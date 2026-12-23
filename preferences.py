import os
import bpy

_addon_package = __package__


class MUAPI_OT_OpenOutputFolder(bpy.types.Operator):
    """Open the MuAPI output folder in the system file browser."""

    bl_idname = "muapi.open_output_folder"
    bl_label = "Open Output Folder"
    bl_description = "Open the folder where generated assets are saved"

    def execute(self, context: bpy.types.Context) -> set[str]:
        from .utils import open_folder

        output_dir = get_output_dir()
        try:
            open_folder(output_dir)
            self.report({"INFO"}, f"Opened {output_dir}")
        except Exception as e:
            self.report({"ERROR"}, f"Could not open folder: {e}")
            return {"CANCELLED"}
        return {"FINISHED"}


class MuapiPreferences(bpy.types.AddonPreferences):
    """
    Preferences for the MuAPI addon.
    """

    bl_idname = _addon_package

    api_key: bpy.props.StringProperty(
        name="API Key / Token",
        description="Your MuAPI API Key (get one at your MuAPI dashboard settings)",
        subtype="PASSWORD",
        default="",
    )

    server_url: bpy.props.StringProperty(
        name="Server URL",
        description="The base API host URL for MuAPI services",
        default="https://api.muapi.ai",
    )

    output_dir: bpy.props.StringProperty(
        name="Output Directory",
        description="Override output location (leave empty to use Blender's output path)",
        subtype="DIR_PATH",
        default="",
    )

    auto_import: bpy.props.BoolProperty(
        name="Auto-Import Results",
        description="Automatically import generated assets into the scene",
        default=True,
    )

    ffmpeg_path: bpy.props.StringProperty(
        name="FFmpeg executable", subtype="FILE_PATH", default="",
        description="Optional path for video thumbnails and audio waveforms; blank searches PATH",
    )

    def draw(self, context: bpy.types.Context) -> None:
        """
        Draw the preferences.
        """
        layout = self.layout
        layout.label(text="MuAPI — AI Studio Settings", icon="PREFERENCES")
        layout.prop(self, "api_key")
        layout.prop(self, "server_url")

        env_key = os.environ.get("MUAPI_KEY", "")
        if not self.api_key and env_key:
            box = layout.box()
            box.label(
                text=f"Using MUAPI_KEY from environment (…{env_key[-4:]})",
                icon="CHECKMARK",
            )
        elif not self.api_key and not env_key:
            box = layout.box()
            box.label(text="No API key set!", icon="ERROR")

        row = layout.row(align=True)
        row.prop(self, "output_dir")
        row.operator("muapi.open_output_folder", text="", icon="FILE_FOLDER")

        layout.prop(self, "auto_import")
        layout.prop(self, "ffmpeg_path")


def get_api_key() -> str | None:
    """
    Get the MuAPI API key from preferences or environment.
    """
    try:
        prefs = bpy.context.preferences.addons[_addon_package].preferences
        key = prefs.api_key
    except (KeyError, AttributeError):
        key = ""
    if not key:
        key = os.environ.get("MUAPI_KEY", "")
    return key or None


def get_auto_import() -> bool:
    try:
        return bpy.context.preferences.addons[_addon_package].preferences.auto_import
    except (KeyError, AttributeError):
        return True


def get_server_url() -> str:
    """
    Get the MuAPI server url from preferences.
    """
    try:
        prefs = bpy.context.preferences.addons[_addon_package].preferences
        url = prefs.server_url.strip().rstrip("/")
    except (KeyError, AttributeError):
        url = "https://api.muapi.ai"
    return url or "https://api.muapi.ai"


def get_output_dir() -> str:
    """
    Get the output directory for generated assets.
    """
    output_dir = ""

    # Check preference override
    try:
        prefs = bpy.context.preferences.addons[_addon_package].preferences
        output_dir = prefs.output_dir.strip()
    except (KeyError, AttributeError):
        pass

    # If no override, use Blender's scene output path
    if not output_dir:
        try:
            scene_path = bpy.context.scene.render.filepath
            if scene_path:
                scene_path = bpy.path.abspath(scene_path)
                if os.path.isfile(scene_path):
                    output_dir = os.path.dirname(scene_path)
                elif scene_path.endswith(os.sep) or not os.path.splitext(scene_path)[1]:
                    output_dir = scene_path
                else:
                    output_dir = os.path.dirname(scene_path)
        except (AttributeError, RuntimeError):
            pass

    # Final fallback
    if not output_dir:
        output_dir = os.path.expanduser("~/muapi")

    # Expand ~ and make absolute
    output_dir = bpy.path.abspath(os.path.expanduser(output_dir))
    output_dir = os.path.abspath(output_dir)

    # Create directory if it doesn't exist
    os.makedirs(output_dir, exist_ok=True)

    return output_dir
