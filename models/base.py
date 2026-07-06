from __future__ import annotations

from abc import ABCMeta
from typing import Any, ClassVar

__all__ = [
    "MuapiModel",
    "VisualMuapiModel",
]


class MuapiModel(metaclass=ABCMeta):
    """Abstract base class for all MuAPI model integrations."""

    enabled: ClassVar[bool] = True
    endpoint: ClassVar[str]
    display_name: ClassVar[str]
    description: ClassVar[str] = ""
    static_parameters: ClassVar[dict[str, Any] | None] = None

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        """Build and return the API request parameters for this model."""
        params = dict(cls.static_parameters or {})
        return params

    @classmethod
    def catalog(cls) -> dict[str, type[MuapiModel]]:
        catalog: dict[str, type[MuapiModel]] = {}
        for subcls in cls.__subclasses__():
            # Handle direct and nested subclasses
            if subcls.__subclasses__():
                for subsubcls in subcls.__subclasses__():
                    catalog[subsubcls.__name__] = subsubcls
            else:
                catalog[subcls.__name__] = subcls
        return catalog

    @classmethod
    def is_available(cls) -> bool:
        return (
            getattr(cls, "endpoint", None) is not None
            and getattr(cls, "display_name", None) is not None
            and getattr(cls, "enabled", True)
        )

    @classmethod
    def enumerate(cls, **kwargs: Any) -> list[tuple[str, str, str]]:
        cat = cls.catalog()
        return [
            (name, subcls.display_name, subcls.description)
            for name, subcls in cat.items()
            if subcls.is_available()
        ]


class VisualMuapiModel(MuapiModel):
    """Base class for visual models (image/video)."""

    aspect_ratios: ClassVar[list[str]] = ["1:1", "16:9", "9:16", "4:3", "3:4"]

    @classmethod
    def parameters(cls, **kwargs: Any) -> dict[str, Any]:
        params = super().parameters(**kwargs)
        if "prompt" in kwargs and kwargs["prompt"]:
            params["prompt"] = kwargs["prompt"]
        if "width" in kwargs:
            params["width"] = kwargs["width"]
        if "height" in kwargs:
            params["height"] = kwargs["height"]
        if "seed" in kwargs and kwargs["seed"] is not None:
            params["seed"] = kwargs["seed"]
        return params
