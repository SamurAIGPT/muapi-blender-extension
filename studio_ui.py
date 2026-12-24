"""MuAPI Studio library, native media application and cloud request recovery."""
from pathlib import Path
import importlib.util
import json
import threading
from concurrent.futures import Future
from urllib.parse import quote
import uuid

import bpy
import bpy.utils.previews

from .core.media import file_kind, kind_from_category, make_preview, result_files
from .core.runtime import scope_for


class MUAPI_WorkflowParameter(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty()
    title: bpy.props.StringProperty()
    kind: bpy.props.StringProperty()
    schema_json: bpy.props.StringProperty()
    choices_json: bpy.props.StringProperty()
    choice_index: bpy.props.IntProperty(min=0, max=1000)
    required: bpy.props.BoolProperty()
    enabled: bpy.props.BoolProperty(name="Include")
    text: bpy.props.StringProperty()
    integer: bpy.props.IntProperty()
    number: bpy.props.FloatProperty(precision=6)
    boolean: bpy.props.BoolProperty()


class MUAPI_WorkflowStep(bpy.types.PropertyGroup):
    step_id: bpy.props.StringProperty(name="Step ID")
    lane: bpy.props.EnumProperty(items=[(key, key, "MuAPI workflow lane") for key in
        ("MODEL_3D", "IMAGE", "VIDEO", "AUDIO", "UTILITY")], default="MODEL_3D")
    model: bpy.props.StringProperty(name="Model")
    schema_loaded_model: bpy.props.StringProperty()
    parameters: bpy.props.CollectionProperty(type=MUAPI_WorkflowParameter)


class MUAPI_LibraryState(bpy.types.PropertyGroup):
    page: bpy.props.EnumProperty(items=[("CREATE", "Create", ""), ("LIBRARY", "Library", "")], default="CREATE")
    source: bpy.props.EnumProperty(items=[("LOCAL", "Saved Results", ""), ("CLOUD", "MuAPI History", "")], default="LOCAL")
    search: bpy.props.StringProperty(name="Search")
    folder_filter: bpy.props.StringProperty(name="Folder")
    tag_filter: bpy.props.StringProperty(name="Tag")
    reuse_lane: bpy.props.EnumProperty(name="Send result to", items=[
        ("IMAGE", "Image", ""), ("VIDEO", "Video", ""), ("AUDIO", "Audio", ""),
        ("UTILITY", "Utility", ""), ("MODEL_3D", "3D", "")], default="IMAGE")
    film_recipe: bpy.props.StringProperty(name="Film Recipe JSON", subtype="FILE_PATH")
    film_review_scene: bpy.props.BoolProperty(name="Create Review Scene", default=False)
    film_shot_scenes: bpy.props.BoolProperty(name="Create Editable Shot Scenes", default=False)
    workflow_name: bpy.props.StringProperty(name="Recipe Name", default="MuAPI Workflow")
    workflow_budget: bpy.props.FloatProperty(name="USD Ceiling", default=1.0, min=0.0001, precision=4)
    workflow_file: bpy.props.StringProperty(name="Workflow JSON", subtype="FILE_PATH")
    workflow_steps: bpy.props.CollectionProperty(type=MUAPI_WorkflowStep)
    workflow_active_step: bpy.props.IntProperty(default=0)


def _workflow_model(manager, name):
    cached = manager.catalog.data.get("details", {}).get(name)
    return cached or next((model for model in manager.catalog.data.get("models", []) if model.get("name") == name), None)


def _populate_workflow_parameters(step, model):
    from .core.catalog import fields_for
    step.parameters.clear()
    for descriptor in fields_for(model):
        parameter = step.parameters.add()
        schema = descriptor["schema"]
        parameter.name = descriptor["name"]
        parameter.title = descriptor["title"]
        parameter.kind = descriptor["kind"]
        parameter.schema_json = json.dumps(schema)
        parameter.required = descriptor["required"]
        parameter.enabled = parameter.required or "default" in schema
        if "enum" in schema:
            values = schema["enum"]
            parameter.choices_json = json.dumps(values)
            default = schema.get("default", values[0])
            parameter.choice_index = values.index(default) if default in values else 0
        elif parameter.kind == "integer":
            parameter.integer = int(schema.get("default", schema.get("minimum", schema.get("minValue", 0))))
        elif parameter.kind == "number":
            parameter.number = float(schema.get("default", schema.get("minimum", schema.get("minValue", 0))))
        elif parameter.kind == "boolean":
            parameter.boolean = bool(schema.get("default", False))
        elif parameter.kind in {"array", "images", "files"}:
            parameter.text = json.dumps(schema.get("default", []))
        else:
            parameter.text = str(schema.get("default", ""))
    step.schema_loaded_model = model["name"]


def _workflow_step_payload(step):
    payload = {}
    for parameter in step.parameters:
        if not parameter.required and not parameter.enabled:
            continue
        if parameter.choices_json:
            choices = json.loads(parameter.choices_json)
            index = parameter.choice_index
            if not 0 <= index < len(choices):
                raise ValueError(f"Select a valid choice for {parameter.title}")
            value = choices[index]
        elif parameter.kind == "integer":
            value = parameter.integer
        elif parameter.kind == "number":
            value = parameter.number
        elif parameter.kind == "boolean":
            value = parameter.boolean
        elif parameter.kind in {"array", "images", "files"}:
            try:
                value = json.loads(parameter.text or "[]")
            except json.JSONDecodeError as error:
                raise ValueError(f"{parameter.title} needs valid JSON: {error.msg}") from None
        else:
            value = parameter.text
            if isinstance(value, str) and value.lstrip().startswith("{"):
                try:
                    reference = json.loads(value)
                except json.JSONDecodeError:
                    reference = None
                if isinstance(reference, dict) and "from_step" in reference:
                    value = reference
        payload[parameter.name] = value
    return payload


def _replace_recipe_references(value):
    if isinstance(value, list):
        return [_replace_recipe_references(item) for item in value]
    if isinstance(value, dict):
        if "from_step" in value:
            return "muapi-recipe-output-reference"
        return {key: _replace_recipe_references(item) for key, item in value.items()}
    return value


def workflow_recipe_from_state(state, manager):
    from .core.catalog import validate_payload
    from .core.recipes import validate_recipe
    steps = []
    for step in state.workflow_steps:
        model = _workflow_model(manager, step.model)
        if not model:
            raise ValueError(f"Step {step.step_id} model is not available in the cached MuAPI catalog")
        if step.schema_loaded_model != step.model:
            raise ValueError(f"Load the schema for step {step.step_id} after changing its model")
        payload = _workflow_step_payload(step)
        validate_payload(model, _replace_recipe_references(payload))
        steps.append({"id": step.step_id, "model": step.model, "parameters": payload})
    return validate_recipe({"version": 1, "name": state.workflow_name,
                            "max_cost_usd": state.workflow_budget, "steps": steps})
    blockout_recipe: bpy.props.StringProperty(name="Blockout JSON", subtype="FILE_PATH")
    blockout_rebuild: bpy.props.BoolProperty(name="Replace Existing Blockout", default=False)


class StudioController:
    def __init__(self, manager):
        self.manager = manager
        self.scope = ""
        self.history = []
        self.cursor = None
        self.busy = False
        self.message = ""
        self.preview_errors = {}
        self.preview_pending = set()
        self.icons = bpy.utils.previews.new()

    def invalidate(self):
        self.busy = False
        self.preview_pending.clear()

    def sync(self):
        self.manager.catalog.sync()
        if self.scope != self.manager.catalog.scope:
            self.scope = self.manager.catalog.scope
            self.history.clear()
            self.cursor = None
            self.message = ""
            self.invalidate()
            self.icons.clear()
            self.preview_errors.clear()
        if not bpy.app.online_access and self.busy:
            self.busy = False
            self.message = "Enable Online Access to refresh cloud history"

    def close(self):
        bpy.utils.previews.remove(self.icons)

    def refresh_history(self, more=False):
        self.sync()
        if self.busy:
            raise ValueError("A history request is already running")
        if more and not self.cursor:
            raise ValueError("No more history pages")
        client = self.manager.connection()
        route = "history?limit=30" + ("&cursor=" + quote(self.cursor, safe="") if more else "")
        self.busy = True
        self.message = "Loading MuAPI history..."
        def deliver(response):
            self.busy = False
            if not isinstance(response, dict) or not isinstance(response.get("items"), list):
                raise ValueError("MuAPI returned an invalid history response")
            rows = {str(row["request_id"]): row for row in (self.history if more else [])}
            for row in response["items"]:
                if isinstance(row, dict) and row.get("request_id"):
                    rows[str(row["request_id"])] = row
            self.history = list(rows.values())
            self.cursor = response.get("next_cursor")
            self.message = f"Loaded {len(self.history)} cloud requests"
        def fail(error):
            self.busy = False
            self.message = "History unavailable: " + error
        try:
            self.manager.catalog.launch(lambda check: client.request(route), deliver, fail)
        except Exception:
            self.busy = False
            raise

    def recover(self, request_id):
        from .preferences import get_output_dir
        self.sync()
        item = next((r for r in self.history if str(r["request_id"]) == request_id), None)
        if not item:
            raise ValueError("Refresh history under the original account first")
        kind = kind_from_category(item.get("category"))
        if not kind:
            files = result_files(item.get("output"), "media")
            kind = file_kind(files[0][1]) if files else ""
        record = self.manager.engine.recover(item, self.manager.connection(), get_output_dir(), kind)
        self.message = "Recovering existing request. Results will appear under Saved Results."
        return record

    def preview(self, job_id, index):
        path = saved_file(job_id, index)
        key = str(path)
        if key in self.preview_pending or key in self.icons:
            return
        try:
            executable = bpy.context.preferences.addons[__package__].preferences.ffmpeg_path
        except (KeyError, AttributeError):
            executable = ""
        executable = bpy.path.abspath(executable) if executable else ""
        output = path.parent / (path.stem + "_preview.png")
        self.preview_pending.add(key)
        self.preview_errors.pop(key, None)
        signature = (path.stat().st_size, path.stat().st_mtime_ns)
        def deliver(filename):
            self.preview_pending.discard(key)
            if (path.stat().st_size, path.stat().st_mtime_ns) != signature:
                raise ValueError("File changed; request the preview again")
            self.icons.load(key, filename, "IMAGE", force_reload=True)
        def fail(error):
            self.preview_pending.discard(key)
            self.preview_errors[key] = error
        try:
            self.manager.catalog.launch(lambda check: make_preview(path, output, executable), deliver, fail, network=False)
        except Exception:
            self.preview_pending.discard(key)
            raise


def manager():
    from .job_queue import JobManager
    return JobManager.get()


def saved_file(job_id, index):
    owner = manager()
    owner.studio.sync()
    record = owner.engine.records.get(job_id)
    if not record or record["scope"] != owner.studio.scope:
        raise ValueError("Select the original MuAPI connection to use this saved result")
    files = list(record["downloaded_files"].values())
    if not 0 <= index < len(files) or not Path(files[index]).is_file():
        raise ValueError("Saved file is missing; retry the download")
    return Path(files[index])


class MUAPI_OT_History(bpy.types.Operator):
    bl_idname = "muapi.history"
    bl_label = "Refresh History"
    more: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        try:
            manager().studio.refresh_history(self.more)
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class MUAPI_OT_RecoverHistory(bpy.types.Operator):
    bl_idname = "muapi.recover_history"
    bl_label = "Download / Recover"
    request_id: bpy.props.StringProperty()

    def execute(self, context):
        try:
            manager().studio.recover(self.request_id)
            context.scene.muapi_library.source = "LOCAL"
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class MUAPI_OT_MediaPreview(bpy.types.Operator):
    bl_idname = "muapi.media_preview"
    bl_label = "Preview"
    job_id: bpy.props.StringProperty()
    file_index: bpy.props.IntProperty(min=0)

    def invoke(self, context, event):
        try:
            key = str(saved_file(self.job_id, self.file_index))
            if key in manager().studio.icons:
                return context.window_manager.invoke_props_dialog(self, width=420)
        except ValueError:
            pass
        return self.execute(context)

    def draw(self, context):
        try:
            key = str(saved_file(self.job_id, self.file_index))
            self.layout.template_icon(icon_value=manager().studio.icons[key].icon_id, scale=16)
        except (KeyError, ValueError):
            self.layout.label(text="Preview is unavailable")

    def execute(self, context):
        try:
            manager().studio.preview(self.job_id, self.file_index)
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class MUAPI_OT_OpenMedia(bpy.types.Operator):
    bl_idname = "muapi.open_media"
    bl_label = "Open / Play"
    bl_description = "Open this saved file in the system's associated application"
    job_id: bpy.props.StringProperty()
    file_index: bpy.props.IntProperty(min=0)

    def execute(self, context):
        try:
            path = saved_file(self.job_id, self.file_index)
            return bpy.ops.wm.path_open(filepath=str(path))
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}


