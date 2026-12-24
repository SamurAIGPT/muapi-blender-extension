"""Native catalog forms and main-thread delivery of asynchronous API metadata."""
import json
import threading
import time
import uuid
from pathlib import Path
import hashlib
import shutil
import tempfile
from urllib.parse import quote

import bpy

from .core.catalog import (CatalogCache, fields_for, filter_models, fingerprint,
                           money, prepare_estimate, validate_payload)
from .core.runtime import ApiError, scope_for
from .core.media import LANE_GROUPS, model_lane

STATE_NAMES = {"MODEL_3D": "muapi_catalog", "IMAGE": "muapi_catalog_image",
               "VIDEO": "muapi_catalog_video", "AUDIO": "muapi_catalog_audio", "UTILITY": "muapi_catalog_utility"}


def state_for(scene, lane=None):
    return getattr(scene, STATE_NAMES[lane or scene.muapi_props.active_tab])


def quote_key(scene):
    return (scene.as_pointer(), scene.muapi_props.active_tab)


class MUAPI_CatalogModel(bpy.types.PropertyGroup):
    label: bpy.props.StringProperty()
    category: bpy.props.StringProperty()


class MUAPI_CatalogChoice(bpy.types.PropertyGroup):
    value_json: bpy.props.StringProperty()


class MUAPI_CatalogField(bpy.types.PropertyGroup):
    title: bpy.props.StringProperty()
    kind: bpy.props.StringProperty()
    schema_json: bpy.props.StringProperty()
    required: bpy.props.BoolProperty()
    enabled: bpy.props.BoolProperty(name="Include")
    choices_json: bpy.props.StringProperty()
    options: bpy.props.CollectionProperty(type=MUAPI_CatalogChoice)
    choice: bpy.props.StringProperty()
    text: bpy.props.StringProperty()
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    integer: bpy.props.IntProperty()
    number: bpy.props.FloatProperty(precision=6)
    boolean: bpy.props.BoolProperty()
    image_a: bpy.props.PointerProperty(type=bpy.types.Image)
    image_b: bpy.props.PointerProperty(type=bpy.types.Image)
    image_c: bpy.props.PointerProperty(type=bpy.types.Image)
    image_d: bpy.props.PointerProperty(type=bpy.types.Image)


class MUAPI_CatalogState(bpy.types.PropertyGroup):
    source: bpy.props.EnumProperty(name="Models", items=[("CATALOG", "MuAPI Catalog", "Models and parameters from your MuAPI server"),
        ("PRESETS", "Existing Presets", "Use the original eight 3D workflows")], default="CATALOG")
    models: bpy.props.CollectionProperty(type=MUAPI_CatalogModel)
    model_id: bpy.props.StringProperty(name="Model")
    fields: bpy.props.CollectionProperty(type=MUAPI_CatalogField)
    schema_json: bpy.props.StringProperty()
    schema_scope: bpy.props.StringProperty()
    loaded_model: bpy.props.StringProperty()
    revision: bpy.props.IntProperty()
    quote_text: bpy.props.StringProperty(options={"SKIP_SAVE"})
    message: bpy.props.StringProperty(options={"SKIP_SAVE"})


class MUAPI_CameraWaypoint(bpy.types.PropertyGroup):
    frame: bpy.props.IntProperty(name="Frame Offset", min=0, max=1199)
    location: bpy.props.FloatVectorProperty(name="Camera", size=3, subtype="TRANSLATION")
    target: bpy.props.FloatVectorProperty(name="Target", size=3, subtype="TRANSLATION")
    interpolation: bpy.props.EnumProperty(items=[("BEZIER", "Bezier", "Smooth camera movement"),
        ("LINEAR", "Linear", "Constant speed between points"), ("CONSTANT", "Constant", "Hold until the next point")], default="BEZIER")


