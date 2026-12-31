import logging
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
            result = subprocess.run(
                command, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=settings.youtube_download_timeout_seconds,
            )
            if result.returncode:
                logger.error("YouTube download failed for %s: %s", job_id, result.stderr[-4000:])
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
