from __future__ import annotations

from typing import Any
from .base import MuapiModel

__all__ = [
    "MMAudioT2A",
    "MMAudioV2V",
]


class MMAudioT2A(MuapiModel):
    endpoint = "mmaudio-v2/text-to-audio"
    display_name = "MMAudio v2 Text-to-Audio"
    description = "Generate speech, sound effects, or music from a prompt"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "prompt": kwargs.get("prompt", ""),
            "duration": min(max(int(kwargs.get("duration", 8)), 1), 30),
        }


class MMAudioV2V(MuapiModel):
    endpoint = "mmaudio-v2/video-to-video"
    display_name = "MMAudio v2 Video-to-Audio"
    description = "Generate audio/foley effects matched to an input video"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "prompt": kwargs.get("prompt", ""),
            "video_url": kwargs.get("video_url", ""),
            "duration": min(max(int(kwargs.get("duration", 8)), 1), 30),
        }
