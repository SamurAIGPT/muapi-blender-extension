"""Bounded, traversal-safe extraction of MuAPI model archives."""
import hashlib
import os
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath

SUPPORTED_MODELS = {".glb", ".gltf", ".fbx", ".obj", ".ply"}
MAX_ENTRIES = 10_000
MAX_TOTAL_SIZE = 2 * 1024 * 1024 * 1024
MAX_FILE_SIZE = 1024 * 1024 * 1024


def _safe_parts(name):
    normalized = name.replace("\\", "/")
    windows = PureWindowsPath(name)
    path = PurePosixPath(normalized)
    if (not normalized or normalized.startswith("/") or windows.drive or windows.root
            or any(part in {"", ".", ".."} for part in path.parts)):
        raise ValueError("Archive contains an unsafe path")
    return path.parts


def _model_file(root):
    candidates = _model_files(root)
    if not candidates:
        raise ValueError("Archive has no supported GLB, glTF, FBX, OBJ, or PLY model")
    return candidates[0]


def _model_files(root):
    candidates = [path for path in root.rglob("*") if path.is_file() and not path.is_symlink()
                  and path.suffix.lower() in SUPPORTED_MODELS]
    priority = {".glb": 0, ".gltf": 1, ".fbx": 2, ".obj": 3, ".ply": 4}
    candidates.sort(key=lambda path: (priority[path.suffix.lower()], len(path.parts), str(path).lower()))
    return candidates


def list_model_archive(archive):
    """Safely extract a model package and return all supported model files in stable order."""
    archive = Path(archive).resolve()
    if archive.suffix.lower() != ".zip" or not archive.is_file():
        raise ValueError("Saved model archive is missing")
    checksum = hashlib.sha256()
    with archive.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    digest = checksum.hexdigest()[:16]
    parent = archive.parent
    target = parent / ("extracted_" + archive.stem + "_" + digest)
    if target.is_dir():
        if target.is_symlink():
            raise ValueError("Extracted model directory cannot be a symbolic link")
        return [str(path) for path in _model_files(target)]
    parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".muapi_extract_", dir=parent))
    try:
        with zipfile.ZipFile(archive) as package:
            entries = package.infolist()
            if len(entries) > MAX_ENTRIES:
                raise ValueError("Archive contains too many files")
            total = 0
            safe_entries = []
            for entry in entries:
                parts = _safe_parts(entry.filename)
                mode = entry.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise ValueError("Archive links are not supported")
                if entry.file_size > MAX_FILE_SIZE:
                    raise ValueError("Archive contains an oversized file")
                total += entry.file_size
                if total > MAX_TOTAL_SIZE:
                    raise ValueError("Archive expands beyond the 2 GiB safety limit")
                if entry.file_size and entry.compress_size == 0:
                    raise ValueError("Archive has an invalid compression size")
                if entry.compress_size and entry.file_size / entry.compress_size > 1000:
                    raise ValueError("Archive contains an excessive compression ratio")
                safe_entries.append((entry, parts))
            for entry, parts in safe_entries:
                destination = temporary.joinpath(*parts)
                if entry.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with package.open(entry) as source, destination.open("xb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
        models = _model_files(temporary)
        if not models:
            raise ValueError("Archive has no supported GLB, glTF, FBX, OBJ, or PLY model")
        try:
            os.replace(temporary, target)
        except OSError:
            if not target.is_dir():
                raise
        return [str(target / model.relative_to(temporary)) for model in models]
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def resolve_model_archive(archive, model_index=0):
    """Extract a model package and return one supported model by stable variant index."""
    models = list_model_archive(archive)
    if not isinstance(model_index, int) or not 0 <= model_index < len(models):
        raise ValueError("Archive model selection is out of range")
    return models[model_index]
