
from threading import Lock
from app.models.job import AudioJob


class JobRepository:

    def __init__(self):

        self._jobs: dict[str, AudioJob] = {}
        self._lock = Lock()

    def save(self, job: AudioJob):

        with self._lock:
            self._jobs[job.job_id] = job.model_copy(deep=True)

    def find_by_id(self, job_id: str):

        with self._lock:

            job = self._jobs.get(job_id)

            return job.model_copy(deep=True) if job else None

    def update(self, job_id: str, **kwargs):

        with self._lock:

            job = self._jobs.get(job_id)

            if job is None:
                return None

            updated = job.model_copy(
                update=kwargs,
                deep=True
            )

            self._jobs[job_id] = updated

            return updated.model_copy(deep=True)


job_repository = JobRepository()
