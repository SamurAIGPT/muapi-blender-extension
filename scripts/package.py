"""Build an installable extension ZIP with runtime files at its root."""
import tomllib
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
manifest = tomllib.loads((root / "blender_manifest.toml").read_text(encoding="utf-8"))
output = root / "dist" / f"muapi-ai-{manifest['version']}.zip"
output.parent.mkdir(exist_ok=True)
files = list(root.glob("*.py")) + [root / "blender_manifest.toml"]
files.append(root / "scripts" / "muapi_command.py")
for folder in ("core", "controllers", "models"):
    files.extend((root / folder).rglob("*.py"))
with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
    for path in sorted(files):
        archive.write(path, path.relative_to(root).as_posix())
print(output)
