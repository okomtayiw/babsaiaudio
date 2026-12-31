"""Generate production Uvicorn logging configuration without changing the app."""
import json
import os
from pathlib import Path


def write_config(storage_path, level="info"):
    levels = {"trace": 5, "debug": 10, "info": 20, "warning": 30,
              "error": 40, "critical": 50}
    if level.lower() not in levels:
        raise ValueError(f"Unsupported log level: {level}")
    directory = Path(storage_path).resolve() / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    handlers = ["console", "file"]
    config = {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {"access_redaction": {"()": "app.request_logging.AccessLogFilter"}},
        "formatters": {"standard": {
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
        "handlers": {
            "console": {"class": "logging.StreamHandler", "stream": "ext://sys.stderr",
                        "formatter": "standard"},
            "file": {"class": "logging.handlers.RotatingFileHandler",
                     "filename": str(directory / "audioai.log"), "encoding": "utf-8",
                     "maxBytes": 10 * 1024 * 1024, "backupCount": 5,
                     "formatter": "standard"},
        },
        "root": {"handlers": handlers, "level": levels[level.lower()]},
        "loggers": {
            "uvicorn": {"handlers": handlers, "level": levels[level.lower()],
                        "propagate": False},
            "uvicorn.error": {"handlers": [], "level": levels[level.lower()],
                              "propagate": True},
            "uvicorn.access": {"handlers": handlers, "level": levels[level.lower()],
                               "filters": ["access_redaction"],
                               "propagate": False},
        },
    }
    path = directory / "logging.json"
    path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    print(write_config(os.environ["STORAGE_PATH"], os.environ.get("UVICORN_LOG_LEVEL", "info")))
