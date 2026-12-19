
import shutil
import aiofiles

from uuid import uuid4
from pathlib import Path

from fastapi import (
    APIRouter,
    UploadFile,
    File,
    HTTPException,
    status
)

from app.config.settings import settings
from app.models.job import AudioJob
from app.models.youtube_request import YouTubeRequest
from app.repositories.job_repository import job_repository
from app.workers.audio_worker import audio_worker


router = APIRouter(
    prefix="/api/v1/audio",
    tags=["Audio"]
)


ALLOWED_EXTENSIONS = {
    ".mp3",
    ".mp4",
    ".wav",
    ".flac",
    ".m4a",
    ".ogg",
    ".aac",
    ".webm"
}


@router.post("/separate-youtube", status_code=status.HTTP_202_ACCEPTED)
async def separate_youtube(request: YouTubeRequest):
    job_id = str(uuid4())
    filename = "youtube-" + request.url.rsplit("=", 1)[-1]
    job_repository.save(AudioJob(job_id=job_id, filename=filename))
    audio_worker.submit_youtube(job_id, request.url)
    return {
        "jobId": job_id,
        "filename": filename,
        "status": "PENDING",
        "statusUrl": f"/api/v1/jobs/{job_id}",
    }


@router.post(
    "/separate",
    status_code=status.HTTP_202_ACCEPTED
)
async def separate_audio(
    file: UploadFile = File(...)
):

    filename = Path(file.filename or "").name
    extension = Path(filename).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:

        await file.close()

        raise HTTPException(
            status_code=400,
            detail="Unsupported audio format"
        )

    job_id = str(uuid4())

    directory = (
        settings.storage_path
        / "uploads"
        / job_id
    )

    directory.mkdir(
        parents=True,
        exist_ok=True
    )

    destination = directory / f"original{extension}"

    max_size = (
        settings.max_upload_size_mb
        * 1024
        * 1024
    )

    total_size = 0

    try:

        async with aiofiles.open(
            destination, "wb"
        ) as target:

            while chunk := await file.read(1024 * 1024):

                total_size += len(chunk)

                if total_size > max_size:

                    raise HTTPException(
                        status_code=413,
                        detail="File too large"
                    )

                await target.write(chunk)

        if total_size == 0:

            raise HTTPException(
                status_code=400,
                detail="Empty file"
            )

    except Exception:

        shutil.rmtree(directory, ignore_errors=True)
        raise

    finally:

        await file.close()

    job = AudioJob(
        job_id=job_id,
        filename=filename
    )

    job_repository.save(job)

    audio_worker.submit(
        job_id,
        destination.resolve()
    )

    return {
        "jobId": job_id,
        "filename": filename,
        "status": "PENDING",
        "statusUrl": f"/api/v1/jobs/{job_id}"
    }
