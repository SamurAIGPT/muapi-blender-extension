"""Media classification, result normalization and local preview decoding."""
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from urllib.parse import urlsplit

EXTENSIONS = {
    "image": {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".exr", ".avif"},
    "video": {".mp4", ".mov", ".webm", ".mkv", ".avi"},
    "audio": {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"},
    "model_3d": {".glb", ".gltf", ".obj", ".zip"},
}
UTILITY_MODELS = {"ai-background-remover", "ai-image-upscale", "ai-image-face-swap"}
LANE_GROUPS = {"MODEL_3D": ["3d"], "IMAGE": ["image"], "VIDEO": ["video", "avatar"],
               "AUDIO": ["audio", "music", "ai-tools"], "UTILITY": ["ai-tools", "image-tools", "video-tools", "video-edit"]}


def kind_from_category(category):
    target = str(category).lower().split(" to ")[-1]
    return {"3d": "model_3d", "image": "image", "video": "video", "audio": "audio"}.get(target, "")


def model_lane(model):
    kind = kind_from_category(model.get("category"))
    if not kind:
        return ""
    if model.get("name") == "mmaudio-v2-video-to-video":
        return "AUDIO"  # Foley returns a video with the generated soundtrack.
    if kind == "model_3d":
        return "MODEL_3D"
    if model.get("name") in UTILITY_MODELS or (model.get("group_of") in {"ai-tools", "image-tools", "video-tools", "video-edit"} and kind != "audio"):
        return "UTILITY"
    return {"image": "IMAGE", "video": "VIDEO", "audio": "AUDIO"}[kind]


def file_kind(path):
    suffix = Path(urlsplit(str(path)).path).suffix.lower()
    return next((kind for kind, extensions in EXTENSIONS.items() if suffix in extensions), "")


def result_files(result, kind, keys=()):
    """Only walk output containers, never input URLs or polling links."""
    found = []
    seen = set()
    def add(path, value):
        if isinstance(value, str) and value.startswith(("https://", "http://")):
            actual = file_kind(value)
            if actual and (kind == "media" or actual == kind) and value not in seen:
                seen.add(value)
                found.append((path, value))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                add(f"{path}.{index}", item)
        elif isinstance(value, dict):
            for key, item in value.items():
                if key in {"output", "outputs", "result", "data", "images", "image", "video", "videos", "audio", "audios", "url", "model", "model_url", "model_glb", "files", "file", "image_url", "video_url", "audio_url"}:
                    add(f"{path}.{key}" if path else key, item)
    # Known schema keys retain precedence over generic containers.
    for key in keys:
        current = result
        try:
            for part in key.split("."):
                current = current[int(part)] if isinstance(current, list) else current[part]
            add(key, current)
        except (TypeError, KeyError, ValueError, IndexError):
            continue
    add("", result)
    return found[:1] if kind == "model_3d" else found[:32]


def make_preview(path, output, executable=""):
    path = Path(path)
    kind = file_kind(path)
    if kind == "image" and path.suffix.lower() != ".avif":
        return str(path)
    if kind not in {"image", "video", "audio"}:
        raise ValueError("Import this model into the scene to inspect it")
    ffmpeg = executable or shutil.which("ffmpeg")
    if not ffmpeg or not Path(ffmpeg).is_file():
        raise ValueError("Set the FFmpeg path in MuAPI preferences for video/audio previews")
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + "." + uuid.uuid4().hex + ".tmp.png")
    command = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-t", "30", "-i", str(path)]
    if kind == "audio":
        command += ["-filter_complex", "showwavespic=s=400x100:colors=0x67c8ed", "-frames:v", "1"]
    else:
        command += ["-vf", "scale=320:-2", "-frames:v", "1"]
    command.append(str(temporary))
    try:
        completed = subprocess.run(command, capture_output=True, timeout=45,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if completed.returncode or not temporary.is_file():
            raise ValueError("Could not decode this media preview; use Open / Play to inspect the saved file")
        os.replace(temporary, output)
        return str(output)
    finally:
        temporary.unlink(missing_ok=True)
