from __future__ import annotations

import base64
import mimetypes
import os
import re
import tempfile
import time
import urllib.request
import urllib.error
import uuid
import json
import warnings
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    import bpy

__all__ = [
    "snake_case",
    "path_to_data_uri",
    "download_file",
    "upload_file",
    "upload_blender_image",
    "open_folder",
    "get_eevee_engine",
    "get_compositor_node_tree",
    "ensure_compositor_enabled",
    "has_usable_compositor",
    "create_compositor_output_node",
    "get_model_details",
]


def snake_case(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def path_to_data_uri(path: str, mime_type: str | None = None) -> str:
    if not mime_type:
        mime_type, _ = mimetypes.guess_type(path)
        if not mime_type:
            warnings.warn(
                f"Could not determine MIME type for {path}, using application/octet-stream"
            )
            mime_type = "application/octet-stream"
    with open(path, "rb") as f:
        return f"data:{mime_type};base64,{base64.b64encode(f.read()).decode('utf-8')}"


def internet_access_allowed() -> bool:
    import bpy
    # Modern Blender 4.2+ online access check
    try:
        return bpy.app.online_access
    except AttributeError:
        return True


def requires_internet_access(fn: Callable) -> Callable:
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if not internet_access_allowed():
            raise RuntimeError("This function requires internet access.")
        return fn(*args, **kwargs)
    return wrapper


@requires_internet_access
def download_file(url: str, suffix: str = ".bin", to_temp: bool = False) -> str:
    from .preferences import get_output_dir

    ext = Path(url.split("?")[0]).suffix or suffix
    filename = f"muapi_{uuid.uuid4().hex[:8]}{ext}"

    if to_temp:
        filepath = os.path.join(tempfile.gettempdir(), filename)
    else:
        output_dir = get_output_dir()
        filepath = os.path.join(output_dir, filename)

    urllib.request.urlretrieve(url, filepath)
    print(f"MuAPI: Downloaded {url} -> {filepath}")
    return filepath


@requires_internet_access
def upload_file(filepath: str) -> str:
    from .preferences import get_api_key, get_server_url

    key = get_api_key()
    server_url = get_server_url()
    if not key:
        raise RuntimeError(
            "No MuAPI API key configured. Set it in Addon Preferences."
        )

    boundary = f"----MuAPIBoundary{uuid.uuid4().hex}"
    filename = os.path.basename(filepath)
    content_type, _ = mimetypes.guess_type(filepath)
    if not content_type:
        content_type = "application/octet-stream"

    with open(filepath, "rb") as f:
        file_bytes = f.read()

    body = []
    body.append(f"--{boundary}".encode("utf-8"))
    body.append(f'Content-Disposition: form-data; name="file"; filename="{filename}"'.encode("utf-8"))
    body.append(f"Content-Type: {content_type}".encode("utf-8"))
    body.append(b"")
    body.append(file_bytes)
    body.append(f"--{boundary}--".encode("utf-8"))
    body.append(b"")

    payload = b"\r\n".join(body)

    req = urllib.request.Request(
        f"{server_url}/api/v1/upload_file",
        data=payload,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Authorization": f"Bearer {key}",
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(req) as resp:
            res_data = json.loads(resp.read().decode("utf-8"))
            url = res_data["url"]
            print(f"MuAPI: Uploaded file {filepath} -> {url}")
            return url
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8")
        raise RuntimeError(f"MuAPI upload failed: {e.code} - {err_msg}")
    except Exception as e:
        raise RuntimeError(f"MuAPI upload error: {e}")


@requires_internet_access
def upload_blender_image(image: bpy.types.Image) -> str:
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        old_path = image.filepath_raw
        old_format = image.file_format
        image.filepath_raw = f.name
        image.file_format = "PNG"
        image.save()
        image.filepath_raw = old_path
        image.file_format = old_format
        tmp_name = f.name
    try:
        url = upload_file(tmp_name)
        return url
    finally:
        if os.path.exists(tmp_name):
            try:
                os.remove(tmp_name)
            except Exception:
                pass


@requires_internet_access
def get_model_details(model_name: str) -> dict[str, Any] | None:
    from .preferences import get_server_url
    server_url = get_server_url()
    url = f"{server_url}/api/v1/models/{model_name}"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as e:
        print(f"MuAPI: Could not fetch details for {model_name}: {e}")
        return None


def open_folder(path: str) -> None:
    import subprocess
    import sys

    path = os.path.abspath(os.path.expanduser(path))

    if sys.platform == "darwin":
        subprocess.run(["open", path])
    elif sys.platform == "win32":
        subprocess.run(["explorer", path])
    else:
        subprocess.run(["xdg-open", path])


def get_eevee_engine() -> str:
    import bpy
    if bpy.app.version >= (5, 0, 0):
        return "BLENDER_EEVEE"
    return "BLENDER_EEVEE_NEXT"


def get_compositor_node_tree(scene: bpy.types.Scene) -> bpy.types.NodeTree | None:
    import bpy
    if bpy.app.version >= (5, 0, 0):
        return getattr(scene, "compositing_node_group", None)
    if scene.use_nodes:
        return scene.node_tree
    return None


def ensure_compositor_enabled(scene: bpy.types.Scene) -> bpy.types.NodeTree:
    import bpy
    if bpy.app.version >= (5, 0, 0):
        tree = scene.compositing_node_group
        if tree is None:
            tree = bpy.data.node_groups.new("Compositing", "CompositorNodeTree")
            scene.compositing_node_group = tree
        return tree
    else:
        scene.use_nodes = True
        return scene.node_tree


def has_usable_compositor(scene: bpy.types.Scene) -> bool:
    tree = get_compositor_node_tree(scene)
    if tree is None:
        return False
    output_types = {
        "NodeGroupOutput",
        "CompositorNodeComposite",
        "CompositorNodeOutputFile",
    }
    return any(node.bl_idname in output_types for node in tree.nodes)


def create_compositor_output_node(tree: bpy.types.NodeTree) -> bpy.types.Node:
    import bpy
    if bpy.app.version >= (5, 0, 0):
        output = tree.nodes.new(type="NodeGroupOutput")
        tree.interface.new_socket(
            name="Image", in_out="OUTPUT", socket_type="NodeSocketColor"
        )
        return output
    else:
        return tree.nodes.new("CompositorNodeComposite")