class MUAPI_CameraPathState(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Path Name", default="Camera Path")
    frames: bpy.props.IntProperty(name="Duration (frames)", default=48, min=2, max=1200)
    waypoints: bpy.props.CollectionProperty(type=MUAPI_CameraWaypoint)
    active_index: bpy.props.IntProperty(default=0)


class MUAPI_OT_AddCameraWaypoint(bpy.types.Operator):
    bl_idname = "muapi.add_camera_waypoint"
    bl_label = "Add Current Camera Waypoint"
    bl_description = "Record the active camera and its view target at the current frame"

    def execute(self, context):
        from mathutils import Vector
        scene = context.scene
        state = scene.muapi_camera_path
        camera = scene.camera
        if not camera:
            self.report({"ERROR"}, "Set an active camera before recording a waypoint")
            return {"CANCELLED"}
        offset = scene.frame_current - scene.frame_start
        if offset < 0 or offset >= state.frames:
            self.report({"ERROR"}, "Current frame is outside the camera path duration")
            return {"CANCELLED"}
        target_object = context.active_object
        if target_object and target_object is not camera:
            bounds = [target_object.matrix_world @ Vector(point) for point in target_object.bound_box]
            target = sum(bounds, Vector()) / len(bounds)
        else:
            target = camera.matrix_world.translation + camera.matrix_world.to_quaternion() @ Vector((0, 0, -10))
        point = next((item for item in state.waypoints if item.frame == offset), None)
        if point is None:
            point = state.waypoints.add()
        point.frame = offset
        point.location = camera.matrix_world.translation
        point.target = target
        ordered = sorted((item.frame, item.location[:], item.target[:], item.interpolation) for item in state.waypoints)
        state.waypoints.clear()
        for frame, location, target, interpolation in ordered:
            item = state.waypoints.add()
            item.frame, item.location, item.target, item.interpolation = frame, location, target, interpolation
        state.active_index = next((index for index, item in enumerate(state.waypoints) if item.frame == offset), 0)
        self.report({"INFO"}, f"Recorded camera waypoint at path frame {offset}")
        return {"FINISHED"}


class MUAPI_OT_RemoveCameraWaypoint(bpy.types.Operator):
    bl_idname = "muapi.remove_camera_waypoint"
    bl_label = "Remove Camera Waypoint"

    def execute(self, context):
        state = context.scene.muapi_camera_path
        if not state.waypoints:
            return {"CANCELLED"}
        state.waypoints.remove(min(state.active_index, len(state.waypoints) - 1))
        state.active_index = min(state.active_index, max(0, len(state.waypoints) - 1))
        return {"FINISHED"}


class MUAPI_OT_ExportCameraWaypoints(bpy.types.Operator):
    bl_idname = "muapi.export_camera_waypoints"
    bl_label = "Export Camera Path JSON"
    bl_options = {"REGISTER"}
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.json", options={"HIDDEN"})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        import json
        from .core.camera_path import validate_camera_path
        state = context.scene.muapi_camera_path
        recipe = {"version": 1, "name": state.name, "frames": state.frames, "keyframes": [
            {"frame": item.frame, "location": list(item.location), "target": list(item.target),
             "interpolation": item.interpolation} for item in state.waypoints]}
        try:
            recipe = validate_camera_path(recipe)
            destination = Path(bpy.path.abspath(self.filepath)).expanduser().resolve()
            if destination.suffix.lower() != ".json":
                destination = destination.with_suffix(".json")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(json.dumps({"version": 1, "name": state.name, "frames": state.frames,
                "keyframes": recipe["keyframes"]}, indent=2) + "\n", encoding="utf-8")
        except Exception as error:
            self.report({"ERROR"}, f"Could not export camera path: {error}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Exported {len(state.waypoints)} camera waypoints to {destination.name}")
        return {"FINISHED"}


def fill_form(scene, model, scope, cached=False, lane=None):
    descriptors = fields_for(model)
    state = state_for(scene, lane)
    state.fields.clear()
    for descriptor in descriptors:
        field = state.fields.add()
        prop = descriptor["schema"]
        field.name = descriptor["name"]
        field.title = descriptor["title"]
        field.kind = descriptor["kind"]
        field.schema_json = json.dumps(prop)
        field.required = descriptor["required"]
        field.enabled = field.required or "default" in prop
        default = prop.get("default")
        if "enum" in prop:
            field.choices_json = json.dumps(prop["enum"])
            values = prop["enum"]
            for value in values:
                option = field.options.add()
                option.name = str(value) if value != "" else "(Default)"
                option.value_json = json.dumps(value)
            if not values:
                raise ValueError(f"No choices available for {field.title}")
            field.choice = field.options[values.index(default) if default in values else 0].name
        elif field.kind == "integer":
            field.integer = int(default if default is not None else prop.get("minimum", prop.get("minValue", 0)))
        elif field.kind == "number":
            field.number = float(default if default is not None else prop.get("minimum", prop.get("minValue", 0)))
        elif field.kind == "boolean":
            field.boolean = bool(default)
        elif field.kind in {"array", "images", "files"}:
            field.text = json.dumps(default or [])
        else:
            field.text = str(default) if default is not None else ""
    state.schema_json = json.dumps(model)
    state.schema_scope = scope
    state.loaded_model = model["name"]
    state.revision += 1
    state.quote_text = ""
    state.message = "Cached parameters loaded" if cached else "Parameters loaded from MuAPI"


def snapshot(scene):
    """Copy Blender images on the main thread; return payload and content identity."""
    from .controllers.operators import save_blender_image_to_temp
    state = state_for(scene)
    payload, identity, temporary = {}, {}, []
    try:
        for field in state.fields:
            if not field.required and not field.enabled:
                continue
            if field.choices_json:
                option = field.options.get(field.choice)
                if option is None:
                    raise ValueError(f"Select a valid choice for {field.title}")
                value = json.loads(option.value_json)
            elif field.kind in {"image", "images"}:
                images = [getattr(field, "image_" + suffix) for suffix in ("a" if field.kind == "image" else "abcd")]
                paths, identities = [], []
                for image in images:
                    if image is None:
                        continue
                    path = save_blender_image_to_temp(image)
                    if not path:
                        raise ValueError(f"Could not prepare {field.title}")
                    temporary.append(path)
                    paths.append(path)
                    identities.append(hashlib.sha256(Path(path).read_bytes()).hexdigest())
                if paths:
                    value = paths[0] if field.kind == "image" else paths
                    identity[field.name] = identities
                else:
                    value = field.text.strip() if field.kind == "image" else json.loads(field.text or "[]")
                    urls = [value] if field.kind == "image" else value
                    if not isinstance(urls, list) or any(not isinstance(url, str) or not url.startswith(("https://", "http://")) for url in urls):
                        raise ValueError(f"Select Blender images or enter HTTP URLs for {field.title}")
            elif field.kind in {"file", "files"}:
                sources = [field.filepath or field.text.strip()] if field.kind == "file" else json.loads(field.text or "[]")
                paths, identities = [], []
                for source in sources:
                    if source.startswith(("https://", "http://")):
                        paths.append(source)
                        identities.append(source)
                        continue
                    original = Path(bpy.path.abspath(source)).expanduser()
                    if not source or not original.is_file():
                        raise ValueError(f"Choose an existing file or HTTP URL for {field.title}")
                    with tempfile.NamedTemporaryFile(prefix="muapi_input_", suffix=original.suffix, delete=False) as stream:
                        path = stream.name
                    temporary.append(path)
                    shutil.copyfile(original, path)
                    digest = hashlib.sha256()
                    with open(path, "rb") as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            digest.update(chunk)
                    paths.append(path)
                    identities.append(digest.hexdigest())
                value = paths[0] if field.kind == "file" else paths
                identity[field.name] = identities
            elif field.kind == "integer":
                value = field.integer
            elif field.kind == "number":
                value = field.number
            elif field.kind == "boolean":
                value = field.boolean
            elif field.kind == "array":
                value = json.loads(field.text)
            else:
                value = field.text
            payload[field.name] = value
            if field.name not in identity:
                identity[field.name] = value
        model = json.loads(state.schema_json)
        validate_payload(model, payload)
        return payload, fingerprint({"model": model, "values": identity}), temporary
    except Exception:
        cleanup(temporary)
        raise


def cleanup(paths):
    for path in paths:
        Path(path).unlink(missing_ok=True)


def form_key(scene, lane=None):
    """Compare forms without RNA update callbacks or mutation during drawing."""
    state = state_for(scene, lane)
    values = []
    for field in state.fields:
        values.append([field.name, field.enabled, field.choice, field.text, field.filepath,
                       field.integer, field.number, field.boolean,
                       *[getattr(field, "image_" + suffix).as_pointer()
                         if getattr(field, "image_" + suffix) else 0 for suffix in "abcd"]])
    return fingerprint([state.model_id, state.source, state.revision, state.schema_json, values])


class CatalogController:
    def __init__(self, manager, directory):
        self.manager = manager
        self.cache = CatalogCache(directory)
        self.scope = ""
        self.data = {"models": [], "details": {}}
        self.tasks = []
        self.quotes = {}
        self.balance = None
        self.balance_error = ""
        self.epoch = 0
        self.closed = False

    def invalidate(self):
        self.epoch += 1
        self.quotes.clear()
        for task in self.tasks:
            task[1].set()
        for scene in getattr(bpy.data, "scenes", ()):
            for lane in STATE_NAMES:
                state_for(scene, lane).quote_text = ""

    def close(self):
        self.closed = True
        self.invalidate()

    def sync(self):
        from .preferences import get_api_key, get_api_scope_identity, get_server_url
        selected = scope_for(get_server_url(), get_api_key() or "", get_api_scope_identity())
        if selected != self.scope:
            self.invalidate()
            self.scope = selected
            self.balance = None
            self.balance_error = ""
            self.data = self.cache.load(selected)
            self.publish_models()

    def publish_models(self):
        for scene in getattr(bpy.data, "scenes", ()):
            for lane in STATE_NAMES:
                state = state_for(scene, lane)
                models = [m for m in self.data["models"] if model_lane(m) == lane]
                if [item.name for item in state.models] == [m["name"] for m in models]:
                    continue
                state.models.clear()
                for model in models:
                    item = state.models.add()
                    item.name = model["name"]
                    item.label = model.get("description", "") or item.name
                    item.category = model.get("category", "")
                if not state.model_id and state.models:
                    state.model_id = state.models[0].name

    def launch(self, work, deliver, fail, paths=(), network=True):
        if self.closed or len(self.tasks) >= 6:
            cleanup(paths)
            raise ValueError("Wait for the current catalog requests to finish")
        scope, epoch = self.scope, self.epoch
        stop = threading.Event()
        def check():
            if stop.is_set():
                raise ValueError("Catalog request cancelled")
        def run():
            try:
                check()
                return work(check)
            finally:
                cleanup(paths)
        future = self.manager.engine.executor.submit(run)
        self.tasks.append((future, stop, scope, epoch, deliver, fail, network))

    def poll(self):
        self.sync()
        self.publish_models()
        if not bpy.app.online_access:
            self.quotes.clear()
            for task in self.tasks:
                if task[6]:
                    task[1].set()
        pending = []
        for future, stop, scope, epoch, deliver, fail, network in self.tasks:
            if not future.done():
                pending.append((future, stop, scope, epoch, deliver, fail, network))
                continue
            if self.closed or stop.is_set() or scope != self.scope or epoch != self.epoch:
                continue
            try:
                result = future.result()
                deliver(result)
            except ReferenceError:
                pass
            except Exception as error:
                try:
                    fail(str(error) if isinstance(error, (ValueError, ApiError)) else type(error).__name__)
                except ReferenceError:
                    pass
        self.tasks = pending

    def refresh(self, scene):
        self.sync()
        client = self.manager.connection()
        lane = scene.muapi_props.active_tab
        state = state_for(scene, lane)
        state.message = "Loading catalog..."
        def fetch(check):
            models = {}
            for group in LANE_GROUPS[lane]:
                check()
                for model in filter_models(client.request("models?group_of=" + group), lane):
                    models[model["name"]] = model
            return list(models.values())
        def deliver(models):
            retained = [m for m in self.data["models"] if model_lane(m) != lane]
            self.data.update(models=retained + models, updated=time.time(), version=1)
            self.cache.save(self.scope, self.data)
            self.publish_models()
            state.message = f"Loaded {len(models)} available models"
        self.launch(fetch, deliver,
                    lambda error: setattr(state, "message", "Catalog unavailable; cached models retained. " + error))

    def refresh_balance(self):
        self.sync()
        client = self.manager.connection()
        self.balance_error = "Loading balance..."
        def deliver(result):
            if result.get("currency") != "USD":
                raise ValueError("Unsupported balance currency")
            self.balance = money(result.get("balance"))
            self.balance_error = ""
        self.launch(lambda check: client.request("account/balance"), deliver,
                    lambda error: setattr(self, "balance_error", "Balance unavailable: " + error))

    def load_model(self, scene, refresh=False):
        self.sync()
        state = state_for(scene)
        lane = scene.muapi_props.active_tab
        name, selection = state.model_id, form_key(scene)
        if not any(model["name"] == name for model in self.data["models"]):
            raise ValueError("Select a model from the current catalog")
        cached = self.data["details"].get(name)
        if cached and not refresh:
            fill_form(scene, cached, self.scope, cached=True, lane=lane)
            return
        client = self.manager.connection()
        state.message = "Loading model parameters..."
        def deliver(model):
            if model.get("name") != name or model.get("is_coming_soon") or not model.get("is_enabled", True):
                raise ValueError("Model is unavailable")
            fields_for(model)
            self.data["details"][name] = model
            self.cache.save(self.scope, self.data)
            if state.model_id == name and form_key(scene, lane) == selection:
                fill_form(scene, model, self.scope, lane=lane)
        def fail(error):
            if state.model_id == name and form_key(scene, lane) == selection:
                if cached:
                    fill_form(scene, cached, self.scope, cached=True, lane=lane)
                state.message = "Could not refresh parameters. " + error
        self.launch(lambda check: client.request("models/" + quote(name, safe="")), deliver, fail)

    def check_form(self, scene):
        self.sync()
        state = state_for(scene)
        if state.loaded_model != state.model_id or state.schema_scope != self.scope or not state.schema_json:
            raise ValueError("Load parameters for this model and connection first")
        if not any(model["name"] == state.model_id for model in self.data["models"]):
            raise ValueError("This model is no longer available in the current catalog")
        return state

    def estimate(self, scene):
        state = self.check_form(scene)
        client = self.manager.connection()
        payload, digest, paths = snapshot(scene)
        model = json.loads(state.schema_json)
        selection, scene_id = form_key(scene), quote_key(scene)
        lane = scene.muapi_props.active_tab
        self.quotes.pop(scene_id, None)
        state.quote_text = ""
        state.message = "Preparing inputs and fetching estimate..."
        def deliver(result):
            if form_key(scene, lane) != selection or state.model_id != model["name"]:
                state.message = "Inputs changed. Request a new estimate."
                return
            result.update(digest=digest, form_key=selection, scope=self.scope,
                          token=uuid.uuid4().hex, issued=time.monotonic())
            self.quotes[scene_id] = result
            state.quote_text = f"Estimated cost: ${result['cost']} USD"
            state.message = "Estimate ready. Generate uses these prepared inputs."
        self.launch(lambda check: prepare_estimate(client, model, payload, check=check), deliver,
                    lambda error: setattr(state, "message", "Estimate failed: " + error), paths)

    def current_quote(self, scene):
        result = self.quotes.get(quote_key(scene))
        if not result or result["scope"] != self.scope or result["form_key"] != form_key(scene) or time.monotonic() - result["issued"] > 300:
            return None
        return result

    def generate(self, scene, token):
        from .job_queue import MuapiJob
        state = self.check_form(scene)
        self.manager.connection()
        result = self.current_quote(scene)
        if not result or token != result["token"]:
            raise ValueError("Request a fresh estimate before generating")
        _, digest, paths = snapshot(scene)
        cleanup(paths)
        if digest != result["digest"]:
            self.quotes.pop(quote_key(scene), None)
            state.quote_text = ""
            raise ValueError("Inputs or image contents changed. Request a new estimate.")
        # Consume before durable submission; double-clicks cannot spend twice.
        self.quotes.pop(quote_key(scene), None)
        state.quote_text = ""
        job = MuapiJob(result["endpoint"], result["payload"], label=result["model"],
                       download_keys=result["output_keys"], kind=result["kind"])
        job.record["estimate"] = {"amount_usd": result["cost"], "quoted_at": result["quoted_at"]}
        self.manager.submit(job)
        state.message = "Generation submitted. Follow progress in Jobs."
        return job


def controller():
    from .job_queue import JobManager
    return JobManager.get().catalog


class MUAPI_OT_CatalogRefresh(bpy.types.Operator):
    bl_idname = "muapi.catalog_refresh"
    bl_label = "Refresh Catalog"

    def execute(self, context):
        try:
            controller().refresh(context.scene)
            controller().refresh_balance()
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class MUAPI_OT_CatalogBalance(bpy.types.Operator):
    bl_idname = "muapi.catalog_balance"
    bl_label = "Refresh Balance"

    def execute(self, context):
        try:
            controller().refresh_balance()
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class MUAPI_OT_CatalogLoad(bpy.types.Operator):
    bl_idname = "muapi.catalog_load"
    bl_label = "Load Parameters"
    refresh: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        try:
            controller().load_model(context.scene, self.refresh)
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class MUAPI_OT_CatalogEstimate(bpy.types.Operator):
    bl_idname = "muapi.catalog_estimate"
    bl_label = "Prepare Inputs & Estimate"
    bl_description = "Upload selected media and fetch the price for these parameters; does not generate"

    def execute(self, context):
        try:
            controller().estimate(context.scene)
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class MUAPI_OT_CatalogGenerate(bpy.types.Operator):
    bl_idname = "muapi.catalog_generate"
    bl_label = "Generate"
    token: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, event):
        controller().sync()
        result = controller().current_quote(context.scene)
        if not result:
            self.report({"ERROR"}, "Request a fresh estimate first")
            return {"CANCELLED"}
        self.token = result["token"]
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        result = controller().current_quote(context.scene)
        if result and result["token"] == self.token:
            self.layout.label(text=result["model"])
            self.layout.label(text=f"Estimated charge: ${result['cost']} USD")
            self.layout.label(text="Final charges are determined by MuAPI.")
        else:
            self.layout.label(text="Estimate expired or inputs changed.", icon="ERROR")

    def execute(self, context):
        try:
            controller().generate(context.scene, self.token)
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class MUAPI_OT_ExportSelectedMesh(bpy.types.Operator):
    """Export selected mesh objects as one GLB and attach it to this model input."""
    bl_idname = "muapi.export_selected_mesh"
    bl_label = "Export Selected Mesh as GLB"
    bl_options = {"REGISTER", "UNDO"}
    field_name: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and any(obj.type == "MESH" for obj in context.selected_objects)

    def execute(self, context):
        from .preferences import get_output_dir
        from datetime import datetime
        import re

        meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]
        if not meshes:
            self.report({"ERROR"}, "Select at least one mesh object in Object Mode")
            return {"CANCELLED"}
        state = state_for(context.scene)
        field = next((item for item in state.fields if item.name == self.field_name and item.kind == "file"), None)
        if not field:
            self.report({"ERROR"}, "This model has no supported single-file mesh input")
            return {"CANCELLED"}
        stem = re.sub(r"[^A-Za-z0-9_-]+", "_", meshes[0].name).strip("_") or "mesh"
        folder = Path(get_output_dir()) / "inputs"
        folder.mkdir(parents=True, exist_ok=True)
        filepath = folder / f"{stem}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.glb"
        try:
            result = bpy.ops.export_scene.gltf(filepath=str(filepath), export_format="GLB",
                                               use_selection=True, export_apply=False)
            if "FINISHED" not in result or not filepath.is_file() or filepath.stat().st_size == 0:
                raise RuntimeError("Blender did not create the GLB export")
        except Exception as error:
            filepath.unlink(missing_ok=True)
            self.report({"ERROR"}, f"Mesh export failed: {error}")
            return {"CANCELLED"}
        field.filepath = str(filepath)
        field.text = ""
        self.report({"INFO"}, f"Exported {len(meshes)} selected mesh object(s) to {filepath.name}")
        return {"FINISHED"}