class MUAPI_OT_UseAsInput(bpy.types.Operator):
    """Place a saved result into a compatible loaded catalog input."""
    bl_idname = "muapi.use_as_input"
    bl_label = "Use Saved Result as Input"
    job_id: bpy.props.StringProperty()
    file_index: bpy.props.IntProperty(min=0)
    lane: bpy.props.EnumProperty(items=[("IMAGE", "Image", ""), ("VIDEO", "Video", ""),
                                        ("AUDIO", "Audio", ""), ("UTILITY", "Utility", ""),
                                        ("MODEL_3D", "3D", "")])

    def execute(self, context):
        from .catalog_ui import state_for
        try:
            path = saved_file(self.job_id, self.file_index)
            kind = file_kind(path)
            state = state_for(context.scene, self.lane)
            if state.loaded_model != state.model_id or state.schema_scope != manager().catalog.scope:
                raise ValueError("Load a model for the target lane and account first")
            candidates = []
            for field in state.fields:
                schema = __import__("json").loads(field.schema_json)
                if kind == "image" and field.kind in {"image", "images"}:
                    candidates.append((field, "image"))
                elif kind == "video" and field.kind == "file" and (field.name == "video_url" or schema.get("field") == "video"):
                    candidates.append((field, "file"))
                elif kind == "audio" and field.kind == "file" and (field.name == "audio_url" or schema.get("field") == "audio"):
                    candidates.append((field, "file"))
                elif kind == "model_3d" and field.kind == "file" and field.name == "mesh_url":
                    candidates.append((field, "file"))
            if not candidates:
                raise ValueError("The loaded model has no compatible input for this saved result")
            field, target = candidates[0]
            if target == "image":
                field.image_a = bpy.data.images.load(str(path), check_existing=True)
            else:
                field.filepath = str(path)
                field.text = ""
            context.scene.muapi_props.active_tab = self.lane
            context.scene.muapi_library.page = "CREATE"
            self.report({"INFO"}, f"Loaded {path.name} into {field.title}")
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class MUAPI_OT_OrganizeJob(bpy.types.Operator):
    """Persist a local folder and comma-separated tags on a saved job."""
    bl_idname = "muapi.organize_job"
    bl_label = "Organize Saved Result"
    job_id: bpy.props.StringProperty()
    folder: bpy.props.StringProperty(name="Folder", default="Unsorted")
    tags: bpy.props.StringProperty(name="Tags", description="Comma-separated tags")

    def invoke(self, context, event):
        record = manager().engine.records.get(self.job_id)
        if not record or record.get("scope") != manager().studio.scope:
            self.report({"ERROR"}, "Saved result is unavailable for this account")
            return {"CANCELLED"}
        self.folder = record.get("folder", "Unsorted")
        self.tags = ", ".join(record.get("tags", []))
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        self.layout.prop(self, "folder")
        self.layout.prop(self, "tags")

    def execute(self, context):
        owner = manager()
        record = owner.engine.records.get(self.job_id)
        if not record or record.get("scope") != owner.studio.scope:
            self.report({"ERROR"}, "Saved result is unavailable for this account")
            return {"CANCELLED"}
        folder = self.folder.strip().strip("/\\") or "Unsorted"
        if any(part in {".", ".."} for part in folder.replace("\\", "/").split("/")):
            self.report({"ERROR"}, "Folder names cannot contain . or .. path segments")
            return {"CANCELLED"}
        tags = list(dict.fromkeys(tag.strip()[:64] for tag in self.tags.split(",") if tag.strip()))[:30]
        owner.engine.update(record, folder=folder[:160], tags=tags)
        return {"FINISHED"}


