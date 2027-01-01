import base64
import logging
import os
import tempfile
from contextlib import ExitStack
import shutil
import subprocess
import sys
from pathlib import Path

from app.config.settings import settings
from app.models.youtube_request import YouTubeRequest

logger = logging.getLogger(__name__)


class YouTubeDownloadError(Exception):
    pass


class YouTubeService:
    def _cookie_file(self, stack: ExitStack) -> Path:
        try:
            data = base64.b64decode(settings.youtube_cookies_base64.get_secret_value().strip(), validate=True)
            lines = data.decode("utf-8-sig").splitlines()
        except ValueError:
            raise YouTubeDownloadError("Konfigurasi Base64 cookies YouTube tidak valid.") from None
        if not lines or lines[0] not in ("# Netscape HTTP Cookie File", "# HTTP Cookie File") or not any(
            len(line.split("\t")) == 7 and not line.removeprefix("#HttpOnly_").startswith("#")
            for line in lines[1:]
        ):
            raise YouTubeDownloadError("Cookies YouTube harus berupa file Netscape yang tidak kosong.")
        path = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "cookies.txt"
        path.write_bytes(("\n".join(lines) + "\n").encode())
        return path

    def download(self, job_id: str, url: str) -> Path:
        url = YouTubeRequest(url=url).url
        logger.info("youtube.download.started job_id=%s", job_id)
        directory = settings.storage_path.resolve() / "uploads" / job_id
        directory.mkdir(parents=True, exist_ok=False)
        max_size = settings.youtube_max_download_size_mb * 1024 * 1024
        command = [
            sys.executable, "-m", "yt_dlp", "--ignore-config",
            "--no-playlist", "--no-progress", "--no-warnings",
            "--js-runtimes", "node", "--format", "bestaudio",
            "--max-filesize", str(max_size),
            "--match-filters",
            f"duration <= {settings.youtube_max_duration_seconds} & !is_live & !is_upcoming",
            "--socket-timeout", "20", "--retries", "2", "--fragment-retries", "2",
            "--output", str(directory / "original.%(ext)s"), url,
        ]
        try:
            with ExitStack() as stack:
                if settings.youtube_cookies_enabled:
                    command[-1:-1] = ["--cookies", str(self._cookie_file(stack))]
                env = {k: v for k, v in os.environ.items() if k.upper() != "YOUTUBE_COOKIES_BASE64"}
                result = subprocess.run(
                    command, capture_output=True, text=True, encoding="utf-8", env=env,
                    errors="replace", timeout=settings.youtube_download_timeout_seconds,
                )
            if result.returncode:
                # Malformed cookie warnings can include the entire cookie line.
                detail = result.stderr[-4000:]
                if settings.youtube_cookies_enabled:
                    detail = next((s for s in ("HTTP Error 429", "LOGIN_REQUIRED", "Sign in to confirm")
                                   if s in result.stderr), f"exit code {result.returncode}")
                logger.error("YouTube download failed for %s: %s", job_id, detail)
                raise YouTubeDownloadError(
                    "Tidak dapat mengambil audio YouTube. Pastikan video publik dan tersedia; "
                    "periksa koneksi serta log server."
                )
            files = [p for p in directory.glob("original.*")
                     if p.is_file() and p.suffix in {".m4a", ".webm", ".mp3", ".ogg", ".opus", ".mp4"}]
            if len(files) != 1:
                raise YouTubeDownloadError(
                    "Audio tidak diunduh. Video harus bukan siaran langsung dan durasinya "
                    f"maksimal {settings.youtube_max_duration_seconds} detik; ukuran maksimal "
                    f"{settings.youtube_max_download_size_mb} MB."
                )
            if not 0 < files[0].stat().st_size <= max_size:
                raise YouTubeDownloadError("Ukuran audio kosong atau melewati batas unduhan.")
            logger.info("youtube.download.completed job_id=%s bytes=%s", job_id,
                        files[0].stat().st_size)
            return files[0]
        except subprocess.TimeoutExpired as exc:
            logger.warning("youtube.download.timeout job_id=%s", job_id)
            shutil.rmtree(directory, ignore_errors=True)
            raise YouTubeDownloadError("Pengambilan audio melewati batas waktu. Coba kembali.") from exc
        except Exception:
            shutil.rmtree(directory, ignore_errors=True)
            raise


youtube_service = YouTubeService()
