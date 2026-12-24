from __future__ import annotations

import os
import tempfile
import bpy

from ..job_queue import MuapiJob, JobManager
from ..models import MuapiModel
from ..core.runtime import MODEL_KEYS


def save_blender_image_to_temp(image: bpy.types.Image) -> str | None:
    if not image:
        return None
    suffix = ".png"
    tmp_file = tempfile.NamedTemporaryFile(prefix="muapi_tmp_", suffix=suffix, delete=False)
    tmp_file.close()

    old_path = image.filepath_raw
    old_format = image.file_format

    try:
        image.filepath_raw = tmp_file.name
        image.file_format = "PNG"
        image.save()
    except Exception:
        os.remove(tmp_file.name)
        return None
    finally:
        image.filepath_raw = old_path
        image.file_format = old_format

    return tmp_file.name


class MUAPI_OT_Generate3DModel(bpy.types.Operator):
    """Generate a 3D model using MuAPI."""

    bl_idname = "muapi.generate_3d_model"
    bl_label = "Generate 3D Model"
    bl_description = "Submit a 3D model generation task to MuAPI"

    def execute(self, context: bpy.types.Context) -> set[str]:
        props = context.scene.muapi_props
        model_name = props.model_3d_model

        catalog = MuapiModel.catalog()
        model_cls = catalog.get(model_name)
        if not model_cls:
            self.report({"ERROR"}, f"Unknown model: {model_name}")
            return {"CANCELLED"}

        try:
            JobManager.connection()
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        args = {}
        if model_name in ("TripoP1TextTo3D", "TripoH31TextTo3D", "Meshy6TextTo3D"):
            if not props.model_3d_prompt.strip():
                self.report({"ERROR"}, "Enter a prompt before generating")
                return {"CANCELLED"}
            args = {
                "prompt": props.model_3d_prompt,
            }
            if model_name == "TripoP1TextTo3D":
                args["texture"] = True
            elif model_name == "TripoH31TextTo3D":
                args["texture"] = True
                args["texture_quality"] = "standard"
                args["geometry_quality"] = "standard"
            elif model_name == "Meshy6TextTo3D":
                args["mode"] = "full"
                args["topology"] = "triangle"

        elif model_name in ("TripoP1ImageTo3D", "TripoH31ImageTo3D", "Meshy6ImageTo3D"):
            if not props.model_3d_image_source:
                self.report({"ERROR"}, "Please select a Source Image for Image-to-3D")
                return {"CANCELLED"}
            temp_path = save_blender_image_to_temp(props.model_3d_image_source)
            if not temp_path:
                self.report({"ERROR"}, "Failed to save image to temporary file")
                return {"CANCELLED"}
            args = {
                "image_url": temp_path,
            }
            if model_name == "TripoP1ImageTo3D":
                args["texture"] = True
            elif model_name == "TripoH31ImageTo3D":
                args["texture"] = True
                args["texture_quality"] = "standard"
                args["geometry_quality"] = "standard"
            elif model_name == "Meshy6ImageTo3D":
                args["should_texture"] = True
                args["topology"] = "triangle"

        elif model_name in ("TripoH31MultiviewTo3D", "Meshy6MultiImageTo3D"):
            images_to_save = []
            if props.model_3d_multiview_source_1:
                images_to_save.append(props.model_3d_multiview_source_1)
            if props.model_3d_multiview_source_2:
                images_to_save.append(props.model_3d_multiview_source_2)
            if props.model_3d_multiview_source_3:
                images_to_save.append(props.model_3d_multiview_source_3)
            if props.model_3d_multiview_source_4:
                images_to_save.append(props.model_3d_multiview_source_4)

            min_req = 2 if model_name == "TripoH31MultiviewTo3D" else 1
            if len(images_to_save) < min_req:
                self.report({"ERROR"}, f"Please select at least {min_req} Multiview Images")
                return {"CANCELLED"}

            temp_paths = []
            for img in images_to_save:
                path = save_blender_image_to_temp(img)
                if not path:
                    for saved in temp_paths:
                        os.remove(saved)
                    self.report({"ERROR"}, "Could not save every input image")
                    return {"CANCELLED"}
                temp_paths.append(path)

            args = {
                "images_list": temp_paths,
            }
            if model_name == "TripoH31MultiviewTo3D":
                args["texture"] = True
                args["texture_quality"] = "standard"
                args["geometry_quality"] = "standard"
            elif model_name == "Meshy6MultiImageTo3D":
                args["should_texture"] = True
                args["topology"] = "triangle"

        job = MuapiJob(
            endpoint=model_cls.endpoint,
            arguments=args,
            label=model_cls.display_name,
            kind="model_3d",
            download_keys=MODEL_KEYS,
        )
        try:
            JobManager.get().submit(job)
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        finally:
            for value in args.values():
                for path in value if isinstance(value, list) else [value]:
                    if isinstance(path, str) and os.path.basename(path).startswith("muapi_tmp_") and os.path.isfile(path):
                        os.remove(path)
        self.report({"INFO"}, f"Submitted {model_cls.display_name} 3D model job")
        return {"FINISHED"}