class MUAPI_OT_AssembleFilm(bpy.types.Operator):
    """Place completed local video results in creation order on the VSE timeline."""
    bl_idname = "muapi.assemble_film"
    bl_label = "Assemble Videos in Folder"
    bl_options = {"REGISTER", "UNDO"}
    folder: bpy.props.StringProperty(default="")
    recipe_file: bpy.props.StringProperty(subtype="FILE_PATH")
    create_review_scene: bpy.props.BoolProperty(default=False)
    create_shot_scenes: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        owner = manager()
        owner.studio.sync()
        review_title = "MuAPI Film Review"
        if self.recipe_file:
            try:
                import json
                from .core.film import resolve_recipe
                recipe = json.loads(Path(bpy.path.abspath(self.recipe_file)).read_text(encoding="utf-8"))
                review_title, videos = resolve_recipe(recipe, owner.engine.records, owner.studio.scope)
                videos = [(index, shot["path"], shot["trim_start"], shot["trim_end"], shot["transition_in"])
                          for index, shot in enumerate(videos)]
            except Exception as error:
                self.report({"ERROR"}, f"Invalid film recipe: {error}")
                return {"CANCELLED"}
        else:
            videos = []
            for record in owner.engine.records.values():
                if (record.get("scope") != owner.studio.scope or record.get("status") != "complete"
                        or record.get("kind") != "video" or self.folder and record.get("folder", "Unsorted") != self.folder):
                    continue
                for filename in record.get("downloaded_files", {}).values():
                    if file_kind(filename) == "video" and Path(filename).is_file():
                        videos.append((record.get("created", 0), filename, 0, 0, None))
            videos.sort(key=lambda item: (item[0], item[1]))
        if not videos:
            self.report({"ERROR"}, "No completed video results match this folder")
            return {"CANCELLED"}
        source_scene = context.scene
        scene = source_scene
        if self.recipe_file and (self.create_review_scene or self.create_shot_scenes):
            scene = bpy.data.scenes.new(review_title[:63])
            for name in ("resolution_x", "resolution_y", "resolution_percentage", "fps", "fps_base", "engine"):
                try:
                    setattr(scene.render, name, getattr(source_scene.render, name))
                except (AttributeError, TypeError):
                    pass
            scene.frame_start = source_scene.frame_start
            scene.frame_end = source_scene.frame_end
            scene.frame_current = source_scene.frame_current
            if context.window:
                context.window.scene = scene
        from .importers import (_vse_editable_strips, _fit_movie_strip_to_target,
                                _schedule_fit_retry, _refresh_vse_for_scene)
        editor = scene.sequence_editor_create()
        strips = _vse_editable_strips(editor)
        used = {strip.channel for strip in strips}
        created = []
        created_scenes = []
        frame = scene.frame_current
        previous_movie = None
        previous_sound = None
        previous_transition_frames = 0
        def free_channel():
            for channel in range(1, 128):
                if channel not in used:
                    used.add(channel)
                    return channel
            raise ValueError("No free Video Sequencer channel")
        try:
            for number, (_, filename, trim_start, trim_end, transition) in enumerate(videos, 1):
                name = f"MuAPI Film Shot {number:02d}"
                transition_frames = transition["frames"] if transition else 0
                outgoing_transition = (videos[number][4]["frames"]
                                       if number < len(videos) and videos[number][4] else 0)
                if transition_frames and previous_movie is None:
                    raise ValueError("A transition needs a preceding video shot")
                shot_start = frame - transition_frames
                shot_scene = None
                if self.create_shot_scenes:
                    shot_scene = bpy.data.scenes.new(f"{review_title[:40]} · Shot {number:02d}")
                    created_scenes.append(shot_scene)
                    for attr in ("resolution_x", "resolution_y", "resolution_percentage", "fps", "fps_base", "engine"):
                        try:
                            setattr(shot_scene.render, attr, getattr(source_scene.render, attr))
                        except (AttributeError, TypeError):
                            pass
                    shot_scene.frame_start = 1
                    shot_scene.frame_end = source_scene.frame_end
                    shot_scene.render.use_sequencer = True
                    child_editor = shot_scene.sequence_editor_create()
                    child_strips = _vse_editable_strips(child_editor)
                    source_movie = child_strips.new_movie(name=name + " Source", filepath=filename,
                                                          channel=1, frame_start=1)
                    source_movie.frame_offset_start = trim_start
                    source_movie.frame_offset_end = trim_end
                    if source_movie.frame_final_duration <= transition_frames + outgoing_transition:
                        raise ValueError(f"Shot {number} is too short for its trims and transitions")
                    source_sound = None
                    try:
                        source_sound = child_strips.new_sound(name=name + " Audio", filepath=filename,
                                                              channel=2, frame_start=1)
                        source_sound.frame_offset_start = trim_start
                        source_sound.frame_offset_end = trim_end
                        # Scene strips do not reliably expose nested sequencer
                        # audio to the master mix. Keep the per-shot source
                        # available in its scene and mix its active counterpart
                        # directly in the master review timeline.
                        source_sound.mute = True
                        if source_sound.frame_duration <= 1:
                            child_strips.remove(source_sound)
                            source_sound = None
                        elif source_sound.frame_final_end != source_movie.frame_final_end:
                            source_sound.frame_final_end = source_movie.frame_final_end
                    except RuntimeError:
                        source_sound = None
                    shot_scene.frame_end = source_movie.frame_final_end - 1
                    shot_scene.frame_set(1)
                    if source_sound:
                        if transition_frames:
                            source_sound.volume = 0.0
                            source_sound.keyframe_insert(data_path="volume", frame=1)
                            source_sound.volume = 1.0
                            source_sound.keyframe_insert(data_path="volume", frame=1 + transition_frames)
                        if outgoing_transition:
                            source_sound.volume = 1.0
                            source_sound.keyframe_insert(data_path="volume",
                                frame=shot_scene.frame_end - outgoing_transition)
                            source_sound.volume = 0.0
                            source_sound.keyframe_insert(data_path="volume", frame=shot_scene.frame_end)
                    movie = strips.new_scene(name=name, scene=shot_scene,
                                             channel=free_channel(), frame_start=shot_start)
                    movie.scene_input = "SEQUENCER"
                else:
                    movie = strips.new_movie(name=name, filepath=filename,
                                             channel=free_channel(), frame_start=shot_start)
                created.append(movie)
                if not shot_scene:
                    movie.frame_offset_start = trim_start
                    movie.frame_offset_end = trim_end
                if movie.frame_final_duration <= transition_frames:
                    raise ValueError(f"Shot {number} is too short for its trims and incoming transition")
                if transition_frames and previous_movie.frame_final_duration <= transition_frames + previous_transition_frames:
                    raise ValueError(f"Shot {number - 1} is too short for its incoming and outgoing transitions")
                if not shot_scene and not _fit_movie_strip_to_target(scene, movie, None, None):
                    _schedule_fit_retry(scene, movie, None, None)
                sound = None
                try:
                    sound = strips.new_sound(name=name + " audio", filepath=filename,
                                             channel=free_channel(), frame_start=shot_start)
                    created.append(sound)
                    sound.frame_offset_start = trim_start
                    sound.frame_offset_end = trim_end
                    if sound.frame_duration <= 1:
                        strips.remove(sound)
                        created.remove(sound)
                        sound = None
                    elif sound.frame_final_end != movie.frame_final_end:
                        sound.frame_final_end = movie.frame_final_end
                except RuntimeError:
                    sound = None
                if transition_frames:
                    effect = strips.new_effect(name=f"MuAPI {transition['type']} {number - 1:02d}-{number:02d}",
                        type=transition["type"], channel=free_channel(),
                        frame_start=shot_start, frame_end=frame,
                        seq1=previous_movie, seq2=movie)
                    created.append(effect)
                    if transition["type"] == "WIPE":
                        effect.direction = transition["direction"]
                        effect.angle = transition["angle"]
                        effect.blur_width = transition["blur_width"]
                        effect.transition_type = transition["transition_type"]
                    if sound is not None and previous_sound is not None:
                        previous_sound.volume = 1.0
                        previous_sound.keyframe_insert(data_path="volume", frame=shot_start)
                        previous_sound.volume = 0.0
                        previous_sound.keyframe_insert(data_path="volume", frame=frame - 1)
                        sound.volume = 0.0
                        sound.keyframe_insert(data_path="volume", frame=shot_start)
                        sound.volume = 1.0
                        sound.keyframe_insert(data_path="volume", frame=frame - 1)
                previous_movie, previous_sound = movie, sound
                previous_transition_frames = transition_frames
                frame = movie.frame_final_end
            scene.frame_end = max(scene.frame_end, frame - 1)
            scene.render.use_sequencer = True
            _refresh_vse_for_scene(scene)
        except Exception as error:
            for strip in created:
                try:
                    strips.remove(strip)
                except (ReferenceError, RuntimeError):
                    pass
            if scene != source_scene:
                if context.window:
                    context.window.scene = source_scene
                bpy.data.scenes.remove(scene)
            for shot_scene in created_scenes:
                try:
                    bpy.data.scenes.remove(shot_scene)
                except (ReferenceError, RuntimeError):
                    pass
            self.report({"ERROR"}, f"Could not assemble film timeline: {error}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Assembled {len(videos)} video shot(s) starting at frame {scene.frame_current}")
        return {"FINISHED"}


