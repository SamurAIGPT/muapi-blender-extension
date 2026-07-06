from __future__ import annotations

from typing import Any
from .base import VisualMuapiModel

__all__ = [
    "FluxDevImage",
    "FluxSchnellImage",
    "FluxKontextT2I",
    "FluxKontextI2I",
    "HiDreamImage",
]


class FluxDevImage(VisualMuapiModel):
    endpoint = "flux-dev-image"
    display_name = "Flux.1 Dev"
    description = "Flux.1 Developer model for high quality detail"


class FluxSchnellImage(VisualMuapiModel):
    endpoint = "flux-schnell-image"
    display_name = "Flux.1 Schnell"
    description = "Flux.1 Schnell model for fast generation"


class FluxKontextT2I(VisualMuapiModel):
    endpoint = "flux-kontext-dev-t2i"
    display_name = "Flux Kontext T2I"
    description = "Flux Kontext text-to-image with layout precision"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        params = {
            "prompt": kwargs.get("prompt", ""),
            "aspect_ratio": kwargs.get("aspect_ratio", "1:1"),
            "num_images": kwargs.get("num_images", 1),
        }
        return params


class FluxKontextI2I(VisualMuapiModel):
    endpoint = "flux-kontext-dev-i2i"
    display_name = "Flux Kontext I2I"
    description = "Flux Kontext image-to-image style transfer"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        params = {
            "prompt": kwargs.get("prompt", ""),
            "images_list": kwargs.get("images_list", []),
            "aspect_ratio": kwargs.get("aspect_ratio", "1:1"),
            "num_images": kwargs.get("num_images", 1),
        }
        return params


class HiDreamImage(VisualMuapiModel):
    endpoint = "hidream_i1_fast_image"
    display_name = "HiDream Fast Image"
    description = "HiDream model for high speed generation"
