"""Headless entry point for inspection, catalog quotes, and approved jobs.

Example: blender -b scene.blend --python scripts/muapi_command.py -- --command inspect-scene
"""
import argparse
import importlib
import json
import sys
import time
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote


def arguments(argv):
    parser = argparse.ArgumentParser(description="Run a MuAPI command in Blender's active scene")
    parser.add_argument("--command", required=True,
                        choices=("inspect-scene", "jobs", "models", "quote", "generate", "run-recipe"))
    parser.add_argument("--lane", choices=("MODEL_3D", "IMAGE", "VIDEO", "AUDIO", "UTILITY"), default="MODEL_3D")
    parser.add_argument("--confirm", choices=("APPROVE",), help="Required to submit a generation")
    parser.add_argument("--max-cost", type=float, help="Required maximum quoted USD total; final server charges may differ")
    parser.add_argument("--recipe", help="Version 1 JSON workflow file for run-recipe")
    parser.add_argument("--timeout", type=float, default=900, help="Maximum wait for quotes and jobs, in seconds")
    return parser.parse_args(argv)


def addon_module():
    import bpy
    candidates = [name for name in bpy.context.preferences.addons.keys()
                  if name == "muapi_ai" or name.endswith(".muapi_ai")]
    if not candidates:
        raise RuntimeError("Enable MuAPI AI Studio in this Blender profile before running the command")
    return importlib.import_module(candidates[0])


def wait_for_quote(manager, timeout):
    import importlib
    import bpy
    state_for = importlib.import_module(manager.catalog.__class__.__module__).state_for
    deadline = time.monotonic() + timeout
    scene = bpy.context.scene
    while time.monotonic() < deadline:
        manager.catalog.poll()
        quote = manager.catalog.current_quote(scene)
        if quote:
            return quote
        state = state_for(scene)
        if state.message.startswith("Estimate failed:"):
            raise RuntimeError(state.message)
        time.sleep(0.05)
    raise TimeoutError("MuAPI estimate did not finish before the timeout")


