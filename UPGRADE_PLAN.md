# MuAPI Blender upgrade plan

This comparison is based on the local muapi-blender-extension, blender-plugin
(Scenario 0.14.0), and muapiapp checkouts. It is a source review, not a native
Blender or live API acceptance result.

## Direction

Build a richer MuAPI Blender client while retaining muapiapp as the service
backend. Keep the extension ID `muapi_ai`, configurable server URL, existing API
key preferences, and existing 3D workflows. Preserve the declared Blender 4.2+
support until native compatibility checks justify changing it.

Use Scenario's separation of concerns as a reference: pure API/job/storage code,
Blender main-thread integration, and optional local automation. Its service SDK,
authentication and model contracts are specific to Scenario and cannot simply
be substituted into MuAPI. Scenario also documents unresolved native/live
acceptance boundaries, so feature presence is not proof of production readiness.

## Feature comparison

| Area | Scenario checkout | MuAPI extension checkout | Upgrade |
| --- | --- | --- | --- |
| Creation | Image, video, audio, 3D, materials, environments and render workflows | Only 3D tab is enabled; image/video/audio/utility implementations exist but tabs are commented out | Restore supported lanes after validating their payloads and result handling |
| Model selection | Shared catalog and schema-driven forms | Hardcoded model enums and classes, including eight 3D choices | Fetch MuAPI catalog/schema; retain cached data and curated Blender presets |
| Controls | Schema-based parameter validation | Prompts/images exposed; several quality/topology parameters fixed in operators | Expose supported quality, topology, texture, seed and other model-specific fields |
| Pricing | Quote bound to payload and session | No generation estimate or balance UI | Read MuAPI estimate/balance; invalidate estimates when input changes |
| Jobs | Durable storage, recovery, coordinated workers and scoped delivery | Three-worker executor, memory-only jobs and 20 history records | Persist local intent, request ID, state, output paths and account/server scope |
| Files | Saved manifests and recoverable transfers | Job downloads use system temporary files | Use configured output directory, atomic downloads and independent download retry |
| Results | Library, previews and explicit application destinations | Basic job rows and completion callbacks | Searchable history, thumbnails, download/open/import actions and clear failures |
| Scene inputs | Captures, selected mesh exports, render and clip preparation | Existing Blender images supplied as references | Add viewport/render capture and supported mesh inputs |
| Scene application | Target/context guards and specialized image, mesh, material, World and media flows | Basic GLB/OBJ imports, color texture assignment, image editor and VSE helpers | Capture original destination, support explicit placement and reversible application |
| Workflows | Workflow controls and Film planning | Individual generation operators | Add reference-to-3D and render-to-video recipes, then broader workflows |
| Automation | Local MCP sharing the job runtime | No local Blender MCP | Optional local tools after the common runtime is stable |
| Delivery | Build tooling, CI, unit/native tests and update repository | Small source package and manual ZIP instructions | Reproducible ZIP, contract tests, isolated Blender checks and release process |

Source entry points: `app.py`, `controllers/operators.py`, `models/`,
`job_queue.py`, `importers.py`; Scenario's `docs/architecture/runtime.md`,
`docs/architecture/workflows-and-library.md` and
`docs/architecture/scene-inputs.md` distinguish integration from acceptance.

## Reliability issues visible in current MuAPI code

1. `JobManager` is memory-only. Restarting loses local tracking and history.
   Persist accepted request IDs and recover polling without resubmitting a paid job.
2. `_download_results` creates temporary files and suppresses transfer errors.
   `_run` can then mark the job complete without usable files. Track generation,
   download and application separately; retain recovery actions.
3. The 3D completion callback does not consult `auto_import` and reads the current
   `bpy.context.scene.cursor.location`. Switching scenes while waiting can send
   the result to a different destination. Capture scene and placement at submission
   and check their validity before application.
4. `_run` invokes `upload_file`, which reads Blender preferences and Online Access
   through helper calls. Snapshot connection settings and permission on the main
   thread; workers should receive ordinary Python data. Uploads should use the
   same captured connection as submission and polling.
5. `cancel` calls `Future.cancel()` but ignores its return value. A running worker
   can continue and later overwrite the cancellation state. Introduce cooperative
   local cancellation; do not claim it cancels remote generation or charges.
6. `reset` only drops the singleton. It does not stop existing workers or unregister
   the timer. Add explicit retirement and shutdown ownership.
7. Submission/polling use no explicit HTTP timeout; polling has a fixed two-second
   delay and no recovery policy. Add bounded I/O and backoff for safe reads. Treat
   an ambiguous paid submission as unknown, not permission to submit again.
