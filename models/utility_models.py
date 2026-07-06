from __future__ import annotations

from typing import Any
from .base import MuapiModel

__all__ = [
    "MuapiImageUpscale",
    "MuapiBackgroundRemover",
    "MuapiImageFaceSwap",
]


class MuapiImageUpscale(MuapiModel):
    endpoint = "ai-image-upscale"
    display_name = "MuAPI Image Upscale"
    description = "Upscale input image using super resolution"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "image_url": kwargs.get("image_url", ""),
        }


class MuapiBackgroundRemover(MuapiModel):
    endpoint = "ai-background-remover"
    display_name = "MuAPI Background Remover"
    description = "Remove background from an image"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "image_url": kwargs.get("image_url", ""),
        }


class MuapiImageFaceSwap(MuapiModel):
    endpoint = "ai-image-face-swap"
    display_name = "MuAPI Image Face Swap"
    description = "Swap faces between base image and swap image"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "image_url": kwargs.get("image_url", ""),
            "swap_url": kwargs.get("swap_url", ""),
            "target_index": int(kwargs.get("target_index", 0)),
        }
