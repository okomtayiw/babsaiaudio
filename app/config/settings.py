
from pathlib import Path
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):

    app_name: str = "AudioAI"
    app_version: str = "1.0.0"
    app_host: str = "127.0.0.1"
    app_port: int = 8888

    storage_path: Path = Path("storage")
    torch_home: Path = Path("models")

    demucs_model: str = "htdemucs_6s"
    demucs_device: str = "cpu"
    demucs_threads: int = 6
    demucs_segment: int = 7

    max_upload_size_mb: int = 100

    youtube_max_duration_seconds: int = 900
    youtube_max_download_size_mb: int = 100
    youtube_download_timeout_seconds: int = 300
    youtube_cookies_enabled: bool = False
    youtube_cookies_base64: SecretStr = SecretStr("")

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore"
    )


settings = Settings()