8. The image completion callback looks up preferences with the controllers
   subpackage's `__package__`; preferences are registered under the root package.
   Centralize preference lookup before restoring the image lane.

## Preserve the muapiapp integration

The current flow is Blender -> MuAPI HTTP API -> muapiapp backend -> generation
services, then polling/download/import. Keep that flow and existing Bearer-key
authentication. The backend continues to own account scope, billing and service
execution; Blender owns scene actions and local downloaded assets.

The inspected `muapiapp/server/app/routers/api_router.py` already declares:

| API | Use in Blender |
| --- | --- |
| `GET /api/v1/models` | Supported model catalog, category filters, endpoint metadata and base pricing |
| `GET /api/v1/models/{name}` | Input/output schemas and model details |
| `POST /api/v1/models/{name}/estimate-cost` | Estimate for the exact proposed payload |
| `GET /api/v1/account/balance` | Account balance |
| `POST /api/v1/upload_file` | Existing reference upload contract |
| Existing model generation endpoints | Existing paid submission contract |
| `GET /api/v1/predictions/{id}/result` | Existing prediction polling and recovery by ID |
| `GET /api/v1/history` | Paginated history scoped to the calling identity |

Use the catalog's actual endpoint metadata rather than inventing a route from a
display name. Filter to capabilities Blender can present and import; the catalog
also includes unrelated domains. Parse output schemas and normalize result files
instead of assuming every result is `outputs.0`.

These routes exist in source; their deployed availability and individual model
contracts still need acceptance checks. Keep schema/cache fallbacks for existing
3D models when discovery is unavailable. Do not interpret a price estimate as a
reserved price or guaranteed final charge. Generation responses also expose actual
cost metadata according to the catalog contract.

Cloud history enables browsing past MuAPI jobs using the same identity. It does
not automatically provide two-way synchronization of Blender scenes, collections
or placements. That would be a separate feature with a defined backend contract.

Before implementing automatic retry of paid submissions, verify a generation
idempotency/reconciliation contract. No such guarantee was established in this
review. Do not infer one from payment or sandbox idempotency code.

## Proposed structure

```text
core/
  api.py          MuAPI transport and response normalization
  catalog.py      Remote models, schemas and local cache
  jobs.py         Job state and worker coordination
  storage.py      Durable job/history records
  transfers.py    Upload/download lifecycle
blender/
  runtime.py      Main-thread event pump and session ownership
  capture.py      Viewport, render and source preparation
  application.py  Validated import destinations and undo boundaries
ui/
  create.py       Workflow tabs and model forms
  jobs.py         Progress, errors and recovery
  library.py      Local assets and MuAPI history
mcp/              Optional later interface to the same runtime
```

Introduce this structure incrementally behind current operators. Preserve saved
scene property identifiers or provide a deliberate migration; avoid breaking
existing blend files while reorganizing Python modules.

## Build order and acceptance

1. **Reliable 3D foundation.** Central API client, immutable job context, durable
   storage, output-folder downloads, accurate status, Auto-Import behavior and
   shutdown handling. Acceptance: existing text/image/multiview flows remain
   compatible; restart recovers known requests; scene switches do not misroute
   imports; failed download retry never regenerates the asset.
2. **Catalog, parameters and costs.** Remote discovery, cached schemas, curated
   model forms, estimates and balance. Acceptance: parameter validation matches
   backend schemas; unsupported models are excluded; existing 3D defaults remain
   usable; displayed estimate matches the submitted input snapshot.
3. **Creative studio and library.** Restore image/video/audio/utilities after
   contract checks, add previews and cloud history, then controlled image/mesh/VSE
   import actions. Acceptance: users can browse an earlier MuAPI job and explicitly
   import a supported result; downloads survive restart.
4. **Blender-specific workflows.** Viewport-to-image, image-to-3D, material/World
   application, render-to-video and supported mesh editing. Gate each feature on
   actual MuAPI model inputs/outputs. PBR map generation or mesh editing cannot be
   promised solely because Blender can apply those outputs.
5. **Automation and delivery.** Optional local MCP over the same jobs, then workflow
   orchestration and update distribution. Avoid creating a separate API/job engine
   for automation.

Validation should include offline transport/schema contracts, meaningful job
recovery tests and isolated native Blender runs on the versions we claim to support.
Use backend test-key facilities where supported. Live paid generations require an
explicit test budget. Never restart production muapiapp or worker services as part
of extension development.
