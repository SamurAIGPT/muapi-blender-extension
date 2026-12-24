# MuAPI Official Blender Extension

Generate and use MuAPI 3D, image, video, and audio assets directly inside Blender using [MuAPI](https://muapi.ai).

![MuAPI Blender Extension Interface](https://cdn.muapi.ai/assets/Screenshot_2026-07-10_100938.png)
![MuAPI Blender Extension Workflow](https://cdn.muapi.ai/assets/Screenshot_2026-07-10_101309.png)

## Related Projects

- [MuAPI model playground](https://muapi.ai/playground) — Explore the image, video, and 3D-capable models available to the extension.
- [MuAPI model docs](https://muapi.ai/docs/models) — Browse model IDs and capabilities.

---

## 🚀 Quick Start

1. Download or package the addon folder into a `.zip` file (see [Installation](#installation)).
2. Install the extension in Blender (supports Blender 4.2 and up on Windows, macOS, and Linux).
3. Set your **MuAPI API Key / Token** in the addon preferences (defaults to production URL `https://api.muapi.ai`).
4. Press **`N`** in the **3D Viewport** to open the sidebar and click the **MuAPI** tab.
5. In **MuAPI Catalog**, click **Refresh Catalog**, choose a model, and click
   **Load Parameters**. Set its inputs, click **Prepare Inputs & Estimate**, then
   **Generate 3D Model** and confirm the displayed estimate.

Preferences also support **Browser Sign-In** through MuAPI's public OAuth PKCE flow. The extension opens a loopback callback on the local machine, exchanges the approved code for account tokens, and refreshes access tokens during later API use. API key authentication remains available. OAuth tokens are stored in Blender user preferences; sign out there to remove them from the extension.

### Local MCP server

Enable **Local MCP Server** in the extension preferences to expose Blender to a local MCP client. The server uses sessionless Streamable HTTP (MCP protocol `2025-03-26`) and binds only to `127.0.0.1`; reveal and copy the bearer token, then configure the client to send it as `Authorization: Bearer <token>` to the shown `/mcp` URL. Rotate the token to invalidate existing clients. The tools can inspect the active scene, jobs, and cached live catalog. Generation uses the loaded Studio model and inputs: request a quote, read the quote and expiry, then call `approve_generation` with that `quote_id` and the exact `APPROVE` value. No generation is submitted by the quote step. CI checks the connection lifecycle and tool flow with the official MCP Python Streamable HTTP client; the server still requires Blender to be running with the extension enabled.

### Headless commands

Run the bundled command script with Blender's Python option and pass its arguments after `--`:

```powershell
blender -b project.blend --python scripts/muapi_command.py -- --command inspect-scene
blender -b project.blend --python scripts/muapi_command.py -- --command models --lane IMAGE
blender -b project.blend --python scripts/muapi_command.py -- --command quote --lane MODEL_3D
blender -b project.blend --python scripts/muapi_command.py -- --command generate --lane MODEL_3D --confirm APPROVE --max-cost 0.50
```

The CLI requires the extension to be enabled in that Blender profile and reads the saved active Studio lane, loaded model, and inputs. `generate` makes a fresh server estimate and stops if the quoted cost exceeds `--max-cost`; `--confirm APPROVE` is also required. The ceiling applies to estimates; MuAPI determines the final charge. Output is one JSON result line for scripts and agents.

`run-recipe` chains up to 20 live MuAPI models sequentially. Each step names a catalog model and supplies schema parameters; a later media input can reference a downloaded file from an earlier step with `{"from_step":"concept","file_key":"outputs.0"}`. Each stage is estimated before it is submitted. The runner stops before a stage if cumulative estimates would exceed the lower of the JSON recipe budget and the CLI `--max-cost` quote ceiling. MuAPI determines final charges, which may differ from estimates. Completed jobs and assets remain in normal MuAPI history if a later stage fails.

In Blender, open **MuAPI Studio → Create → JSON Workflows**. Load a model from the live catalog, then click **Add Current Catalog Model** to add it as a recipe step. Select a step to edit its ID, model, lane, and schema-backed parameters; use **Load Selected Model Schema** when changing its model. Reorder or remove steps with the adjacent controls. For a media parameter that consumes an earlier step's downloaded output, enter a reference such as `{"from_step":"concept","file_key":"outputs.0"}`. References must point to an earlier step. Set the cumulative USD ceiling and click **Save Recipe** to write the versioned JSON file. **Estimate & Run Saved Recipe** opens the existing staged estimate and approval flow; **Choose & Run JSON** also accepts an existing recipe. Studio shows per-step estimates, progress, and downloaded outputs, and the jobs remain in the normal MuAPI history if a later stage fails.

```json
{
  "version": 1,
  "name": "Concept to 3D asset",
  "max_cost_usd": 2.0,
  "steps": [
    {"id": "concept", "model": "your-image-model", "parameters": {"prompt": "A sculptural chair"}},
    {"id": "asset", "model": "your-image-to-3d-model", "parameters": {"image_url": {"from_step": "concept", "file_key": "outputs.0"}}}
  ]
}
```

Run it with `blender -b project.blend --python scripts/muapi_command.py -- --command run-recipe --recipe workflow.json --confirm APPROVE --max-cost 2.00`. Model names and parameter keys must match the live catalog for the configured account.

### Static extension repository

To prepare a folder suitable for static hosting, run `python scripts/build_extension_repo.py` after installing Blender 4.2 or newer on `PATH`. It places the install ZIP, Blender-generated `index.json`, and browseable `index.html` in `dist/repository/`. Host that folder without changing relative paths, then add its `index.json` URL in Blender's extension repositories. The CI workflow also publishes the folder as a downloadable artifact after the compatibility matrix passes. A separate workflow deploys the feed to GitHub Pages when a release matching `blender_manifest.toml` is published, or when manually dispatched. Enable **Settings → Pages → Build and deployment → GitHub Actions** once in the repository before the first deployment; the project URL will be `https://samuraigpt.github.io/muapi-blender-extension/`.

### Dynamic models, parameters and prices

The catalog uses your configured MuAPI server's `/api/v1/models?group_of=3d` and model-detail
routes. It lists enabled 3D models, including compatible new models added to the
server. Parameters come from each model's input schema: prompts, image references,
quality, topology, PBR, polygon budgets and other supported scalar/list fields.
Optional parameters can be omitted with their **Include** checkbox; an unchecked
optional parameter is not sent as a false or empty value. Choices are searchable.

**Prepare Inputs & Estimate** exports selected Blender images, uploads them to
MuAPI, and requests `/api/v1/models/{name}/estimate-cost` with the final payload.
It does not generate an asset. **Generate** uses those exact prepared inputs and
the endpoint returned by the catalog. Estimates expire after five minutes and
cannot be reused after submission. Changes to parameters, image contents, the
selected account, or the blend file require a new estimate. The estimate is a
preview; the server determines the final charge. Jobs retain both the estimate
and actual cost when MuAPI returns it.

**Refresh Balance** reads `/api/v1/account/balance`. The UI labels it as the last
fetched balance; it is not a reservation or a guarantee that a future request can
run. Catalog and schema caches are separated by server and API key. They remain
available if catalog refresh fails. Balances and generation approvals are not
restored from disk. **Refresh Parameters** fetches a new schema explicitly;
loading cached parameters otherwise avoids discarding edits during background
refreshes.

Prompt fields support a local **Build Prompt** dialog for adding user-specified
style, lighting, composition, camera, and material details. **Randomize Prompt
Details** appends locally selected style, lighting, and composition descriptions.
These helpers edit the quoted prompt field and do not make a separate model call.

Use **Existing Presets** for the original eight text/image/multiview workflows,
including when discovery is unavailable. Existing saved scene properties remain
supported. Preset generation retains its original direct-submit behavior.

This phase supports flat schema fields, primitive lists and image references.
Models with unsupported conditional or nested forms show an error instead of
silently omitting required inputs. Output-format choices prefer standalone GLB
when a model exposes a format selector. The importer supports standalone GLB,
glTF, OBJ, FBX, and PLY files, plus ZIP results containing those model formats
and their sidecars. Each imported result is grouped in a named MuAPI collection.
Choose the downloaded variant in the import dialog, set its cursor placement and
scale, and import another variant later if needed. FBX animation is retained
when present; PLY imports as the geometry Blender's PLY importer exposes.

Completed 3D ZIP results can also be imported directly. The extension safely extracts GLB, glTF, FBX, OBJ, or PLY packages with their sidecars into the job folder, rejects unsafe paths and links, and lets you select among model variants in the import dialog. Extracted files remain available for inspection and retry.

Jobs run asynchronously in the background. Monitor them in the **Active Jobs**
sub-panel. Models are saved under your output directory in a separate folder per
job. With **Auto-Import** enabled, a result imports at the cursor position captured
when you submitted, provided the original scene is still active. Otherwise use
**Import into Current Scene** on the saved job.

Completed image, video, and audio jobs expose **Open / Play**, **Preview**, and
direct import actions in Active Jobs. Image results also offer material, camera
background, image plane, and timeline destinations. Each downloaded output has
separate actions.

### Recovery and saved jobs

- Job records survive Blender restarts. Use **Recover / Retry Download** to resume
  polling an existing request or download its result again. Recovery never submits
  another generation and requires the original server and API key.
- A submission whose response was lost is marked **unknown**. Find its request ID
  in MuAPI account history and enter it in the recovery dialog. Do not generate
  again merely because the first submission timed out.
- **Stop Local Processing** stops this client's work. It does not cancel remote
  generation or its charge. Disabling the extension stops workers after their
  current bounded network operation and preserves their records.
- Recovered jobs never auto-import. Use **Import into Current Scene** explicitly;
  **Import Again** deliberately creates another copy and supports Blender Undo.
- **Open Saved Files** opens that job's folder, including staged source images.
  Standalone GLB, glTF, OBJ, FBX, and PLY outputs are supported. Download and
  import errors remain visible with recovery actions.
- Loading a different blend file invalidates automatic scene application. A
  previous interrupted import is retained for inspection instead of replayed.

### MuAPI Studio: image, video, audio and utilities

Open **MuAPI Studio** from the sidebar and select **Image**, **Video**, **Audio**, or **Utility**. Studio loads the enabled models and their live parameter schemas from the configured MuAPI server. Fill the model's required inputs, prepare any file or Blender image inputs, request an estimate, and confirm generation. The quote is tied to the prepared input and account just like the 3D catalog. Utilities expose supported image operations such as upscaling, background removal, and face swap when the server enables those models.

Completed media is downloaded into the job folder. Each output has its own preview, open, and apply controls. Images can be opened in Blender, applied as a new material to the selected mesh, assigned to the active camera as a background, placed on a camera-facing plane, or used as an equirectangular World environment. Choose the World action only for panorama images. Video and audio can be inserted at the captured frame in the Video Sequencer; video sound is added when present. Multiple outputs remain available separately. Automatic import is available for the first output when enabled and the original scene remains active. Existing 3D submission and import workflows continue to use the same durable job records.

For compatible catalog inputs, **Render Camera Still** renders the active camera at the current frame, and **Capture Viewport** saves the current 3D View as an image reference. **Render Animation** renders the scene frame range to MP4; **Playblast** makes a reduced-resolution camera animation preview. **Plan Orbit + Capture First Frame** creates a framed 360° orbit around the selected object, assigns the first frame to an image input when the model has one, and attaches a reduced-resolution playblast to the video input. **Export Selected Mesh as GLB** exports selected mesh objects for models with a `mesh_url` input. These files are kept in the output folder's `inputs` directory and pass through the same snapshot, upload, estimate, and generation flow as manually selected files. Animation capture can take as long as a normal Blender animation render.

For a camera move with authored waypoints, use **Use Camera Path JSON** beside a video input. Camera path files use world-space locations and targets, with frame offsets starting at 0 and ending at `frames - 1`:

The **Camera Path Editor** in the same input section records the active camera and selected object's center at the current frame. Set the duration, adjust waypoint positions, targets, and interpolation in Blender, then export a validated JSON file for application and playblast capture.

```json
{
  "version": 1,
  "name": "Product reveal",
  "frames": 48,
  "keyframes": [
    {"frame": 0, "location": [4, -5, 3], "target": [0, 0, 0]},
    {"frame": 24, "location": [5, 4, 3], "target": [0, 0, 0], "interpolation": "LINEAR"},
    {"frame": 47, "location": [-4, -5, 3], "target": [0, 0, 0]}
  ]
}
```

After review and confirmation, Blender creates a camera animation, captures its opening frame for an available image input, and renders a playblast into the video input.

When the 3D catalog exposes **Seed3D 3.0 Mesh to Texture**, the **Texture Selected Mesh** shortcut loads its live schema. Export the selected mesh as GLB, add a front photo and optional views, then request a quote. MuAPI returns a textured 3D model; the extension does not fabricate individual texture-map outputs.

The Studio **Library** shows local outputs and authenticated MuAPI cloud history. Cloud history is account scoped and paginated. Recovering a cloud entry fetches the result for its existing request ID and downloads its files; it does not submit another generation. Local previews are created from downloaded files while offline. Image previews use Blender; video frame and audio waveform previews require an `ffmpeg` executable. Set its path in Preferences when it is not available on `PATH`.

In Saved Results, **Use in [lane]** loads a compatible image, video, audio, or GLB result into the currently loaded model input for the selected lane. Select the target lane and load its model first; the action then switches to Create with the file or image assigned, ready for input preparation and a fresh estimate.

Saved Results can also be organized into named folders with comma-separated tags. Folder and tag filters narrow the local library, and this metadata is stored with the durable job record.

To assemble a film from completed MuAPI video jobs, set the Saved Results **Folder** filter to the exact folder, click **Assemble Folder Videos**, and then **Export Film to MP4**. Clips are ordered by job creation time, placed consecutively from the current frame, and include their source audio when present. Enable **Create Editable Shot Scenes** to put each clip and its audio into a separate scene and reference those scenes from the master VSE timeline. Edits to the source strips in a shot scene flow through to the master timeline. Export temporarily uses the VSE and restores the scene render settings afterward.

For a chosen shot order or a separate review scene, select a JSON file in **Film Recipe JSON**. **Create Review Scene** makes a separate master timeline; **Create Editable Shot Scenes** creates a separate editable scene for each shot and automatically creates the master timeline. Use completed video `request_id` values shown in Active Jobs:

```json
{
  "title": "Product Review",
  "shots": [
    {"request_id": "muapi-request-id-one", "file_index": 0},
    {"request_id": "muapi-request-id-two", "file_index": 0, "trim_start": 12, "trim_end": 8,
     "transition_in": {"type": "WIPE", "frames": 12, "direction": "IN", "angle": 0.0,
                       "blur_width": 0.05, "transition_type": "IRIS"}}
  ]
}
```

Recipes can reference only completed video results belonging to the active MuAPI account. Optional `trim_start` and `trim_end` values cut that many frames from each end of a shot; the linked audio receives the same trims. `transition_in` supports Blender's `CROSS`, `GAMMA_CROSS`, and `WIPE` effect strips between adjacent shots, with matching audio volume fades over the same frame range. Wipes accept `direction` (`IN` or `OUT`), `angle` (from `-pi/2` to `pi/2`), `blur_width` (0 to 1), and `transition_type` (`SINGLE`, `DOUBLE`, `IRIS`, or `CLOCK`). Transition lengths must fit inside both neighboring clips. Film export includes the synchronized audio track using AAC and restores the scene's prior render settings afterward. The VSE assembly and MP4 export use those saved files and do not submit additional generations.

The **Build Blockout from JSON** action creates editable box, sphere, cylinder, cone, and plane proxies in a named collection. Enable **Replace Existing Blockout** to rebuild the collection from the selected recipe. This is a deterministic layout tool; it does not claim to parse natural-language descriptions or call a MuAPI scene-generation model.

---

## 📦 3D Generation Workflows

Generate textured 3D models from text or image prompts and import them directly as GLB models.

### Text-to-3D
Generate a textured 3D mesh from a text description.

| Model / Endpoint | Description |
|------------------|-------------|
| **Tripo P1 Text-to-3D** | Low-poly friendly, 48–20k face budget. |
| **Tripo H3.1 Text-to-3D** | High-quality text-to-3D with quad-topology options. |
| **Meshy v6 Text-to-3D** | High-detail game-ready assets from text prompts. |

### Image-to-3D
Condition 3D generation on a static Blender image texture.

| Model / Endpoint | Description |
|------------------|-------------|
| **Tripo P1 Image-to-3D** | Turns single images into 3D models. |
| **Tripo H3.1 Image-to-3D** | High-fidelity image-to-3D with quad topology option. |
| **Meshy v6 Image-to-3D** | Turns any 2D illustration or render into a 3D model. |

### Multiview-to-3D
Create a 3D mesh by supplying multiple camera angles of the same object.

| Model / Endpoint | Description |
|------------------|-------------|
| **Tripo H3.1 Multiview-to-3D** | Supports 2 to 4 input images for precise geometry. |
| **Meshy v6 Multi-Image-to-3D** | Generates consistent geometry from multi-view inputs. |

---

## 🔧 Preferences

In `Edit → Preferences → Get Extensions → MuAPI — AI Studio`:

- **API Key** — Your secure MuAPI token (required).
- **Server URL** — Server address (defaults to production `https://api.muapi.ai`).
- **Output Directory** — Location where downloaded GLB files are saved.
- **FFmpeg** — Optional executable path used to create local video frame and audio waveform previews.
- **Auto-Import** — Toggle auto-importing completed assets into the active scene.

---

## 🛠️ Requirements

- **Blender 4.2+** (supports 4.x and 5.x).
- A valid **MuAPI API Key / Token**.

---

## 📥 Installation

From the extension source directory, build the installable ZIP:

```sh
python scripts/package.py
```

Then, inside Blender:
1. Go to **Edit → Preferences... → Get Extensions**.
2. Click the arrow/menu icon in the top-right and choose **Install from Disk...**
3. Select the generated `dist/muapi-ai-<version>.zip`.
4. Enable the addon, allow **Online Access** in the top prompt, and enter your API Key.

---

## 📂 Architecture

```text
controllers/          Blender operators and logic wrappers
  __init__.py         Operator exports
  operators.py        MUAPI_OT_Generate3DModel and other operators
models/               Request schema templates
  __init__.py         Model catalog exports
  base.py             MuapiModel base structures
  model_3d.py         Tripo and Meshy 3D API parameters
  image_models.py     Flux Dev/Schnell/Kontext parameter schemas (hidden)
  video_models.py     Veo 3.1 parameter schemas (hidden)
  audio_models.py     MMAudio parameter schemas (hidden)
  utility_models.py   Upscale, BG Remover, Face Swap schemas (hidden)
__init__.py           Addon class registration and timer setups
app.py                Side panel layout drawing for View3D & VSE
job_queue.py          Blender event pump, scene guards and recovery operators
core/runtime.py       HTTP client, durable jobs, workers and atomic transfers
core/catalog.py       Model schemas, validation, price preparation and cache
catalog_ui.py         Native forms, balance, estimates and generation confirmation
preferences.py        Addon options (API key, server path, outputs)
utils.py              Legacy media helpers and Blender compatibility utilities
```

### Development checks

`python -m unittest discover -s tests -v` exercises submission, uploads, polling,
downloads, restart recovery and failure paths against a local HTTP fixture using
the muapiapp response shapes. `tests/blender_smoke.py` runs actual Blender property
registration, the eight 3D operator branches, PNG upload preparation, GLB import,
scene guards and lifecycle checks in an isolated Blender Python process. It uses
temporary job storage and a local HTTP fixture; it does not spend API credits.
Catalog checks also cover typed parameters, exact-payload estimates, account and
image-change invalidation, server-added models, cache fallback and saved form
restoration. These checks do not certify live provider behavior or every declared
Blender/OS version.

`python scripts/check_live_catalog.py` checks public live catalog/schema/estimate
responses without submitting a generation or using an account key. Its default
server is `https://api.muapi.ai`; use `--server` to check another deployment.

---

## 📄 License

GPL-3.0-or-later
