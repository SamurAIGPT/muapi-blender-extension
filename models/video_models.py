from __future__ import annotations

from typing import Any
from .base import MuapiModel

__all__ = [
    "Veo3FastT2V",
    "Veo3FastI2V",
    "Veo3T2V",
    "Veo3I2V",
]


class Veo3FastT2V(MuapiModel):
    endpoint = "veo3-fast-text-to-video"
    display_name = "Veo 3.1 Fast Text-to-Video"
    description = "Generate fast, short video clips from text prompts"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "prompt": kwargs.get("prompt", ""),
            "aspect_ratio": kwargs.get("aspect_ratio", "16:9"),
        }


class Veo3FastI2V(MuapiModel):
    endpoint = "veo3-fast-image-to-video"
    display_name = "Veo 3.1 Fast Image-to-Video"
    description = "Animate an input image using fast Veo 3.1 model"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "prompt": kwargs.get("prompt", ""),
            "images_list": kwargs.get("images_list", []),
            "aspect_ratio": kwargs.get("aspect_ratio", "16:9"),
        }


class Veo3T2V(MuapiModel):
    endpoint = "veo3-text-to-video"
    display_name = "Veo 3.1 Text-to-Video"
    description = "High quality text-to-video generation"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "prompt": kwargs.get("prompt", ""),
            "aspect_ratio": kwargs.get("aspect_ratio", "16:9"),
        }


class Veo3I2V(MuapiModel):
    endpoint = "veo3-image-to-video"
    display_name = "Veo 3.1 Image-to-Video"
    description = "High quality image-to-video generation"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "prompt": kwargs.get("prompt", ""),
            "images_list": kwargs.get("images_list", []),
            "aspect_ratio": kwargs.get("aspect_ratio", "16:9"),
        }
