"""Main-thread Blender bridge for the durable, bpy-free job engine."""
import queue
import time
from datetime import datetime
from pathlib import Path
import bpy
from .core.runtime import ACTIVE, Client, Engine, scope_for

_retired = []


class MuapiJob:
    def __init__(self, endpoint, arguments, on_complete=None, *, job_id=None,
                 label="", download_keys=None, kind="media"):
        self.record = dict(endpoint=endpoint, arguments=arguments, label=label or endpoint,
                           download_keys=download_keys or [], kind=kind, job_id=job_id,
                           status="pending", result=None, downloaded_files={}, error=None)
        self.on_complete = on_complete

    def __getattr__(self, name):
        if name in self.record:
            return self.record[name]
        raise AttributeError(name)

    @property
    def endpoint_short(self):
        return self.endpoint.strip("/").split("/")[-1]

    @property
    def duration_str(self):
        start = self.record.get("created", time.time())
        end = time.time() if self.status in ACTIVE else self.record.get("updated", start)
        return f"{max(0, end - start):.0f}s"

    @property
    def start_time_str(self):
        return datetime.fromtimestamp(self.record.get("created", time.time())).strftime("%H:%M")

    @property
    def progress_message(self):
        return self.status.replace("_", " ").title()


class JobManager:
    _instance = None

    def __init__(self):
        if any(engine.running for engine in _retired):
            raise RuntimeError("MuAPI workers are finishing shutdown. Enable the extension again shortly.")
        _retired.clear()
        directory = bpy.utils.extension_path_user(__package__, path="jobs", create=True)
        self.engine = Engine(directory)
        self.origins = {}
        self.callbacks = {}
        self.mcp = None
        self._mcp_settings = None
        self.workflow_future = None
        self.workflow_status = ""
        self.workflow_result = None
        from .catalog_ui import CatalogController
        self.catalog = CatalogController(self, bpy.utils.extension_path_user(__package__, path="catalog", create=True))
        self.catalog.sync()
        from .studio_ui import StudioController
        self.studio = StudioController(self)
        self.studio.sync()
        self._timer = self._poll
        bpy.app.timers.register(self._timer, first_interval=0.5, persistent=True)

    @classmethod
    def get(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls):
        if cls._instance is not None:
            manager = cls._instance
            if bpy.app.timers.is_registered(manager._timer):
                bpy.app.timers.unregister(manager._timer)
            manager.origins.clear()
            manager.callbacks.clear()
            if manager.mcp:
                manager.mcp.close()
                manager.mcp = None
            manager.catalog.close()
            manager.studio.close()
            manager.engine.close()
            _retired.append(manager.engine)
            cls._instance = None

    def invalidate_scene(self):
        self.origins.clear()
        self.callbacks.clear()
        self.catalog.invalidate()
        self.studio.invalidate()

    @staticmethod
    def connection():
        from .preferences import get_api_key, get_api_scope_identity, get_server_url
        if not bpy.app.online_access:
            raise ValueError("Enable Blender Online Access before using MuAPI")
        key = get_api_key()
        if not key:
            raise ValueError("Set your MuAPI API key in extension preferences")
        return Client(get_server_url(), key, scope_identity=get_api_scope_identity())

    def submit(self, job):
        from .preferences import get_output_dir, get_auto_import
        client = self.connection()
        scene = bpy.context.scene
        record = self.engine.submit(job.endpoint, job.arguments, client, get_output_dir(),
                                    job.download_keys, label=job.label, kind=job.kind,
                                    auto_import=get_auto_import(), estimate=job.record.get("estimate"))
        job.record = record
        self.origins[job.job_id] = (scene, tuple(scene.cursor.location), scene.frame_current)
        if job.on_complete:
            self.callbacks[job.job_id] = job.on_complete
        return job

    def resume(self, job_id, request_id=None):
        self.origins.pop(job_id, None)
        self.callbacks.pop(job_id, None)
        self.engine.resume(job_id, self.connection(), request_id)

    def cancel(self, job_id):
        self.engine.pause(job_id)
        self.origins.pop(job_id, None)
        self.callbacks.pop(job_id, None)

    @staticmethod
    def wrap(record):
        job = MuapiJob(record["endpoint"], record["arguments"])
        job.record = record
        return job

    @property
    def jobs(self):
        return {key: self.wrap(r) for key, r in self.engine.records.items() if key in self.engine.running}

    @property
    def history(self):
        return sorted([self.wrap(r) for key, r in self.engine.records.items()
                       if key not in self.engine.running], key=lambda j: j.record["created"])

    @property
    def active_jobs(self):
        return list(self.jobs.values())

    @property
    def active_count(self):
        return len(self.engine.running)

    def _poll(self):
        from .preferences import get_auto_import
        self.catalog.poll()
        self.studio.sync()
        self._ensure_mcp()
        if self.mcp:
            for _ in range(16):
                if not self.mcp.dispatch_one():
                    break
        future = self.workflow_future
        if future and future.done():
            try:
                self.workflow_result = future.result()
                self.workflow_status = "Workflow complete"
            except Exception as error:
                self.workflow_status = f"Workflow stopped: {error}"
            self.workflow_future = None
        if not bpy.app.online_access:
            for key in list(self.engine.running):
                self.cancel(key)
        while True:
            try:
                key = self.engine.events.get_nowait()
            except queue.Empty:
                break
            record = self.engine.records[key]
            origin = self.origins.pop(key, None)
            callback = self.callbacks.pop(key, None)
            if record["status"] != "complete" or not record["auto_import"] or not get_auto_import() or not origin:
                continue
            try:
                client = self.connection()
                if scope_for(client.server, client.key, client.scope_identity) != record["scope"] or bpy.context.scene != origin[0]:
                    continue
                if record["kind"] == "model_3d":
                    bpy.ops.muapi.import_job(job_id=key, location=origin[1])
                elif record["kind"] in {"image", "video", "audio"}:
                    bpy.ops.muapi.import_media(job_id=key, file_index=0, frame=origin[2])
                elif callback:
                    callback(self.wrap(record))
            except Exception as error:
                self.engine.update(record, error=f"Saved result needs manual import ({type(error).__name__})")
        wm = getattr(bpy.context, "window_manager", None)
        for window in wm.windows if wm else ():
            for area in window.screen.areas:
                if area.type in {"VIEW_3D", "SEQUENCE_EDITOR"}:
                    area.tag_redraw()
        return 0.5

    def _ensure_mcp(self):
        from .preferences import _addon_package
        prefs = bpy.context.preferences.addons[_addon_package].preferences
        settings = (bool(prefs.mcp_enabled), int(prefs.mcp_port), prefs.mcp_token)
        if self.mcp and (not settings[0] or settings != self._mcp_settings):
            self.mcp.close()
            self.mcp = None
            self._mcp_settings = None
        if not settings[0] or self.mcp:
            return
        try:
            from .core.mcp import LocalMCPServer
            self.mcp = LocalMCPServer(self, settings[1], settings[2])
            self._mcp_settings = settings
            prefs.mcp_status = f"Running at {self.mcp.address}"
        except Exception as error:
            prefs.mcp_status = f"MCP server stopped: {error}"

    def _mcp_scene(self):
        scene = bpy.context.scene
        objects = []
        all_objects = list(scene.objects)
        for obj in all_objects[:500]:
            objects.append({"name": obj.name, "type": obj.type,
                            "location": [round(float(x), 6) for x in obj.location],
                            "rotation_euler": [round(float(x), 6) for x in obj.rotation_euler],
                            "scale": [round(float(x), 6) for x in obj.scale]})
        camera = scene.camera.name if scene.camera else None
        return {"scene": scene.name, "active_object": bpy.context.object.name if bpy.context.object else None,
                "camera": camera, "frame": scene.frame_current, "frame_start": scene.frame_start,
                "frame_end": scene.frame_end, "objects": objects,
                "truncated": len(all_objects) > len(objects)}

    def _mcp_jobs(self):
        return [{"job_id": job.job_id, "label": job.label, "status": job.status,
                 "kind": job.record.get("kind"), "request_id": job.record.get("request_id"),
                 "files": list(job.record.get("downloaded_files", {}).values()),
                 "error": job.error}
                for job in sorted((self.wrap(r) for r in self.engine.records.values()),
                                  key=lambda item: item.record.get("created", 0), reverse=True)[:50]]

    def _mcp_models(self, lane):
        from .core.media import model_lane
        from .catalog_ui import STATE_NAMES
        if lane not in STATE_NAMES:
            raise ValueError("Unsupported workflow lane")
        models = [model for model in self.catalog.data["models"] if model_lane(model) == lane]
        return {"lane": lane, "models": [{"name": model["name"], "category": model.get("category", ""),
                                             "description": model.get("description", "")}
                                            for model in models]}

    def _mcp_quote(self):
        from .catalog_ui import state_for
        scene = bpy.context.scene
        self.catalog.estimate(scene)
        return {"status": "estimating", "model": state_for(scene).model_id}

    def _mcp_get_quote(self):
        from .catalog_ui import state_for
        scene = bpy.context.scene
        quote = self.catalog.current_quote(scene)
        if not quote:
            return {"status": "pending_or_expired", "message": state_for(scene).message}
        return {"status": "ready", "quote_id": quote["token"], "model": quote["model"],
                "cost_usd": quote["cost"], "expires_in_seconds": max(0, int(300 - (time.monotonic() - quote["issued"]))) }

    def _mcp_approve(self, token):
        scene = bpy.context.scene
        if not isinstance(token, str) or not token:
            raise ValueError("A current quote_id is required")
        job = self.catalog.generate(scene, token)
        return {"status": "submitted", "job_id": job.job_id, "model": job.label}


