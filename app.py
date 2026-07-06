from __future__ import annotations

import os
import bpy

from .job_queue import JobManager


class MuapiSceneProperties(bpy.types.PropertyGroup):
    """
    Per-scene properties for MuAPI UI state.
    """

    active_tab: bpy.props.EnumProperty(
        name="Workflow",
        items=[
            # ("IMAGE", "Image Gen", "Generate and style images", "IMAGE_DATA", 0),
            # ("VIDEO", "Video Gen", "Generate and animate video clips", "PLAY", 1),
            # ("AUDIO", "Audio Gen", "Generate speech, sound effects, or music", "VOLUME_HIGH", 2),
            # ("UTILITY", "AI Utilities", "Upscale, face swap, or background remover", "TOOL_PEN", 3),
            ("MODEL_3D", "3D Models", "Generate 3D meshes and models", "MESH_MONKEY", 0),
        ],
        default="MODEL_3D",
    )

    # Image properties
    image_prompt: bpy.props.StringProperty(
        name="Prompt",
        description="Describe what you want to generate",
        default="A beautiful cinematic 3D render of a futuristic spaceship flying through space",
    )

    image_model: bpy.props.EnumProperty(
        name="Image Model",
        items=[
            ("FluxDevImage", "Flux.1 Dev", "Flux.1 Developer model"),
            ("FluxSchnellImage", "Flux.1 Schnell", "Flux.1 Schnell fast model"),
            ("FluxKontextT2I", "Flux Kontext T2I", "Flux Kontext text-to-image"),
            ("FluxKontextI2I", "Flux Kontext I2I", "Flux Kontext image-to-image"),
            ("HiDreamImage", "HiDream Fast", "HiDream high speed model"),
        ],
        default="FluxDevImage",
    )

    image_aspect_ratio: bpy.props.EnumProperty(
        name="Aspect Ratio",
        items=[
            ("1:1", "1:1 Square", "Square generation"),
            ("16:9", "16:9 Landscape", "Widescreen landscape"),
            ("9:16", "9:16 Portrait", "Vertical portrait"),
            ("4:3", "4:3 Landscape", "Standard landscape"),
            ("3:4", "3:4 Portrait", "Tall portrait"),
        ],
        default="1:1",
    )

    image_i2i_source: bpy.props.PointerProperty(
        name="Source Image",
        type=bpy.types.Image,
        description="Image to use as a style/structure guide",
    )

    image_swap_source: bpy.props.PointerProperty(
        name="Target Face",
        type=bpy.types.Image,
        description="The image containing the face to swap onto the source",
    )

    # Video properties
    video_prompt: bpy.props.StringProperty(
        name="Prompt",
        description="Describe the motion or subject of the video",
        default="A majestic dragon breathing fire in slow motion, photorealistic",
    )

    video_model: bpy.props.EnumProperty(
        name="Video Model",
        items=[
            ("Veo3FastT2V", "Veo 3.1 Fast T2V", "Fast text-to-video generation"),
            ("Veo3FastI2V", "Veo 3.1 Fast I2V", "Fast image-to-video generation"),
            ("Veo3T2V", "Veo 3.1 T2V", "High quality text-to-video generation"),
            ("Veo3I2V", "Veo 3.1 I2V", "High quality image-to-video generation"),
        ],
        default="Veo3FastT2V",
    )

    video_aspect_ratio: bpy.props.EnumProperty(
        name="Aspect Ratio",
        items=[
            ("16:9", "16:9 Widescreen", "Widescreen video"),
            ("9:16", "9:16 Vertical", "Vertical video"),
        ],
        default="16:9",
    )

    video_i2v_source: bpy.props.PointerProperty(
        name="Source Image",
        type=bpy.types.Image,
        description="Static image to animate",
    )

    # Audio properties
    audio_prompt: bpy.props.StringProperty(
        name="Sound/Music Prompt",
        description="Describe the sound effects, speech, or music",
        default="Lively electronic dance music with synth pads and sub bass",
    )

    audio_model: bpy.props.EnumProperty(
        name="Audio Model",
        items=[
            ("MMAudioT2A", "MMAudio v2 T2A", "Text-to-Audio/Music generation"),
            ("MMAudioV2V", "MMAudio v2 V2A", "Video-to-Audio/Foley generation"),
        ],
        default="MMAudioT2A",
    )

    audio_duration: bpy.props.IntProperty(
        name="Duration",
        description="Duration of audio track (seconds)",
        default=8,
        min=1,
        max=30,
    )

    audio_video_source: bpy.props.StringProperty(
        name="Video Path",
        description="Select local video file for sound synchronization",
        subtype="FILE_PATH",
        default="",
    )

    # Utility properties
    utility_model: bpy.props.EnumProperty(
        name="Utility",
        items=[
            ("MuapiBackgroundRemover", "Background Remover", "Remove image backgrounds"),
            ("MuapiImageUpscale", "Image Upscale", "Super-resolution image upscaling"),
            ("MuapiImageFaceSwap", "Face Swap", "Swap faces between two images"),
        ],
        default="MuapiBackgroundRemover",
    )

    utility_source: bpy.props.PointerProperty(
        name="Image to Process",
        type=bpy.types.Image,
        description="Blender image to process",
    )

    # 3D properties
    model_3d_prompt: bpy.props.StringProperty(
        name="Prompt",
        description="Describe what 3D model you want to generate",
        default="A high-quality 3D asset of a medieval knight sword, highly detailed",
    )

    model_3d_model: bpy.props.EnumProperty(
        name="3D Model",
        items=[
            ("TripoP1TextTo3D", "Tripo P1 Text-to-3D", ""),
            ("TripoP1ImageTo3D", "Tripo P1 Image-to-3D", ""),
            ("TripoH31TextTo3D", "Tripo H3.1 Text-to-3D", ""),
            ("TripoH31ImageTo3D", "Tripo H3.1 Image-to-3D", ""),
            ("TripoH31MultiviewTo3D", "Tripo H3.1 Multiview-to-3D", ""),
            ("Meshy6TextTo3D", "Meshy v6 Text-to-3D", ""),
            ("Meshy6ImageTo3D", "Meshy v6 Image-to-3D", ""),
            ("Meshy6MultiImageTo3D", "Meshy v6 Multi-Image-to-3D", ""),
        ],
        default="TripoP1TextTo3D",
    )

    model_3d_image_source: bpy.props.PointerProperty(
        name="Source Image",
        type=bpy.types.Image,
        description="Source image for Image-to-3D",
    )

    model_3d_multiview_source_1: bpy.props.PointerProperty(
        name="View 1",
        type=bpy.types.Image,
        description="Multiview image 1",
    )

    model_3d_multiview_source_2: bpy.props.PointerProperty(
        name="View 2",
        type=bpy.types.Image,
        description="Multiview image 2",
    )

    model_3d_multiview_source_3: bpy.props.PointerProperty(
        name="View 3",
        type=bpy.types.Image,
        description="Multiview image 3",
    )

    model_3d_multiview_source_4: bpy.props.PointerProperty(
        name="View 4",
        type=bpy.types.Image,
        description="Multiview image 4",
    )


