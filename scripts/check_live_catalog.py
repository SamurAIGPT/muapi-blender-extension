"""Check public MuAPI catalog/schema/estimate contracts without generating assets."""
import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.catalog import fields_for, filter_models, prepare_estimate
from core.runtime import Client

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--server", default="https://api.muapi.ai")
args = parser.parse_args()
client = Client(args.server, "", timeout=20)
models = filter_models(client.request("models?group_of=3d"))
if not models:
    raise SystemExit("No supported 3D models returned")


def inspect(model):
    detail = client.request("models/" + quote(model["name"], safe=""))
    fields = fields_for(detail)
    return detail, len(fields)


with ThreadPoolExecutor(max_workers=4) as executor:
    details = list(executor.map(inspect, models))
print(f"Validated live schemas for {len(details)} available 3D models")
lookup = {model["name"]: model for model, _ in details}
model = lookup.get("tripo3d-h31-text-to-3d")
if model:
    standard = prepare_estimate(client, model, {"prompt": "A wooden chair", "texture": True,
                                               "geometry_quality": "standard", "quad": False})
    detailed = prepare_estimate(client, model, {"prompt": "A wooden chair", "texture": True,
                                               "geometry_quality": "detailed", "quad": True})
    print(f"Live estimates: standard ${standard['cost']} USD; detailed quad ${detailed['cost']} USD")
print("Only public metadata and estimate endpoints were called; no generation was submitted")
