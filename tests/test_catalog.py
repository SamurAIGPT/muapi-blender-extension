import copy
import tempfile
import unittest
from pathlib import Path

from core.catalog import (CatalogCache, endpoint_path, fields_for, filter_models,
                          money, prepare_estimate, validate_payload)
from core.runtime import Client
from test_runtime import Service


def model_fixture():
    return {"name": "catalog-chair-3d", "category": "Text to 3D", "domain": "ai",
            "endpoint_url": "custom-chair-route", "is_enabled": 1, "is_coming_soon": False,
            "dynamic_pricing": True,
            "input_schema": {"schemas": {"input_data": {
                "type": "object", "required": ["prompt"], "properties": {
                    "prompt": {"type": "string", "title": "Prompt"},
                    "geometry_quality": {"type": "string", "enum": ["standard", "detailed"], "default": "standard"},
                    "quad": {"type": "boolean", "default": False},
                    "face_limit": {"type": "int", "minValue": 48, "maxValue": 20000},
                    "seed": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "pose": {"type": "string", "enum": ["", "a-pose"], "default": ""}
                }}}},
            "output_schema": {"schemas": {"properties": {"output": {"properties": {
                "model_url": {"type": "string", "format": "uri"}}}}}}}


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.model = model_fixture()

    def test_catalog_filters_disabled_future_and_unrelated_models(self):
        variants = [self.model, dict(self.model, name="disabled", is_enabled=0),
                    dict(self.model, name="future", is_coming_soon=True),
                    dict(self.model, name="image", category="Text to Image"),
                    dict(self.model, name="seo", domain="seo")]
        self.assertEqual([m["name"] for m in filter_models({"models": variants})], [self.model["name"]])

    def test_endpoint_metadata_is_used_and_cross_host_rejected(self):
        self.assertEqual(endpoint_path(self.model, "https://api.example"), "custom-chair-route")
        self.model["endpoint_url"] = "https://api.example/api/v1/actual-route"
        self.assertEqual(endpoint_path(self.model, "https://api.example"), "actual-route")
        with self.assertRaises(ValueError):
            endpoint_path(self.model, "https://other.example")

    def test_custom_and_standard_numeric_bounds(self):
        for values in ({"face_limit": 47}, {"face_limit": 20001}, {"seed": -1}, {"seed": 1001}):
            with self.assertRaises(ValueError):
                validate_payload(self.model, {"prompt": "chair", **values})
        validate_payload(self.model, {"prompt": "chair", "face_limit": 500, "seed": 42})

    def test_empty_enum_value_is_a_real_value(self):
        validate_payload(self.model, {"prompt": "chair", "pose": ""})
        with self.assertRaises(ValueError):
            validate_payload(self.model, {"prompt": "chair", "pose": "unknown"})

    def test_missing_required_and_wrong_types(self):
        for payload in ({}, {"prompt": ""}, {"prompt": "chair", "quad": "false"},
                        {"prompt": "chair", "seed": 1.5}, {"prompt": "chair", "seed": True}):
            with self.assertRaises(ValueError):
                validate_payload(self.model, payload)

    def test_conditional_schema_is_not_silently_dropped(self):
        self.model["input_schema"]["schemas"]["input_data"]["oneOf"] = []
        with self.assertRaises(ValueError):
            fields_for(self.model)

    def test_output_format_choices_exclude_unsupported_packages(self):
        self.model["input_schema"]["schemas"]["input_data"]["properties"]["file_format"] = {
            "type": "string", "enum": ["glb", "obj", "fbx", "usdz"], "default": "glb"}
        field = next(f for f in fields_for(self.model) if f["name"] == "file_format")
        self.assertEqual(field["schema"]["enum"], ["glb"])
        with self.assertRaises(ValueError):
            validate_payload(self.model, {"prompt": "chair", "file_format": "fbx"})

    def test_price_validation_rejects_missing_negative_and_nonfinite_values(self):
        for value in (None, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                money(value)
        self.assertEqual(money(0), "0")

    def test_schema_cache_survives_restart_and_isolates_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = CatalogCache(directory)
            value = {"version": 1, "models": [self.model], "details": {self.model["name"]: self.model}}
            cache.save("account-one", value)
            self.assertEqual(CatalogCache(directory).load("account-one"), value)
            self.assertEqual(cache.load("account-two")["models"], [])

    def test_real_http_estimate_uploads_before_quote_and_uses_actual_endpoint(self):
        service = Service()
        try:
            client = Client(service.url, "fixture-key")
            model = copy.deepcopy(self.model)
            schema = model["input_schema"]["schemas"]["input_data"]
            schema["properties"]["front_image_url"] = {"type": "string", "field": "image"}
            schema["required"].append("front_image_url")
            with tempfile.TemporaryDirectory() as directory:
                image = Path(directory) / "front.png"
                image.write_bytes(b"png-reference")
                result = prepare_estimate(client, model, {"prompt": "chair", "front_image_url": str(image),
                                                         "geometry_quality": "detailed", "quad": True})
            self.assertEqual(result["cost"], "0.35")
            self.assertEqual(result["endpoint"], "custom-chair-route")
            self.assertEqual(result["payload"]["front_image_url"], service.url + "/source.png")
            self.assertEqual([p[0] for p in service.posts], ["/api/v1/upload_file", "/api/v1/models/catalog-chair-3d/estimate-cost"])
        finally:
            service.close()

    def test_catalog_controller_handles_restrict_data_without_scenes(self):
        import importlib
        import sys
        import types
        from unittest import mock

        class _RestrictData:
            pass

        class _RestrictContext:
            pass

        fake_bpy = types.ModuleType("bpy")
        fake_bpy.data = _RestrictData()
        fake_bpy.context = _RestrictContext()
        fake_bpy.types = types.SimpleNamespace(
            PropertyGroup=object,
            Operator=object,
            Image=object,
        )
        fake_bpy.props = types.SimpleNamespace(
            StringProperty=lambda **kw: None,
            BoolProperty=lambda **kw: None,
            IntProperty=lambda **kw: None,
            FloatProperty=lambda **kw: None,
            FloatVectorProperty=lambda **kw: None,
            EnumProperty=lambda **kw: None,
            CollectionProperty=lambda **kw: None,
            PointerProperty=lambda **kw: None,
        )
        pkg = types.ModuleType("muapi_test_pkg")
        pkg.__path__ = [str(Path(__file__).resolve().parents[1])]
        prefs_mod = types.ModuleType("muapi_test_pkg.preferences")
        prefs_mod.get_api_key = lambda: ""
        prefs_mod.get_api_scope_identity = lambda: None
        prefs_mod.get_server_url = lambda: "https://api.muapi.ai"
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(sys.modules, {"bpy": fake_bpy, "muapi_test_pkg": pkg, "muapi_test_pkg.preferences": prefs_mod}):
                catalog_ui = importlib.import_module("muapi_test_pkg.catalog_ui")
                try:
                    controller = catalog_ui.CatalogController(types.SimpleNamespace(), directory)
                    controller.sync()
                    controller.invalidate()
                    controller.publish_models()
                finally:
                    for key in list(sys.modules):
                        if key == "muapi_test_pkg" or key.startswith("muapi_test_pkg."):
                            sys.modules.pop(key, None)


if __name__ == "__main__":
    unittest.main()