class BaseMainPanel:
    """Base logic for the Main Panels."""

    def draw_content(self, layout: bpy.types.UILayout, context: bpy.types.Context) -> None:
        props = context.scene.muapi_props

        # Tab Selection Row
        row = layout.row(align=True)
        row.prop(props, "active_tab", expand=True)
        layout.separator()

        # if props.active_tab == "IMAGE":
        #     self.draw_image_tab(layout, props)
        # elif props.active_tab == "VIDEO":
        #     self.draw_video_tab(layout, props)
        # elif props.active_tab == "AUDIO":
        #     self.draw_audio_tab(layout, props)
        # elif props.active_tab == "UTILITY":
        #     self.draw_utility_tab(layout, props)
        if props.active_tab == "MODEL_3D":
            self.draw_3d_tab(layout, props)

    def draw_3d_tab(self, layout: bpy.types.UILayout, props: MuapiSceneProperties) -> None:
        box = layout.box()
        box.label(text="3D Model Generation", icon="MESH_MONKEY")
        box.prop(props, "model_3d_model")

        model_name = props.model_3d_model

        if model_name in ("TripoP1TextTo3D", "TripoH31TextTo3D", "Meshy6TextTo3D"):
            col = box.column(align=True)
            col.label(text="Prompt:")
            col.prop(props, "model_3d_prompt", text="")

        elif model_name in ("TripoP1ImageTo3D", "TripoH31ImageTo3D", "Meshy6ImageTo3D"):
            col = box.column(align=True)
            col.label(text="Prompt (Optional):")
            col.prop(props, "model_3d_prompt", text="")
            box.prop(props, "model_3d_image_source")

        elif model_name in ("TripoH31MultiviewTo3D", "Meshy6MultiImageTo3D"):
            box.label(text="Select Multiview Input Images:")
            box.prop(props, "model_3d_multiview_source_1", text="View 1")
            box.prop(props, "model_3d_multiview_source_2", text="View 2")
            box.prop(props, "model_3d_multiview_source_3", text="View 3")
            box.prop(props, "model_3d_multiview_source_4", text="View 4")

        layout.separator()
        layout.operator("muapi.generate_3d_model", icon="OUTLINER_OB_MESH")

    def draw_image_tab(self, layout: bpy.types.UILayout, props: MuapiSceneProperties) -> None:
        box = layout.box()
        box.label(text="Image Generation", icon="IMAGE_DATA")
        box.prop(props, "image_model")
        box.prop(props, "image_aspect_ratio")

        col = box.column(align=True)
        col.label(text="Prompt:")
        col.prop(props, "image_prompt", text="")

        if props.image_model == "FluxKontextI2I":
            box.prop(props, "image_i2i_source")

        layout.separator()
        layout.operator("muapi.generate_image", icon="RENDER_STILL")

    def draw_video_tab(self, layout: bpy.types.UILayout, props: MuapiSceneProperties) -> None:
        box = layout.box()
        box.label(text="Video Generation", icon="PLAY")
        box.prop(props, "video_model")
        box.prop(props, "video_aspect_ratio")

        col = box.column(align=True)
        col.label(text="Prompt:")
        col.prop(props, "video_prompt", text="")

        if props.video_model in ("Veo3FastI2V", "Veo3I2V"):
            box.prop(props, "video_i2v_source")

        layout.separator()
        layout.operator("muapi.generate_video", icon="PLAY")

    def draw_audio_tab(self, layout: bpy.types.UILayout, props: MuapiSceneProperties) -> None:
        box = layout.box()
        box.label(text="Audio & Foley", icon="VOLUME_HIGH")
        box.prop(props, "audio_model")
        box.prop(props, "audio_duration", slider=True)

        col = box.column(align=True)
        col.label(text="Prompt:")
        col.prop(props, "audio_prompt", text="")

        if props.audio_model == "MMAudioV2V":
            box.prop(props, "audio_video_source")

        layout.separator()
        layout.operator("muapi.generate_audio", icon="SOUND")

    def draw_utility_tab(self, layout: bpy.types.UILayout, props: MuapiSceneProperties) -> None:
        box = layout.box()
        box.label(text="AI Utilities", icon="TOOL_PEN")
        box.prop(props, "utility_model")

        if props.utility_model == "MuapiImageFaceSwap":
            box.prop(props, "image_i2i_source", text="Base Image")
            box.prop(props, "image_swap_source", text="Face Image")
            layout.separator()
            layout.operator("muapi.face_swap", icon="UV_SYNC_SELECT")
        elif props.utility_model == "MuapiImageUpscale":
            box.prop(props, "utility_source")
            layout.separator()
            layout.operator("muapi.upscale_image", icon="ZOOM_IN")
        elif props.utility_model == "MuapiBackgroundRemover":
            box.prop(props, "utility_source")
            layout.separator()
            layout.operator("muapi.remove_background", icon="FREE_FREE")


