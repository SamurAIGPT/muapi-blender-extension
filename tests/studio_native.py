"""Exercise Studio using real Blender imports and real PNG/MP4/WAV files."""
import json
import copy
import shutil
import subprocess
import time
import uuid
import zipfile
from pathlib import Path

import bpy
from test_runtime import wait_for


def studio_checks(addon, service):
    owner = addon.JobManager.get()
    scene = bpy.context.scene
    prefs = bpy.context.preferences.addons[addon.__package__].preferences
    prefs.auto_import = False
    folder = Path(owner.engine.store.directory).parent / "studio-fixtures"
    folder.mkdir(exist_ok=True)
    image = bpy.data.images.new("Studio input", width=16, height=16)
    image.generated_color = (0.2, 0.5, 0.8, 1)
    png = folder / "image.png"
    image.save_render(str(png))
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "Native Studio acceptance requires FFmpeg"
    prefs.ffmpeg_path = ffmpeg
    wav, movie = folder / "sound.wav", folder / "movie.mp4"
    flags = dict(check=True, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    subprocess.run([ffmpeg, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=24000", "-t", "0.5", str(wav)], **flags)
    subprocess.run([ffmpeg, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:r=12", "-i", str(wav), "-t", "0.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(movie)], **flags)
    service.assets.update({"/first.png": png.read_bytes(), "/second.png": png.read_bytes(),
                           "/movie.mp4": movie.read_bytes(), "/sound.wav": wav.read_bytes()})

    def model(name, category, group, properties, required):
        return {"name": name, "category": category, "group_of": group, "domain": "ai", "is_enabled": 1,
                "endpoint_url": name + "-route", "input_schema": {"schemas": {"input_data": {
                    "properties": properties, "required": required, "type": "object"}}}}
    text = {"type": "string", "title": "Prompt"}
    models = [model("studio-image", "Text to Image", "image", {"prompt": text, "num_images": {"type": "int", "default": 2}}, ["prompt"]),
              model("studio-video", "Text to Video", "video", {"prompt": text}, ["prompt"]),
              model("studio-audio", "Video to Audio", "audio", {"prompt": text, "video_url": {"type": "string", "field": "video"}}, ["prompt", "video_url"]),
              model("studio-background", "Image to Image", "ai-tools", {"image_url": {"type": "string", "field": "image"}}, ["image_url"]),
              model("seed3d-3-0-mesh-to-texture", "Image to 3D", "3d", {
                  "mesh_url": {"type": "string"}, "front_image_url": {"type": "string", "field": "image"},
                  "texture_resolution": {"type": "string", "enum": ["4k", "8k"], "default": "4k"},
                  "preserve_uv": {"type": "boolean", "default": False},
                  "file_format": {"type": "string", "enum": ["glb", "obj"], "default": "glb"}}, ["mesh_url", "front_image_url"])]
    service.catalog_models += models
    service.model_details.update({m["name"]: m for m in models})

    # Exercise scene capture with Blender's actual render operators and output files.
    from importlib import import_module
    ui = import_module(addon.__package__ + ".catalog_ui")
    scene.muapi_props.active_tab = "IMAGE"
    capture_state = ui.state_for(scene)
    capture_state.fields.clear()
    capture_field = capture_state.fields.add()
    capture_field.name = "image_url"
    capture_field.kind = "image"
    bpy.ops.object.camera_add(location=(0, -6, 4))
    capture_camera = bpy.context.object
    capture_camera.rotation_euler = (1.1, 0, 0)
    scene.camera = capture_camera
    scene.render.resolution_x = scene.render.resolution_y = 64
    scene.render.resolution_percentage = 25
    scene.render.fps = 12
    scene.frame_start, scene.frame_end = 1, 3
    old_resolution = (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage)
    old_range = (scene.frame_start, scene.frame_end, scene.render.fps)
    assert bpy.ops.muapi.capture_render_input(field_name="image_url", media="IMAGE") == {"FINISHED"}
    assert capture_field.image_a and capture_field.image_a.size[0] > 0
    scene.muapi_props.active_tab = "VIDEO"
    capture_state = ui.state_for(scene)
    capture_state.fields.clear()
    capture_field = capture_state.fields.add()
    capture_field.name = "video_url"
    capture_field.kind = "file"
    capture_field.schema_json = json.dumps({"field": "video"})
    assert bpy.ops.muapi.capture_render_input(field_name="video_url", media="VIDEO") == {"FINISHED"}
    assert Path(capture_field.filepath).is_file() and Path(capture_field.filepath).stat().st_size > 0
    assert (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage) == old_resolution
    assert (scene.frame_start, scene.frame_end, scene.render.fps) == old_range
    assert bpy.ops.muapi.capture_render_input(field_name="video_url", media="PLAYBLAST", playblast_scale=10) == {"FINISHED"}
    assert Path(capture_field.filepath).is_file() and Path(capture_field.filepath).stat().st_size > 0
    assert scene.render.resolution_percentage == old_resolution[2]
    print("PASS camera still, rendered animation and reduced-resolution playblast captures")

    def flush():
        deadline = time.monotonic() + 15
        while owner.catalog.tasks:
            owner._poll()
            assert time.monotonic() < deadline, "Studio task did not finish"
            time.sleep(0.02)

    scene.muapi_props.active_tab = "MODEL_3D"
    assert bpy.ops.muapi.catalog_refresh() == {"FINISHED"}
    flush()
    assert bpy.ops.muapi.seed_texture_workflow() == {"FINISHED"}
    flush()
    texture_state = ui.state_for(scene, "MODEL_3D")
    assert texture_state.loaded_model == "seed3d-3-0-mesh-to-texture"
    assert texture_state.fields.get("mesh_url").kind == "file"
    assert texture_state.fields.get("front_image_url").kind == "image"
    print("PASS Seed3D mesh-texturing shortcut loads the live schema and GLB/photo inputs")

    def generate(lane, name, output, auto=False):
        scene.muapi_props.active_tab = lane
        assert bpy.ops.muapi.catalog_refresh() == {"FINISHED"}
        flush()
        from importlib import import_module
        ui = import_module(addon.__package__ + ".catalog_ui")
        state = ui.state_for(scene)
        state.model_id = name
        assert bpy.ops.muapi.catalog_load() == {"FINISHED"}
        flush()
        if lane == "IMAGE":
            assert bpy.ops.muapi.prompt_builder(lane="IMAGE", field_name="prompt", base="A test chair",
                                                style="studio photography", lighting="softbox light",
                                                composition="centered", camera="three-quarter view",
                                                materials="matte oak") == {"FINISHED"}
            prompt_field = ui.state_for(scene, "IMAGE").fields.get("prompt")
            assert "softbox light" in prompt_field.text and "matte oak" in prompt_field.text
            before_random = prompt_field.text
            assert bpy.ops.muapi.prompt_randomize(lane="IMAGE", field_name="prompt") == {"FINISHED"}
            assert prompt_field.text != before_random
        if state.fields.get("prompt"):
            state.fields["prompt"].text = "Create a test asset"
        if state.fields.get("image_url"):
            state.fields["image_url"].image_a = image
        if state.fields.get("video_url"):
            state.fields["video_url"].filepath = str(movie)
        assert bpy.ops.muapi.catalog_estimate() == {"FINISHED"}
        flush()
        result = owner.catalog.current_quote(scene)
        assert result, state.message
        if lane == "AUDIO":
            assert result["payload"]["video_url"].endswith("source.mp4")
        service.result_response = output
        prefs.auto_import = auto
        previous = set(owner.engine.records)
        assert bpy.ops.muapi.catalog_generate(token=result["token"]) == {"FINISHED"}
        scene.frame_current = 99
        wait_for(lambda: not owner.engine.running)
        owner._poll()
        record = owner.engine.records[(set(owner.engine.records) - previous).pop()]
        assert record["status"] == "complete", record
        return record

    images = generate("IMAGE", "studio-image", {"images": [{"url": service.url + "/first.png"}, {"url": service.url + "/second.png"}]})
    assert images["kind"] == "image" and len(images["downloaded_files"]) == 2
    assert bpy.ops.muapi.organize_job(job_id=images["job_id"], folder="Reviews/Approved", tags="product, hero") == {"FINISHED"}
    organized = owner.engine.records[images["job_id"]]
    assert organized["folder"] == "Reviews/Approved" and organized["tags"] == ["product", "hero"]
    assert bpy.ops.muapi.import_media(job_id=images["job_id"], file_index=1) == {"FINISHED"}
    assert any(image.filepath.endswith("result_01.png") for image in bpy.data.images)
    bpy.ops.mesh.primitive_cube_add()
    target = bpy.context.active_object
    scene.muapi_props.active_tab = "MODEL_3D"
    ui = import_module(addon.__package__ + ".catalog_ui")
    mesh_state = ui.state_for(scene)
    mesh_state.fields.clear()
    mesh_field = mesh_state.fields.add()
    mesh_field.name = "mesh_url"
    mesh_field.kind = "file"
    assert bpy.ops.muapi.export_selected_mesh(field_name="mesh_url") == {"FINISHED"}
    assert Path(mesh_field.filepath).is_file() and Path(mesh_field.filepath).stat().st_size > 0
    model_archive = folder / "mesh_package.zip"
    with zipfile.ZipFile(model_archive, "w", zipfile.ZIP_DEFLATED) as package:
        package.write(mesh_field.filepath, "package/model.glb")
    archive_id = uuid.uuid4().hex
    archive_record = dict(version=1, job_id=archive_id, endpoint="archive-fixture", arguments={},
                          label="Packaged model", kind="model_3d", server=owner.catalog.scope,
                          scope=owner.catalog.scope, output_dir=str(folder), download_keys=[],
                          status="complete", request_id="archive-fixture", result={},
                          downloaded_files={"package": str(model_archive)}, application="pending",
                          auto_import=False, estimate=None, actual_cost=None, created=time.time(), updated=time.time())
    owner.engine.store.save(archive_record)
    owner.engine.records[archive_id] = archive_record
    before_archive_import = set(bpy.data.objects)
    assert bpy.ops.muapi.import_job(job_id=archive_id) == {"FINISHED"}
    assert set(bpy.data.objects) - before_archive_import
    assert list(folder.glob("extracted_mesh_package_*"))
    print("PASS packaged GLB extracted safely and imported with its archive sidecars")
    print("PASS selected Blender mesh exported as a real GLB input")
    bpy.ops.object.select_all(action="DESELECT")
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    shared = target.data
    linked = target.copy()
    scene.collection.objects.link(linked)
    assert bpy.ops.muapi.import_media(job_id=images["job_id"], destination="MATERIAL") == {"FINISHED"}
    assert target.data is not shared and linked.data == shared
    assert target.active_material.node_tree.nodes.get("Image Texture").image is not None
    assert bpy.ops.muapi.import_media(job_id=images["job_id"], destination="CAMERA") == {"FINISHED"}
    assert scene.camera.data.show_background_images
    assert any(slot.image for slot in scene.camera.data.background_images)
    assert bpy.ops.muapi.import_media(job_id=images["job_id"], destination="PLANE") == {"FINISHED"}
    plane = next(obj for obj in scene.objects if obj.name.startswith("MuAPI result_00") and obj.type == "MESH")
    assert plane.data.materials and plane.data.materials[0].node_tree.nodes.get("Image Texture").image
    assert bpy.ops.muapi.import_media(job_id=images["job_id"], destination="WORLD") == {"FINISHED"}
    environment = next(node for node in scene.world.node_tree.nodes if node.type == "TEX_ENVIRONMENT")
    assert environment.image and scene.world.node_tree.links
    assert bpy.ops.muapi.import_media(job_id=images["job_id"], destination="VSE", frame=10, duration=24) == {"FINISHED"}
    print("PASS Studio image generation, multiple outputs, image/material/timeline imports")

    scene.frame_current = 23
    video = generate("VIDEO", "studio-video", {"video": {"url": service.url + "/movie.mp4"}}, auto=True)
    strips = scene.sequence_editor.strips if hasattr(scene.sequence_editor, "strips") else scene.sequence_editor.sequences
    assert any(s.type == "MOVIE" and s.frame_start == 23 for s in strips)
    assert not scene.render.use_sequencer

    # The in-Blender recipe editor builds schema parameters, preserves an
    # earlier-step output reference, and saves the runner's existing format.
    from importlib import import_module
    studio_ui = import_module(addon.__package__ + ".studio_ui")
    recipe_state = scene.muapi_library
    recipe_state.workflow_steps.clear()
    recipe_state.workflow_name, recipe_state.workflow_budget = "Native Studio Workflow", 2.5
    scene.muapi_props.active_tab = "IMAGE"
    image_state = ui.state_for(scene, "IMAGE")
    assert bpy.ops.muapi.catalog_refresh() == {"FINISHED"}
    flush()
    image_state.model_id = "studio-image"
    assert bpy.ops.muapi.catalog_load() == {"FINISHED"}
    flush()
    assert bpy.ops.muapi.add_workflow_step() == {"FINISHED"}
    first_step = recipe_state.workflow_steps[0]
    assert first_step.model == "studio-image" and first_step.parameters.get("prompt")
    first_step.parameters["prompt"].text = "Native recipe concept"
    scene.muapi_props.active_tab = "AUDIO"
    audio_state = ui.state_for(scene, "AUDIO")
    assert bpy.ops.muapi.catalog_refresh() == {"FINISHED"}
    flush()
    audio_state.model_id = "studio-audio"
    assert bpy.ops.muapi.catalog_load() == {"FINISHED"}
    flush()
    assert bpy.ops.muapi.add_workflow_step() == {"FINISHED"}
    second_step = recipe_state.workflow_steps[1]
    second_step.parameters["prompt"].text = "Create synced sound"
    second_step.parameters["video_url"].text = json.dumps({"from_step": "step1", "file_key": "outputs.0"})
    assert bpy.ops.muapi.move_workflow_step(index=1, direction=-1) == {"FINISHED"}
    try:
        studio_ui.workflow_recipe_from_state(recipe_state, owner)
        raise AssertionError("Reordered output references must fail validation")
    except ValueError as error:
        assert "earlier step" in str(error)
    assert bpy.ops.muapi.move_workflow_step(index=0, direction=1) == {"FINISHED"}
    workflow_path = folder / "native-workflow.json"
    assert bpy.ops.muapi.save_workflow_recipe("EXEC_DEFAULT", filepath=str(workflow_path)) == {"FINISHED"}
    saved_workflow = json.loads(workflow_path.read_text(encoding="utf-8"))
    assert saved_workflow["steps"][1]["parameters"]["video_url"] == {
        "from_step": "step1", "file_key": "outputs.0"}
    assert len(first_step.parameters) == 2 and recipe_state.workflow_file == str(workflow_path)
    print("PASS in-Blender workflow editor, live schemas, output references, ordering and JSON save")

    second_video_id = uuid.uuid4().hex
    second_video = copy.deepcopy(owner.engine.records[video["job_id"]])
    second_movie = folder / "movie-second.mp4"
    shutil.copy2(next(iter(second_video["downloaded_files"].values())), second_movie)
    second_video["downloaded_files"] = {"output": str(second_movie)}
    second_video.update(job_id=second_video_id, label="Second film shot", created=second_video["created"] + 1)
    owner.engine.store.save(second_video)
    owner.engine.records[second_video_id] = second_video
    film_start = 60
    scene.frame_current = film_start
    assert bpy.ops.muapi.assemble_film(folder="Unsorted") == {"FINISHED"}
    film_shots = sorted((strip for strip in strips if strip.type == "MOVIE" and strip.frame_start >= film_start),
                        key=lambda strip: strip.frame_start)
    assert len(film_shots) == 2 and film_shots[0].frame_final_end == film_shots[1].frame_start
    assert scene.render.use_sequencer
    assert bpy.ops.muapi.export_film() == {"FINISHED"}
    print("PASS ordered VSE film assembly and MP4 export from saved MuAPI shots")
    recipe_path = folder / "film_recipe.json"
    recipe_path.write_text(json.dumps({"title": "Recipe Review", "shots": [
        {"job_id": second_video_id, "trim_start": 1, "trim_end": 1},
        {"job_id": video["job_id"], "transition_in": {"type": "WIPE", "frames": 2,
            "direction": "IN", "angle": 0.4, "blur_width": 0.15, "transition_type": "IRIS"}}]}), encoding="utf-8")
    assert bpy.ops.muapi.assemble_film(recipe_file=str(recipe_path), create_review_scene=True,
                                       create_shot_scenes=True) == {"FINISHED"}
    review_scene = bpy.context.window.scene
    assert review_scene != scene and review_scene.name.startswith("Recipe Review")
    review_strips = review_scene.sequence_editor.strips if hasattr(review_scene.sequence_editor, "strips") else review_scene.sequence_editor.sequences
    review_shots = sorted((strip for strip in review_strips if strip.type == "SCENE"), key=lambda strip: strip.frame_start)
    assert len(review_shots) == 2
    first_editor = review_shots[0].scene.sequence_editor
    first_shot_strips = first_editor.strips if hasattr(first_editor, "strips") else first_editor.sequences
    first_movie = next(strip for strip in first_shot_strips if strip.type == "MOVIE")
    assert first_movie.filepath.endswith("movie-second.mp4")
    assert first_movie.frame_offset_start == 1 and first_movie.frame_offset_end == 1
    second_editor = review_shots[1].scene.sequence_editor
    second_shot_strips = second_editor.strips if hasattr(second_editor, "strips") else second_editor.sequences
    assert next(strip for strip in second_shot_strips if strip.type == "MOVIE").filepath.endswith("result_00.mp4")
    assert review_shots[0].frame_final_end > review_shots[1].frame_start
    transitions = [strip for strip in review_strips if strip.type == "WIPE"]
    assert len(transitions) == 1 and transitions[0].frame_final_duration == 2
    assert transitions[0].direction == "IN" and abs(transitions[0].angle - 0.4) < 1e-5
    assert abs(transitions[0].blur_width - 0.15) < 1e-5 and transitions[0].transition_type == "IRIS"
    first_sound = next(strip for strip in first_shot_strips if strip.type == "SOUND")
    second_sound = next(strip for strip in second_shot_strips if strip.type == "SOUND")
    assert first_sound.frame_offset_start == 1 and first_sound.frame_offset_end == 1
    assert first_sound.mute and second_sound.mute
    master_sounds = [strip for strip in review_strips if strip.type == "SOUND"]
    assert len(master_sounds) == 2
    assert review_scene.animation_data and any(
        "volume" in curve.data_path for curve in review_scene.animation_data.action.fcurves)
    assert first_shot_strips and review_shots[1].scene.animation_data.action
    assert any("volume" in curve.data_path for curve in review_shots[1].scene.animation_data.action.fcurves)
    print("PASS editable shot scenes, recipe trims, synced audio fades and configured wipe")
    old_audio_codec = review_scene.render.ffmpeg.audio_codec
    films_before_export = set(Path(prefs.output_dir).glob("muapi_film_*.mp4"))
    assert bpy.ops.muapi.export_film() == {"FINISHED"}
    assert review_scene.render.ffmpeg.audio_codec == old_audio_codec
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        exported_film = next(iter(set(Path(prefs.output_dir).glob("muapi_film_*.mp4")) - films_before_export))
        probe = subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=codec_type",
                                "-of", "csv=p=0", str(exported_film)], **flags)
        assert "audio" in probe.stdout.decode("utf-8").splitlines(), "Shot-scene film export lost its source audio"
    bpy.context.window.scene = scene
    print("PASS JSON recipe order, separate review scene and MP4 export")
    blockout_path = folder / "blockout.json"
    blockout_path.write_text(json.dumps({"title": "Room Blockout", "objects": [
        {"name": "Floor", "type": "box", "location": [0, 0, -0.1], "size": [8, 8, 0.2]},
        {"name": "Table", "type": "box", "location": [0, 0, 1], "size": [2, 1, 0.2]},
        {"name": "Lamp", "type": "sphere", "location": [0, 0, 2], "size": [0.3, 0.3, 0.3]}]}), encoding="utf-8")
    assert bpy.ops.muapi.build_blockout(recipe_file=str(blockout_path)) == {"FINISHED"}
    blockout = bpy.data.collections.get("Room Blockout")
    assert blockout and len(blockout.objects) == 3
    assert bpy.ops.muapi.build_blockout(recipe_file=str(blockout_path), replace_existing=True) == {"FINISHED"}
    blockout = bpy.data.collections.get("Room Blockout")
    assert blockout and len(blockout.objects) == 3
    print("PASS JSON blockout builds and replaces editable geometry")
    audio = generate("AUDIO", "studio-audio", {"audio": {"url": service.url + "/sound.wav"}})
    assert bpy.ops.muapi.import_media(job_id=audio["job_id"], frame=45) == {"FINISHED"}
    assert any(s.type == "SOUND" and s.frame_start == 45 for s in strips)
    utility = generate("UTILITY", "studio-background", {"output": {"outputs": [service.url + "/first.png"]}})
    assert utility["kind"] == "image"
    assert bpy.ops.muapi.use_as_input(job_id=images["job_id"], file_index=0, lane="UTILITY") == {"FINISHED"}
    reused = ui.state_for(scene, "UTILITY").fields.get("image_url")
    assert reused and reused.image_a and Path(reused.image_a.filepath).is_file()
    assert scene.muapi_library.page == "CREATE" and scene.muapi_props.active_tab == "UTILITY"
    print("PASS video/audio generation, local video upload, captured timeline placement and utilities")

    # Local previews must also work when network access is disabled.
    bpy.context.preferences.system.use_online_access = False
    for record in (images, video, audio):
        assert bpy.ops.muapi.media_preview(job_id=record["job_id"]) == {"FINISHED"}
        flush()
        filename = next(iter(record["downloaded_files"].values()))
        assert filename in owner.studio.icons, owner.studio.preview_errors
        # Headless bpy does not allocate UI icon IDs. Verify the decoded pixels.
        preview_path = Path(filename) if record["kind"] == "image" else Path(filename).with_name(Path(filename).stem + "_preview.png")
        decoded = bpy.data.images.load(str(preview_path), check_existing=False)
        assert decoded.size[0] > 0 and decoded.size[1] > 0
        assert len(decoded.pixels) > 0
        bpy.data.images.remove(decoded)
    bpy.context.preferences.system.use_online_access = True
    print("PASS real image thumbnails, video-frame previews and audio waveforms offline")

    service.history_pages = [
        {"items": [{"request_id": "cloud-existing", "model": "studio-image", "category": "Text to Image", "status": "completed", "created_at": "2026-12-23T00:00:00+00:00"}], "next_cursor": "2026-12-23T00:00:00+00:00"},
        {"items": [{"request_id": "cloud-existing", "model": "studio-image", "category": "Text to Image", "status": "completed"},
                   {"request_id": "cloud-second", "model": "studio-video", "category": "Text to Video", "status": "processing"}], "next_cursor": None}]
    assert bpy.ops.muapi.history() == {"FINISHED"}
    flush()
    assert len(owner.studio.history) == 1
    assert bpy.ops.muapi.history(more=True) == {"FINISHED"}
    flush()
    assert len(owner.studio.history) == 2
    assert any("cursor=" in path and "%2B" in path for path in service.gets)
    service.result_response = {"outputs": [service.url + "/first.png", service.url + "/second.png"]}
    paid_requests = len(service.posts)
    assert bpy.ops.muapi.recover_history(request_id="cloud-existing") == {"FINISHED"}
    wait_for(lambda: not owner.engine.running)
    owner._poll()
    recovered = next(r for r in owner.engine.records.values() if r["request_id"] == "cloud-existing")
    assert recovered["status"] == "complete" and not recovered["auto_import"]
    assert len(recovered["downloaded_files"]) == 2
    assert recovered["application"] == "pending"
    assert len(service.posts) == paid_requests
    assert bpy.ops.muapi.import_media(job_id=recovered["job_id"], file_index=1) == {"FINISHED"}
    original_key = prefs.api_key
    prefs.api_key = "different-history-account"
    owner.studio.sync()
    assert not owner.studio.history and not owner.studio.icons
    try:
        owner.studio.recover("cloud-existing")
        raise AssertionError("Cross-account history recovery was allowed")
    except ValueError:
        pass
    prefs.api_key = original_key
    owner.studio.sync()
    print("PASS paginated cloud history, existing-request recovery, explicit import and account isolation")
    scene.muapi_props.active_tab = "MODEL_3D"
    service.result_response = None
