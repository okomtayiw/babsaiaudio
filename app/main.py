
import logging

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config.settings import settings
from app.controllers.audio_controller import router as audio_router
from app.controllers.job_controller import router as job_router
from app.workers.audio_worker import audio_worker
from app.request_logging import RequestLoggingMiddleware


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)


@asynccontextmanager
async def lifespan(app: FastAPI):

    for folder in [
        "uploads",
        "processing",
        "results"
    ]:

        (
            settings.storage_path / folder
        ).mkdir(
            parents=True,
            exist_ok=True
        )

    yield

    audio_worker.shutdown()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:5173"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


app.add_middleware(RequestLoggingMiddleware)

app.include_router(audio_router)
app.include_router(job_router)


@app.get("/health", tags=["Health"])
def health():

    return {
        "status": "UP",
        "service": settings.app_name
    }


@app.get("/")
def index():

    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "message": "AudioAI API is running"
    }
