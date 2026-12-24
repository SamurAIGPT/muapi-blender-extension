# Missing Features (`muapi-blender-extension` vs `blender-plugin`)

Comparison of the current `muapi-blender-extension` implementation against the `blender-plugin` (`Scenario`) reference checkout.

## Summary

`muapi-blender-extension` currently implements the core durable job engine, scoped disk storage, dynamic catalog/schema forms, pre-generation USD estimates, account balance checks, multi-lane Studio (`MODEL_3D`, `IMAGE`, `VIDEO`, `AUDIO`, `UTILITY`), local preview generation (FFmpeg), local/cloud history recovery, and scene imports for GLB, glTF, OBJ, FBX, and PLY alongside image, material, world, and VSE actions.

The extension now also exports selected mesh objects to a local GLB for a model's `mesh_url` input, captures an active-camera still for image model inputs, and renders the scene frame range to MP4 for video inputs. These files enter the existing upload and estimate flow. The items below remain **not yet implemented** or partially supported.

---

## 1. Scene Captures & Mesh Export Inputs
- **Viewport / Camera Render Capture (`Render Image`)**: Active-camera still and current 3D viewport capture are implemented and assigned to the model's image input.
- **Timeline / Playblast Capture (`Render Video`)**: Rendering the scene animation range or a reduced-resolution camera animation playblast to MP4 is implemented. **Plan Orbit + Capture First Frame** builds a keyed 360° move around the selected object. **Use Camera Path JSON** applies up to 64 validated world-space waypoints, captures the opening frame into an image input, and attaches the playblast to a video input. The in-Blender camera path editor records and edits world-space waypoints from the active camera, then exports the same validated JSON format for reuse.
- **Selected Mesh Export Input**: Implemented for schema fields named `mesh_url`: select mesh objects in Object Mode, export one GLB to the configured output `inputs` folder, and use it as the selected model's uploaded input. Other model-specific mesh/file fields still require selecting a file or URL manually.

## 2. Missing Generation Lanes & Specialized Workflows
- **PBR Materials Lane**: MuAPI exposes Seed3D 3.0 Mesh to Texture in the 3D catalog, which accepts a GLB and reference photos and returns a textured GLB; Blender's GLB importer applies the returned materials. A dedicated material workflow and separately surfaced Albedo/Normal/Roughness/Metallic/AO/Height outputs are still missing, and the current API output contract does not expose these as separate files.
- **Environment / 360 HDRI Lane**: Applying an existing equirectangular image result to the scene World shader is implemented. Live MuAPI catalog inspection found no model or schema promising HDRI, skybox, or equirectangular output, so dedicated generation remains blocked on a real backend contract.
- **3D Mesh Edit & Gaussian Splat Support**: The real Seed3D 3.0 Mesh to Texture route is surfaced as a one-click catalog workflow for an exported selected GLB plus reference photos. Live catalog inspection found no geometry-edit or Gaussian-splat model/output contract; general geometry editing and `.splat`/point-cloud imports remain unsupported by MuAPI's current catalog.
- **Blockout**: A validated JSON builder for editable primitive layouts and replace/rebuild is implemented. Natural-language conversion is still missing; MuAPI exposes no scene-blockout endpoint.
- **Film Tasks**: Completed MuAPI video jobs can be assembled in creation order, or selected and ordered from a validated JSON recipe, in the VSE and exported to MP4. Assembly can create editable per-shot scenes with local video and audio strips, then reference them from the master review timeline. Recipes support trims plus `CROSS`, `GAMMA_CROSS`, and configurable `WIPE` transitions with matching audio fades. Automatic shot-scene transitions beyond those types remain missing.
- **Workflow Recipes**: Studio and the headless CLI run versioned JSON workflows with up to 20 live model steps, schema-validated parameters, downloaded-file references between steps, per-stage estimates, durable jobs, and an explicit cumulative quote ceiling. Studio now includes an in-Blender editor to add the loaded catalog model, load/edit each step from its live schema, reorder/remove steps, save a recipe JSON file, and estimate/run the saved recipe. MuAPI still determines final charges.

## 3. Scene Application & Asset Management Gaps
- **3D Result Import and Organization**: Completed results support GLB, glTF, OBJ, FBX, and PLY, including safe archive extraction and selectable multi-model archive contents. Imports can be grouped in a named MuAPI collection with cursor placement and scale controls; FBX animation is retained where provided by the file. Gaussian splats still require a real model/output contract.

## 4. UI & UX Features
- **Floating Viewport Composer**: Implemented as the MuAPI Studio popup, with Library and dynamic Catalog pages available from the 3D Viewport and VSE.
- **Prompt Helpers**: Local in-form prompt expansion and randomized style/lighting/composition details are implemented. Translation and model-backed prompt editing remain unsupported; the live catalog has no dedicated prompt-helper contract.
- **Browser Sign-In**: Public OAuth authorization-code flow with PKCE, a state-checked loopback callback, token refresh, stable account-scoped history, and local sign-out is implemented. A live account sign-in still needs a production smoke check.
- **Legacy Generation Cleanup**: Unused hard-coded image/video/audio/utility operators and their controller exports are removed. These workflows continue through the live catalog and Studio; the legacy 3D fallback remains available for older scene files.

## 5. Automation & Local MCP Server
- **Local Blender MCP Server**: Implemented as a token-protected, origin-checked loopback Streamable HTTP MCP endpoint using protocol `2025-03-26`. It supports initialize, notifications, batch messages, tool discovery, and scene/jobs/catalog inspection plus quote-then-explicit-approval generation through the shared Studio catalog and durable `Engine`. The official MCP Python client is exercised in CI; interoperability with other named client applications still needs user-facing setup checks.
- **Headless CLI Entry Point**: Implemented in `scripts/muapi_command.py` for scene/job/model inspection, estimates, approved generation, and JSON workflow recipes with a required USD quote ceiling. It requires an enabled extension and saved Studio form in the selected Blender profile.

## 6. Distribution, CI & Compatibility Tooling
- **Remote Extension Repository (`index.json`)**: A release workflow now deploys the Blender-generated static feed to GitHub Pages, after checking the release tag against the manifest version. The repository must enable GitHub Pages with the Actions source, and a matching release must be published before the public feed is live.
- **CI & Cross-Platform Native Matrix**: `.github/workflows/ci.yml` runs unit tests and packaged native Blender smoke checks on Windows, macOS, and Linux with Blender 4.2, 4.5, and 5.2. The first hosted CI results are pending.