class MUAPI_OT_ExportFilm(bpy.types.Operator):
    """Render the current VSE timeline range as an MP4 file."""
    bl_idname = "muapi.export_film"
    bl_label = "Export Film to MP4"
    bl_options = {"REGISTER"}

    def execute(self, context):
        from datetime import datetime
        from .preferences import get_output_dir
        scene, render = context.scene, context.scene.render
        if not scene.sequence_editor:
            self.report({"ERROR"}, "Assemble video shots in the VSE first")
            return {"CANCELLED"}
        from .importers import _vse_editable_strips
        strips = _vse_editable_strips(scene.sequence_editor)
        if not strips:
            self.report({"ERROR"}, "The Video Sequencer has no strips to export")
            return {"CANCELLED"}
        old = (render.filepath, render.image_settings.file_format, render.ffmpeg.format,
               render.ffmpeg.codec, render.ffmpeg.audio_codec, render.use_sequencer, scene.frame_start, scene.frame_end,
               scene.frame_current)
        start = min(strip.frame_final_start for strip in strips)
        end = max(strip.frame_final_end for strip in strips) - 1
        output_dir = Path(get_output_dir())
        output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        output = output_dir / f"muapi_film_{stamp}.mp4"
        try:
            render.filepath = str(output.with_suffix(""))
            render.image_settings.file_format = "FFMPEG"
            render.ffmpeg.format = "MPEG4"
            render.ffmpeg.codec = "H264"
            render.ffmpeg.audio_codec = "AAC"
            render.use_sequencer = True
            scene.frame_start, scene.frame_end = start, end
            result = bpy.ops.render.render(animation=True, scene=scene.name)
            if not output.is_file():
                output = next((path for path in output_dir.glob(f"muapi_film_{stamp}*")
                               if path.is_file() and path.suffix.lower() in {".mp4", ".m4v", ".mov"}), output)
            if "FINISHED" not in result or not output.is_file() or output.stat().st_size == 0:
                raise RuntimeError("Blender did not create the MP4 export")
        except Exception as error:
            output.unlink(missing_ok=True)
            self.report({"ERROR"}, f"Film export failed: {error}")
            return {"CANCELLED"}
        finally:
            (render.filepath, render.image_settings.file_format, render.ffmpeg.format,
             render.ffmpeg.codec, render.ffmpeg.audio_codec, render.use_sequencer,
             scene.frame_start, scene.frame_end, old_frame) = old
            scene.frame_set(old_frame)
        self.report({"INFO"}, f"Exported film to {output}")
        return {"FINISHED"}


