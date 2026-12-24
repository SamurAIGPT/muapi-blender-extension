"""Catalog acceptance steps called by the isolated Blender smoke suite."""
import copy
import importlib.util
import json
import tempfile
import time
from pathlib import Path

import bpy
from test_catalog import model_fixture
from test_runtime import wait_for


def catalog_checks(addon, service, scene, image):
    manager = addon.JobManager.get()
    state = scene.muapi_catalog
    prefs = bpy.context.preferences.addons[addon.__package__].preferences
    prefs.auto_import = False
    model = model_fixture()
    image_model = copy.deepcopy(model)
    image_model.update(name="new-image-model-3d", category="Image to 3D", endpoint_url="new-image-route")
    schema = image_model["input_schema"]["schemas"]["input_data"]
    schema["required"] = ["front_image_url"]
    schema["properties"]["front_image_url"] = {"type": "string", "field": "image", "title": "Front Image"}
    schema["properties"]["video_url"] = {"type": "string", "field": "video", "title": "Animation Input"}
    service.catalog_models = [model, image_model, dict(model, name="disabled", is_enabled=0),
                              dict(model, name="non-3d", category="Text to Image")]
    service.model_details = {m["name"]: m for m in (model, image_model)}

    def flush():
        deadline = time.monotonic() + 10
        while manager.catalog.tasks:
            manager._poll()
            if time.monotonic() > deadline:
                raise AssertionError("Catalog request timed out")
            time.sleep(0.01)

    def estimate():
        assert bpy.ops.muapi.catalog_estimate() == {"FINISHED"}
        flush()
        result = manager.catalog.current_quote(scene)
        assert result, state.message
        return result

    def rejected(operation):
        try:
            result = operation()
        except RuntimeError:
            return
        assert result == {"CANCELLED"}, result

    assert bpy.ops.muapi.catalog_refresh() == {"FINISHED"}
    flush()
    assert {m.name for m in state.models} == {model["name"], image_model["name"]}
    assert manager.catalog.balance == "12.5"
    state.model_id = model["name"]
    assert bpy.ops.muapi.catalog_load() == {"FINISHED"}
    flush()
    assert state.loaded_model == model["name"], state.message
    state.fields["prompt"].text = "A chair"
    state.fields["geometry_quality"].choice = "detailed"
    state.fields["quad"].boolean = True
    state.fields["face_limit"].enabled = True
    state.fields["face_limit"].integer = 1000
    result = estimate()
    assert result["cost"] == "0.35"
    assert result["payload"]["face_limit"] == 1000
    assert result["payload"]["pose"] == ""
    assert "seed" not in result["payload"]
    before = len(service.posts)
    state.fields["face_limit"].integer = 2000
    rejected(lambda: bpy.ops.muapi.catalog_generate(token=result["token"]))
    assert len(service.posts) == before
    result = estimate()
    assert bpy.ops.muapi.catalog_generate(token=result["token"]) == {"FINISHED"}
    wait_for(lambda: not manager.engine.running)
    manager._poll()
    assert service.posts[-1][0] == "/api/v1/custom-chair-route"
    assert json.loads(service.posts[-1][1]) == result["payload"]
    before = len(service.posts)
    rejected(lambda: bpy.ops.muapi.catalog_generate(token=result["token"]))
    assert len(service.posts) == before
    record = sorted(manager.engine.records.values(), key=lambda r: r["created"])[-1]
    assert record["estimate"]["amount_usd"] == "0.35"
    assert record["actual_cost"]["amount_usd"] == 0.35
    assert record["status"] == "complete"
    print("PASS native catalog discovery, balance, typed parameters, pricing and exact-payload generation")

    # Bounds must fail before upload/estimate/generation network calls.
    state.fields["face_limit"].integer = 20001
    before = len(service.posts)
    rejected(lambda: bpy.ops.muapi.catalog_estimate())
    assert len(service.posts) == before
    state.fields["face_limit"].integer = 2000

    # A new image field and model from the server require no hardcoded operator.
    state.model_id = image_model["name"]
    assert bpy.ops.muapi.catalog_load() == {"FINISHED"}
    flush()
    state.fields["front_image_url"].image_a = image
    result = estimate()
    assert result["payload"]["front_image_url"].startswith(service.url)
    image.pixels[0] = 0.75
    image.update()
    before = len(service.posts)
    rejected(lambda: bpy.ops.muapi.catalog_generate(token=result["token"]))
    assert len(service.posts) == before
    result = estimate()
    before_uploads = sum(path.endswith("upload_file") for path, _ in service.posts)
    assert bpy.ops.muapi.catalog_generate(token=result["token"]) == {"FINISHED"}
    wait_for(lambda: not manager.engine.running)
    manager._poll()
    assert sum(path.endswith("upload_file") for path, _ in service.posts) == before_uploads
    assert service.posts[-1][0] == "/api/v1/new-image-route"
    print("PASS new remote image model, content-change invalidation and reuse of quoted upload")

    # Connection changes invalidate quotes and cached credentials never mix.
    result = estimate()
    original_key = prefs.api_key
    prefs.api_key = "different-account"
    before = len(service.posts)
    rejected(lambda: bpy.ops.muapi.catalog_generate(token=result["token"]))
    assert len(service.posts) == before
    assert manager.catalog.balance is None
    prefs.api_key = original_key
    manager.catalog.sync()
    assert len(state.models) == 2
    assert bpy.ops.muapi.catalog_load() == {"FINISHED"}
    assert "Cached" in state.message
    service.metadata_unavailable = True
    assert bpy.ops.muapi.catalog_refresh() == {"FINISHED"}
    flush()
    assert len(state.models) == 2
    assert "cached models retained" in state.message
    service.metadata_unavailable = False
    print("PASS account isolation and cached model fallback")

    # Persisted schema and choices survive .blend save/reopen; quotes do not.
    blend_path = Path(manager.engine.store.directory).parent / "catalog-state.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    bpy.ops.wm.open_mainfile(filepath=str(blend_path))
    reopened = bpy.context.scene.muapi_catalog
    assert reopened.loaded_model == image_model["name"]
    assert reopened.fields["pose"].choice == "(Default)"
    assert manager.catalog.current_quote(bpy.context.scene) is None
    print("PASS saved form restoration without restoring spending approval")

    # Sequential recipes use live schemas, server estimates, durable downloads, and exact prior-step files.
    package_root = Path(addon.__file__).resolve().parent
    cli_spec = importlib.util.spec_from_file_location("muapi_recipe_smoke", package_root / "scripts" / "muapi_command.py")
    cli = importlib.util.module_from_spec(cli_spec)
    cli_spec.loader.exec_module(cli)
    recipe = {"version": 1, "name": "Native recipe", "max_cost_usd": 1,
              "steps": [{"id": "image", "model": image_model["name"],
                         "parameters": {"prompt": "chair concept", "front_image_url": service.url + "/source.png"}}]}
    with tempfile.TemporaryDirectory() as directory:
        recipe_path = Path(directory) / "recipe.json"
        recipe_path.write_text(json.dumps(recipe), encoding="utf-8")
        result = cli.execute_recipe(addon, manager, recipe_path, 1, 10)
    assert result["status"] == "complete" and result["steps"][0]["files"]
    assert service.posts[-1][0] == "/api/v1/new-image-route"
    print("PASS JSON workflow recipe quote, generation, durable output and summary")

    # Orbit planning builds real camera keys, a first-frame image and a video input.
    scene = bpy.context.scene
    state = scene.muapi_catalog
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.mesh.primitive_cube_add()
    scene.frame_start, scene.frame_end, scene.frame_current = 1, 3, 1
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 64, 64, 100
    orbit_result = bpy.ops.muapi.plan_orbit_camera("EXEC_DEFAULT", field_name="video_url",
                                                   frame_count=24, playblast_scale=10)
    assert orbit_result == {"FINISHED"}, orbit_result
    assert scene.camera and scene.camera.name == "MuAPI Orbit Camera"
    assert scene.frame_end == 24 and scene.camera.animation_data
    assert state.fields["front_image_url"].image_a
    assert Path(state.fields["video_url"].filepath).is_file()
    print("PASS planned orbit, rendered first-frame handoff and playblast input")

    camera_path = {"version": 1, "name": "Two-shot move", "frames": 2, "keyframes": [
        {"frame": 0, "location": [4, -5, 3], "target": [0, 0, 0], "interpolation": "LINEAR"},
        {"frame": 1, "location": [-4, -5, 3], "target": [0, 0, 0], "interpolation": "LINEAR"},
    ]}
    with tempfile.TemporaryDirectory() as directory:
        camera_path_file = Path(directory) / "camera-path.json"
        camera_path_file.write_text(json.dumps(camera_path), encoding="utf-8")
        result = bpy.ops.muapi.apply_camera_path_recipe("EXEC_DEFAULT", filepath=str(camera_path_file),
                                                        field_name="video_url", confirm_dialog=True, approved=True)
    assert result == {"FINISHED"}, result
    assert scene.camera.name == "MuAPI Camera Path" and scene.frame_end == 2
    assert Path(state.fields["video_url"].filepath).is_file()
    editor = scene.muapi_camera_path
    editor.name, editor.frames = "Native editor path", 2
    editor.waypoints.clear()
    scene.frame_set(1)
    assert bpy.ops.muapi.add_camera_waypoint() == {"FINISHED"}
    scene.frame_set(2)
    scene.camera.location.x += 1
    assert bpy.ops.muapi.add_camera_waypoint() == {"FINISHED"}
    assert len(editor.waypoints) == 2 and [point.frame for point in editor.waypoints] == [0, 1]
    with tempfile.TemporaryDirectory() as directory:
        exported_path = Path(directory) / "authored.json"
        result = bpy.ops.muapi.export_camera_waypoints("EXEC_DEFAULT", filepath=str(exported_path))
        assert result == {"FINISHED"} and json.loads(exported_path.read_text(encoding="utf-8"))["name"] == editor.name
    print("PASS authored JSON camera waypoints, in-Blender editor and media handoff")
