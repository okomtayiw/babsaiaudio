
import os
import sys
import shutil
import subprocess
import logging
import time

from pathlib import Path
from app.config.settings import settings


logger = logging.getLogger(__name__)


class SeparationService:

    def run_command(self, command, env=None):

        started = time.monotonic()
        tool = "demucs" if "demucs" in command else Path(command[0]).name
        logger.info("audio.command.started tool=%s", tool)
        try:
            subprocess.run(command, env=env, check=True)
        except Exception:
            logger.exception("audio.command.failed tool=%s duration_seconds=%.3f",
                             tool, time.monotonic() - started)
            raise
        logger.info("audio.command.completed tool=%s duration_seconds=%.3f",
                    tool, time.monotonic() - started)

    def preprocess(self, source: Path, target: Path):

        self.run_command([
            "ffmpeg",
            "-y",
            "-i", str(source),
            "-vn",
            "-ac", "2",
            "-ar", "44100",
            "-c:a", "pcm_f32le",
            str(target)
        ])

    def separate(self, source: Path, output: Path):

        env = os.environ.copy()

        env["TORCH_HOME"] = str(
            settings.torch_home.resolve()
        )

        env["OMP_NUM_THREADS"] = str(
            settings.demucs_threads
        )

        env["MKL_NUM_THREADS"] = str(
            settings.demucs_threads
        )

        command = [
            sys.executable,
            "-m", "demucs",
            "-n", settings.demucs_model,
            "-d", settings.demucs_device,
            "--shifts", "0",
            "--segment", str(settings.demucs_segment),
            "-j", "1",
            "--float32",
            "-o", str(output),
            str(source)
        ]

        self.run_command(command, env=env)

    def merge_other(self, source: Path, target: Path):

        self.run_command([
            "ffmpeg",
            "-y",
            "-i", str(source / "other.wav"),
            "-i", str(source / "piano.wav"),
            "-filter_complex",
            "amix=inputs=2:duration=longest:normalize=0",
            "-c:a", "pcm_f32le",
            str(target)
        ])

    def process(self, job_id, source, on_stage):

        root = settings.storage_path.resolve()

        processing = root / "processing" / job_id
        results = root / "results" / job_id

        processing.mkdir(parents=True, exist_ok=True)
        results.mkdir(parents=True, exist_ok=True)

        normalized = processing / "audio.wav"
        separated = processing / "separated"

        try:

            on_stage("PREPROCESSING")

            self.preprocess(source, normalized)

            on_stage("SEPARATING")

            self.separate(normalized, separated)

            stem_dir = (
                separated
                / settings.demucs_model
                / "audio"
            )

            on_stage("FINALIZING")

            for stem in [
                "vocals",
                "drums",
                "bass",
                "guitar"
            ]:

                shutil.copy2(
                    stem_dir / f"{stem}.wav",
                    results / f"{stem}.wav"
                )

            self.merge_other(
                stem_dir,
                results / "other.wav"
            )

            return results

        except Exception:

            shutil.rmtree(results, ignore_errors=True)
            raise

        finally:

            shutil.rmtree(
                processing,
                ignore_errors=True
            )


separation_service = SeparationService()