class MUAPI_OT_BuildBlockout(bpy.types.Operator):
    """Build an editable collection of primitive geometry from a JSON layout."""
    bl_idname = "muapi.build_blockout"
    bl_label = "Build Blockout from JSON"
    bl_options = {"REGISTER", "UNDO"}
    recipe_file: bpy.props.StringProperty(subtype="FILE_PATH")
    replace_existing: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        import json
        import math
        from .core.blockout import validate_blockout
        try:
            source = Path(bpy.path.abspath(self.recipe_file))
            recipe = validate_blockout(json.loads(source.read_text(encoding="utf-8")))
        except Exception as error:
            self.report({"ERROR"}, f"Invalid blockout recipe: {error}")
            return {"CANCELLED"}
        scene = context.scene
        base_name = recipe["title"][:63]
        previous = bpy.data.collections.get(base_name)
        if previous and not self.replace_existing:
            base_name = base_name + " " + uuid.uuid4().hex[:6]
            previous = None
        collection = bpy.data.collections.new(base_name + " (building)")
        scene.collection.children.link(collection)
        created = []
        adders = {"box": (bpy.ops.mesh.primitive_cube_add, {"size": 1}),
                  "sphere": (bpy.ops.mesh.primitive_uv_sphere_add, {"radius": 0.5, "segments": 16, "ring_count": 8}),
                  "cylinder": (bpy.ops.mesh.primitive_cylinder_add, {"vertices": 16, "radius": 0.5, "depth": 1}),
                  "cone": (bpy.ops.mesh.primitive_cone_add, {"vertices": 16, "radius1": 0.5, "radius2": 0, "depth": 1}),
                  "plane": (bpy.ops.mesh.primitive_plane_add, {"size": 1})}
        try:
            for spec in recipe["objects"]:
                operator, options = adders[spec["type"]]
                result = operator(location=spec["location"], **options)
                if "FINISHED" not in result:
                    raise RuntimeError(f"Blender could not create {spec['name']}")
                obj = context.object
                created.append(obj)
                obj.name = spec["name"]
                obj.dimensions = [spec["size"][0], spec["size"][1], 0] if spec["type"] == "plane" else spec["size"]
                obj.rotation_euler = [math.radians(value) for value in spec["rotation"]]
                context.view_layer.update()
                for linked_collection in list(obj.users_collection):
                    linked_collection.objects.unlink(obj)
                collection.objects.link(obj)
                material = bpy.data.materials.new(spec["name"] + " Blockout Material")
                material.diffuse_color = spec["color"]
                material.use_nodes = True
                shader = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
                shader.inputs["Base Color"].default_value = spec["color"]
                obj.data.materials.append(material)
            if previous:
                old_objects = list(previous.objects)
                bpy.data.collections.remove(previous, do_unlink=True)
                for obj in old_objects:
                    if obj.name in bpy.data.objects and not obj.users_collection:
                        bpy.data.objects.remove(obj, do_unlink=True)
            collection.name = recipe["title"]
        except Exception as error:
            for obj in created:
                if obj.name in bpy.data.objects:
                    bpy.data.objects.remove(obj, do_unlink=True)
            if collection.name in bpy.data.collections:
                bpy.data.collections.remove(collection, do_unlink=True)
            self.report({"ERROR"}, f"Could not build blockout: {error}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Built {len(created)} editable blockout object(s) in {collection.name}")
        return {"FINISHED"}


class MUAPI_OT_ImportMedia(bpy.types.Operator):
    bl_idname = "muapi.import_media"
    bl_label = "Import Media"
    bl_options = {"REGISTER", "UNDO"}
    job_id: bpy.props.StringProperty()
    file_index: bpy.props.IntProperty(min=0)
    destination: bpy.props.EnumProperty(items=[("EDITOR", "Load Image", ""), ("MATERIAL", "Apply to Selected Object", ""),
        ("CAMERA", "Camera Background", ""), ("PLANE", "Camera-facing Image Plane", ""),
        ("WORLD", "World Environment (Equirectangular)", ""), ("VSE", "Add to Timeline", "")])
    frame: bpy.props.IntProperty(name="Start Frame", default=1)
    duration: bpy.props.IntProperty(name="Image Duration", default=72, min=1)

    def invoke(self, context, event):
        self.frame = context.scene.frame_current
        return self.execute(context)

    def execute(self, context):
        owner = manager()
        try:
            path = saved_file(self.job_id, self.file_index)
            kind = file_kind(path)
            if kind not in {"image", "video", "audio"}:
                raise ValueError("Use the 3D import action for models")
            record = owner.engine.records[self.job_id]
            key = list(record["downloaded_files"])[self.file_index]
            applications = record.get("applications", {})
            if applications.get(key) == "applying":
                raise ValueError("Previous import was interrupted; inspect the scene before importing manually")
            obj = context.active_object
            if kind == "image" and self.destination == "MATERIAL" and (not obj or not hasattr(obj.data, "materials")):
                raise ValueError("Select an object that supports materials")
            camera = context.scene.camera
            if kind == "image" and self.destination in {"CAMERA", "PLANE"} and not camera:
                raise ValueError("Set an active camera before applying this image")
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        scene = context.scene
        previous_data = obj.data if obj and self.destination == "MATERIAL" else None
        before = {name: set(getattr(bpy.data, name)) for name in ("images", "materials", "meshes", "curves")}
        created_plane = None
        camera_slot = None
        previous_world = scene.world
        camera_backgrounds_before = set(scene.camera.data.background_images) if scene.camera else set()
        from .importers import (_vse_editable_strips, _fit_movie_strip_to_target,
                                _schedule_fit_retry, _refresh_vse_for_scene)
        had_editor = scene.sequence_editor is not None
        existing_strips = set(_vse_editable_strips(scene.sequence_editor)) if had_editor else set()
        editors = [(area.spaces.active, area.spaces.active.image) for window in context.window_manager.windows
                   for area in window.screen.areas if area.type == "IMAGE_EDITOR"]
        try:
            owner.engine.update(record, applications={**applications, key: "applying"})
            if kind == "image" and self.destination != "VSE":
                image = bpy.data.images.load(str(path), check_existing=True)
                if image not in before["images"]:
                    image.name = "MuAPI " + path.stem
                if self.destination == "MATERIAL":
                    obj.data = obj.data.copy()
                    material = bpy.data.materials.new("MuAPI " + path.stem)
                    material.use_nodes = True
                    tree = material.node_tree
                    texture = tree.nodes.new("ShaderNodeTexImage")
                    texture.image = image
                    shader = next(node for node in tree.nodes if node.type == "BSDF_PRINCIPLED")
                    tree.links.new(texture.outputs["Color"], shader.inputs["Base Color"])
                    tree.links.new(texture.outputs["Alpha"], shader.inputs["Alpha"])
                    if obj.data.materials:
                        obj.data.materials[obj.active_material_index] = material
                    else:
                        obj.data.materials.append(material)
                elif self.destination == "CAMERA":
                    camera_slot = scene.camera.data.background_images.new()
                    camera_slot.image = image
                    scene.camera.data.show_background_images = True
                elif self.destination == "PLANE":
                    from mathutils import Matrix
                    width, height = max(1, image.size[0]), max(1, image.size[1])
                    aspect = width / height
                    plane_width, plane_height = (aspect, 1.0) if aspect >= 1 else (1.0, 1.0 / aspect)
                    mesh = bpy.data.meshes.new("MuAPI Image Plane")
                    mesh.from_pydata([(-plane_width / 2, -plane_height / 2, 0),
                                      (plane_width / 2, -plane_height / 2, 0),
                                      (plane_width / 2, plane_height / 2, 0),
                                      (-plane_width / 2, plane_height / 2, 0)], [], [(0, 1, 2, 3)])
                    created_plane = bpy.data.objects.new("MuAPI " + path.stem, mesh)
                    scene.collection.objects.link(created_plane)
                    created_plane.matrix_world = scene.camera.matrix_world @ Matrix.Translation((0, 0, -2.0))
                    material = bpy.data.materials.new("MuAPI " + path.stem)
                    material.use_nodes = True
                    texture = material.node_tree.nodes.new("ShaderNodeTexImage")
                    texture.image = image
                    shader = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
                    material.node_tree.links.new(texture.outputs["Color"], shader.inputs["Base Color"])
                    material.node_tree.links.new(texture.outputs["Alpha"], shader.inputs["Alpha"])
                    created_plane.data.materials.append(material)
                elif self.destination == "WORLD":
                    world = bpy.data.worlds.new("MuAPI Environment " + path.stem)
                    scene.world = world
                    world.use_nodes = True
                    nodes = world.node_tree.nodes
                    background = next((node for node in nodes if node.type == "BACKGROUND"), None)
                    output = next((node for node in nodes if node.type == "OUTPUT_WORLD"), None)
                    if background is None:
                        background = nodes.new("ShaderNodeBackground")
                    if output is None:
                        output = nodes.new("ShaderNodeOutputWorld")
                    environment = nodes.new("ShaderNodeTexEnvironment")
                    environment.image = image
                    world.node_tree.links.new(environment.outputs["Color"], background.inputs["Color"])
                    world.node_tree.links.new(background.outputs["Background"], output.inputs["Surface"])
                else:
                    for space, _ in editors:
                        space.image = image
            else:
                editor = scene.sequence_editor_create()
                strips = _vse_editable_strips(editor)
                used = {strip.channel for strip in strips}
                def channel():
                    for value in range(1, 128):
                        if value not in used:
                            used.add(value)
                            return value
                    raise ValueError("No free timeline channel")
                options = dict(name="MuAPI " + path.stem, filepath=str(path), channel=channel(), frame_start=self.frame)
                if kind == "image":
                    strip = strips.new_image(**options)
                    strip.frame_final_duration = self.duration
                elif kind == "audio":
                    strips.new_sound(**options)
                else:
                    strip = strips.new_movie(**options)
                    if not _fit_movie_strip_to_target(scene, strip, None, None):
                        _schedule_fit_retry(scene, strip, None, None)
                    try:
                        sound = strips.new_sound(name=options["name"] + " audio", filepath=str(path), channel=channel(), frame_start=self.frame)
                        if sound.frame_duration <= 1:
                            strips.remove(sound)
                        elif sound.frame_final_end != strip.frame_final_end:
                            sound.frame_final_end = strip.frame_final_end
                    except RuntimeError:
                        pass  # Silent movies are valid.
                    if scene.render.use_sequencer:
                        scene.render.use_sequencer = False
                    _refresh_vse_for_scene(scene)
            owner.engine.update(record, applications={**applications, key: "applied"}, application="applied", error=None)
        except Exception as error:
            if previous_data is not None:
                obj.data = previous_data
            if created_plane:
                bpy.data.objects.remove(created_plane, do_unlink=True)
            scene.world = previous_world
            if scene.camera:
                for slot in set(scene.camera.data.background_images) - camera_backgrounds_before:
                    scene.camera.data.background_images.remove(slot)
            if scene.sequence_editor:
                strips = _vse_editable_strips(scene.sequence_editor)
                for strip in set(strips) - existing_strips:
                    strips.remove(strip)
                if not had_editor:
                    scene.sequence_editor_clear()
            for space, image in editors:
                space.image = image
            for name, old in before.items():
                blocks = getattr(bpy.data, name)
                for block in set(blocks) - old:
                    blocks.remove(block, do_unlink=True)
            owner.engine.update(record, applications={**applications, key: "pending"}, error=f"Media import failed: {error}")
            self.report({"ERROR"}, f"Media import failed: {error}")
            return {"CANCELLED"}
        return {"FINISHED"}