class MUAPI_OT_CaptureRenderInput(bpy.types.Operator):
    """Render the active camera or animation range into a catalog media input."""
    bl_idname = "muapi.capture_render_input"
    bl_label = "Render Scene Input"
    bl_options = {"REGISTER", "UNDO"}
    field_name: bpy.props.StringProperty()
    media: bpy.props.EnumProperty(items=[("IMAGE", "Camera Still", "Render the current frame from the active camera"),
        ("VIEWPORT", "Viewport Still", "Capture the current 3D viewport"),
        ("VIDEO", "Animation Clip", "Render the scene frame range to MP4"),
        ("PLAYBLAST", "Animation Playblast", "Render a smaller MP4 preview of the camera animation")])
    playblast_scale: bpy.props.IntProperty(name="Playblast resolution (%)", min=10, max=100, default=40)

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        from datetime import datetime
        from .preferences import get_output_dir

        scene = context.scene
        state = state_for(scene)
        field = next((item for item in state.fields if item.name == self.field_name), None)
        is_image = self.media in {"IMAGE", "VIEWPORT"}
        is_playblast = self.media == "PLAYBLAST"
        wanted = "image" if is_image else "file"
        if not field or field.kind != wanted:
            self.report({"ERROR"}, "The selected model does not have a compatible media input")
            return {"CANCELLED"}
        if self.media == "VIEWPORT" and (not context.area or context.area.type != "VIEW_3D"):
            self.report({"ERROR"}, "Viewport capture must be run from the 3D View")
            return {"CANCELLED"}
        if self.media in {"IMAGE", "VIDEO", "PLAYBLAST"} and not scene.camera:
            self.report({"ERROR"}, "Set an active scene camera before rendering an input")
            return {"CANCELLED"}
        folder = Path(get_output_dir()) / "inputs"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        prefix = {"IMAGE": "camera", "VIEWPORT": "viewport", "VIDEO": "animation", "PLAYBLAST": "playblast"}[self.media]
        filepath = folder / (f"{prefix}_{stamp}.png" if is_image else f"{prefix}_{stamp}.mp4")
        render = scene.render
        old_path = render.filepath
        old_format = render.image_settings.file_format
        old_ffmpeg_format = render.ffmpeg.format
        old_ffmpeg_codec = render.ffmpeg.codec
        old_resolution_percentage = render.resolution_percentage
        old_resolution_x, old_resolution_y = render.resolution_x, render.resolution_y
        old_frame = scene.frame_current
        try:
            if self.media == "VIEWPORT":
                render.image_settings.file_format = "PNG"
                render.filepath = str(filepath)
                result = bpy.ops.render.opengl(write_still=True, view_context=True)
            elif self.media == "IMAGE":
                render.image_settings.file_format = "PNG"
                render.filepath = str(filepath)
                result = bpy.ops.render.render(write_still=True, scene=scene.name)
            else:
                render.image_settings.file_format = "FFMPEG"
                render.ffmpeg.format = "MPEG4"
                render.ffmpeg.codec = "H264"
                if is_playblast:
                    import math
                    minimum = math.ceil(16 * 100 / max(1, min(render.resolution_x, render.resolution_y)))
                    percentage = min(100, max(self.playblast_scale, minimum))
                    # H.264 requires even frame dimensions. Preserve the source
                    # aspect ratio while rounding only the temporary playblast
                    # dimensions up to an encoder-safe size.
                    render.resolution_x = max(2, math.ceil(render.resolution_x / 2) * 2)
                    render.resolution_y = max(2, math.ceil(render.resolution_y / 2) * 2)
                    while percentage < 100 and any(
                        int(dimension * percentage / 100) % 2 for dimension in (render.resolution_x, render.resolution_y)
                    ):
                        percentage += 1
                    render.resolution_percentage = percentage
                render.filepath = str(filepath.with_suffix(""))
                result = bpy.ops.render.render(animation=True, scene=scene.name)
                if not filepath.is_file():
                    # Blender's FFmpeg writer may append its container extension
                    # differently when the output basename already has a suffix.
                    actual = next((candidate for candidate in folder.glob(f"{prefix}_{stamp}*")
                                   if candidate.is_file() and candidate.suffix.lower() in {".mp4", ".m4v", ".mov"}), None)
                    if actual:
                        filepath = actual
            if "FINISHED" not in result or not filepath.is_file() or filepath.stat().st_size == 0:
                raise RuntimeError("Blender did not create the requested render file")
            if is_image:
                image = bpy.data.images.load(str(filepath), check_existing=False)
                image.name = "MuAPI Camera Capture " + stamp
                field.image_a = image
            else:
                field.filepath = str(filepath)
                field.text = ""
        except Exception as error:
            filepath.unlink(missing_ok=True)
            self.report({"ERROR"}, f"Scene capture failed: {error}")
            return {"CANCELLED"}
        finally:
            render.filepath = old_path
            render.image_settings.file_format = old_format
            render.ffmpeg.format = old_ffmpeg_format
            render.ffmpeg.codec = old_ffmpeg_codec
            render.resolution_percentage = old_resolution_percentage
            render.resolution_x, render.resolution_y = old_resolution_x, old_resolution_y
            scene.frame_set(old_frame)
        self.report({"INFO"}, f"Rendered {filepath.name} as a MuAPI input")
        return {"FINISHED"}


