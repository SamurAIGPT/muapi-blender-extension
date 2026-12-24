"""Exercise the full HTTP lifecycle against the muapiapp wire contract."""
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from core.runtime import Client, Engine, MODEL_KEYS, scope_for


class Service:
    def __init__(self, model_bytes=b"glTF-test", suffix=".glb"):
        self.posts = []
        self.gets = []
        self.headers = []
        self.model_bytes = model_bytes
        self.suffix = suffix
        self.processing = False
        self.fail_download = False
        self.fail_job = False
        self.drop_submission = False
        self.short_download = False
        self.result_key = "outputs"
        self.catalog_models = []
        self.model_details = {}
        self.metadata_unavailable = False
        self.assets = {}
        self.result_response = None
        self.history_pages = [{"items": [], "next_cursor": None}]
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, value, status=200):
                data = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                data = self.rfile.read(int(self.headers["Content-Length"]))
                owner.posts.append((self.path, data))
                owner.headers.append(self.headers.get("Authorization"))
                if self.path.endswith("upload_file"):
                    suffix = ".mp4" if b"Content-Type: video/" in data else ".wav" if b"Content-Type: audio/" in data else ".png"
                    self.send({"url": owner.url + "/source" + suffix})
                elif self.path.endswith("/estimate-cost"):
                    name = unquote(self.path.split("/")[-2])
                    payload = json.loads(data)
                    amount = 0.2 + (0.1 if payload.get("geometry_quality") == "detailed" else 0) + (0.05 if payload.get("quad") else 0)
                    self.send({"model": name, "cost": round(amount, 6), "currency": "USD", "dynamic_pricing": True})
                elif owner.drop_submission:
                    self.close_connection = True
                else:
                    self.send({"request_id": "req-123", "status": "processing", "cost": {"amount_usd": 0.35}})

            def do_GET(self):
                owner.gets.append(self.path)
                if self.path.startswith("/api/v1/history"):
                    owner.headers.append(self.headers.get("Authorization"))
                    self.send(owner.history_pages[min(1 if "cursor=" in self.path else 0, len(owner.history_pages)-1)])
                elif self.path.startswith("/api/v1/models") or self.path == "/api/v1/account/balance":
                    if owner.metadata_unavailable:
                        self.send({}, 503)
                    elif self.path.split("?")[0] == "/api/v1/models":
                        self.send({"models": owner.catalog_models, "currency": "USD"})
                    elif self.path == "/api/v1/account/balance":
                        owner.headers.append(self.headers.get("Authorization"))
                        self.send({"balance": 12.5, "bonus_balances": {}, "currency": "USD"})
                    else:
                        model = owner.model_details.get(unquote(self.path.split("/")[-1]))
                        self.send(model or {}, 200 if model else 404)
                elif self.path.startswith("/api/v1/predictions/"):
                    owner.headers.append(self.headers.get("Authorization"))
                    if owner.fail_job:
                        self.send({"detail": {"status": "failed", "error": "failed"}}, 400)
                    elif owner.processing:
                        self.send({"id": "req-123", "status": "processing", "outputs": []})
                    elif owner.result_response is not None:
                        self.send(owner.result_response)
                    else:
                        url = owner.url + "/model" + owner.suffix
                        if owner.result_key == "output.model_url":
                            self.send({"status": "completed", "output": {"model_url": url}})
                        else:
                            self.send({owner.result_key: [url] if owner.result_key == "outputs" else url})
                elif owner.fail_download:
                    self.send({}, 503)
                else:
                    data = owner.assets.get(self.path, owner.model_bytes)
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data) + (100 if owner.short_download else 0)))
                    self.end_headers()
                    self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


def wait_for(predicate, seconds=8):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("Timed out waiting for job state")
        time.sleep(0.01)


