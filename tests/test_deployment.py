"""Deployment safety checks: mock every network call and every wait."""
import os
import unittest
from unittest.mock import patch

from deploy import salad_deploy as deploy


IMAGE = "ghcr.io/example/babs-audio-ai:" + "a" * 40
OLD = "ghcr.io/example/babs-audio-ai:" + "b" * 40
ENV = {
    "SALAD_API_KEY": "fake-key", "SALAD_ORGANIZATION": "example-org",
    "SALAD_PROJECT": "example-project", "SALAD_CONTAINER_GROUP": "audioai",
    "SALAD_GATEWAY_URL": "https://example.invalid", "DEPLOY_IMAGE": IMAGE,
    "GHCR_USERNAME": "example", "GHCR_READ_TOKEN": "fake-read-token",
}


def group(image=OLD, version=1):
    return {"container": {"image": image, "resources": {"cpu": 8, "memory": 16384},
                          "environment_variables": {"DEMUCS_DEVICE": "cuda"}},
            "replicas": 1, "version": version, "pending_change": False,
            "networking": {"port": 8000}, "current_state": {"status": "running"}}


class DeploymentTests(unittest.TestCase):
    def test_patch_only_image_and_registry_authentication(self):
        with patch.dict(os.environ, ENV, clear=True):
            payload = deploy.patch_payload(IMAGE)
        self.assertEqual(set(payload), {"container"})
        self.assertEqual(set(payload["container"]), {"image", "registry_authentication"})
        self.assertEqual(payload["container"]["image"], IMAGE)

    def test_partial_registry_login_rejected(self):
        with patch.dict(os.environ, {"GHCR_USERNAME": "example"}, clear=True):
            with self.assertRaises(ValueError):
                deploy.patch_payload(IMAGE)

    def test_old_instance_does_not_validate_new_deployment(self):
        updated = group(IMAGE, 2)
        responses = [updated, {"instances": [{"ready": True, "version": 1}]},
                     updated, {"instances": [{"ready": True, "version": 2}]},
                     {"status": "UP"}]
        with patch.object(deploy, "request", side_effect=responses) as request, \
                patch.object(deploy.time, "sleep") as sleep:
            deploy.wait_ready("https://example.invalid/group", "fake-key", IMAGE,
                              deploy.preserved_config(group()), "https://example.invalid")
        sleep.assert_called_once_with(20)
        self.assertEqual(request.call_count, 5)

    def test_resource_change_rejected(self):
        updated = group(IMAGE, 2)
        updated["container"]["resources"]["cpu"] = 4
        with patch.object(deploy, "request", return_value=updated):
            with self.assertRaises(ValueError):
                deploy.wait_ready("url", "key", IMAGE, deploy.preserved_config(group()), "gateway")

    def test_server_image_metadata_can_change(self):
        before = group()
        before["container"].update(hash="sha256:old", size=100)
        after = group(IMAGE, 2)
        after["container"].update(hash="sha256:new", size=200)
        self.assertEqual(deploy.preserved_config(before), deploy.preserved_config(after))

    def test_pending_change_or_multiple_replicas_never_patch(self):
        for field, value in [("pending_change", True), ("replicas", 2)]:
            before = group()
            before[field] = value
            with self.subTest(field=field), patch.dict(os.environ, ENV, clear=True), \
                    patch.object(deploy, "request", return_value=before) as request:
                with self.assertRaises(ValueError):
                    deploy.main()
                self.assertEqual(request.call_count, 1)
                self.assertEqual(len(request.call_args.args), 2)

    def test_success_uses_patch_on_existing_group_only(self):
        with patch.dict(os.environ, ENV, clear=True), \
                patch.object(deploy, "request", side_effect=[group(), group(IMAGE, 2)]) as request, \
                patch.object(deploy, "wait_ready") as wait:
            deploy.main()
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.args[2], "PATCH")
        self.assertTrue(request.call_args.args[0].endswith("/containers/audioai"))
        wait.assert_called_once()

    def test_timeout_fails_without_automatic_rollback(self):
        with patch.dict(os.environ, ENV, clear=True), \
                patch.object(deploy, "request", side_effect=[group(), group(IMAGE, 2)]) as request, \
                patch.object(deploy, "wait_ready", side_effect=RuntimeError("timeout")):
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                deploy.main()
        self.assertEqual(request.call_count, 2)

    def test_latest_tag_rejected_before_network(self):
        with patch.dict(os.environ, {**ENV, "DEPLOY_IMAGE": "ghcr.io/example/babs-audio-ai:latest"}, clear=True), \
                patch.object(deploy, "request") as request:
            with self.assertRaises(ValueError):
                deploy.main()
            request.assert_not_called()
