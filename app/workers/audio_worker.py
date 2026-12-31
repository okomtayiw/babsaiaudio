
import logging
import time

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

        logger.info("job.queued job_id=%s source=upload", job_id)
        self.executor.submit(
            self.process,
            job_id,
            source
        )

    def submit_youtube(self, job_id: str, url: str):
        logger.info("job.queued job_id=%s source=youtube", job_id)
        self.executor.submit(self.process, job_id, None, url)

    def process(self, job_id: str, source: Path | None, youtube_url: str | None = None):

        started = time.monotonic()
        logger.info("job.started job_id=%s", job_id)

        def on_stage(stage):
            logger.info("job.stage job_id=%s stage=%s", job_id, stage)
            return job_repository.update(job_id, stage=stage)

        try:

            job_repository.update(
                job_id,
                status=JobStatus.PROCESSING
            )

            if youtube_url is not None:
                logger.info("job.stage job_id=%s stage=DOWNLOADING", job_id)
                job_repository.update(job_id, stage="DOWNLOADING")
                source = youtube_service.download(job_id, youtube_url)
                job_repository.update(job_id, filename=source.name)

            separation_service.process(
                job_id,
                source,
                on_stage=on_stage
            )

            job_repository.update(
                job_id,
                status=JobStatus.COMPLETED,
                stage="COMPLETED",
                completed_at=datetime.now(timezone.utc)
            )
            logger.info("job.completed job_id=%s duration_seconds=%.3f", job_id,
                        time.monotonic() - started)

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
            logger.error("job.failed job_id=%s duration_seconds=%.3f", job_id,
                         time.monotonic() - started)

    def shutdown(self):

        self.executor.shutdown(wait=True)


audio_worker = AudioWorker()