def draw_library(layout, context):
    owner = manager()
    studio = owner.studio
    state = context.scene.muapi_library
    layout.prop(state, "source", expand=True)
    layout.prop(state, "search", text="", icon="VIEWZOOM")
    layout.prop(state, "blockout_recipe")
    layout.prop(state, "blockout_rebuild")
    build = layout.operator("muapi.build_blockout", icon="MESH_CUBE")
    build.recipe_file = bpy.path.abspath(state.blockout_recipe) if state.blockout_recipe else ""
    build.replace_existing = state.blockout_rebuild
    search = state.search.lower()
    if state.source == "CLOUD":
        row = layout.row()
        row.enabled = not studio.busy
        row.operator("muapi.history")
        if studio.cursor:
            row.operator("muapi.history", text="Load More").more = True
        if studio.message:
            layout.label(text=studio.message)
        for item in studio.history:
            if search and search not in (str(item.get("model", "")) + str(item["request_id"])).lower():
                continue
            box = layout.box()
            box.label(text=str(item.get("model") or item["request_id"]))
            box.label(text=f"{item.get('status', 'unknown')} | {item.get('created_at', '')}")
            if str(item.get("status", "")).lower() not in {"failed", "cancelled"}:
                box.operator("muapi.recover_history").request_id = str(item["request_id"])
        return
    records = sorted(owner.engine.records.values(), key=lambda r: r["created"], reverse=True)
    layout.prop(state, "reuse_lane")
    layout.prop(state, "film_recipe")
    layout.prop(state, "film_review_scene")
    layout.prop(state, "film_shot_scenes")
    filters = layout.row(align=True)
    filters.prop(state, "folder_filter", text="Folder")
    filters.prop(state, "tag_filter", text="Tag")
    row = layout.row(align=True)
    assemble = row.operator("muapi.assemble_film", text="Assemble Folder Videos", icon="SEQUENCE")
    assemble.folder = state.folder_filter
    assemble.recipe_file = bpy.path.abspath(state.film_recipe) if state.film_recipe else ""
    assemble.create_review_scene = state.film_review_scene
    assemble.create_shot_scenes = state.film_shot_scenes
    row.operator("muapi.export_film", icon="RENDER_ANIMATION")
    for record in records:
        tags = record.get("tags", [])
        if (record["scope"] != studio.scope or search and search not in record["label"].lower()
                or state.folder_filter and state.folder_filter.casefold() not in record.get("folder", "Unsorted").casefold()
                or state.tag_filter and not any(state.tag_filter.casefold() in tag.casefold() for tag in tags)):
            continue
        box = layout.box()
        box.label(text=record["label"] + " | " + record["status"])
        box.label(text=f"{record.get('folder', 'Unsorted')} | {', '.join(tags) if tags else 'No tags'}")
        box.operator("muapi.organize_job", text="Organize", icon="FILE_FOLDER").job_id = record["job_id"]
        if record.get("error"):
            box.label(text=record["error"], icon="ERROR")
        if record["job_id"] not in owner.engine.running:
            box.operator("muapi.resume_job", text="Recover / Retry Download").job_id = record["job_id"]
        for index, filename in enumerate(record["downloaded_files"].values()):
            filebox = box.box()
            filebox.label(text=Path(filename).name)
            kind = file_kind(filename)
            if filename in studio.icons:
                filebox.template_icon(icon_value=studio.icons[filename].icon_id, scale=6)
            elif filename in studio.preview_pending:
                filebox.label(text="Preparing preview...")
            if filename in studio.preview_errors:
                filebox.label(text=studio.preview_errors[filename])
            row = filebox.row(align=True)
            row.operator_context = "INVOKE_DEFAULT"
            if kind != "model_3d":
                action = row.operator("muapi.media_preview", text="Waveform (30s)" if kind == "audio" else "Preview")
                action.job_id, action.file_index = record["job_id"], index
                reuse = row.operator("muapi.use_as_input", text="Use in " + state.reuse_lane.replace("MODEL_3D", "3D").title(), icon="DECORATE_LINKED")
                reuse.job_id, reuse.file_index, reuse.lane = record["job_id"], index, state.reuse_lane
                action = row.operator("muapi.open_media")
                action.job_id, action.file_index = record["job_id"], index
                action = row.operator("muapi.import_media", text="Load Image" if kind == "image" else "Add to Timeline")
                action.job_id, action.file_index = record["job_id"], index
                if kind == "image":
                    row = filebox.row(align=True)
                    row.operator_context = "INVOKE_DEFAULT"
                    for destination, label in (("MATERIAL", "Apply to Selected"), ("CAMERA", "Set Camera Background"),
                                               ("PLANE", "Create Image Plane"), ("WORLD", "Apply as World Environment"),
                                               ("VSE", "Add to Timeline")):
                        action = row.operator("muapi.import_media", text=label)
                        action.job_id, action.file_index, action.destination = record["job_id"], index, destination
            else:
                action = row.operator("muapi.import_job")
                action.job_id, action.file_index = record["job_id"], index
                reuse = row.operator("muapi.use_as_input", text="Use in 3D", icon="DECORATE_LINKED")
                reuse.job_id, reuse.file_index, reuse.lane = record["job_id"], index, "MODEL_3D"


