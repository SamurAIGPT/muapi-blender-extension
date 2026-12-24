"""Prepare a static Blender extension repository from the packaged MuAPI ZIP."""
import argparse
import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def build(blender="blender", repository_dir=None, *, runner=subprocess.run, package_path=None):
    manifest = tomllib.loads((ROOT / "blender_manifest.toml").read_text(encoding="utf-8"))
    package = Path(package_path).resolve() if package_path else ROOT / "dist" / f"muapi-ai-{manifest['version']}.zip"
    if not package.is_file():
        runner([sys.executable, str(ROOT / "scripts" / "package.py")], cwd=ROOT, check=True)
    if not package.is_file():
        raise FileNotFoundError(f"Extension package was not created: {package}")
    target = Path(repository_dir or ROOT / "dist" / "repository").resolve()
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(package, target / package.name)
    runner([blender, "--command", "extension", "server-generate",
            "--repo-dir", str(target), "--html"], cwd=ROOT, check=True)
    index = target / "index.json"
    data = json.loads(index.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise ValueError("Blender generated an invalid static extension index")
    if not any(item.get("id") == manifest["id"] and item.get("version") == manifest["version"]
               for item in data["data"] if isinstance(item, dict)):
        raise ValueError("Generated extension index does not include this MuAPI package")
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", default="blender", help="Blender executable with extension server-generate support")
    parser.add_argument("--repository-dir", default=str(ROOT / "dist" / "repository"))
    args = parser.parse_args(argv)
    try:
        target = build(args.blender, args.repository_dir)
    except Exception as error:
        print(f"Could not build extension repository: {error}", file=sys.stderr)
        return 1
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
