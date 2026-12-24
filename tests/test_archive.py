import tempfile
import unittest
import zipfile
from pathlib import Path

from core.archive import list_model_archive, resolve_model_archive


class ModelArchiveTests(unittest.TestCase):
    def test_lists_supported_variants_in_stable_import_priority(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "outputs.zip"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("result/mesh.ply", "ply")
                package.writestr("result/rig.fbx", "fbx")
                package.writestr("result/variant.obj", "obj")
                package.writestr("result/scene.gltf", "{}")
                package.writestr("result/primary.glb", b"glb")
            models = list_model_archive(archive)
            self.assertEqual([Path(path).suffix for path in models], [".glb", ".gltf", ".fbx", ".obj", ".ply"])
            self.assertEqual(resolve_model_archive(archive, 2), models[2])
            with self.assertRaisesRegex(ValueError, "out of range"):
                resolve_model_archive(archive, 5)

    def test_rejects_archive_traversal_before_extracting(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "unsafe.zip"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("../escape.glb", b"glb")
            with self.assertRaisesRegex(ValueError, "unsafe path"):
                list_model_archive(archive)
            self.assertFalse((Path(temp).parent / "escape.glb").exists())


if __name__ == "__main__":
    unittest.main()
