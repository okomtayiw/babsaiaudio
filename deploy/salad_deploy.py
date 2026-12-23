"""Update one existing group. Standard library only; never creates a group.

Official API verified on 2026-12-24. See DEPLOYMENT.md for reference links.
Only call this script when a deployment or rollback is explicitly intended.
"""
import json
import os
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward API credentials to a redirected host.


def request(url, key, method="GET", payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json"}
    if key:
        headers["Salad-Api-Key"] = key
    if data is not None:
        headers["Content-Type"] = "application/merge-patch+json"
    try:
        with build_opener(NoRedirect()).open(
                Request(url, data=data, headers=headers, method=method), timeout=30) as response:
            return json.load(response)
    except HTTPError as exc:
        # Response bodies can contain configuration/secrets. Do not print them.
        raise RuntimeError(f"{method} request failed: HTTP {exc.code}") from None
    except URLError:
        raise RuntimeError(f"{method} request failed: network/TLS error") from None


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"Missing configuration: {name}")
    return value


def patch_payload(image):
    username = os.environ.get("GHCR_USERNAME", "")
    token = os.environ.get("GHCR_READ_TOKEN", "")
    if bool(username) != bool(token):
        raise ValueError("Set both GHCR_USERNAME and GHCR_READ_TOKEN for private GHCR")
    container = {"image": image}
    # Salad requires private registry credentials again when changing the image.
    if token:
        container["registry_authentication"] = {
            "basic": {"username": username, "password": token}}
    return {"container": container}


def preserved_config(group):
    # Compare all group settings, excluding server-maintained metadata and the
    # image/registry authentication fields this deployment intentionally changes.
    ignored = {"container", "current_state", "pending_change", "version",
               "create_time", "update_time"}
    result = {k: v for k, v in group.items() if k not in ignored}
    result["container"] = {k: v for k, v in group["container"].items()
                           if k not in {"image", "registry_authentication", "hash", "size"}}
    return result


def wait_ready(url, key, image, previous_config, gateway):
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        try:
            group = request(url, key)
            if preserved_config(group) != previous_config:
                raise ValueError("Group configuration changed during rollout; inspect SaladCloud before continuing")
            instances = request(url + "/instances", key)["instances"]
            ready = (
                group["container"]["image"] == image
                and group.get("pending_change") is False
                and len(instances) == group["replicas"]
                and all(i.get("ready") is True and i.get("version") == group["version"]
                        for i in instances)
            )
            if ready:
                health = request(gateway + "/health", os.environ.get("SALAD_GATEWAY_API_KEY", ""))
                if health.get("status") == "UP":
                    return
        except RuntimeError as exc:
            print(f"Waiting: {exc}", flush=True)
        print("Waiting for requested image, instance version, readiness and /health...", flush=True)
        time.sleep(20)
    raise RuntimeError("Rollout did not become healthy within 30 minutes")


def main():
    key = required("SALAD_API_KEY")
    names = [required(n) for n in ("SALAD_ORGANIZATION", "SALAD_PROJECT", "SALAD_CONTAINER_GROUP")]
    for name in names:
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,61}[a-z0-9]", name):
            raise ValueError("Invalid SaladCloud organization/project/group name")
    image = required("DEPLOY_IMAGE")
    if not re.fullmatch(r"ghcr\.io/[a-z0-9_.-]+/babs-audio-ai:[0-9a-f]{40}", image):
        raise ValueError("DEPLOY_IMAGE must use the full 40-character commit SHA tag")
    gateway = required("SALAD_GATEWAY_URL").rstrip("/")
    parsed = urlsplit(gateway)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment or parsed.port not in (None, 443)):
        raise ValueError("SALAD_GATEWAY_URL must be an HTTPS origin with no path or credentials")
    payload = patch_payload(image)
    org, project, name = names
    url = f"https://api.salad.com/api/public/organizations/{org}/projects/{project}/containers/{name}"
    before = request(url, key)
    if before.get("pending_change"):
        raise ValueError("Group already has a pending change; wait before deploying")
    if before.get("replicas") != 1:
        raise ValueError("Existing in-memory jobs require exactly one replica; configure this in the portal first")
    previous = before["container"]["image"]
    baseline = preserved_config(before)
    print(f"Previous image: {previous}\nRequested image: {image}", flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as file:
            file.write(f"Previous image (rollback): `{previous}`\n\nRequested image: `{image}`\n\n")
    # Keep this record before attempting PATCH, including ambiguous network failure.
    # Never serialize the full GET response, which may include credentials.
    try:
        request(url, key, "PATCH", payload)
        wait_ready(url, key, image, baseline, gateway)
    except Exception:
        print(f"Deployment is not validated. Inspect the group. Previous image: {previous}. "
              "Use the documented manual rollback; no automatic rollback was attempted.", file=sys.stderr)
        raise
    print("Deployment validated: requested version ready and /health UP", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"SaladCloud deployment failed: {exc}", file=sys.stderr)
        sys.exit(1)
