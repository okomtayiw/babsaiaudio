import re
from urllib.parse import parse_qs, urlsplit

from pydantic import BaseModel, Field, field_validator


class YouTubeRequest(BaseModel):
    url: str = Field(max_length=2048, description="URL satu video YouTube, bukan playlist")

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parts = urlsplit(value.strip())
        if (parts.scheme not in {"http", "https"} or parts.username
                or parts.password or parts.port not in {None, 80, 443}):
            raise ValueError("Gunakan URL video YouTube yang valid")
        host = (parts.hostname or "").lower()
        path = parts.path.strip("/").split("/")
        video_id = ""
        if host in {"youtu.be", "www.youtu.be"} and len(path) == 1:
            video_id = path[0]
        elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
            if parts.path == "/watch":
                video_id = parse_qs(parts.query).get("v", [""])[0]
            elif len(path) == 2 and path[0] in {"shorts", "embed", "live"}:
                video_id = path[1]
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            raise ValueError("Gunakan URL satu video YouTube dengan ID yang valid")
        return f"https://www.youtube.com/watch?v={video_id}"
