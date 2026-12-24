"""Validation for local film recipes referencing durable MuAPI video jobs."""
from pathlib import Path

from .media import file_kind


def resolve_recipe(recipe, records, scope):
    if not isinstance(recipe, dict) or not isinstance(recipe.get("shots"), list):
        raise ValueError("Film recipe must contain a shots list")
    shots = recipe["shots"]
    if not shots or len(shots) > 200:
        raise ValueError("Film recipe must contain between 1 and 200 shots")
    jobs = list(records.values()) if isinstance(records, dict) else list(records)
    result = []
    for position, shot in enumerate(shots, 1):
        if not isinstance(shot, dict):
            raise ValueError(f"Shot {position} must be an object")
        identifier = str(shot.get("job_id") or shot.get("request_id") or "")
        record = next((item for item in jobs if identifier and identifier in {item.get("job_id"), item.get("request_id")}), None)
        if not record or record.get("scope") != scope:
            raise ValueError(f"Shot {position} does not reference a saved job in the active account")
        if record.get("status") != "complete" or record.get("kind") != "video":
            raise ValueError(f"Shot {position} is not a completed video job")
        index = shot.get("file_index", 0)
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError(f"Shot {position} has an invalid file_index")
        files = list(record.get("downloaded_files", {}).values())
        if index >= len(files):
            raise ValueError(f"Shot {position} references a missing output")
        path = Path(files[index])
        if not path.is_file() or file_kind(path) != "video":
            raise ValueError(f"Shot {position} output is not an available video file")
        trims = {}
        for name in ("trim_start", "trim_end"):
            value = shot.get(name, 0)
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100000:
                raise ValueError(f"Shot {position} has an invalid {name}; use a frame count from 0 to 100000")
            trims[name] = value
        result.append({"path": str(path), **trims})
    title = str(recipe.get("title") or "MuAPI Film Review")[:80]
    return title, result