class MUAPI_OT_PlanOrbitCamera(bpy.types.Operator):
    """Create a framed orbit camera and hand its first frame and playblast to the loaded model."""
    bl_idname = "muapi.plan_orbit_camera"
    bl_label = "Plan Orbit & Capture Inputs"
    bl_description = "Create a camera orbit around the active object, capture its first frame, and render a playblast input"
    bl_options = {"REGISTER", "UNDO"}

    field_name: bpy.props.StringProperty()
    frame_count: bpy.props.IntProperty(name="Orbit Frames", default=48, min=24, max=240)
    elevation: bpy.props.FloatProperty(name="Camera Elevation", default=18, min=-10, max=75, subtype="ANGLE")
    distance_scale: bpy.props.FloatProperty(name="Distance", default=2.0, min=1.1, max=5.0)
    playblast_scale: bpy.props.IntProperty(name="Playblast Resolution (%)", default=30, min=10, max=100)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        self.layout.label(text="Frames the active object and creates a 360° camera orbit.")
        self.layout.prop(self, "frame_count")
        self.layout.prop(self, "elevation")
        self.layout.prop(self, "distance_scale")
        self.layout.prop(self, "playblast_scale")

    def execute(self, context):
        from math import cos, pi, sin
        from mathutils import Vector

        scene = context.scene
        state = state_for(scene)
        video_field = next((field for field in state.fields if field.name == self.field_name), None)
        if not video_field or video_field.kind != "file":
            self.report({"ERROR"}, "The loaded model has no video file input")
            return {"CANCELLED"}
        target = context.active_object
        if not target or target.type not in {"MESH", "CURVE", "SURFACE", "FONT", "META"}:
            self.report({"ERROR"}, "Select the object to orbit before planning a camera path")
            return {"CANCELLED"}
        start = scene.frame_start
        old_end, old_frame, old_camera = scene.frame_end, scene.frame_current, scene.camera
        corners = [target.matrix_world @ Vector(point) for point in target.bound_box]
        minimum = Vector(tuple(min(point[i] for point in corners) for i in range(3)))
        maximum = Vector(tuple(max(point[i] for point in corners) for i in range(3)))
        center = (minimum + maximum) * 0.5
        size = max((maximum - minimum).length, 1.0)
        radius = size * self.distance_scale
        height = radius * sin(self.elevation)
        horizontal = radius * cos(self.elevation)
        camera_data = bpy.data.cameras.new("MuAPI Orbit Camera")
        camera = bpy.data.objects.new("MuAPI Orbit Camera", camera_data)
        scene.collection.objects.link(camera)
        try:
            camera.data.lens = 50
            camera.data.clip_end = max(1000, radius * 100)
            camera.rotation_mode = "XYZ"
            for index in range(5):
                frame = start + round((self.frame_count - 1) * index / 4)
                angle = 2 * pi * index / 4
                camera.location = center + Vector((horizontal * cos(angle), horizontal * sin(angle), height))
                camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()
                camera.keyframe_insert(data_path="location", frame=frame)
                camera.keyframe_insert(data_path="rotation_euler", frame=frame)
            try:
                for curve in camera.animation_data.action.fcurves:
                    for key in curve.keyframe_points:
                        key.interpolation = "LINEAR"
            except (AttributeError, RuntimeError):
                pass
            scene.camera = camera
            scene.frame_end = start + self.frame_count - 1
            scene.frame_set(start)
        except Exception as error:
            scene.camera = old_camera
            scene.frame_end = old_end
            scene.frame_set(old_frame)
            bpy.data.objects.remove(camera, do_unlink=True)
            bpy.data.cameras.remove(camera_data)
            self.report({"ERROR"}, f"Could not create the orbit path: {error}")
            return {"CANCELLED"}

        image_field = next((field for field in state.fields if field.kind == "image"), None)
        if image_field:
            image_field.enabled = True
        if not video_field.required:
            video_field.enabled = True
        if image_field:
            still = bpy.ops.muapi.capture_render_input("EXEC_DEFAULT", field_name=image_field.name, media="IMAGE")
            if "FINISHED" not in still:
                self.report({"ERROR"}, "Orbit camera is ready, but first-frame capture failed")
                return {"CANCELLED"}
        result = bpy.ops.muapi.capture_render_input("EXEC_DEFAULT", field_name=video_field.name,
                                                    media="PLAYBLAST", playblast_scale=self.playblast_scale)
        if "FINISHED" not in result:
            self.report({"ERROR"}, "Orbit camera and first frame are ready, but playblast capture failed")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Created {self.frame_count}-frame orbit and attached its first frame and playblast inputs")
        return {"FINISHED"}