class MUAPI_PT_3D_MainPanel(bpy.types.Panel, BaseMainPanel):
    """Main panel in 3D Viewport sidebar."""

    bl_label = "MuAPI AI Studio"
    bl_idname = "MUAPI_PT_3D_MainPanel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MuAPI"

    def draw(self, context: bpy.types.Context) -> None:
        self.draw_content(self.layout, context)


class MUAPI_PT_VSE_MainPanel(bpy.types.Panel, BaseMainPanel):
    """Main panel in Video Sequence Editor sidebar."""

    bl_label = "MuAPI AI Studio"
    bl_idname = "MUAPI_PT_VSE_MainPanel"
    bl_space_type = "SEQUENCE_EDITOR"
    bl_region_type = "UI"
    bl_category = "MuAPI"

    def draw(self, context: bpy.types.Context) -> None:
        self.draw_content(self.layout, context)


class BaseJobsPanel:
    """Shared UI for monitoring tasks."""

    def draw_jobs(self, layout: bpy.types.UILayout) -> None:
        mgr = JobManager.get()

        if not mgr.jobs and not mgr.history:
            layout.label(text="No active jobs", icon="INFO")
            return

        # Active jobs running in background
        for job in mgr.active_jobs:
            box = layout.box()
            row = box.row()
            if job.status == "error":
                row.label(text=job.label, icon="ERROR")
            else:
                row.label(text=job.label, icon="TIME")
                row.label(text=f"{job.duration_str}")
            row = box.row()
            row.scale_y = 0.8
            row.label(text=f"{job.endpoint_short}", icon="BLANK1")
            if job.error:
                box.label(text=job.error, icon="ERROR")
            elif job.progress_message:
                box.label(text=job.progress_message)

        # Completed jobs history
        if mgr.history:
            layout.separator()
            layout.label(text="Recent Jobs:", icon="TIME")
            for job in reversed(mgr.history[-5:]):
                box = layout.box()
                row = box.row()
                icon = "CHECKMARK" if job.status == "complete" else "ERROR"
                row.label(text=job.label, icon=icon)

                row = box.row()
                row.scale_y = 0.7
                meta_parts = [job.endpoint_short]
                if job.start_time_str:
                    meta_parts.append(job.start_time_str)
                if job.duration_str:
                    meta_parts.append(f"({job.duration_str})")
                row.label(text=" · ".join(meta_parts), icon="BLANK1")
                if job.error:
                    box.label(text=job.error, icon="ERROR")

        # Open Output Folder Action Button
        layout.separator()
        layout.operator("muapi.open_output_folder", icon="FILE_FOLDER")


class MUAPI_PT_3D_JobsPanel(bpy.types.Panel, BaseJobsPanel):
    bl_label = "Active Jobs"
    bl_idname = "MUAPI_PT_3D_JobsPanel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MuAPI"
    bl_parent_id = MUAPI_PT_3D_MainPanel.bl_idname
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context: bpy.types.Context) -> None:
        self.draw_jobs(self.layout)


class MUAPI_PT_VSE_JobsPanel(bpy.types.Panel, BaseJobsPanel):
    bl_label = "Active Jobs"
    bl_idname = "MUAPI_PT_VSE_JobsPanel"
    bl_space_type = "SEQUENCE_EDITOR"
    bl_region_type = "UI"
    bl_category = "MuAPI"
    bl_parent_id = MUAPI_PT_VSE_MainPanel.bl_idname
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context: bpy.types.Context) -> None:
        self.draw_jobs(self.layout)
