"""Headless entry point for inspection, catalog quotes, and approved jobs.

Example: blender -b scene.blend --python scripts/muapi_command.py -- --command inspect-scene
"""
import argparse
import importlib
import json
import sys
import time


def arguments(argv):
    parser = argparse.ArgumentParser(description="Run a MuAPI command in Blender's active scene")
    parser.add_argument("--command", required=True,
                        choices=("inspect-scene", "jobs", "models", "quote", "generate"))
    parser.add_argument("--lane", choices=("MODEL_3D", "IMAGE", "VIDEO", "AUDIO", "UTILITY"), default="MODEL_3D")
    parser.add_argument("--confirm", choices=("APPROVE",), help="Required to submit a generation")
    parser.add_argument("--max-cost", type=float, help="Required USD spending limit; generation stops if the live quote is higher")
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
        raise ValueError("Generation requires --max-cost with your USD spending limit")
    if args.lane != scene.muapi_props.active_tab:
        raise ValueError("The requested lane must match the active saved Studio lane")
    manager._mcp_quote()
    quote = wait_for_quote(manager, args.timeout)
    if float(quote["cost"]) > args.max_cost:
        raise ValueError(f"MuAPI quoted ${quote['cost']} USD, above the approved ${args.max_cost} USD limit")
    job = manager.catalog.generate(scene, quote["token"])
    record = wait_for_job(manager, job.job_id, args.timeout)
    return {"status": record["status"], "job_id": record["job_id"], "model": record["label"],
            "files": list(record.get("downloaded_files", {}).values()),
            "estimate": record.get("estimate"), "actual_cost": record.get("actual_cost")}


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
