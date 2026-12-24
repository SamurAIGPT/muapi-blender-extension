import importlib.util
import json
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_extension_repo.py"
SPEC = importlib.util.spec_from_file_location("muapi_repository_test", SCRIPT)
BUILDER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILDER)


class RepositoryBuildTests(unittest.TestCase):
    def test_release_tag_must_match_manifest(self):
        release_script = SCRIPT.with_name("check_release_version.py")
        spec = importlib.util.spec_from_file_location("muapi_release_version_test", release_script)
        version_check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(version_check)
        version = tomllib.loads((version_check.ROOT / "blender_manifest.toml").read_text(encoding="utf-8"))["version"]
        self.assertTrue(version_check.matches("v" + version))
        self.assertFalse(version_check.matches("v9.9.9"))

    def test_copies_package_and_asks_blender_to_generate_index(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = root / "muapi-ai-0.1.0.zip"
            with zipfile.ZipFile(package, "w") as archive:
                archive.writestr("blender_manifest.toml", "id = 'muapi_ai'")
            repository = root / "repository"
            calls = []

            def runner(command, **kwargs):
                calls.append((command, kwargs))
                (repository / "index.json").write_text(json.dumps({"version": "v1", "data": [
                    {"id": "muapi_ai", "version": "0.1.0"}]}), encoding="utf-8")

            built = BUILDER.build(repository_dir=repository, runner=runner, package_path=package)
            self.assertTrue((built / package.name).is_file())
            self.assertEqual(json.loads((built / "index.json").read_text())["version"], "v1")
            self.assertIn("server-generate", calls[0][0])
            self.assertIn("--html", calls[0][0])


if __name__ == "__main__":
    unittest.main()
