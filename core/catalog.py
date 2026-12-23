"""MuAPI catalog/schema contracts and exact-payload price preparation."""
import hashlib
import json
import math
import os
import time
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote, urlsplit

from .runtime import MODEL_KEYS
from .media import model_lane, kind_from_category


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def endpoint_path(model, server):
    """Honor endpoint metadata without sending credentials to a different host."""
    endpoint = model.get("endpoint_url") or model.get("endpoint")
    if not isinstance(endpoint, str) or not endpoint:
        raise ValueError("Model has no generation endpoint")
    parsed = urlsplit(endpoint)
    if parsed.scheme or parsed.netloc:
        origin = urlsplit(server)
        if (parsed.scheme, parsed.netloc) != (origin.scheme, origin.netloc):
            raise ValueError("Model endpoint does not belong to the selected MuAPI server")
        endpoint = parsed.path
    if parsed.query or parsed.fragment or ".." in endpoint.split("/"):
        raise ValueError("Unsupported model endpoint")
    endpoint = endpoint.lstrip("/")
    if endpoint.startswith("api/v1/"):
        endpoint = endpoint[7:]
    if not endpoint:
        raise ValueError("Model has no generation endpoint")
    return endpoint


def filter_models(response, lane="MODEL_3D"):
    models = response.get("models") if isinstance(response, dict) else None
    if not isinstance(models, list):
        raise ValueError("MuAPI returned an invalid model catalog")
    return sorted([m for m in models if isinstance(m, dict)
                   and m.get("name") and m.get("domain", "ai") == "ai"
                   and model_lane(m) == lane
                   and m.get("is_enabled", True) and not m.get("is_coming_soon")],
                  key=lambda m: (m.get("category", ""), m["name"]))


def input_schema(model):
    schema = model.get("input_schema", {})
    schema = schema.get("schemas", schema)
    schema = schema.get("input_data", schema)
    if not isinstance(schema, dict) or not isinstance(schema.get("properties"), dict):
        raise ValueError("Model does not provide a supported input schema")
    return schema


def media_kind(name, prop):
    if prop.get("field") in {"video", "audio", "file"} or name in {"video_url", "audio_url", "mesh_url"}:
        return "file"
    if prop.get("field") in {"videos_list", "audios_list"} or name in {"videos_list", "audios_list"}:
        return "files"
    if prop.get("field") in {"images_list", "images"} or name == "images_list":
        return "images"
    if prop.get("field") == "image" or name.endswith("image_url"):
        return "image"
    return ""


def fields_for(model):
    schema = input_schema(model)
    if any(key in schema for key in ("oneOf", "anyOf", "allOf", "if", "dependentRequired", "$ref")):
        raise ValueError("This model's conditional schema needs a dedicated workflow")
    required = schema.get("required", [])
    result = []
    properties = schema["properties"]
    if not set(required).issubset(properties):
        raise ValueError("Model schema is missing definitions for required inputs")
    order = list(dict.fromkeys(schema.get("x-order-properties", []) + list(properties)))
    for name in order:
        if name not in properties:
            continue
        prop = dict(properties[name])
        if "enum" in prop and (not isinstance(prop["enum"], list) or not prop["enum"]):
            raise ValueError(f"No supported choices for {name}")
        if name == "file_format" and "enum" in prop and kind_from_category(model.get("category")) == "model_3d":
            # MuAPI's Seed3D contract packages OBJ with sidecars in a ZIP.
            # GLB is the portable single-file choice for catalog format controls.
            prop["enum"] = [value for value in prop["enum"] if str(value).lower().lstrip(".") == "glb"]
            if not prop["enum"]:
                raise ValueError("This model has no supported standalone GLB output option")
            if prop.get("default") not in prop["enum"]:
                prop["default"] = prop["enum"][0]
        kind = media_kind(name, prop) or {"int": "integer", "float": "number"}.get(prop.get("type"), prop.get("type", "string"))
        if any(key in prop for key in ("oneOf", "anyOf", "allOf", "$ref")) or kind not in {"string", "integer", "number", "boolean", "array", "image", "images", "file", "files"}:
            raise ValueError(f"Unsupported input schema for {name}")
        if kind == "array" and prop.get("items", {}).get("type") not in {"string", "integer", "number", "boolean"}:
            raise ValueError(f"Unsupported array schema for {name}")
        result.append(dict(name=name, title=prop.get("title", name), kind=kind,
                           required=name in required, schema=prop))
    return result


