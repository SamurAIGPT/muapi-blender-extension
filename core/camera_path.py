"""Validation for explicit Blender camera path JSON recipes."""
import math


def validate_camera_path(value):
    if not isinstance(value, dict) or isinstance(value.get("version"), bool) or value.get("version") != 1:
        raise ValueError("Camera path must be a version 1 JSON object")
    frames = value.get("frames")
    if isinstance(frames, bool) or not isinstance(frames, int) or not 2 <= frames <= 1200:
        raise ValueError("Camera path frames must be an integer from 2 to 1200")
    points = value.get("keyframes")
    if not isinstance(points, list) or not 2 <= len(points) <= 64:
        raise ValueError("Camera path needs between 2 and 64 keyframes")
    normalized = []
    previous = -1
    for index, point in enumerate(points):
        if not isinstance(point, dict):
            raise ValueError(f"Camera keyframe {index + 1} must be an object")
        frame = point.get("frame")
        if isinstance(frame, bool) or not isinstance(frame, int) or not 0 <= frame < frames or frame <= previous:
            raise ValueError("Camera keyframes must use strictly increasing frame offsets within the path")
        vectors = {}
        for name in ("location", "target"):
            vector = point.get(name)
            if not isinstance(vector, list) or len(vector) != 3 or any(
                    isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item)
                    for item in vector):
                raise ValueError(f"Camera keyframe {index + 1} needs a finite 3D {name}")
            vectors[name] = [float(item) for item in vector]
        if sum((vectors["location"][i] - vectors["target"][i]) ** 2 for i in range(3)) < 1e-8:
            raise ValueError("Camera location must differ from its target")
        interpolation = point.get("interpolation", "BEZIER")
        if interpolation not in {"LINEAR", "BEZIER", "CONSTANT"}:
            raise ValueError("Camera interpolation must be LINEAR, BEZIER, or CONSTANT")
        normalized.append({"frame": frame, **vectors, "interpolation": interpolation})
        previous = frame
    if normalized[0]["frame"] != 0 or normalized[-1]["frame"] != frames - 1:
        raise ValueError("Camera path must begin at frame offset 0 and end at the final frame")
    return {"version": 1, "frames": frames, "keyframes": normalized}