class MUAPI_OT_ResumeJob(bpy.types.Operator):
    bl_idname = "muapi.resume_job"
    bl_label = "Resume / Retry Download"
    bl_description = "Recover this request without submitting another generation"
    job_id: bpy.props.StringProperty()
    request_id: bpy.props.StringProperty(name="MuAPI Request ID", description="Find the original request in MuAPI history")

    def invoke(self, context, event):
        record = JobManager.get().engine.records[self.job_id]
        if not record.get("request_id") and record.get("result") is None:
            return context.window_manager.invoke_props_dialog(self)
        return self.execute(context)

    def draw(self, context):
        self.layout.label(text="Recover an existing generation from MuAPI history.")
        self.layout.prop(self, "request_id")

    def execute(self, context):
        try:
            JobManager.get().resume(self.job_id, self.request_id or None)
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class MUAPI_OT_PauseJob(bpy.types.Operator):
    bl_idname = "muapi.pause_job"
    bl_label = "Stop Local Processing"
    bl_description = "Stop local work; the remote generation may continue and incur charges"
    job_id: bpy.props.StringProperty()

    def execute(self, context):
        JobManager.get().cancel(self.job_id)
        self.report({"INFO"}, "Stopping local processing. Remote generation is not cancelled.")
        return {"FINISHED"}


