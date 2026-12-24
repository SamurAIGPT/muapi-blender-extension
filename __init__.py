from __future__ import annotations

import bpy

if "JobManager" in locals():
    import importlib
    import sys

    JobManager.reset()
    for _sub in (
        "preferences",
        "core.oauth",
        "core.mcp",
        "core.recipes",
        "core.camera_path",
        "utils",
        "importers",
        "core.media",
        "core.runtime",
        "core.catalog",
        "models.base",
        "models.image_models",
        "models.video_models",
        "models.audio_models",
        "models.utility_models",
        "models.model_3d",
        "models",
        "catalog_ui",
        "studio_ui",
        "job_queue",
        "controllers.operators",
        "controllers",
        "app",
    ):
        _mod = sys.modules.get(f"{__package__}.{_sub}")
        if _mod is not None:
            importlib.reload(_mod)

from .catalog_ui import (CLASSES as CATALOG_CLASSES, MUAPI_CameraPathState,
                         MUAPI_CatalogState, STATE_NAMES)
from .studio_ui import CLASSES as STUDIO_CLASSES, MUAPI_LibraryState

from .preferences import (MUAPI_OT_OpenOutputFolder, MUAPI_OT_OAuthLogin,
                          MUAPI_OT_OAuthLogout, MUAPI_OT_RotateMCPToken,
                          MuapiPreferences)
from .app import (
    MuapiSceneProperties,
    MUAPI_PT_3D_MainPanel,
    MUAPI_PT_VSE_MainPanel,
    MUAPI_PT_3D_JobsPanel,
    MUAPI_PT_VSE_JobsPanel,
)
from .controllers.operators import (
    MUAPI_OT_Generate3DModel,
)
from .job_queue import JobManager, MUAPI_OT_ResumeJob, MUAPI_OT_PauseJob, MUAPI_OT_ImportJob, MUAPI_OT_OpenJobFolder
from bpy.app.handlers import persistent


@persistent
def _file_loading(_):
    if JobManager._instance is not None:
        JobManager._instance.invalidate_scene()

classes = CATALOG_CLASSES + STUDIO_CLASSES + (
    MUAPI_OT_ResumeJob,
    MUAPI_OT_PauseJob,
    MUAPI_OT_ImportJob,
    MUAPI_OT_OpenJobFolder,
    MUAPI_OT_OpenOutputFolder,
    MUAPI_OT_OAuthLogin,
    MUAPI_OT_OAuthLogout,
    MUAPI_OT_RotateMCPToken,
    MuapiPreferences,
    MuapiSceneProperties,
    MUAPI_PT_3D_MainPanel,
    MUAPI_PT_VSE_MainPanel,
    MUAPI_PT_3D_JobsPanel,
    MUAPI_PT_VSE_JobsPanel,
    MUAPI_OT_Generate3DModel,
)


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.muapi_props = bpy.props.PointerProperty(type=MuapiSceneProperties)
    for name in STATE_NAMES.values():
        setattr(bpy.types.Scene, name, bpy.props.PointerProperty(type=MUAPI_CatalogState))
    bpy.types.Scene.muapi_camera_path = bpy.props.PointerProperty(type=MUAPI_CameraPathState)
    bpy.types.Scene.muapi_library = bpy.props.PointerProperty(type=MUAPI_LibraryState)
    bpy.app.handlers.load_pre.append(_file_loading)
    try:
        JobManager.get()
    except Exception:
        unregister()
        raise
    print("MuAPI AI Studio addon registered successfully.")


def unregister() -> None:
    JobManager.reset()
    if _file_loading in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_file_loading)
    if hasattr(bpy.types.Scene, "muapi_props"):
        del bpy.types.Scene.muapi_props
    for name in STATE_NAMES.values():
        if hasattr(bpy.types.Scene, name):
            delattr(bpy.types.Scene, name)
    if hasattr(bpy.types.Scene, "muapi_camera_path"):
        del bpy.types.Scene.muapi_camera_path
    if hasattr(bpy.types.Scene, "muapi_library"):
        del bpy.types.Scene.muapi_library
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass

    print("MuAPI AI Studio addon unregistered successfully.")
