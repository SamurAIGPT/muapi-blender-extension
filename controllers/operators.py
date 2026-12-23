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


class MUAPI_OT_GenerateImage(bpy.types.Operator):
    """Generate an image using MuAPI."""

    bl_idname = "muapi.generate_image"
    bl_label = "Generate Image"
    bl_description = "Submit an image generation task to MuAPI"

    def execute(self, context: bpy.types.Context) -> set[str]:
        props = context.scene.muapi_props
        model_name = props.image_model

        catalog = MuapiModel.catalog()
        model_cls = catalog.get(model_name)
        if not model_cls:
            self.report({"ERROR"}, f"Unknown model: {model_name}")
            return {"CANCELLED"}

        args = {}
        if model_name in ("FluxDevImage", "FluxSchnellImage", "HiDreamImage"):
            width, height = 1024, 1024
            ar = props.image_aspect_ratio
            if ar == "16:9":
                width, height = 1344, 768
            elif ar == "9:16":
                width, height = 768, 1344
            elif ar == "4:3":
                width, height = 1152, 864
            elif ar == "3:4":
                width, height = 864, 1152

            args = {
                "prompt": props.image_prompt,
                "width": width,
                "height": height,
                "num_images": 1,
            }
        elif model_name == "FluxKontextT2I":
            args = {
                "prompt": props.image_prompt,
                "aspect_ratio": props.image_aspect_ratio,
                "num_images": 1,
            }
        elif model_name == "FluxKontextI2I":
            if not props.image_i2i_source:
                self.report({"ERROR"}, "Please select a Source Image for Kontext I2I")
                return {"CANCELLED"}
            temp_path = save_blender_image_to_temp(props.image_i2i_source)
            if not temp_path:
                self.report({"ERROR"}, "Failed to save source image to temporary file")
                return {"CANCELLED"}
            args = {
                "prompt": props.image_prompt,
                "images_list": [temp_path],
                "aspect_ratio": props.image_aspect_ratio,
                "num_images": 1,
            }

        def on_complete(job: MuapiJob):
            if job.status == "complete" and job.result:
                local_path = (
                    job.downloaded_files.get("outputs.0")
                    or job.downloaded_files.get("images.0.url")
                    or job.downloaded_files.get("url")
                )
                if local_path and os.path.exists(local_path):
                    from ..importers import import_image_to_editor, apply_texture_to_object

                    img = import_image_to_editor(local_path, name=f"muapi_{job.job_id}")
                    # Apply to selected object material if auto import is enabled
                    from ..preferences import get_auto_import
                    if get_auto_import() and bpy.context.active_object:
                        apply_texture_to_object(bpy.context.active_object, img)
                        print("MuAPI: Auto-applied generated texture to selected object")
                else:
                    print("MuAPI: No output image file downloaded")

        job = MuapiJob(
            endpoint=model_cls.endpoint,
            arguments=args,
            on_complete=on_complete,
            label=model_cls.display_name,
            download_keys=["outputs.0", "images.0.url", "url"],
        )

        JobManager.get().submit(job)
        self.report({"INFO"}, f"Submitted {model_cls.display_name} image job")
        return {"FINISHED"}