def wait_for_job(manager, job_id, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        record = manager.engine.records[job_id]
        if record["status"] not in {"queued", "uploading", "submitting", "polling", "downloading"}:
            if record["status"] != "complete":
                raise RuntimeError(record.get("error") or "MuAPI job did not complete")
            return record
        time.sleep(0.1)
    manager.cancel(job_id)
    raise TimeoutError("MuAPI job is still processing; local polling was stopped")


def run(args):
    import bpy
    addon = addon_module()
    manager = addon.JobManager.get()
    scene = bpy.context.scene
    if args.command == "inspect-scene":
        return manager._mcp_scene()
    if args.command == "jobs":
        return manager._mcp_jobs()
    if args.command == "models":
        import importlib
        previous_lane = scene.muapi_props.active_tab
        scene.muapi_props.active_tab = args.lane
        catalog_ui = importlib.import_module(addon.__package__ + ".catalog_ui")
        try:
            manager.catalog.refresh(scene)
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline:
                manager.catalog.poll()
                current = catalog_ui.state_for(scene, args.lane)
                if current.message.startswith(("Loaded ", "Catalog unavailable;")):
                    if current.message.startswith("Catalog unavailable;"):
                        raise RuntimeError(current.message)
                    break
                time.sleep(0.05)
            else:
                raise TimeoutError("MuAPI catalog did not finish before the timeout")
        finally:
            scene.muapi_props.active_tab = previous_lane
        return manager._mcp_models(args.lane)
    if args.command == "run-recipe":
        if not args.recipe:
            raise ValueError("run-recipe requires --recipe PATH")
        if args.confirm != "APPROVE" or args.max_cost is None or args.max_cost < 0:
            raise ValueError("run-recipe requires --confirm APPROVE and a maximum quoted USD --max-cost")
        return execute_recipe(addon, manager, Path(args.recipe), args.max_cost, args.timeout)
    if args.command == "quote":
        if args.lane != scene.muapi_props.active_tab:
            raise ValueError("The requested lane must match the active saved Studio lane")
        result = manager._mcp_quote()
        quote = wait_for_quote(manager, args.timeout)
        return {"status": "ready", "model": quote["model"], "cost_usd": quote["cost"],
                "quote_id": quote["token"],
                "expires_in_seconds": max(0, int(300 - (time.monotonic() - quote["issued"]))),
                "message": result["status"]}
    if not args.confirm:
        raise ValueError('Generation requires the explicit --confirm APPROVE flag')
    if args.max_cost is None or args.max_cost < 0:
        raise ValueError("Generation requires --max-cost with your maximum quoted USD total")
    if args.lane != scene.muapi_props.active_tab:
        raise ValueError("The requested lane must match the active saved Studio lane")
    manager._mcp_quote()
    quote = wait_for_quote(manager, args.timeout)
    if float(quote["cost"]) > args.max_cost:
        raise ValueError(f"MuAPI quoted ${quote['cost']} USD, above the approved ${args.max_cost} USD quote ceiling")
    job = manager.catalog.generate(scene, quote["token"])
    record = wait_for_job(manager, job.job_id, args.timeout)
    return {"status": record["status"], "job_id": record["job_id"], "model": record["label"],
            "files": list(record.get("downloaded_files", {}).values()),
            "estimate": record.get("estimate"), "actual_cost": record.get("actual_cost")}


def execute_recipe(addon, manager, recipe_path, approved_cap, timeout, *, client=None,
                   output_dir=None, progress=None):
    recipe_module = importlib.import_module(addon.__package__ + ".core.recipes")
    catalog_module = importlib.import_module(addon.__package__ + ".core.catalog")
    media_module = importlib.import_module(addon.__package__ + ".core.media")
    recipe_path = Path(recipe_path).expanduser().resolve()
    recipe = recipe_module.validate_recipe(json.loads(recipe_path.read_text(encoding="utf-8")))
    cap = min(Decimal(str(approved_cap)), Decimal(str(recipe["max_cost_usd"])))
    outputs, completed = {}, []
    spent = Decimal("0")
    client = client or manager.connection()
    if output_dir is None:
        prefs_module = importlib.import_module(addon.__package__ + ".preferences")
        output_dir = prefs_module.get_output_dir()
    for step in recipe["steps"]:
        if progress:
            progress(f"Quoting step {step['id']} ({step['model']})")
        model = client.request("models/" + quote(step["model"], safe=""))
        if model.get("name") != step["model"] or not model.get("is_enabled", True) or model.get("is_coming_soon"):
            raise ValueError(f"Recipe model is not available: {step['model']}")
        if media_module.model_lane(model) not in {"MODEL_3D", "IMAGE", "VIDEO", "AUDIO", "UTILITY"}:
            raise ValueError(f"Recipe model has an unsupported workflow lane: {step['model']}")
        payload = recipe_module.resolve_references(step["parameters"], outputs)
        for field in catalog_module.fields_for(model):
            name, kind = field["name"], field["kind"]
            if kind not in {"file", "files", "image", "images"} or name not in payload:
                continue
            values = payload[name] if kind in {"files", "images"} else [payload[name]]
            normalized = []
            for source in values:
                if isinstance(source, str) and not source.startswith(("http://", "https://")) and not Path(source).is_absolute():
                    source = str((recipe_path.parent / source).resolve())
                normalized.append(source)
            payload[name] = normalized if kind in {"files", "images"} else normalized[0]
        estimate = catalog_module.prepare_estimate(client, model, payload)
        stage_cost = Decimal(estimate["cost"])
        if spent + stage_cost > cap:
            raise ValueError(f"Recipe paused before {step['id']}: cumulative estimate ${spent + stage_cost} exceeds approved quote ceiling ${cap} USD")
        if progress:
            progress(f"Running step {step['id']} at estimated ${stage_cost} USD")
        record = manager.engine.submit(estimate["endpoint"], estimate["payload"], client,
                                       output_dir, estimate["output_keys"],
                                       label=step["model"], kind=estimate["kind"], auto_import=False,
                                       estimate={"amount_usd": estimate["cost"], "quoted_at": estimate["quoted_at"]})
        record = wait_for_job(manager, record["job_id"], timeout)
        spent += stage_cost
        outputs[step["id"]] = dict(record.get("downloaded_files", {}))
        completed.append({"id": step["id"], "model": step["model"], "job_id": record["job_id"],
                          "request_id": record.get("request_id"), "files": outputs[step["id"]],
                          "estimated_cost_usd": str(stage_cost)})
    if progress:
        progress("Workflow complete")
    return {"status": "complete", "name": recipe["name"], "estimated_total_usd": str(spent),
            "approved_quote_ceiling_usd": str(cap), "steps": completed}


def main(argv=None):
    try:
        args = arguments(sys.argv[sys.argv.index("--") + 1:] if argv is None and "--" in sys.argv
                         else sys.argv[1:] if argv is None else argv)
        result = run(args)
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False, default=str))
        return 0
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)[:500]}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
