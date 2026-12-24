import os
import secrets
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
import bpy

_addon_package = __package__
_oauth_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="muapi-oauth")


class MUAPI_OT_OAuthLogin(bpy.types.Operator):
    bl_idname = "muapi.oauth_login"
    bl_label = "Sign In with MuAPI"
    bl_description = "Open the MuAPI authorization page using OAuth PKCE"

    def execute(self, context):
        from .core.oauth import LoopbackOAuth
        prefs = context.preferences.addons[_addon_package].preferences
        if not context.window:
            self.report({"ERROR"}, "Browser sign-in needs an active Blender window")
            return {"CANCELLED"}
        self._flow = LoopbackOAuth(prefs.oauth_authorize_url)
        self._future = _oauth_executor.submit(self._flow.authorize, prefs.server_url.strip().rstrip("/"), "MuAPI Blender")
        self._window_manager = context.window_manager
        self._timer = self._window_manager.event_timer_add(0.5, window=context.window)
        self._window_manager.modal_handler_add(self)
        self.report({"INFO"}, "Complete MuAPI sign-in in your browser")
        return {"RUNNING_MODAL"}

    def _finish(self):
        if getattr(self, "_timer", None):
            self._window_manager.event_timer_remove(self._timer)
            self._timer = None

    def modal(self, context, event):
        if event.type == "ESC":
            self._flow.cancel()
            self._future.cancel()
            self._finish()
            self.report({"INFO"}, "MuAPI sign-in cancelled")
            return {"CANCELLED"}
        if event.type != "TIMER" or not self._future.done():
            return {"PASS_THROUGH"}
        self._finish()
        try:
            tokens = self._future.result()
            prefs = context.preferences.addons[_addon_package].preferences
            prefs.oauth_client_id = tokens["client_id"]
            prefs.oauth_access_token = tokens["access_token"]
            prefs.oauth_refresh_token = tokens["refresh_token"]
            prefs.oauth_expires_at = time.time() + int(tokens.get("expires_in", 3600))
            prefs.oauth_scope_identity = uuid.uuid4().hex
            prefs.auth_mode = "OAUTH"
        except Exception as error:
            self.report({"ERROR"}, f"MuAPI sign-in failed: {error}")
            return {"CANCELLED"}
        self.report({"INFO"}, "MuAPI account connected")
        return {"FINISHED"}


class MUAPI_OT_OAuthLogout(bpy.types.Operator):
    bl_idname = "muapi.oauth_logout"
    bl_label = "Sign Out of MuAPI"

    def execute(self, context):
        prefs = context.preferences.addons[_addon_package].preferences
        prefs.oauth_access_token = ""
        prefs.oauth_refresh_token = ""
        prefs.oauth_client_id = ""
        prefs.oauth_scope_identity = ""
        prefs.oauth_expires_at = 0
        prefs.auth_mode = "API_KEY"
        return {"FINISHED"}


class MUAPI_OT_RotateMCPToken(bpy.types.Operator):
    bl_idname = "muapi.rotate_mcp_token"
    bl_label = "Generate New MCP Token"
    bl_description = "Replace the local token used by external MCP clients"

    def execute(self, context):
        prefs = context.preferences.addons[_addon_package].preferences
        prefs.mcp_token = secrets.token_urlsafe(36)
        prefs.mcp_status = "Token changed; local MCP server will restart."
        return {"FINISHED"}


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

    auth_mode: bpy.props.EnumProperty(name="Authentication", items=[
        ("API_KEY", "API Key", "Use the API key below or MUAPI_KEY environment variable"),
        ("OAUTH", "Browser Sign-In", "Use a MuAPI account token obtained through OAuth PKCE")], default="API_KEY")
    oauth_authorize_url: bpy.props.StringProperty(name="Authorization Page", default="https://muapi.ai/oauth/authorize")
    oauth_client_id: bpy.props.StringProperty(options={"HIDDEN"}, default="")
    oauth_access_token: bpy.props.StringProperty(options={"HIDDEN"}, default="")
    oauth_refresh_token: bpy.props.StringProperty(options={"HIDDEN"}, default="")
    oauth_expires_at: bpy.props.FloatProperty(options={"HIDDEN"}, default=0)
    oauth_scope_identity: bpy.props.StringProperty(options={"HIDDEN"}, default="")

    mcp_enabled: bpy.props.BoolProperty(name="Enable Local MCP Server", default=False)
    mcp_port: bpy.props.IntProperty(name="MCP Port", default=8765, min=1024, max=65535)
    mcp_token: bpy.props.StringProperty(name="MCP Bearer Token", subtype="PASSWORD",
                                        default=secrets.token_urlsafe(36))
    mcp_status: bpy.props.StringProperty(options={"HIDDEN"}, default="Stopped")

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
        layout.prop(self, "auth_mode")
        if self.auth_mode == "API_KEY":
            layout.prop(self, "api_key")
        else:
            row = layout.row(align=True)
            row.operator("muapi.oauth_login", text="Connect MuAPI Account", icon="URL")
            row.operator("muapi.oauth_logout", text="Sign Out")
            layout.prop(self, "oauth_authorize_url")
            layout.label(text="OAuth tokens are stored in Blender user preferences.")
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
        layout.separator()
        layout.label(text="Local MCP for AI clients", icon="NETWORK_DRIVE")
        layout.prop(self, "mcp_enabled")
        if self.mcp_enabled:
            layout.prop(self, "mcp_port")
            row = layout.row(align=True)
            row.prop(self, "mcp_token")
            row.operator("muapi.rotate_mcp_token", text="", icon="FILE_REFRESH")
            layout.label(text=self.mcp_status)
            layout.label(text="Binds only to 127.0.0.1. Keep the bearer token private.")


def get_api_key() -> str | None:
    """
    Get the MuAPI API key from preferences or environment.
    """
    try:
        prefs = bpy.context.preferences.addons[_addon_package].preferences
        if prefs.auth_mode == "OAUTH":
            if not prefs.oauth_refresh_token or not prefs.oauth_client_id:
                raise ValueError("Sign in to MuAPI or switch authentication to API Key")
            if not prefs.oauth_access_token or prefs.oauth_expires_at <= time.time() + 60:
                from .core.oauth import refresh_tokens
                try:
                    tokens = refresh_tokens(prefs.server_url.strip().rstrip("/"),
                                            prefs.oauth_client_id, prefs.oauth_refresh_token)
                except Exception:
                    raise ValueError("MuAPI session expired; sign in again") from None
                prefs.oauth_access_token = tokens["access_token"]
                prefs.oauth_refresh_token = tokens["refresh_token"]
                prefs.oauth_expires_at = time.time() + int(tokens.get("expires_in", 3600))
            return prefs.oauth_access_token
        key = prefs.api_key
    except (KeyError, AttributeError):
        key = ""
    if not key:
        key = os.environ.get("MUAPI_KEY", "")
    return key or None


def get_api_scope_identity() -> str | None:
    try:
        prefs = bpy.context.preferences.addons[_addon_package].preferences
        return prefs.oauth_scope_identity or None if prefs.auth_mode == "OAUTH" else None
    except (KeyError, AttributeError):
        return None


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
