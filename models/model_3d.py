from __future__ import annotations

from typing import Any
from .base import MuapiModel

__all__ = [
    "TripoP1TextTo3D",
    "TripoP1ImageTo3D",
    "TripoH31TextTo3D",
    "TripoH31ImageTo3D",
    "TripoH31MultiviewTo3D",
    "Meshy6TextTo3D",
    "Meshy6ImageTo3D",
    "Meshy6MultiImageTo3D",
]


class TripoP1TextTo3D(MuapiModel):
    endpoint = "tripo3d-p1-text-to-3d"
    display_name = "Tripo P1 Text-to-3D"
    description = "Generate 3D model from a text prompt using Tripo P1"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "prompt": kwargs.get("prompt", ""),
            "texture": True,
        }


class TripoP1ImageTo3D(MuapiModel):
    endpoint = "tripo3d-p1-image-to-3d"
    display_name = "Tripo P1 Image-to-3D"
    description = "Generate 3D model from an image using Tripo P1"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "image_url": kwargs.get("image_url", ""),
            "texture": True,
        }


class TripoH31TextTo3D(MuapiModel):
    endpoint = "tripo3d-h31-text-to-3d"
    display_name = "Tripo H3.1 Text-to-3D"
    description = "High quality text-to-3D generation using Tripo H3.1"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "prompt": kwargs.get("prompt", ""),
            "texture": True,
            "texture_quality": "standard",
            "geometry_quality": "standard",
        }


class TripoH31ImageTo3D(MuapiModel):
    endpoint = "tripo3d-h31-image-to-3d"
    display_name = "Tripo H3.1 Image-to-3D"
    description = "High quality image-to-3D generation using Tripo H3.1"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "image_url": kwargs.get("image_url", ""),
            "texture": True,
            "texture_quality": "standard",
            "geometry_quality": "standard",
        }


class TripoH31MultiviewTo3D(MuapiModel):
    endpoint = "tripo3d-h31-multiview-to-3d"
    display_name = "Tripo H3.1 Multiview-to-3D"
    description = "Generate 3D model from multiple views using Tripo H3.1"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "images_list": kwargs.get("images_list", []),
            "texture": True,
            "texture_quality": "standard",
            "geometry_quality": "standard",
        }


class Meshy6TextTo3D(MuapiModel):
    endpoint = "meshy-6-text-to-3d"
    display_name = "Meshy v6 Text-to-3D"
    description = "Generate textured 3D model from a text prompt using Meshy v6"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "prompt": kwargs.get("prompt", ""),
            "mode": "full",
            "topology": "triangle",
        }


class Meshy6ImageTo3D(MuapiModel):
    endpoint = "meshy-6-image-to-3d"
    display_name = "Meshy v6 Image-to-3D"
    description = "Generate textured 3D model from an image using Meshy v6"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "image_url": kwargs.get("image_url", ""),
            "should_texture": True,
            "topology": "triangle",
        }


class Meshy6MultiImageTo3D(MuapiModel):
    endpoint = "meshy-6-multi-image-to-3d"
    display_name = "Meshy v6 Multi-Image-to-3D"
    description = "Generate 3D model from multiple angles using Meshy v6"

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        return {
            "images_list": kwargs.get("images_list", []),
            "should_texture": True,
            "topology": "triangle",
        }