class MUAPI_OT_ApplyCameraPathRecipe(bpy.types.Operator):
    """Apply user-authored world-space camera waypoints and capture model inputs."""
    bl_idname = "muapi.apply_camera_path_recipe"
    bl_label = "Apply Camera Path JSON"
    bl_description = "Apply a validated JSON camera path, then capture its first frame and playblast"

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.json", options={"HIDDEN"})
    approved: bpy.props.BoolProperty(name="Apply camera path and render inputs", default=False)
    confirm_dialog: bpy.props.BoolProperty(default=False, options={"HIDDEN"})
    recipe_name: bpy.props.StringProperty(default="", options={"HIDDEN"})
    recipe_frames: bpy.props.IntProperty(default=0, options={"HIDDEN"})
    field_name: bpy.props.StringProperty()

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def draw(self, context):
        self.layout.label(text=self.recipe_name, icon="CAMERA_DATA")
        self.layout.label(text=f"{self.recipe_frames} frames, world-space keyframes")
        self.layout.prop(self, "approved")

    def execute(self, context):
        import json
        from pathlib import Path
        from mathutils import Vector
        from .core.camera_path import validate_camera_path

        path = Path(bpy.path.abspath(self.filepath)).expanduser().resolve()
        try:
            recipe = validate_camera_path(json.loads(path.read_text(encoding="utf-8")))
            if not self.confirm_dialog:
                self.confirm_dialog = True
                self.filepath = str(path)
                self.recipe_name = str(json.loads(path.read_text(encoding="utf-8")).get("name") or path.stem)[:80]
                self.recipe_frames = recipe["frames"]
                return context.window_manager.invoke_props_dialog(self, width=420)
            if not self.approved:
                raise ValueError("Check the approval box before applying and rendering this camera path")
            state = state_for(context.scene)
            video_field = next((field for field in state.fields if field.name == self.field_name), None)
            if not video_field or video_field.kind != "file":
                raise ValueError("The loaded model has no video file input")
            scene = context.scene
            start, old_end, old_frame, old_camera = scene.frame_start, scene.frame_end, scene.frame_current, scene.camera
            data = bpy.data.cameras.new("MuAPI Camera Path")
            camera = bpy.data.objects.new("MuAPI Camera Path", data)
            scene.collection.objects.link(camera)
            camera.rotation_mode = "XYZ"
            try:
                for point in recipe["keyframes"]:
                    frame = start + point["frame"]
                    location, target = Vector(point["location"]), Vector(point["target"])
                    camera.location = location
                    camera.rotation_euler = (target - location).to_track_quat("-Z", "Y").to_euler()
                    camera.keyframe_insert(data_path="location", frame=frame)
                    camera.keyframe_insert(data_path="rotation_euler", frame=frame)
                try:
                    for curve in camera.animation_data.action.fcurves:
                        for key in curve.keyframe_points:
                            point = min(recipe["keyframes"], key=lambda spec: abs((start + spec["frame"]) - key.co.x))
                            key.interpolation = point["interpolation"]
                except (AttributeError, RuntimeError):
                    pass
                scene.camera = camera
                scene.frame_end = start + recipe["frames"] - 1
                scene.frame_set(start)
            except Exception as error:
                scene.camera = old_camera
                scene.frame_end = old_end
                scene.frame_set(old_frame)
                bpy.data.objects.remove(camera, do_unlink=True)
                bpy.data.cameras.remove(data)
                raise ValueError(f"Could not apply camera path: {error}") from None
            image_field = next((field for field in state.fields if field.kind == "image"), None)
            if image_field:
                image_field.enabled = True
            if not video_field.required:
                video_field.enabled = True
            if image_field:
                result = bpy.ops.muapi.capture_render_input("EXEC_DEFAULT", field_name=image_field.name, media="IMAGE")
                if "FINISHED" not in result:
                    raise ValueError("Camera path is ready, but first-frame capture failed")
            result = bpy.ops.muapi.capture_render_input("EXEC_DEFAULT", field_name=video_field.name, media="PLAYBLAST")
            if "FINISHED" not in result:
                raise ValueError("Camera path and first frame are ready, but playblast capture failed")
            self.report({"INFO"}, f"Applied {len(recipe['keyframes'])} camera waypoints and captured model inputs")
            return {"FINISHED"}
        except Exception as error:
            self.report({"ERROR"}, f"Camera path recipe failed: {error}")
            return {"CANCELLED"}