def validate_payload(model, payload):
    schema = input_schema(model)
    fields = fields_for(model)
    if set(payload) - set(schema["properties"]):
        raise ValueError("Parameters do not match the selected model schema")
    for field in fields:
        name, prop, kind = field["name"], field["schema"], field["kind"]
        if name not in payload:
            if field["required"]:
                raise ValueError(f"{field['title']} is required")
            continue
        value = payload[name]
        if value is None:
            raise ValueError(f"{field['title']} cannot be null")
        if "enum" in prop and value not in prop["enum"]:
            raise ValueError(f"Invalid choice for {field['title']}")
        if kind in {"string", "image", "file"}:
            if not isinstance(value, str) or field["required"] and not value.strip():
                raise ValueError(f"{field['title']} is required")
            if len(value) < prop.get("minLength", 0) or len(value) > prop.get("maxLength", float("inf")):
                raise ValueError(f"{field['title']} has an invalid length")
        elif kind in {"integer", "number"}:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{field['title']} must be a finite number")
            if kind == "integer" and not isinstance(value, int):
                raise ValueError(f"{field['title']} must be an integer")
            low, high = prop.get("minimum", prop.get("minValue")), prop.get("maximum", prop.get("maxValue"))
            if low is not None and value < low or high is not None and value > high:
                raise ValueError(f"{field['title']} must be between {low if low is not None else '-infinity'} and {high if high is not None else 'infinity'}")
        elif kind == "boolean" and not isinstance(value, bool):
            raise ValueError(f"{field['title']} must be true or false")
        elif kind in {"array", "images", "files"}:
            if not isinstance(value, list):
                raise ValueError(f"{field['title']} must be a list")
            minimum = prop.get("minItems", 1 if field["required"] else 0)
            # Current backend describes Tripo's minimum only in prose.
            if model.get("name") == "tripo3d-h31-multiview-to-3d" and name == "images_list":
                minimum = max(minimum, 2)
            if not minimum <= len(value) <= prop.get("maxItems", float("inf")):
                raise ValueError(f"{field['title']} has an invalid number of items (minimum {minimum})")
            item_type = prop.get("items", {}).get("type", "string")
            for item in value:
                valid = {"string": isinstance(item, str), "boolean": isinstance(item, bool),
                         "integer": isinstance(item, int) and not isinstance(item, bool),
                         "number": isinstance(item, (int, float)) and not isinstance(item, bool)}.get(item_type, False)
                if not valid:
                    raise ValueError(f"{field['title']} contains an invalid item")
    return payload


def output_keys(model):
    result = list(MODEL_KEYS) if kind_from_category(model.get("category")) == "model_3d" else ["outputs", "output.outputs", "images", "video", "audio", "image", "output", "url"]
    schema = model.get("output_schema", {})
    schema = schema.get("schemas", schema)
    def visit(node, prefix=""):
        for key, value in node.get("properties", {}).items():
            path = f"{prefix}.{key}" if prefix else key
            if "properties" in value:
                visit(value, path)
            elif any(token in key.lower() for token in ("model", "glb", "mesh")) and value.get("type") == "string":
                result.append(path)
    if isinstance(schema, dict):
        visit(schema)
    return list(dict.fromkeys(result))


def money(value):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0:
            raise ValueError("Invalid price returned by MuAPI")
        return format(amount, "f")
    except InvalidOperation:
        raise ValueError("Invalid price returned by MuAPI") from None


def prepare_estimate(client, model, payload, check=lambda: None):
    """Upload explicit image fields and quote the exact generation payload."""
    validate_payload(model, payload)
    check()
    prepared = dict(payload)
    for field in fields_for(model):
        name = field["name"]
        if name not in prepared or field["kind"] not in {"image", "images", "file", "files"}:
            continue
        def upload(value):
            check()
            return value if value.startswith(("https://", "http://")) else client.upload(value)
        prepared[name] = [upload(v) for v in prepared[name]] if field["kind"] in {"images", "files"} else upload(prepared[name])
    check()
    response = client.request("models/" + quote(model["name"], safe="") + "/estimate-cost", prepared)
    if response.get("model") != model["name"] or response.get("currency") != "USD":
        raise ValueError("MuAPI returned an estimate for a different model or currency")
    return dict(payload=prepared, cost=money(response.get("cost")), currency="USD",
                endpoint=endpoint_path(model, client.server), model=model["name"],
                output_keys=output_keys(model), kind=kind_from_category(model.get("category")), quoted_at=time.time())


class CatalogCache:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def load(self, scope):
        try:
            value = json.loads((self.directory / (scope + ".json")).read_text(encoding="utf-8"))
            if value.get("version") == 1 and isinstance(value.get("models"), list) and isinstance(value.get("details"), dict):
                return value
        except (OSError, ValueError, AttributeError):
            pass
        return {"version": 1, "models": [], "details": {}, "updated": None}

    def save(self, scope, value):
        path = self.directory / (scope + ".json")
        temporary = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(value, stream)
        os.replace(temporary, path)