class MUAPI_OT_ImportJob(bpy.types.Operator):
    bl_idname = "muapi.import_job"
    bl_label = "Import into Current Scene"
    bl_description = "Import the saved model at the 3D cursor in the current scene"
    bl_options = {"REGISTER", "UNDO"}
    job_id: bpy.props.StringProperty()
    file_index: bpy.props.IntProperty(name="Downloaded File", min=0, default=0)
    model_variant: bpy.props.IntProperty(name="Model in Archive", min=0, default=0)
    location: bpy.props.FloatVectorProperty(size=3)
    scale: bpy.props.FloatProperty(name="Scale", default=1.0, min=0.0001, max=10000.0)

    def invoke(self, context, event):
        self.location = context.scene.cursor.location
        record = JobManager.get().engine.records.get(self.job_id)
        self._archive_variants_by_file = {}
        if record:
            files = list(record.get("downloaded_files", {}).values())
            for index, path in enumerate(files):
                if Path(path).suffix.lower() != ".zip":
                    continue
                try:
                    from .core.archive import list_model_archive
                    self._archive_variants_by_file[index] = [Path(item).name for item in list_model_archive(path)]
                except Exception:
                    self._archive_variants_by_file[index] = []
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        layout = self.layout
        record = JobManager.get().engine.records.get(self.job_id)
        files = list(record.get("downloaded_files", {}).values()) if record else []
        layout.prop(self, "file_index")
        for index, path in enumerate(files):
            layout.label(text=f"{index}: {Path(path).name}", icon="FILE_3D" if Path(path).suffix.lower() in {
                ".glb", ".gltf", ".obj", ".fbx", ".ply", ".zip"} else "FILE")
        variants_by_file = getattr(self, "_archive_variants_by_file", {})
        variants = variants_by_file.get(self.file_index, [])
        if len(variants) > 1:
            layout.prop(self, "model_variant")
            for index, name in enumerate(variants):
                layout.label(text=f"{index}: {name}")
        layout.prop(self, "location")
        layout.prop(self, "scale")

    def execute(self, context):
        manager = JobManager.get()
        record = manager.engine.records.get(self.job_id)
        if not record or record["status"] != "complete":
            self.report({"ERROR"}, "Download the model before importing")
            return {"CANCELLED"}
        if record["application"] == "applying":
            self.report({"ERROR"}, "Previous import was interrupted. Inspect the scene and saved model before importing manually.")
            return {"CANCELLED"}
        paths = list(record["downloaded_files"].values())
        if not paths or not 0 <= self.file_index < len(paths) or not Path(paths[self.file_index]).is_file():
            self.report({"ERROR"}, "Saved model is missing. Retry the download.")
            return {"CANCELLED"}
        model_path = paths[self.file_index]
        if Path(model_path).suffix.lower() == ".zip":
            try:
                from .core.archive import resolve_model_archive
                model_path = resolve_model_archive(model_path, self.model_variant)
            except Exception as error:
                self.report({"ERROR"}, f"Could not prepare model archive: {error}")
                return {"CANCELLED"}
        if Path(model_path).suffix.lower() not in {".glb", ".gltf", ".obj", ".fbx", ".ply"}:
            self.report({"ERROR"}, "This result is not a supported standalone model")
            return {"CANCELLED"}
        before = set(bpy.data.objects)
        data_before = {name: set(getattr(bpy.data, name)) for name in
                       ("meshes", "materials", "images", "textures", "armatures", "cameras", "lights", "collections")}
        selection = list(context.selected_objects)
        active = context.view_layer.objects.active
        try:
            manager.engine.update(record, application="applying")
            from .importers import import_model
            label = (record.get("label") or "3D Result").strip()[:48]
            collection_name = f"MuAPI {label} [{self.job_id[:8]}]"
            objects = import_model(model_path, name=f"muapi_3d_{self.job_id[:12]}_{Path(model_path).stem[:32]}",
                                   collection_name=collection_name, location=self.location, scale=self.scale)
            if not objects:
                raise ValueError("Model contained no objects")
            imported_roots = [obj for obj in objects if obj.parent is None]
            for obj in context.selected_objects:
                obj.select_set(False)
            for obj in objects:
                obj.select_set(True)
            if imported_roots:
                context.view_layer.objects.active = imported_roots[0]
            manager.engine.update(record, application="applied", error=None)
        except Exception as error:
            for obj in set(bpy.data.objects) - before:
                bpy.data.objects.remove(obj, do_unlink=True)
            for name, existing in data_before.items():
                collection = getattr(bpy.data, name)
                for block in set(collection) - existing:
                    collection.remove(block, do_unlink=True)
            for obj in selection:
                obj.select_set(True)
            context.view_layer.objects.active = active
            manager.engine.update(record, application="pending", error=f"Import failed: {type(error).__name__}")
            self.report({"ERROR"}, "Import failed; saved model retained for inspection or retry")
            return {"CANCELLED"}
        return {"FINISHED"}


class MUAPI_OT_OpenJobFolder(bpy.types.Operator):
    bl_idname = "muapi.open_job_folder"
    bl_label = "Open Saved Files"
    job_id: bpy.props.StringProperty()

    def execute(self, context):
        from .utils import open_folder
        record = JobManager.get().engine.records[self.job_id]
        directory = Path(record["output_dir"]) / ("muapi_" + self.job_id)
        if not directory.is_dir():
            self.report({"ERROR"}, "No files have been saved for this job yet")
            return {"CANCELLED"}
        open_folder(str(directory))
        return {"FINISHED"}