class RuntimeTests(unittest.TestCase):
    def test_oauth_account_scope_survives_access_token_refresh(self):
        identity = "local-oauth-account-session"
        first = scope_for("https://api.example.test", "access-token-one", identity)
        refreshed = scope_for("https://api.example.test", "access-token-two", identity)
        other = scope_for("https://api.example.test", "other-token", "different-account")
        self.assertEqual(first, refreshed)
        self.assertNotEqual(first, other)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.service = Service()
        self.client = Client(self.service.url, "test-secret", timeout=1)
        self.engine = Engine(self.directory / "jobs", poll_interval=0.01)

    def tearDown(self):
        self.engine.close()
        wait_for(lambda: not self.engine.running)
        self.service.close()
        self.temp.cleanup()

    def submit(self, arguments=None):
        return self.engine.submit("meshy-6-text-to-3d", arguments or {"prompt": "a chair"},
                                  self.client, self.directory / "output", MODEL_KEYS,
                                  kind="model_3d")

    def finish(self):
        wait_for(lambda: not self.engine.running)

    def test_submit_poll_download_persist_without_credentials(self):
        record = self.submit()
        self.finish()
        self.assertEqual(record["status"], "complete")
        path = Path(next(iter(record["downloaded_files"].values())))
        self.assertEqual(path.read_bytes(), self.service.model_bytes)
        self.assertTrue(path.is_relative_to(self.directory / "output"))
        saved = (self.directory / "jobs" / (record["job_id"] + ".json")).read_text()
        self.assertNotIn("test-secret", saved)
        self.assertEqual(self.service.posts[0][0], "/api/v1/meshy-6-text-to-3d")
        self.assertTrue(all(h == "Bearer test-secret" for h in self.service.headers))

    def test_3d_download_keeps_each_supported_mesh_variant(self):
        self.service.result_response = {"outputs": [
            self.service.url + "/primary.glb", self.service.url + "/variant.obj",
            self.service.url + "/rig.fbx", self.service.url + "/points.ply"]}
        self.service.assets = {"/primary.glb": b"glb", "/variant.obj": b"obj",
                               "/rig.fbx": b"fbx", "/points.ply": b"ply"}
        record = self.submit()
        self.finish()
        self.assertEqual(record["status"], "complete")
        self.assertEqual(set(record["downloaded_files"]), {
            "outputs.0", "outputs.1", "outputs.2", "outputs.3"})
        self.assertEqual([Path(path).read_bytes() for path in record["downloaded_files"].values()],
                         [b"glb", b"obj", b"fbx", b"ply"])

    def test_image_upload_uses_same_connection_and_staged_file(self):
        source = self.directory / "image.png"
        source.write_bytes(b"image-data")
        record = self.submit({"image_url": str(source)})
        source.unlink()
        self.finish()
        self.assertEqual(record["status"], "complete")
        self.assertEqual(self.service.posts[0][0], "/api/v1/upload_file")
        self.assertIn(b"image-data", self.service.posts[0][1])
        self.assertEqual(json.loads(self.service.posts[1][1])["image_url"], self.service.url + "/source.png")

    def test_multiview_uploads_every_input(self):
        source = self.directory / "image.png"
        source.write_bytes(b"image-data")
        record = self.submit({"images_list": [str(source), str(source)]})
        self.finish()
        self.assertEqual(record["status"], "complete")
        self.assertEqual(len(self.service.posts), 3)
        self.assertEqual(len(json.loads(self.service.posts[-1][1])["images_list"]), 2)

    def test_download_failure_recovery_never_resubmits(self):
        self.service.fail_download = True
        record = self.submit()
        self.finish()
        self.assertEqual(record["status"], "error")
        self.assertEqual(record["downloaded_files"], {})
        self.assertEqual(list(self.directory.rglob("*.part")), [])
        self.service.fail_download = False
        self.engine.resume(record["job_id"], self.client)
        self.finish()
        self.assertEqual(record["status"], "complete")
        self.assertEqual(len(self.service.posts), 1)

    def test_truncated_download_is_not_published(self):
        self.service.short_download = True
        record = self.submit()
        self.finish()
        self.assertEqual(record["status"], "error")
        self.assertEqual(record["downloaded_files"], {})
        self.assertFalse(list((self.directory / "output").rglob("*.glb")))
        self.assertFalse(list((self.directory / "output").rglob("*.part")))

    def test_restart_recovers_request_without_generation(self):
        self.service.processing = True
        record = self.submit()
        wait_for(lambda: record.get("request_id") is not None)
        self.engine.close()
        self.finish()
        self.engine = Engine(self.directory / "jobs", poll_interval=0.01)
        recovered = self.engine.records[record["job_id"]]
        self.assertEqual(recovered["status"], "paused")
        self.service.processing = False
        self.engine.resume(record["job_id"], self.client)
        self.finish()
        self.assertEqual(recovered["status"], "complete")
        self.assertEqual(len(self.service.posts), 1)

    def test_wrong_account_cannot_resume(self):
        record = self.submit()
        self.finish()
        with self.assertRaisesRegex(ValueError, "original server and API key"):
            self.engine.resume(record["job_id"], Client(self.service.url, "another-key"))

    def test_unknown_submission_requires_request_id(self):
        self.service.drop_submission = True
        record = self.submit()
        self.finish()
        self.assertEqual(record["status"], "unknown")
        with self.assertRaisesRegex(ValueError, "No request ID"):
            self.engine.resume(record["job_id"], self.client)
        self.engine.resume(record["job_id"], self.client, "req-123")
        self.finish()
        self.assertEqual(record["status"], "complete")
        self.assertEqual(len(self.service.posts), 1)

    def test_backend_failed_envelope_is_terminal(self):
        self.service.fail_job = True
        record = self.submit()
        self.finish()
        self.assertEqual(record["status"], "failed")
        self.assertFalse(record["downloaded_files"])

    def test_missing_output_does_not_succeed(self):
        self.service.result_key = "unsupported"
        record = self.submit()
        self.finish()
        self.assertEqual(record["status"], "error")
        self.assertIn("no supported result URL", record["error"])

    def test_model_output_schema_supported(self):
        self.service.result_key = "model"
        record = self.submit()
        self.finish()
        self.assertEqual(record["status"], "complete")

    def test_backend_nested_output_schema_supported(self):
        self.service.result_key = "output.model_url"
        record = self.submit()
        self.finish()
        self.assertEqual(record["status"], "complete")

    def test_pause_does_not_claim_remote_cancel(self):
        self.service.processing = True
        record = self.submit()
        wait_for(lambda: record.get("request_id") is not None)
        self.engine.pause(record["job_id"])
        self.finish()
        self.assertEqual(record["status"], "paused")
        self.assertIn("Remote generation may continue", record["error"])
        self.assertEqual(len(self.service.posts), 1)


if __name__ == "__main__":
    unittest.main()
