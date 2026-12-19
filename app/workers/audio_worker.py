
import logging

from pathlib import Path
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor

from app.models.job import JobStatus
from app.repositories.job_repository import job_repository
from app.services.separation_service import separation_service
from app.services.youtube_service import youtube_service, YouTubeDownloadError


logger = logging.getLogger(__name__)


class AudioWorker:

    def __init__(self):

        self.executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="audio-worker"
        )

    def submit(self, job_id: str, source: Path):

        self.executor.submit(
            self.process,
            job_id,
            source
        )

    def submit_youtube(self, job_id: str, url: str):
        self.executor.submit(self.process, job_id, None, url)

    def process(self, job_id: str, source: Path | None, youtube_url: str | None = None):

        try:

            job_repository.update(
                job_id,
                status=JobStatus.PROCESSING
            )

            if youtube_url is not None:
                job_repository.update(job_id, stage="DOWNLOADING")
                source = youtube_service.download(job_id, youtube_url)
                job_repository.update(job_id, filename=source.name)

            separation_service.process(
                job_id,
                source,
                on_stage=lambda stage: job_repository.update(
                    job_id,
                    stage=stage
                )
            )

            job_repository.update(
                job_id,
                status=JobStatus.COMPLETED,
                stage="COMPLETED",
                completed_at=datetime.now(timezone.utc)
            )

        except Exception as exc:

            logger.exception(
                "Audio processing failed: %s",
                job_id
            )

            job_repository.update(
                job_id,
                status=JobStatus.FAILED,
                stage="FAILED",
                error=str(exc) if isinstance(exc, YouTubeDownloadError) else "Audio processing failed"
            )

    def shutdown(self):

        self.executor.shutdown(wait=True)


audio_worker = AudioWorker()
