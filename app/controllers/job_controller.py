
from fastapi import (
    APIRouter,
    HTTPException,
    Request
)

from fastapi.responses import FileResponse

from app.config.settings import settings
from app.models.job import JobStatus
from app.repositories.job_repository import job_repository


router = APIRouter(
    prefix="/api/v1/jobs",
    tags=["Jobs"]
)


STEMS = [
    "vocals",
    "drums",
    "bass",
    "guitar",
    "other"
]


def get_job_or_throw(job_id):

    job = job_repository.find_by_id(job_id)

    if job is None:

        raise HTTPException(
            status_code=404,
            detail="Job not found"
        )

    return job


def get_completed_job(job_id):

    job = get_job_or_throw(job_id)

    if job.status != JobStatus.COMPLETED:

        raise HTTPException(
            status_code=409,
            detail="Job is not completed"
        )

    return job


@router.get("/{job_id}")
def get_job(job_id: str):

    job = get_job_or_throw(job_id)

    return {
        "jobId": job.job_id,
        "filename": job.filename,
        "status": job.status,
        "stage": job.stage,
        "error": job.error,
        "createdAt": job.created_at,
        "completedAt": job.completed_at
    }


@router.get("/{job_id}/result")
def get_result(job_id: str, request: Request):

    job = get_completed_job(job_id)

    tracks = []

    for stem in STEMS:

        path = (
            settings.storage_path
            / "results"
            / job_id
            / f"{stem}.wav"
        )

        if not path.is_file():

            raise HTTPException(
                status_code=404,
                detail="Result file missing"
            )

        tracks.append({
            "stem": stem,
            "filename": f"{stem}.wav",
            "fileSize": path.stat().st_size,
            "contentType": "audio/wav",
            "url": str(
                request.url_for(
                    "get_audio_file",
                    job_id=job_id,
                    stem=stem
                )
            )
        })

    return {
        "jobId": job_id,
        "filename": job.filename,
        "status": job.status,
        "totalTracks": len(tracks),
        "tracks": tracks
    }


@router.get(
    "/{job_id}/files/{stem}",
    name="get_audio_file"
)
def get_audio_file(job_id: str, stem: str):

    get_completed_job(job_id)

    if stem not in STEMS:

        raise HTTPException(
            status_code=400,
            detail="Invalid stem"
        )

    path = (
        settings.storage_path
        / "results"
        / job_id
        / f"{stem}.wav"
    )

    if not path.is_file():

        raise HTTPException(
            status_code=404,
            detail="Audio file not found"
        )

    return FileResponse(
        path=path,
        media_type="audio/wav",
        filename=f"{stem}.wav",
        content_disposition_type="inline"
    )
