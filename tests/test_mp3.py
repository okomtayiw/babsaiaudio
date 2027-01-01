import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config.settings import settings
from app.main import app
from app.models.job import AudioJob, JobStatus
from app.repositories.job_repository import job_repository
from app.services.separation_service import separation_service


class Mp3Tests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "Requires FFmpeg")
    def test_export_and_download(self):
        job = AudioJob(job_id="mp3-test", filename="sample.wav", status=JobStatus.COMPLETED)
        with tempfile.TemporaryDirectory() as tmp, patch.object(settings, "storage_path", Path(tmp)), \
                patch.object(job_repository, "find_by_id", return_value=job):
            source = Path(tmp)
            results = source / "results" / job.job_id
            results.mkdir(parents=True)
            stems = ["vocals", "drums", "bass", "guitar", "other"]
            for stem in stems + ["piano"]:
                with wave.open(str(source / f"{stem}.wav"), "wb") as wav:
                    wav.setparams((2, 2, 44100, 0, "NONE", ""))
                    sample = b"\x00\x10" if stem == "piano" else b"\x00\x00"
                    wav.writeframes(sample * 88200)
            separation_service.export_mp3(source, results)
            client = TestClient(app)
            tracks = client.get("/api/v1/jobs/mp3-test/result").json()["tracks"]
            self.assertEqual([t["filename"] for t in tracks], [s + ".mp3" for s in stems])
            for track in tracks:
                response = client.get(track["url"])
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["content-type"], "audio/mpeg")
                self.assertEqual(track["contentType"], "audio/mpeg")
                self.assertIn(track["filename"], response.headers["content-disposition"])
                self.assertEqual(len(response.content), track["fileSize"])
                decoded = subprocess.run([
                    "ffmpeg", "-i", str(results / track["filename"]), "-f", "s16le", "-"
                ], check=True, capture_output=True)
                self.assertIn(b"320 kb/s", decoded.stderr)
                self.assertEqual(len(decoded.stdout), 44100 * 4)
                if track["stem"] == "other":
                    self.assertTrue(any(decoded.stdout))
