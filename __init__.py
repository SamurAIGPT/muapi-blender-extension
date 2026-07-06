from __future__ import annotations

import bpy

from .preferences import MUAPI_OT_OpenOutputFolder, MuapiPreferences
from .app import (
    MuapiSceneProperties,
    MUAPI_PT_3D_MainPanel,
    MUAPI_PT_VSE_MainPanel,
    MUAPI_PT_3D_JobsPanel,
    MUAPI_PT_VSE_JobsPanel,
)
from .controllers.operators import (
    MUAPI_OT_GenerateImage,
    MUAPI_OT_GenerateVideo,
    MUAPI_OT_GenerateAudio,
    MUAPI_OT_RemoveBackground,
    MUAPI_OT_UpscaleImage,
    MUAPI_OT_FaceSwap,
    MUAPI_OT_Generate3DModel,
)
from .job_queue import JobManager

classes = (
    MUAPI_OT_OpenOutputFolder,
    MuapiPreferences,
    MuapiSceneProperties,
    MUAPI_PT_3D_MainPanel,
    MUAPI_PT_VSE_MainPanel,
    MUAPI_PT_3D_JobsPanel,
    MUAPI_PT_VSE_JobsPanel,
    MUAPI_OT_GenerateImage,
    MUAPI_OT_GenerateVideo,
    MUAPI_OT_GenerateAudio,
    MUAPI_OT_RemoveBackground,
    MUAPI_OT_UpscaleImage,
    MUAPI_OT_FaceSwap,
    MUAPI_OT_Generate3DModel,
)


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.muapi_props = bpy.props.PointerProperty(type=MuapiSceneProperties)
    print("MuAPI AI Studio addon registered successfully.")


def unregister() -> None:
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass

    if hasattr(bpy.types.Scene, "muapi_props"):
        del bpy.types.Scene.muapi_props

    JobManager.reset()
    print("MuAPI AI Studio addon unregistered successfully.")
