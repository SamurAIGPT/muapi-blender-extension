"""Validation for reproducible, editable Blender blockout recipes."""
import math

PRIMITIVES = {"box", "sphere", "cylinder", "cone", "plane"}


def _vector(value, name, *, positive=False):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError(f"{name} must be a three-number array")
    result = []
    for component in value:
        if isinstance(component, bool) or not isinstance(component, (int, float)) or not math.isfinite(component):
            raise ValueError(f"{name} must contain finite numbers")
        if positive and component <= 0:
            raise ValueError(f"{name} values must be greater than zero")
        result.append(float(component))
    return result


def validate_blockout(data):
    if not isinstance(data, dict) or not isinstance(data.get("objects"), list):
        raise ValueError("Blockout JSON must contain an objects list")
    objects = data["objects"]
    if not objects or len(objects) > 300:
        raise ValueError("Blockout must contain between 1 and 300 objects")
    normalized = []
    for index, item in enumerate(objects, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Object {index} must be an object")
        kind = str(item.get("type", "")).lower()
        if kind not in PRIMITIVES:
            raise ValueError(f"Object {index} has an unsupported primitive type")
        name = str(item.get("name") or f"Blockout {index}").strip()[:80]
        if not name:
            raise ValueError(f"Object {index} needs a name")
        location = _vector(item.get("location", [0, 0, 0]), f"Object {index} location")
        rotation = _vector(item.get("rotation", [0, 0, 0]), f"Object {index} rotation")
        size = _vector(item.get("size", [1, 1, 1]), f"Object {index} size", positive=True)
        color = item.get("color", [0.35, 0.55, 0.8, 1])
        if (not isinstance(color, list) or len(color) not in (3, 4)
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in color)):
            raise ValueError(f"Object {index} color must contain 3 or 4 values from 0 to 1")
        if len(color) == 3:
            color = [*color, 1.0]
        normalized.append({"name": name, "type": kind, "location": location,
                           "rotation": rotation, "size": size, "color": list(map(float, color))})
    title = str(data.get("title") or "MuAPI Blockout").strip()[:80] or "MuAPI Blockout"
    return {"title": title, "objects": normalized}
