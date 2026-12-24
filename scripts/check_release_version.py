"""Reject GitHub releases whose tag does not match the extension manifest."""
import sys
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def matches(tag):
    manifest = tomllib.loads((ROOT / "blender_manifest.toml").read_text(encoding="utf-8"))
    return str(tag).removeprefix("v") == manifest["version"]


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or not matches(args[0]):
        print("Release tag must match blender_manifest.toml version (optional leading v).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
