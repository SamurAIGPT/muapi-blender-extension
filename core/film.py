"""Validation for local film recipes referencing durable MuAPI video jobs."""
from pathlib import Path
import math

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
        transition = shot.get("transition_in")
        if transition is not None:
            transition_type = transition.get("type") if isinstance(transition, dict) else None
            if position == 1:
                raise ValueError("Shot 1 cannot have a transition_in because it has no preceding shot")
            if not isinstance(transition_type, str) or transition_type not in {"CROSS", "GAMMA_CROSS", "WIPE"}:
                raise ValueError(f"Shot {position} transition_in type must be CROSS, GAMMA_CROSS, or WIPE")
            length = transition.get("frames")
            if isinstance(length, bool) or not isinstance(length, int) or not 1 <= length <= 10000:
                raise ValueError(f"Shot {position} transition_in frames must be from 1 to 10000")
            normalized_transition = {"type": transition_type, "frames": length}
            if transition_type == "WIPE":
                direction = transition.get("direction", "OUT")
                if not isinstance(direction, str) or direction not in {"IN", "OUT"}:
                    raise ValueError(f"Shot {position} WIPE direction must be IN or OUT")
                angle = transition.get("angle", 0)
                if isinstance(angle, bool) or not isinstance(angle, (int, float)):
                    angle = float("nan")
                else:
                    try:
                        angle = float(angle)
                    except OverflowError:
                        angle = float("nan")
                if not math.isfinite(angle) or not -math.pi / 2 <= angle <= math.pi / 2:
                    raise ValueError(f"Shot {position} WIPE angle must be finite and from -pi/2 to pi/2")
                blur = transition.get("blur_width", 0)
                if isinstance(blur, bool) or not isinstance(blur, (int, float)):
                    blur = float("nan")
                else:
                    try:
                        blur = float(blur)
                    except OverflowError:
                        blur = float("nan")
                if not math.isfinite(blur) or not 0 <= blur <= 1:
                    raise ValueError(f"Shot {position} WIPE blur_width must be from 0 to 1")
                shape = transition.get("transition_type", "SINGLE")
                if not isinstance(shape, str) or shape not in {"SINGLE", "DOUBLE", "IRIS", "CLOCK"}:
                    raise ValueError(f"Shot {position} WIPE transition_type must be SINGLE, DOUBLE, IRIS, or CLOCK")
                normalized_transition.update({"direction": direction, "angle": float(angle),
                    "blur_width": float(blur), "transition_type": shape})
            transition = normalized_transition
        result.append({"path": str(path), **trims, "transition_in": transition})
    title = str(recipe.get("title") or "MuAPI Film Review")[:80]
    return title, result
