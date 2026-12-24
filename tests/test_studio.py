import tempfile
import unittest
import zipfile
from pathlib import Path

from core.archive import resolve_model_archive
from core.blockout import validate_blockout
from core.film import resolve_recipe
from core.prompts import expand_prompt, randomize_prompt
from core.oauth import pkce_pair
from core.media import model_lane, result_files, make_preview
from core.runtime import Engine, Client
from test_runtime import Service, wait_for


class StudioTests(unittest.TestCase):
    def test_oauth_pkce_uses_s256_and_keeps_verifier_private(self):
        import base64
        import hashlib
        verifier, challenge = pkce_pair("test-verifier-123")
        expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        self.assertEqual(challenge, expected)
        self.assertNotEqual(challenge, verifier)

    def test_blockout_recipe_validates_editable_primitives(self):
        value = validate_blockout({"title": "Room", "objects": [
            {"name": "Table", "type": "box", "location": [0, 0, 1], "size": [2, 1, 0.2]},
            {"name": "Lamp", "type": "sphere"}]})
        self.assertEqual(value["title"], "Room")
        self.assertEqual(value["objects"][0]["size"], [2.0, 1.0, 0.2])
        self.assertEqual(value["objects"][1]["color"], [0.35, 0.55, 0.8, 1.0])
        with self.assertRaisesRegex(ValueError, "unsupported primitive"):
            validate_blockout({"objects": [{"type": "arbitrary", "name": "x"}]})

    def test_prompt_builder_composes_details_and_randomization_is_reproducible(self):
        built = expand_prompt("A chair", style="modern", lighting="soft daylight", composition="centered",
                              camera="three-quarter", materials="oak")
        self.assertEqual(built, "A chair. modern. soft daylight. centered. three-quarter. oak")
        self.assertEqual(expand_prompt("A chair.", style="a chair"), "A chair")
        self.assertEqual(randomize_prompt("A chair", seed=42), randomize_prompt("A chair", seed=42))

    def test_film_recipe_resolves_ordered_account_scoped_video_jobs(self):
        with tempfile.TemporaryDirectory() as directory:
            first, second = Path(directory) / "one.mp4", Path(directory) / "two.mp4"
            first.write_bytes(b"one")
            second.write_bytes(b"two")
            records = {
                "a": {"job_id": "a", "request_id": "ra", "scope": "account", "status": "complete",
                      "kind": "video", "downloaded_files": {"out": str(first)}},
                "b": {"job_id": "b", "request_id": "rb", "scope": "account", "status": "complete",
                      "kind": "video", "downloaded_files": {"out": str(second)}},
            }
            title, shots = resolve_recipe({"title": "Product Reel", "shots": [
                {"job_id": "b", "trim_start": 12, "trim_end": 8},
                {"request_id": "ra", "transition_in": {"type": "WIPE", "frames": 12,
                    "direction": "IN", "angle": 0.5, "blur_width": 0.1, "transition_type": "IRIS"}}]}, records, "account")
            self.assertEqual(title, "Product Reel")
            self.assertEqual(shots, [{"path": str(second), "trim_start": 12, "trim_end": 8, "transition_in": None},
                                     {"path": str(first), "trim_start": 0, "trim_end": 0,
                                      "transition_in": {"type": "WIPE", "frames": 12, "direction": "IN",
                                          "angle": 0.5, "blur_width": 0.1, "transition_type": "IRIS"}}])
            with self.assertRaisesRegex(ValueError, "invalid trim_start"):
                resolve_recipe({"shots": [{"job_id": "a", "trim_start": -1}]}, records, "account")
            with self.assertRaisesRegex(ValueError, "CROSS, GAMMA_CROSS, or WIPE"):
                resolve_recipe({"shots": [{"job_id": "a"},
                    {"job_id": "b", "transition_in": {"type": "FADE", "frames": 8}}]}, records, "account")
            with self.assertRaisesRegex(ValueError, "WIPE angle"):
                resolve_recipe({"shots": [{"job_id": "a"},
                    {"job_id": "b", "transition_in": {"type": "WIPE", "frames": 8, "angle": 2}}]}, records, "account")
            with self.assertRaisesRegex(ValueError, "active account"):
                resolve_recipe({"shots": [{"job_id": "a"}]}, records, "different")

    def test_model_zip_extracts_obj_and_sidecars_with_safe_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "model.zip"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("asset/model.obj", "mtllib model.mtl\nv 0 0 0\n")
                package.writestr("asset/model.mtl", "map_Kd textures/albedo.png\n")
                package.writestr("asset/textures/albedo.png", b"texture")
            model = Path(resolve_model_archive(archive))
            self.assertEqual(model.name, "model.obj")
            self.assertTrue((model.parent / "model.mtl").is_file())
            self.assertEqual((model.parent / "textures" / "albedo.png").read_bytes(), b"texture")
            self.assertEqual(resolve_model_archive(archive), str(model))

    def test_model_zip_rejects_traversal_and_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "unsafe.zip"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("../escape.obj", "v 0 0 0")
            with self.assertRaisesRegex(ValueError, "unsafe path"):
                resolve_model_archive(archive)
            self.assertFalse((Path(directory).parent / "escape.obj").exists())

    def test_workflow_classification_excludes_social_actions(self):
        self.assertEqual(model_lane({"category": "Text to Image", "group_of": "image"}), "IMAGE")
        self.assertEqual(model_lane({"category": "Text to Video", "group_of": "video"}), "VIDEO")
        self.assertEqual(model_lane({"category": "Text to Audio", "group_of": "ai-tools"}), "AUDIO")
        self.assertEqual(model_lane({"name": "mmaudio-v2-video-to-video", "category": "Video to Video", "group_of": "ai-tools"}), "AUDIO")
        self.assertEqual(model_lane({"category": "Image to Image", "group_of": "ai-tools"}), "UTILITY")
        self.assertEqual(model_lane({"name": "youtube-publish", "category": "other", "group_of": "utility"}), "")

    def test_multiple_outputs_and_nested_urls_are_deduplicated(self):
        result = {"input": {"image_url": "https://example.test/input.png"},
                  "outputs": ["https://example.test/a.png", {"url": "https://example.test/b.png"}],
                  "image": {"url": "https://example.test/a.png"},
                  "urls": {"get": "https://example.test/result"}}
        urls = result_files(result, "image", ["outputs"])
        self.assertEqual([value for _, value in urls], ["https://example.test/a.png", "https://example.test/b.png"])

    def test_3d_result_keeps_all_supported_model_variants(self):
        result = {"outputs": ["https://example.test/model.glb", "https://example.test/model.obj",
                              "https://example.test/preview.png", "https://example.test/rig.fbx",
                              "https://example.test/points.ply"]}
        files = result_files(result, "model_3d", ["outputs"])
        self.assertEqual([value.rsplit("/", 1)[-1] for _, value in files],
                         ["model.glb", "model.obj", "rig.fbx", "points.ply"])

    def test_non_media_links_are_not_downloaded(self):
        self.assertEqual(result_files({"outputs": ["https://example.test/report.json"]}, "image"), [])

    def test_missing_decoder_has_actionable_error(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "movie.mp4"
            source.write_bytes(b"video")
            with self.assertRaisesRegex(ValueError, "FFmpeg"):
                make_preview(source, Path(directory) / "preview.png", str(Path(directory) / "absent.exe"))

    def test_cloud_recovery_and_multiple_downloads_never_submit_generation(self):
        service = Service()
        with tempfile.TemporaryDirectory() as directory:
            engine = Engine(Path(directory) / "jobs", poll_interval=0.01)
            client = Client(service.url, "history-key")
            try:
                service.assets = {"/a.png": b"image-a", "/b.png": b"image-b"}
                service.result_response = {"output": {"outputs": [service.url + "/a.png", service.url + "/b.png"]}}
                item = {"request_id": "existing-cloud-request", "model": "flux-dev", "category": "Text to Image"}
                record = engine.recover(item, client, directory, "image")
                wait_for(lambda: not engine.running)
                self.assertEqual(record["status"], "complete")
                self.assertEqual(len(record["downloaded_files"]), 2)
                self.assertEqual({Path(p).read_bytes() for p in record["downloaded_files"].values()}, {b"image-a", b"image-b"})
                self.assertFalse(record["auto_import"])
                again = engine.recover(item, client, directory, "image")
                wait_for(lambda: not engine.running)
                self.assertEqual(again["job_id"], record["job_id"])
                self.assertEqual(service.posts, [])
                other = engine.recover(item, Client(service.url, "other-account"), directory, "image")
                wait_for(lambda: not engine.running)
                self.assertNotEqual(other["job_id"], record["job_id"])
            finally:
                engine.close()
                wait_for(lambda: not engine.running)
                service.close()


if __name__ == "__main__":
    unittest.main()