class MUAPI_OT_GenerateVideo(bpy.types.Operator):
    """Generate a video using MuAPI."""

    bl_idname = "muapi.generate_video"
    bl_label = "Generate Video"
    bl_description = "Submit a video generation task to MuAPI"

    def execute(self, context: bpy.types.Context) -> set[str]:
        props = context.scene.muapi_props
        model_name = props.video_model

        catalog = MuapiModel.catalog()
        model_cls = catalog.get(model_name)
        if not model_cls:
            self.report({"ERROR"}, f"Unknown model: {model_name}")
            return {"CANCELLED"}

        args = {}
        if model_name in ("Veo3FastT2V", "Veo3T2V"):
            args = {
                "prompt": props.video_prompt,
                "aspect_ratio": props.video_aspect_ratio,
            }
        elif model_name in ("Veo3FastI2V", "Veo3I2V"):
            if not props.video_i2v_source:
                self.report({"ERROR"}, "Please select a Source Image for Image-to-Video")
                return {"CANCELLED"}
            temp_path = save_blender_image_to_temp(props.video_i2v_source)
            if not temp_path:
                self.report({"ERROR"}, "Failed to save source image to temporary file")
                return {"CANCELLED"}
            args = {
                "prompt": props.video_prompt,
                "images_list": [temp_path],
                "aspect_ratio": props.video_aspect_ratio,
            }

        def on_complete(job: MuapiJob):
            if job.status == "complete" and job.result:
                local_path = (
                    job.downloaded_files.get("outputs.0")
                    or job.downloaded_files.get("video.url")
                    or job.downloaded_files.get("url")
                )
                if local_path and os.path.exists(local_path):
                    from ..importers import add_video_to_vse

                    add_video_to_vse(local_path, name=f"muapi_{job.job_id}")
                    print("MuAPI: Successfully imported video to VSE")
                else:
                    print("MuAPI: No output video file downloaded")

        job = MuapiJob(
            endpoint=model_cls.endpoint,
            arguments=args,
            on_complete=on_complete,
            label=model_cls.display_name,
            download_keys=["outputs.0", "video.url", "url"],
        )

        JobManager.get().submit(job)
        self.report({"INFO"}, f"Submitted {model_cls.display_name} video job")
        return {"FINISHED"}


class MUAPI_OT_GenerateAudio(bpy.types.Operator):
    """Generate audio using MuAPI."""

    bl_idname = "muapi.generate_audio"
    bl_label = "Generate Audio"
    bl_description = "Submit an audio generation task to MuAPI"

    def execute(self, context: bpy.types.Context) -> set[str]:
        props = context.scene.muapi_props
        model_name = props.audio_model

        catalog = MuapiModel.catalog()
        model_cls = catalog.get(model_name)
        if not model_cls:
            self.report({"ERROR"}, f"Unknown model: {model_name}")
            return {"CANCELLED"}

        args = {}
        if model_name == "MMAudioT2A":
            args = {
                "prompt": props.audio_prompt,
                "duration": props.audio_duration,
            }
        elif model_name == "MMAudioV2V":
            if not props.audio_video_source or not os.path.exists(props.audio_video_source):
                self.report({"ERROR"}, "Please select a valid local video file path for MMAudio V2V")
                return {"CANCELLED"}
            args = {
                "prompt": props.audio_prompt,
                "video_url": props.audio_video_source,
                "duration": props.audio_duration,
            }

        def on_complete(job: MuapiJob):
            if job.status == "complete" and job.result:
                local_path = (
                    job.downloaded_files.get("outputs.0")
                    or job.downloaded_files.get("audio.url")
                    or job.downloaded_files.get("url")
                )
                if local_path and os.path.exists(local_path):
                    from ..importers import add_audio_to_vse

                    add_audio_to_vse(local_path, name=f"muapi_{job.job_id}")
                    print("MuAPI: Successfully imported audio to VSE")
                else:
                    print("MuAPI: No output audio file downloaded")

        job = MuapiJob(
            endpoint=model_cls.endpoint,
            arguments=args,
            on_complete=on_complete,
            label=model_cls.display_name,
            download_keys=["outputs.0", "audio.url", "url"],
        )

        JobManager.get().submit(job)
        self.report({"INFO"}, f"Submitted {model_cls.display_name} audio job")
        return {"FINISHED"}


class MUAPI_OT_RemoveBackground(bpy.types.Operator):
    """Remove background from an image using MuAPI."""

    bl_idname = "muapi.remove_background"
    bl_label = "Remove Background"
    bl_description = "Remove the background of selected Blender image"

    def execute(self, context: bpy.types.Context) -> set[str]:
        props = context.scene.muapi_props
        if not props.utility_source:
            self.report({"ERROR"}, "Please select an Image to process")
            return {"CANCELLED"}

        temp_path = save_blender_image_to_temp(props.utility_source)
        if not temp_path:
            self.report({"ERROR"}, "Failed to save image to temporary file")
            return {"CANCELLED"}

        args = {
            "image_url": temp_path,
        }

        def on_complete(job: MuapiJob):
            if job.status == "complete" and job.result:
                local_path = (
                    job.downloaded_files.get("outputs.0")
                    or job.downloaded_files.get("url")
                    or job.downloaded_files.get("image.url")
                )
                if local_path and os.path.exists(local_path):
                    from ..importers import import_image_to_editor

                    import_image_to_editor(local_path, name=f"muapi_nobg_{job.job_id}")
                    print("MuAPI: Imported background removed image")
                else:
                    print("MuAPI: No downloaded file path found")

        job = MuapiJob(
            endpoint="ai-background-remover",
            arguments=args,
            on_complete=on_complete,
            label="Background Remover",
            download_keys=["outputs.0", "url"],
        )

        JobManager.get().submit(job)
        self.report({"INFO"}, "Submitted Background Remover job")
        return {"FINISHED"}


