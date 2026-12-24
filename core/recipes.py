"""Validation helpers for durable, sequential MuAPI workflow recipes."""
import math
import re


STEP_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
MAX_STEPS = 20


def validate_recipe(value):
    if not isinstance(value, dict) or value.get("version") != 1:
        raise ValueError("Recipe must be a version 1 JSON object")
    title = value.get("name", "MuAPI Workflow")
    if not isinstance(title, str) or not title.strip() or len(title) > 120:
        raise ValueError("Recipe name must contain 1 to 120 characters")
    budget = value.get("max_cost_usd")
    if isinstance(budget, bool) or not isinstance(budget, (int, float)) or not math.isfinite(budget) or budget <= 0:
        raise ValueError("Recipe needs a positive finite max_cost_usd budget")
    steps = value.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise ValueError(f"Recipe needs between 1 and {MAX_STEPS} steps")
    seen = set()
    normalized = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError(f"Step {index + 1} must be an object")
        step_id = step.get("id")
        model = step.get("model")
        parameters = step.get("parameters")
        if not isinstance(step_id, str) or not STEP_ID.fullmatch(step_id) or step_id in seen:
            raise ValueError(f"Step {index + 1} has an invalid or duplicate id")
        if not isinstance(model, str) or not model.strip() or len(model) > 160:
            raise ValueError(f"Step {step_id} needs a MuAPI model name")
        if not isinstance(parameters, dict):
            raise ValueError(f"Step {step_id} parameters must be an object")
        for reference in _references(parameters):
            if reference["from_step"] not in seen:
                raise ValueError(f"Step {step_id} can only use outputs from an earlier step")
        seen.add(step_id)
        normalized.append({"id": step_id, "model": model.strip(), "parameters": parameters})
    return {"version": 1, "name": title.strip(), "max_cost_usd": float(budget), "steps": normalized}


def _references(value):
    if isinstance(value, list):
        for item in value:
            yield from _references(item)
    elif isinstance(value, dict):
        if "from_step" in value:
            if set(value) != {"from_step", "file_key"}:
                raise ValueError("A recipe output reference needs exactly from_step and file_key")
            if not all(isinstance(value[key], str) and value[key] for key in ("from_step", "file_key")):
                raise ValueError("Recipe output references must use non-empty strings")
            yield value
        else:
            for item in value.values():
                yield from _references(item)


def resolve_references(value, outputs):
    if isinstance(value, list):
        return [resolve_references(item, outputs) for item in value]
    if isinstance(value, dict):
        if "from_step" in value:
            step_id, file_key = value["from_step"], value["file_key"]
            try:
                path = outputs[step_id][file_key]
            except KeyError:
                raise ValueError(f"Step {step_id} has no downloaded file named {file_key}") from None
            return path
        return {key: resolve_references(item, outputs) for key, item in value.items()}
    return value
