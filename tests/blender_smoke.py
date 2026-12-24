"""Run in an isolated Blender Python process; no account or paid API needed.

Uses real bpy operators, PNG export and GLB export/import with a local HTTP
contract server and an isolated user configuration and extension storage.
"""
import importlib.util
import json
import os
import sys
import tempfile
import types
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

_profile = tempfile.TemporaryDirectory(prefix="muapi-native-profile-")
os.environ["BLENDER_USER_CONFIG"] = str(Path(_profile.name) / "config")
os.environ["BLENDER_USER_EXTENSIONS"] = str(Path(_profile.name) / "extensions")

import bpy
import addon_utils
from test_runtime import Service, wait_for


def run():
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        package_root = ROOT
        if len(sys.argv) > 1 and sys.argv[-1].endswith(".zip"):
            package_root = directory / "installed"
            with zipfile.ZipFile(sys.argv[-1]) as archive:
                archive.extractall(package_root)
        package = "bl_ext.muapi_test.muapi_ai"
        for name in ("bl_ext", "bl_ext.muapi_test"):
            if name not in sys.modules:
                parent = types.ModuleType(name)
                parent.__path__ = []
                sys.modules[name] = parent
        spec = importlib.util.spec_from_file_location(package, package_root / "__init__.py",
                                                      submodule_search_locations=[str(package_root)])
        addon = importlib.util.module_from_spec(spec)
        sys.modules[package] = addon
        spec.loader.exec_module(addon)
        service = None
        try:
            addon.register()
            pref_entry = bpy.context.preferences.addons.new()
            pref_entry.module = package
            prefs = pref_entry.preferences
            assert prefs is not None, "Preference registration failed"
            assert hasattr(bpy.context.scene.muapi_props, "model_3d_model"), "Scene properties not registered"
            bpy.context.preferences.system.use_online_access = True
            prefs.api_key = "test-native-key"
            prefs.output_dir = str(directory / "output")

            addon_utils.enable("io_scene_gltf2", default_set=False)
            bpy.ops.object.select_all(action="SELECT")
            bpy.ops.object.delete(use_global=False)
            bpy.ops.mesh.primitive_cube_add(location=(1, 0, 0))
            bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0))
            fixture = directory / "fixture.glb"
            bpy.ops.export_scene.gltf(filepath=str(fixture), export_format="GLB")
            bpy.ops.object.select_all(action="SELECT")
            bpy.ops.object.delete(use_global=False)
            service = Service(fixture.read_bytes())
            prefs.server_url = service.url
            manager = addon.JobManager.get()
            manager.engine.poll_interval = 0.01
            prefs.mcp_port = 24000 + os.getpid() % 20000
            prefs.mcp_enabled = True
            manager._ensure_mcp()
            assert manager.mcp and manager.mcp.address.startswith("http://127.0.0.1:"), "MCP did not bind to loopback"
            mcp_result = manager.mcp._dispatch("tools/call", {"name": "inspect_scene"})
            assert json.loads(mcp_result["content"][0]["text"])["scene"] == bpy.context.scene.name
            prefs.mcp_enabled = False
            manager._ensure_mcp()
            assert manager.mcp is None, "MCP server did not stop when disabled"
            print("PASS local MCP loopback lifecycle and live Blender scene tool")
            cli_spec = importlib.util.spec_from_file_location("muapi_command_smoke", package_root / "scripts" / "muapi_command.py")
            cli = importlib.util.module_from_spec(cli_spec)
            cli_spec.loader.exec_module(cli)
            assert cli.main(["--command", "inspect-scene"]) == 0
            print("PASS headless command runner finds the enabled extension and inspects Blender")
            origin = bpy.context.scene
            origin.cursor.location = (10, 0, 0)
            image = bpy.data.images.new("test-reference", width=8, height=8)

            def generate(model):
                props = bpy.context.scene.muapi_props
                props.model_3d_model = model
                props.model_3d_prompt = "a chair"
                props.model_3d_image_source = image
                props.model_3d_multiview_source_1 = image
                props.model_3d_multiview_source_2 = image
                before = set(manager.engine.records)
                assert bpy.ops.muapi.generate_3d_model() == {"FINISHED"}
                key = (set(manager.engine.records) - before).pop()
                return manager.engine.records[key]

            def finish():
                wait_for(lambda: not manager.engine.running)
                manager._poll()

            # Real operator -> network -> download -> GLB import, captured cursor.
            prefs.auto_import = True
            record = generate("Meshy6TextTo3D")
            origin.cursor.location = (99, 0, 0)
            finish()
            assert record["application"] == "applied", record
            assert sorted(round(obj.location.x) for obj in origin.objects) == [11, 13]
            print("PASS native auto-import and captured placement")

            # A scene switch must suppress automatic application.
            service.processing = True
            record = generate("TripoP1TextTo3D")
            wait_for(lambda: record["request_id"] is not None)
            other = bpy.data.scenes.new("Other scene")
            bpy.context.window.scene = other
            service.processing = False
            finish()
            assert not other.objects
            assert record["application"] == "pending"
            assert bpy.ops.muapi.import_job(job_id=record["job_id"], location=(5, 0, 0)) == {"FINISHED"}
            assert sorted(round(obj.location.x) for obj in other.objects) == [6, 8]
            result_collection = next(collection for collection in bpy.data.collections
                                     if collection.name.startswith("MuAPI ")
                                     and record["job_id"][:8] in collection.name)
            assert result_collection.objects and all(result_collection.objects.get(obj.name) is obj
                                                     for obj in other.objects)
            print("PASS scene switch and explicit recovery import")

            # Multi-output selection, scene grouping, scaling, and supported native formats.
            addon_utils.enable("io_scene_fbx", default_set=False)
            bpy.ops.object.select_all(action="DESELECT")
            bpy.ops.mesh.primitive_cube_add(location=(0, 0, 0))
            model_source = bpy.context.object
            material = bpy.data.materials.new("MuAPI Import Fidelity")
            model_source.data.materials.append(material)
            model_source.keyframe_insert(data_path="location", frame=1)
            model_source.location.x = 2
            model_source.keyframe_insert(data_path="location", frame=10)
            bpy.context.scene.frame_set(1)
            model_fixtures = {"glb": fixture}
            for key, operator, suffix, selection_arg in (("obj", bpy.ops.wm.obj_export, ".obj", "export_selected_objects"),
                                          ("fbx", bpy.ops.export_scene.fbx, ".fbx", "use_selection"),
                                          ("ply", bpy.ops.wm.ply_export, ".ply", "export_selected_objects")):
                path = directory / ("import-" + key + suffix)
                options = {selection_arg: True}
                if key == "fbx":
                    options["bake_anim"] = True
                operator(filepath=str(path), **options)
                assert path.is_file() and path.stat().st_size > 0
                model_fixtures[key] = path
            bpy.data.objects.remove(model_source, do_unlink=True)
            original_downloads = dict(record["downloaded_files"])
            manager.engine.update(record, downloaded_files={key: str(path) for key, path in model_fixtures.items()},
                                  application="pending")
            collections_before_variants = set(bpy.data.collections)
            for index, key in enumerate(model_fixtures):
                assert bpy.ops.muapi.import_job(job_id=record["job_id"], file_index=index,
                    location=(20 + index * 10, 0, 0), scale=1.5) == {"FINISHED"}, key
                collection = next(collection for collection in bpy.data.collections
                                  if record["job_id"][:8] in collection.name)
                imported = list(collection.objects)
                assert imported and all(collection.objects.get(obj.name) is obj for obj in imported), key
                assert any(abs(obj.scale.x - 1.5) < 0.001 for obj in imported if obj.parent is None), key
                if key in {"obj", "fbx"}:
                    assert any(obj.type == "MESH" and obj.data.materials for obj in imported), key
                if key == "fbx":
                    assert any(obj.animation_data and obj.animation_data.action for obj in imported), key
                for obj in imported:
                    bpy.data.objects.remove(obj, do_unlink=True)
            for collection in set(bpy.data.collections) - collections_before_variants:
                bpy.data.collections.remove(collection)
            manager.engine.update(record, downloaded_files=original_downloads, application="pending")
            print("PASS selected GLB/OBJ/FBX/PLY outputs, organized collection, placement and scale")

            # Every existing 3D operator branch must retain its backend contract.
            bpy.context.window.scene = origin
            prefs.auto_import = False
            count = len(origin.objects)
            models = ["TripoP1TextTo3D", "TripoH31TextTo3D", "Meshy6TextTo3D",
                      "TripoP1ImageTo3D", "TripoH31ImageTo3D", "Meshy6ImageTo3D",
                      "TripoH31MultiviewTo3D", "Meshy6MultiImageTo3D"]
            schema_path = ROOT.parent / "muapiapp/server/data/schema_data.json"
            schemas = {m["name"]: m for m in json.loads(schema_path.read_text(encoding="utf-8"))} if schema_path.exists() else {}
            for model in models:
                record = generate(model)
                finish()
                assert record["status"] == "complete", record
                assert record["application"] == "pending"
                assert len(origin.objects) == count
                payload = json.loads(service.posts[-1][1])
                assert service.posts[-1][0] == "/api/v1/" + record["endpoint"]
                if schemas:
                    schema = schemas[record["endpoint"]]["input_schema"]["schemas"]["input_data"]
                    assert set(payload) <= set(schema["properties"]), (model, payload)
                    assert set(schema.get("required", [])) <= set(payload)
                if "ImageTo3D" in model and "MultiImage" not in model:
                    assert payload["image_url"].startswith(service.url)
                if "Multiview" in model or "MultiImage" in model:
                    assert len(payload["images_list"]) == 2
                assert image.filepath_raw == "", "Input image metadata not restored"
            print("PASS all eight model contracts, image/multiview uploads and Auto-Import off")

            # File-load invalidation prevents delayed callbacks even in same scene.
            prefs.auto_import = True
            service.processing = True
            record = generate("Meshy6TextTo3D")
            wait_for(lambda: record["request_id"] is not None)
            addon._file_loading(None)
            service.processing = False
            finish()
            assert len(origin.objects) == count
            assert record["application"] == "pending"
            print("PASS file-load invalidation")

            # Corrupt models fail visibly and preserve the existing scene.
            saved = Path(next(iter(record["downloaded_files"].values())))
            good_bytes = saved.read_bytes()
            saved.write_bytes(b"invalid glb")
            before_objects = set(bpy.data.objects)
            try:
                outcome = bpy.ops.muapi.import_job(job_id=record["job_id"])
            except RuntimeError:
                outcome = {"CANCELLED"}  # Blender raises for an operator ERROR report.
            assert outcome == {"CANCELLED"}
            assert set(bpy.data.objects) == before_objects
            assert record["application"] == "pending"
            assert "Import failed" in record["error"]
            saved.write_bytes(good_bytes)
            print("PASS corrupt model handling without scene loss")

            # Disable during polling, then recover through the registered operator.
            service.processing = True
            record = generate("Meshy6TextTo3D")
            wait_for(lambda: record["request_id"] is not None)
            old_engine = manager.engine
            posts = len(service.posts)
            timer = manager._timer
            addon.unregister()
            assert not bpy.app.timers.is_registered(timer)
            wait_for(lambda: not old_engine.running)
            service.processing = False
            addon.register()
            manager = addon.JobManager.get()
            manager.engine.poll_interval = 0.01
            assert bpy.ops.muapi.resume_job(job_id=record["job_id"]) == {"FINISHED"}
            finish()
            recovered = manager.engine.records[record["job_id"]]
            assert recovered["status"] == "complete"
            assert recovered["application"] == "pending"
            assert len(service.posts) == posts
            assert len(origin.objects) == count
            print("PASS active shutdown and operator recovery without resubmission")

            # Register/unregister owns the timer and reloads durable records.
            total = len(manager.engine.records)
            timer = manager._timer
            addon.unregister()
            assert not bpy.app.timers.is_registered(timer)
            assert addon._file_loading not in bpy.app.handlers.load_pre
            addon.register()
            manager = addon.JobManager.get()
            assert len(manager.engine.records) == total
            print("PASS shutdown, registration and durable history reload")
            from catalog_native import catalog_checks
            catalog_checks(addon, service, origin, image)
            from studio_native import studio_checks
            studio_checks(addon, service)
        finally:
            if addon.JobManager._instance is not None:
                engine = addon.JobManager._instance.engine
                addon.unregister()
                wait_for(lambda: not engine.running)
            if service:
                service.close()
            # Release movie/sound handles before Windows removes fixture files.
            bpy.ops.wm.read_factory_settings(use_empty=True)


if __name__ == "__main__":
    run()
    print("Native Blender smoke checks passed")
