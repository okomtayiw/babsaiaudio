
from enum import Enum
from datetime import datetime, timezone
from pydantic import BaseModel, Field


class JobStatus(str, Enum):

    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class AudioJob(BaseModel):

    job_id: str
    filename: str

    status: JobStatus = JobStatus.PENDING
    stage: str = "QUEUED"

    error: str | None = None

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    completed_at: datetime | None = None