class MUAPI_OT_SeedTextureWorkflow(bpy.types.Operator):
    """Load MuAPI's real Seed3D mesh-to-texture contract into the 3D catalog."""
    bl_idname = "muapi.seed_texture_workflow"
    bl_label = "Texture Selected Mesh"
    bl_description = "Use Seed3D 3.0 to paint reference photos onto a selected GLB mesh"

    def execute(self, context):
        scene = context.scene
        service = controller()
        service.sync()
        state = state_for(scene, "MODEL_3D")
        state.source = "CATALOG"
        scene.muapi_props.active_tab = "MODEL_3D"
        if not state.models.get("seed3d-3-0-mesh-to-texture"):
            state.message = "Refresh the 3D catalog to check whether Seed3D Mesh to Texture is enabled on this MuAPI server"
            self.report({"ERROR"}, state.message)
            return {"CANCELLED"}
        state.model_id = "seed3d-3-0-mesh-to-texture"
        try:
            service.load_model(scene)
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        context.scene.muapi_library.page = "CREATE"
        self.report({"INFO"}, "Load a front photo, export the selected mesh as GLB, then estimate and confirm")
        return {"FINISHED"}


class MUAPI_OT_PromptBuilder(bpy.types.Operator):
    """Compose a richer prompt from explicit user-provided details."""
    bl_idname = "muapi.prompt_builder"
    bl_label = "Build Prompt"
    lane: bpy.props.EnumProperty(items=[(key, key.replace("_", " ").title(), "") for key in STATE_NAMES])
    field_name: bpy.props.StringProperty()
    base: bpy.props.StringProperty(name="Prompt")
    style: bpy.props.StringProperty(name="Visual style")
    lighting: bpy.props.StringProperty(name="Lighting")
    composition: bpy.props.StringProperty(name="Composition")
    camera: bpy.props.StringProperty(name="Camera")
    materials: bpy.props.StringProperty(name="Materials / surface")

    def invoke(self, context, event):
        state = state_for(context.scene, self.lane)
        field = next((field for field in state.fields if field.name == self.field_name), None)
        if not field:
            self.report({"ERROR"}, "Load the model prompt field first")
            return {"CANCELLED"}
        self.base = field.text
        return context.window_manager.invoke_props_dialog(self, width=520)

    def draw(self, context):
        for name in ("base", "style", "lighting", "composition", "camera", "materials"):
            self.layout.prop(self, name)

    def execute(self, context):
        from .core.prompts import expand_prompt
        state = state_for(context.scene, self.lane)
        field = next((field for field in state.fields if field.name == self.field_name), None)
        if not field or field.kind != "string":
            self.report({"ERROR"}, "The target is no longer a text prompt field")
            return {"CANCELLED"}
        field.text = expand_prompt(self.base, style=self.style, lighting=self.lighting,
                                   composition=self.composition, camera=self.camera, materials=self.materials)
        return {"FINISHED"}