class MUAPI_OT_Studio(bpy.types.Operator):
    bl_idname = "muapi.studio"
    bl_label = "MuAPI Studio"

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=800)

    def execute(self, context):
        return {"FINISHED"}

    def draw(self, context):
        state = context.scene.muapi_library
        self.layout.prop(state, "page", expand=True)
        draw_workflow_runner(self.layout)
        if state.page == "LIBRARY":
            draw_library(self.layout, context)
        else:
            self.layout.prop(context.scene.muapi_props, "active_tab", expand=True)
            from .catalog_ui import draw_catalog
            draw_catalog(self.layout, context)


class MUAPI_OT_RunWorkflowRecipe(bpy.types.Operator):
    bl_idname = "muapi.run_workflow_recipe"
    bl_label = "Run Workflow Recipe"
    bl_description = "Estimate and run a sequential JSON workflow through MuAPI"

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.json", options={"HIDDEN"})
    max_cost: bpy.props.FloatProperty(name="Quote Ceiling (USD)", min=0, precision=4)
    approved: bpy.props.BoolProperty(name="Approve each stage up to the quote ceiling", default=False)
    confirm_dialog: bpy.props.BoolProperty(default=False, options={"HIDDEN"})
    recipe_name: bpy.props.StringProperty(default="", options={"HIDDEN"})
    recipe_steps: bpy.props.IntProperty(default=0, options={"HIDDEN"})
    recipe_budget: bpy.props.FloatProperty(default=0, options={"HIDDEN"})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def draw(self, context):
        self.layout.label(text=self.recipe_name, icon="PLAY")
        self.layout.label(text=f"{self.recipe_steps} generation step(s), recipe ceiling ${self.recipe_budget:.4f} USD")
        self.layout.prop(self, "max_cost")
        self.layout.prop(self, "approved")
        self.layout.label(text="MuAPI's final charge can differ from estimates.", icon="INFO")

    def execute(self, context):
        try:
            from .core.recipes import validate_recipe
            path = Path(bpy.path.abspath(self.filepath)).expanduser().resolve()
            recipe = validate_recipe(json.loads(path.read_text(encoding="utf-8")))
            if not self.confirm_dialog:
                self.confirm_dialog = True
                self.filepath = str(path)
                self.recipe_name = recipe["name"]
                self.recipe_steps = len(recipe["steps"])
                self.recipe_budget = recipe["max_cost_usd"]
                self.max_cost = recipe["max_cost_usd"]
                return context.window_manager.invoke_props_dialog(self, width=480)
            if not self.approved:
                raise ValueError("Check the approval box to run this recipe")
            if self.max_cost <= 0:
                raise ValueError("Set a positive quote ceiling")
            from .job_queue import JobManager
            from .preferences import get_output_dir
            manager = JobManager.get()
            if manager.workflow_future:
                raise ValueError("A workflow recipe is already running")
            client = manager.connection()
            output_dir = get_output_dir()
            addon = importlib.import_module(__package__)
            max_cost = float(self.max_cost)
            script_path = Path(__file__).resolve().parent / "scripts" / "muapi_command.py"
            spec = importlib.util.spec_from_file_location("muapi_command_workflow", script_path)
            command = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(command)
            future = Future()
            manager.workflow_future = future
            manager.workflow_result = None
            manager.workflow_status = "Starting workflow recipe"

            def progress(message):
                manager.workflow_status = message

            def worker():
                try:
                    value = command.execute_recipe(addon, manager, path, max_cost,
                                                   900, client=client, output_dir=output_dir,
                                                   progress=progress)
                    future.set_result(value)
                except Exception as error:
                    future.set_exception(error)

            threading.Thread(target=worker, name="muapi-workflow-recipe", daemon=True).start()
            self.report({"INFO"}, "Workflow recipe started. Follow its progress in Studio.")
            return {"FINISHED"}
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}


class MUAPI_OT_AddWorkflowStep(bpy.types.Operator):
    bl_idname = "muapi.add_workflow_step"
    bl_label = "Add Current Catalog Model"
    bl_description = "Add the model and parameters currently loaded in Studio Catalog"

    def execute(self, context):
        from .catalog_ui import state_for
        from .job_queue import JobManager
        manager = JobManager.get()
        lane = context.scene.muapi_props.active_tab
        form = state_for(context.scene, lane)
        model = _workflow_model(manager, form.loaded_model)
        if form.loaded_model and form.schema_json:
            try:
                model = json.loads(form.schema_json)
            except json.JSONDecodeError:
                pass
        if not model or form.schema_scope != manager.catalog.scope:
            self.report({"ERROR"}, "Load a model from the current catalog first")
            return {"CANCELLED"}
        state = context.scene.muapi_library
        if len(state.workflow_steps) >= 20:
            self.report({"ERROR"}, "Workflow recipes support at most 20 steps")
            return {"CANCELLED"}
        step = state.workflow_steps.add()
        used = {state.workflow_steps[index].step_id for index in range(len(state.workflow_steps) - 1)}
        number = 1
        while f"step{number}" in used:
            number += 1
        step.step_id = f"step{number}"
        step.lane = lane
        step.model = model["name"]
        _populate_workflow_parameters(step, model)
        state.workflow_active_step = len(state.workflow_steps) - 1
        self.report({"INFO"}, f"Added {model['name']} as {step.step_id}")
        return {"FINISHED"}


class MUAPI_OT_LoadWorkflowStepSchema(bpy.types.Operator):
    bl_idname = "muapi.load_workflow_step_schema"
    bl_label = "Load Model Schema"
    index: bpy.props.IntProperty(min=0)

    def execute(self, context):
        from .job_queue import JobManager
        state = context.scene.muapi_library
        if self.index >= len(state.workflow_steps):
            return {"CANCELLED"}
        step = state.workflow_steps[self.index]
        model = _workflow_model(JobManager.get(), step.model)
        if not model:
            self.report({"ERROR"}, "Refresh the catalog and choose an available model")
            return {"CANCELLED"}
        try:
            _populate_workflow_parameters(step, model)
        except Exception as error:
            self.report({"ERROR"}, f"Could not load model parameters: {error}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Loaded {len(step.parameters)} schema parameter(s) for {step.model}")
        return {"FINISHED"}


class MUAPI_OT_SelectWorkflowStep(bpy.types.Operator):
    bl_idname = "muapi.select_workflow_step"
    bl_label = "Edit Workflow Step"
    index: bpy.props.IntProperty(min=0)

    def execute(self, context):
        context.scene.muapi_library.workflow_active_step = self.index
        return {"FINISHED"}


class MUAPI_OT_MoveWorkflowStep(bpy.types.Operator):
    bl_idname = "muapi.move_workflow_step"
    bl_label = "Move Workflow Step"
    index: bpy.props.IntProperty(min=0)
    direction: bpy.props.IntProperty(default=1, min=-1, max=1)

    def execute(self, context):
        state = context.scene.muapi_library
        target = self.index + self.direction
        if not 0 <= self.index < len(state.workflow_steps) or not 0 <= target < len(state.workflow_steps):
            return {"CANCELLED"}
        state.workflow_steps.move(self.index, target)
        state.workflow_active_step = target
        return {"FINISHED"}