class MUAPI_OT_UpscaleImage(bpy.types.Operator):
    """Upscale an image using MuAPI."""

    bl_idname = "muapi.upscale_image"
    bl_label = "Upscale Image"
    bl_description = "Upscale the selected Blender image"

    def execute(self, context: bpy.types.Context) -> set[str]:
        props = context.scene.muapi_props
        if not props.utility_source:
            self.report({"ERROR"}, "Please select an Image to process")
            return {"CANCELLED"}

        temp_path = save_blender_image_to_temp(props.utility_source)
        if not temp_path:
            self.report({"ERROR"}, "Failed to save image to temporary file")
            return {"CANCELLED"}

        args = {
            "image_url": temp_path,
        }

        def on_complete(job: MuapiJob):
            if job.status == "complete" and job.result:
                local_path = (
                    job.downloaded_files.get("outputs.0")
                    or job.downloaded_files.get("url")
                    or job.downloaded_files.get("image.url")
                )
                if local_path and os.path.exists(local_path):
                    from ..importers import import_image_to_editor

                    import_image_to_editor(local_path, name=f"muapi_upscale_{job.job_id}")
                    print("MuAPI: Imported upscaled image")
                else:
                    print("MuAPI: No downloaded file path found")

        job = MuapiJob(
            endpoint="ai-image-upscale",
            arguments=args,
            on_complete=on_complete,
            label="Image Upscale",
            download_keys=["outputs.0", "url"],
        )

        JobManager.get().submit(job)
        self.report({"INFO"}, "Submitted Image Upscale job")
        return {"FINISHED"}


class MUAPI_OT_FaceSwap(bpy.types.Operator):
    """Swap faces between base image and target face image."""

    bl_idname = "muapi.face_swap"
    bl_label = "Face Swap"
    bl_description = "Swap face on selected image with a swap face image"

    def execute(self, context: bpy.types.Context) -> set[str]:
        props = context.scene.muapi_props
        if not props.image_i2i_source or not props.image_swap_source:
            self.report({"ERROR"}, "Please select both a Source Image and a Swap Face Image")
            return {"CANCELLED"}

        temp_base = save_blender_image_to_temp(props.image_i2i_source)
        temp_swap = save_blender_image_to_temp(props.image_swap_source)
        if not temp_base or not temp_swap:
            self.report({"ERROR"}, "Failed to save images to temporary files")
            return {"CANCELLED"}

        args = {
            "image_url": temp_base,
            "swap_url": temp_swap,
            "target_index": 0,
        }

        def on_complete(job: MuapiJob):
            if job.status == "complete" and job.result:
                local_path = (
                    job.downloaded_files.get("outputs.0")
                    or job.downloaded_files.get("url")
                    or job.downloaded_files.get("image.url")
                )
                if local_path and os.path.exists(local_path):
                    from ..importers import import_image_to_editor

                    import_image_to_editor(local_path, name=f"muapi_faceswap_{job.job_id}")
                    print("MuAPI: Imported face swapped image")
                else:
                    print("MuAPI: No downloaded file path found")

        job = MuapiJob(
            endpoint="ai-image-face-swap",
            arguments=args,
            on_complete=on_complete,
            label="Face Swap",
            download_keys=["outputs.0", "url"],
        )

        JobManager.get().submit(job)
        self.report({"INFO"}, "Submitted Face Swap job")
        return {"FINISHED"}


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