class MUAPI_OT_PromptRandomize(bpy.types.Operator):
    """Append a random, locally selected style, lighting and composition."""
    bl_idname = "muapi.prompt_randomize"
    bl_label = "Randomize Prompt Details"
    lane: bpy.props.EnumProperty(items=[(key, key.replace("_", " ").title(), "") for key in STATE_NAMES])
    field_name: bpy.props.StringProperty()

    def execute(self, context):
        from .core.prompts import randomize_prompt
        state = state_for(context.scene, self.lane)
        field = next((field for field in state.fields if field.name == self.field_name), None)
        if not field or field.kind != "string":
            self.report({"ERROR"}, "The target is no longer a text prompt field")
            return {"CANCELLED"}
        field.text = randomize_prompt(field.text)
        return {"FINISHED"}


def draw_catalog(layout, context):
    state = state_for(context.scene)
    service = controller()
    row = layout.row(align=True)
    row.operator("muapi.catalog_refresh", icon="FILE_REFRESH")
    row.operator("muapi.catalog_balance", text="Balance")
    if service.balance is not None:
        layout.label(text=f"Last fetched balance: ${service.balance} USD")
    if service.balance_error:
        layout.label(text=service.balance_error)
    layout.prop_search(state, "model_id", state, "models", text="Model")
    if context.scene.muapi_props.active_tab == "MODEL_3D" and state.models.get("seed3d-3-0-mesh-to-texture"):
        layout.operator("muapi.seed_texture_workflow", icon="MOD_UVPROJECT")
    row = layout.row(align=True)
    row.operator("muapi.catalog_load")
    row.operator("muapi.catalog_load", text="Refresh Parameters", icon="FILE_REFRESH").refresh = True
    if state.message:
        layout.label(text=state.message)
    if state.loaded_model != state.model_id or state.schema_scope != service.scope:
        return
    for field in state.fields:
        box = layout.box()
        row = box.row()
        if not field.required:
            row.prop(field, "enabled", text="")
        row.label(text=field.title + (" *" if field.required else ""))
        column = box.column()
        column.enabled = field.required or field.enabled
        if field.choices_json:
            column.prop_search(field, "choice", field, "options", text="")
        elif field.kind in {"image", "images"}:
            for suffix in ("a" if field.kind == "image" else "abcd"):
                column.prop(field, "image_" + suffix, text="Image" if field.kind == "image" else "View " + str("abcd".index(suffix) + 1))
            column.prop(field, "text", text="Or URL" if field.kind == "image" else "Or URLs (JSON)")
            if field.kind == "image":
                action = column.operator("muapi.capture_render_input", text="Render Camera Still", icon="RENDER_STILL")
                action.field_name = field.name
                action.media = "IMAGE"
                action = column.operator("muapi.capture_render_input", text="Capture Viewport", icon="VIEW_CAMERA")
                action.field_name = field.name
                action.media = "VIEWPORT"
        elif field.kind == "file":
            column.prop(field, "filepath", text="Local file")
            column.prop(field, "text", text="Or URL")
            if field.name == "mesh_url":
                action = column.operator("muapi.export_selected_mesh", icon="EXPORT")
                action.field_name = field.name
            elif field.name == "video_url" or json.loads(field.schema_json).get("field") == "video":
                row = column.row(align=True)
                action = row.operator("muapi.capture_render_input", text="Render Animation", icon="RENDER_ANIMATION")
                action.field_name = field.name
                action.media = "VIDEO"
                action = row.operator("muapi.capture_render_input", text="Playblast", icon="SEQ_PREVIEW")
                action.field_name = field.name
                action.media = "PLAYBLAST"
                action = column.operator("muapi.plan_orbit_camera", text="Plan Orbit + Capture First Frame", icon="CAMERA_DATA")
                action.field_name = field.name
                action = column.operator("muapi.apply_camera_path_recipe", text="Use Camera Path JSON", icon="FILE_FOLDER")
                action.field_name = field.name
                path_state = context.scene.muapi_camera_path
                path_box = column.box()
                path_box.label(text="Camera Path Editor", icon="CAMERA_DATA")
                path_box.prop(path_state, "name")
                path_box.prop(path_state, "frames")
                row = path_box.row(align=True)
                row.operator("muapi.add_camera_waypoint", icon="ADD")
                row.operator("muapi.remove_camera_waypoint", icon="REMOVE")
                for index, point in enumerate(path_state.waypoints):
                    point_box = path_box.box()
                    point_box.label(text=f"Waypoint {index + 1} · frame {point.frame}")
                    point_box.prop(point, "frame")
                    point_box.prop(point, "location")
                    point_box.prop(point, "target")
                    point_box.prop(point, "interpolation")
                export = path_box.operator("muapi.export_camera_waypoints", icon="EXPORT")
        elif field.kind == "files":
            column.prop(field, "text", text="Paths or URLs (JSON)")
        elif field.kind == "string" and field.name in {"prompt", "prompt_text", "description", "positive_prompt"}:
            column.prop(field, "text", text="")
            row = column.row(align=True)
            action = row.operator("muapi.prompt_builder", icon="TEXT")
            action.lane, action.field_name = context.scene.muapi_props.active_tab, field.name
            action = row.operator("muapi.prompt_randomize", icon="FILE_REFRESH")
            action.lane, action.field_name = context.scene.muapi_props.active_tab, field.name
        else:
            column.prop(field, {"integer": "integer", "number": "number", "boolean": "boolean"}.get(field.kind, "text"), text="")
        prop = json.loads(field.schema_json)
        lower, upper = prop.get("minimum", prop.get("minValue")), prop.get("maximum", prop.get("maxValue"))
        if lower is not None or upper is not None:
            column.label(text=f"Range: {lower if lower is not None else 'any'} to {upper if upper is not None else 'any'}")
    layout.operator("muapi.catalog_estimate")
    result = service.current_quote(context.scene)
    if result:
        layout.label(text=state.quote_text, icon="INFO")
    row = layout.row()
    row.enabled = result is not None
    row.operator_context = "INVOKE_DEFAULT"
    row.operator("muapi.catalog_generate", icon="OUTLINER_OB_MESH")


CLASSES = (MUAPI_CatalogModel, MUAPI_CatalogChoice, MUAPI_CatalogField, MUAPI_CatalogState,
           MUAPI_CameraWaypoint, MUAPI_CameraPathState, MUAPI_OT_AddCameraWaypoint,
           MUAPI_OT_RemoveCameraWaypoint, MUAPI_OT_ExportCameraWaypoints,
           MUAPI_OT_CatalogRefresh, MUAPI_OT_CatalogBalance, MUAPI_OT_CatalogLoad,
           MUAPI_OT_CatalogEstimate, MUAPI_OT_CatalogGenerate, MUAPI_OT_ExportSelectedMesh,
           MUAPI_OT_CaptureRenderInput, MUAPI_OT_PlanOrbitCamera, MUAPI_OT_ApplyCameraPathRecipe,
           MUAPI_OT_SeedTextureWorkflow,
           MUAPI_OT_PromptBuilder, MUAPI_OT_PromptRandomize)
