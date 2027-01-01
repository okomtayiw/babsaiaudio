import base64
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from unittest.mock import patch
from yt_dlp.utils import match_filter_func

from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.main import app
from app.config.settings import settings
from app.models.job import AudioJob, JobStatus
from app.models.youtube_request import YouTubeRequest
from app.repositories.job_repository import job_repository
from app.services.youtube_service import YouTubeDownloadError, youtube_service
from app.workers.audio_worker import AudioWorker

URL = "https://www.youtube.com/watch?v=BaW_jenozKc"


class YouTubeTests(unittest.TestCase):
    def test_cookie_file_lifetime(self):
        data = b"# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tfake-secret\n"
        secret = SecretStr(base64.b64encode(data).decode())
        for outcome in ("success", "failure", "timeout"):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as tmp, patch.multiple(
                settings, storage_path=Path(tmp), youtube_cookies_enabled=True, youtube_cookies_base64=secret
            ):
                paths = []

                def download(command, **kwargs):
                    path = Path(command[command.index("--cookies") + 1])
                    paths.append(path)
                    self.assertEqual(path.read_bytes(), data)
                    self.assertNotIn("YOUTUBE_COOKIES_BASE64", kwargs["env"])
                    if outcome == "timeout":
                        raise TimeoutExpired(command, 1)
                    if outcome == "failure":
                        return CompletedProcess(command, 1, "", "fake-secret")
                    (Path(tmp) / "uploads/job/original.webm").write_bytes(b"audio")
                    return CompletedProcess(command, 0, "", "")

                with patch("app.services.youtube_service.subprocess.run", side_effect=download), \
                        self.assertLogs("app.services.youtube_service", level="INFO") as logs:
                    if outcome == "success":
                        youtube_service.download("job", URL)
                    else:
                        with self.assertRaises(YouTubeDownloadError):
                            youtube_service.download("job", URL)
                self.assertFalse(paths[0].exists())
                self.assertNotIn("fake-secret", str(logs.output))

    def test_bad_cookies_fail_before_download(self):
        for value in ("", "!!!", "YWJj"):
            with tempfile.TemporaryDirectory() as tmp, patch.multiple(
                settings, storage_path=Path(tmp), youtube_cookies_enabled=True,
                youtube_cookies_base64=SecretStr(value)
            ), patch("app.services.youtube_service.subprocess.run") as run:
                with self.assertRaises(YouTubeDownloadError):
                    youtube_service.download("job", URL)
                run.assert_not_called()

    def test_download_filter_rejects_live_long_and_unknown_duration(self):
        check = match_filter_func("duration <= 900 & !is_live & !is_upcoming")
        self.assertIsNone(check({"duration": 10}, incomplete=False))
        for info in [{"duration": 901}, {"duration": 10, "is_live": True},
                     {"duration": 10, "is_upcoming": True}, {}]:
            self.assertIsNotNone(check(info, incomplete=False))

    def test_supported_urls_are_canonicalized(self):
        for url in [URL + "&list=playlist", "https://youtu.be/BaW_jenozKc?t=1",
                    "https://m.youtube.com/shorts/BaW_jenozKc",
                    "https://music.youtube.com/watch?v=BaW_jenozKc",
                    "https://www.youtube.com/embed/BaW_jenozKc"]:
            with self.subTest(url=url):
                self.assertEqual(YouTubeRequest(url=url).url, URL)

    def test_invalid_urls_are_rejected(self):
        for url in ["http://localhost/file", "https://youtube.com.evil.com/watch?v=BaW_jenozKc",
                    "https://youtube.com/playlist?list=test", "file:///test",
                    "https://user@youtube.com/watch?v=BaW_jenozKc",
                    "https://youtube.com:9999/watch?v=BaW_jenozKc", "https://youtu.be/invalid"]:
            with self.subTest(url=url), self.assertRaises(ValidationError):
                YouTubeRequest(url=url)

    def test_endpoint_queues_without_downloading(self):
        with patch("app.controllers.audio_controller.audio_worker.submit_youtube") as submit:
            response = TestClient(app).post("/api/v1/audio/separate-youtube", json={"url": URL})
            self.assertEqual(response.status_code, 202)
            job_id = response.json()["jobId"]
            submit.assert_called_once_with(job_id, URL)
            status = TestClient(app).get(response.json()["statusUrl"])
            self.assertEqual(status.json()["status"], "PENDING")

    def test_invalid_request_does_not_queue(self):
        with patch("app.controllers.audio_controller.audio_worker.submit_youtube") as submit:
            for data in [{}, {"url": "https://example.com"}]:
                self.assertEqual(TestClient(app).post("/api/v1/audio/separate-youtube", json=data).status_code, 422)
            submit.assert_not_called()

    def test_existing_upload_still_queues(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(settings, "storage_path", Path(tmp)), \
                patch("app.controllers.audio_controller.audio_worker.submit") as submit:
            response = TestClient(app).post("/api/v1/audio/separate", files={"file": ("test.wav", b"audio", "audio/wav")})
            self.assertEqual(response.status_code, 202)
            source = submit.call_args.args[1]
            self.assertEqual(source.read_bytes(), b"audio")

    def test_download_returns_audio_and_sets_limits(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(settings, "storage_path", Path(tmp)):
            def download(command, **kwargs):
                path = Path(tmp) / "uploads" / "job" / "original.webm"
                path.write_bytes(b"audio")
                self.assertIn("--no-playlist", command)
                self.assertNotIn("--cookies", command)
                self.assertIn("--max-filesize", command)
                self.assertIn("duration <= 900 & !is_live & !is_upcoming", command)
                self.assertEqual(command[-1], URL)
                self.assertEqual(kwargs["timeout"], settings.youtube_download_timeout_seconds)
                return CompletedProcess(command, 0, "", "")
            with patch("app.services.youtube_service.subprocess.run", side_effect=download):
                self.assertEqual(youtube_service.download("job", URL).read_bytes(), b"audio")

    def test_failed_or_filtered_download_cleans_directory(self):
        for code in [0, 1]:
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(settings, "storage_path", Path(tmp)), \
                    patch("app.services.youtube_service.subprocess.run", return_value=CompletedProcess([], code, "", "error")):
                with self.assertRaises(YouTubeDownloadError):
                    youtube_service.download("job", URL)
                self.assertFalse((Path(tmp) / "uploads/job").exists())

    def test_timeout_cleans_partial_download(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(settings, "storage_path", Path(tmp)):
            def timeout(*args, **kwargs):
                (Path(tmp) / "uploads/job/original.webm.part").write_bytes(b"partial")
                raise TimeoutExpired("yt-dlp", 300)
            with patch("app.services.youtube_service.subprocess.run", side_effect=timeout):
                with self.assertRaisesRegex(YouTubeDownloadError, "batas waktu"):
                    youtube_service.download("job", URL)
                self.assertFalse((Path(tmp) / "uploads/job").exists())

    def test_size_check_cleans_download(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(settings, "storage_path", Path(tmp)), \
                patch.object(settings, "youtube_max_download_size_mb", 0):
            def download(*args, **kwargs):
                (Path(tmp) / "uploads/job/original.m4a").write_bytes(b"audio")
                return CompletedProcess([], 0, "", "")
            with patch("app.services.youtube_service.subprocess.run", side_effect=download):
                with self.assertRaises(YouTubeDownloadError):
                    youtube_service.download("job", URL)
                self.assertFalse((Path(tmp) / "uploads/job").exists())

    def test_worker_downloads_then_separates(self):
        worker = AudioWorker()
        self.addCleanup(worker.shutdown)
        job_repository.save(AudioJob(job_id="worker-success", filename="youtube"))
        with patch("app.workers.audio_worker.youtube_service.download", return_value=Path("original.webm")) as download, \
                patch("app.workers.audio_worker.separation_service.process") as separate:
            worker.process("worker-success", None, URL)
            download.assert_called_once_with("worker-success", URL)
            self.assertEqual(separate.call_args.args, ("worker-success", Path("original.webm")))
            self.assertEqual(job_repository.find_by_id("worker-success").status, JobStatus.COMPLETED)

    def test_worker_reports_download_failure_without_separating(self):
        worker = AudioWorker()
        self.addCleanup(worker.shutdown)
        job_repository.save(AudioJob(job_id="worker-failed", filename="youtube"))
        with patch("app.workers.audio_worker.youtube_service.download", side_effect=YouTubeDownloadError("Unduhan gagal")), \
                patch("app.workers.audio_worker.separation_service.process") as separate:
            worker.process("worker-failed", None, URL)
            separate.assert_not_called()
            job = job_repository.find_by_id("worker-failed")
            self.assertEqual(job.status, JobStatus.FAILED)
            self.assertEqual(job.error, "Unduhan gagal")


if __name__ == "__main__":
    unittest.main()