class MUAPI_OT_RemoveWorkflowStep(bpy.types.Operator):
    bl_idname = "muapi.remove_workflow_step"
    bl_label = "Remove Workflow Step"
    index: bpy.props.IntProperty(min=0)

    def execute(self, context):
        state = context.scene.muapi_library
        if not 0 <= self.index < len(state.workflow_steps):
            return {"CANCELLED"}
        state.workflow_steps.remove(self.index)
        state.workflow_active_step = min(state.workflow_active_step, max(0, len(state.workflow_steps) - 1))
        return {"FINISHED"}


class MUAPI_OT_SaveWorkflowRecipe(bpy.types.Operator):
    bl_idname = "muapi.save_workflow_recipe"
    bl_label = "Save Workflow Recipe"
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.json", options={"HIDDEN"})

    def invoke(self, context, event):
        state = context.scene.muapi_library
        if state.workflow_file:
            self.filepath = bpy.path.abspath(state.workflow_file)
        else:
            self.filepath = bpy.path.abspath(f"//{state.workflow_name.strip() or 'muapi-workflow'}.json")
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        from .job_queue import JobManager
        try:
            recipe = workflow_recipe_from_state(context.scene.muapi_library, JobManager.get())
            destination = Path(bpy.path.abspath(self.filepath)).expanduser().resolve()
            if destination.suffix.lower() != ".json":
                destination = destination.with_suffix(".json")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(json.dumps(recipe, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except Exception as error:
            self.report({"ERROR"}, f"Could not save workflow recipe: {error}")
            return {"CANCELLED"}
        context.scene.muapi_library.workflow_file = str(destination)
        self.report({"INFO"}, f"Saved {len(recipe['steps'])}-step workflow to {destination.name}")
        return {"FINISHED"}


def draw_workflow_runner(layout):
    from .job_queue import JobManager
    from .catalog_ui import state_for
    manager = JobManager._instance
    state = bpy.context.scene.muapi_library
    box = layout.box()
    box.label(text="JSON Workflow Editor", icon="NODETREE")
    box.prop(state, "workflow_name")
    box.prop(state, "workflow_budget")
    row = box.row(align=True)
    row.operator("muapi.add_workflow_step", text="Add Current Catalog Model", icon="ADD")
    row.operator("muapi.save_workflow_recipe", text="Save Recipe", icon="FILE_TICK")
    box.prop(state, "workflow_file")
    if not state.workflow_steps:
        box.label(text="Load a model in Catalog, then add it as the first step.", icon="INFO")
    for index, step in enumerate(state.workflow_steps):
        row = box.row(align=True)
        select = row.operator("muapi.select_workflow_step", text=f"{step.step_id}: {step.model or 'Choose model'}",
                              icon="CHECKMARK" if index == state.workflow_active_step else "DOT")
        select.index = index
        up = row.operator("muapi.move_workflow_step", text="", icon="TRIA_UP")
        up.index, up.direction = index, -1
        down = row.operator("muapi.move_workflow_step", text="", icon="TRIA_DOWN")
        down.index, down.direction = index, 1
        remove = row.operator("muapi.remove_workflow_step", text="", icon="X")
        remove.index = index
    if state.workflow_steps and 0 <= state.workflow_active_step < len(state.workflow_steps):
        step = state.workflow_steps[state.workflow_active_step]
        step_box = box.box()
        step_box.prop(step, "step_id")
        step_box.prop(step, "lane", expand=True)
        catalog_state = state_for(bpy.context.scene, step.lane)
        step_box.prop_search(step, "model", catalog_state, "models", text="Model")
        if step.schema_loaded_model != step.model:
            load = step_box.operator("muapi.load_workflow_step_schema", text="Load Selected Model Schema", icon="FILE_REFRESH")
            load.index = state.workflow_active_step
        for parameter in step.parameters:
            row = step_box.row(align=True)
            if not parameter.required:
                row.prop(parameter, "enabled", text="")
            row = step_box.row()
            row.enabled = parameter.required or parameter.enabled
            if parameter.choices_json:
                choices = json.loads(parameter.choices_json)
                row.prop(parameter, "choice_index", text=parameter.title)
                row.label(text=str(choices[parameter.choice_index]) if 0 <= parameter.choice_index < len(choices) else "Invalid choice")
            elif parameter.kind == "integer":
                row.prop(parameter, "integer", text=parameter.title)
            elif parameter.kind == "number":
                row.prop(parameter, "number", text=parameter.title)
            elif parameter.kind == "boolean":
                row.prop(parameter, "boolean", text=parameter.title)
            else:
                label = parameter.title
                if parameter.kind in {"array", "images", "files"}:
                    label += " (JSON)"
                elif parameter.kind in {"file", "image", "string"}:
                    label += " (value or output reference JSON)"
                row.prop(parameter, "text", text=label)
        step_box.label(text='Use {"from_step":"step1","file_key":"outputs.0"} for an earlier file output.', icon="INFO")
    row = box.row(align=True)
    row.enabled = bool(state.workflow_file and Path(bpy.path.abspath(state.workflow_file)).is_file())
    row.operator_context = "EXEC_DEFAULT"
    run = row.operator("muapi.run_workflow_recipe", text="Estimate & Run Saved Recipe", icon="PLAY")
    run.filepath = bpy.path.abspath(state.workflow_file) if state.workflow_file else ""
    choose = box.operator("muapi.run_workflow_recipe", text="Choose & Run JSON", icon="FILEBROWSER")
    choose.filepath = ""
    if manager and manager.workflow_status:
        box.label(text=manager.workflow_status)
    if manager and manager.workflow_result:
        box.label(text="Estimated total: $" + str(manager.workflow_result["estimated_total_usd"]) + " USD")
        for step in manager.workflow_result["steps"]:
            box.label(text=f"{step['id']}: {len(step['files'])} downloaded file(s)", icon="CHECKMARK")


class MUAPI_PT_Library(bpy.types.Panel):
    bl_label = "MuAPI Library"
    bl_idname = "MUAPI_PT_Library"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MuAPI"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        draw_library(self.layout, context)


class MUAPI_PT_VSELibrary(MUAPI_PT_Library):
    bl_idname = "MUAPI_PT_VSELibrary"
    bl_space_type = "SEQUENCE_EDITOR"


CLASSES = (MUAPI_WorkflowParameter, MUAPI_WorkflowStep, MUAPI_LibraryState,
           MUAPI_OT_History, MUAPI_OT_RecoverHistory, MUAPI_OT_MediaPreview,
           MUAPI_OT_OpenMedia, MUAPI_OT_UseAsInput, MUAPI_OT_OrganizeJob, MUAPI_OT_AssembleFilm,
           MUAPI_OT_ExportFilm, MUAPI_OT_BuildBlockout, MUAPI_OT_ImportMedia, MUAPI_OT_RunWorkflowRecipe, MUAPI_OT_Studio,
           MUAPI_OT_AddWorkflowStep, MUAPI_OT_LoadWorkflowStepSchema, MUAPI_OT_SelectWorkflowStep,
           MUAPI_OT_MoveWorkflowStep, MUAPI_OT_RemoveWorkflowStep, MUAPI_OT_SaveWorkflowRecipe,
           MUAPI_PT_Library, MUAPI_PT_VSELibrary)
