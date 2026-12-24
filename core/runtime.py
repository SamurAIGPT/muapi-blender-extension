"""Durable MuAPI jobs. Workers never read or mutate Blender state."""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import queue
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from .media import result_files, EXTENSIONS

ACTIVE = {"queued", "uploading", "submitting", "polling", "downloading"}
MODEL_KEYS = ["output.model_url", "outputs.0", "model", "model_url", "model_glb.url", "url"]


def scope_for(server, key, identity=None):
    return hashlib.sha256((server.rstrip("/") + "\0" + (identity or key)).encode()).hexdigest()


class Stopped(Exception):
    pass


class ApiError(Exception):
    def __init__(self, code, failed=False):
        self.code = code
        self.failed = failed
        super().__init__(f"MuAPI HTTP {code}")


class Client:
    def __init__(self, server, key, timeout=30, scope_identity=None):
        self.server = server.rstrip("/")
        self.key = key
        self.timeout = timeout
        self.scope_identity = scope_identity

    def request(self, path, payload=None, *, body=None, content_type=None):
        headers = {"Authorization": f"Bearer {self.key}"}
        if payload is not None:
            body = json.dumps(payload).encode()
            content_type = "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        req = urllib.request.Request(self.server + "/api/v1/" + path.lstrip("/"),
                                     data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            # Do not echo response bodies, credentials or signed URLs into UI/logs.
            failed = False
            try:
                failed = json.load(error).get("detail", {}).get("status") == "failed"
            except (ValueError, AttributeError):
                pass
            raise ApiError(error.code, failed) from None

    def upload(self, path):
        boundary = uuid.uuid4().hex
        name = Path(path).name.replace('"', '').replace('\r', '').replace('\n', '')
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                f'filename="{name}"\r\nContent-Type: {mime}\r\n\r\n').encode()
        body += Path(path).read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        result = self.request("upload_file", body=body,
                              content_type=f"multipart/form-data; boundary={boundary}")
        url = result.get("url")
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            raise ValueError("Upload did not return a file URL")
        return url


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()

    def save(self, record):
        with self.lock:
            path = self.directory / (record["job_id"] + ".json")
            temporary = path.with_suffix(".tmp")
            with temporary.open("w", encoding="utf-8") as stream:
                json.dump(record, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)

    def load(self):
        records = []
        for path in self.directory.glob("*.json"):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                if record.get("version") == 1 and record.get("job_id") == path.stem:
                    records.append(record)
            except (OSError, ValueError):
                # Keep a damaged record for inspection; do not replay it.
                continue
        return records


def extract(data, key):
    for part in key.split("."):
        try:
            data = data[int(part)] if isinstance(data, list) else data[part]
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    if isinstance(data, dict):
        data = data.get("url")
    return data if isinstance(data, str) and data.startswith(("https://", "http://")) else None


class Engine:
    def __init__(self, directory, *, poll_interval=2, timeout=30):
        self.store = Store(directory)
        self.records = {r["job_id"]: r for r in self.store.load()}
        self.events = queue.Queue()
        self.executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="muapi")
        self.running = {}
        self.lock = threading.RLock()
        self.closed = False
        self.poll_interval = poll_interval
        self.timeout = timeout
        for record in self.records.values():
            if record["status"] in ACTIVE:
                record["status"] = "paused" if record.get("request_id") or record.get("result") else "unknown"
                record["error"] = "Interrupted. Resume a known request; never resubmit an uncertain generation."
                self.store.save(record)

    def update(self, record, **changes):
        with self.lock:
            record.update(changes, updated=time.time())
            self.store.save(record)

    def submit(self, endpoint, arguments, client, output_dir, download_keys, *, label="", kind="media", auto_import=False, estimate=None):
        record = dict(version=1, job_id=uuid.uuid4().hex, endpoint=endpoint,
                      arguments=arguments, server=client.server,
                      scope=scope_for(client.server, client.key, client.scope_identity), output_dir=str(Path(output_dir).resolve()),
                      download_keys=download_keys, label=label or endpoint, kind=kind,
                      status="queued", request_id=None, result=None, downloaded_files={},
                      error=None, application="pending", auto_import=auto_import, estimate=estimate, actual_cost=None,
                      created=time.time(), updated=time.time())
        with self.lock:
            if self.closed:
                raise RuntimeError("MuAPI is shutting down")
            inputs = Path(record["output_dir"]) / ("muapi_" + record["job_id"]) / "inputs"
            def stage(value):
                if isinstance(value, list):
                    return [stage(item) for item in value]
                if isinstance(value, str) and not value.startswith(("https://", "http://")):
                    source = Path(value)
                    if not source.is_file():
                        raise ValueError("An input file is missing")
                    inputs.mkdir(parents=True, exist_ok=True)
                    target = inputs / (uuid.uuid4().hex + source.suffix)
                    shutil.copyfile(source, target)
                    return str(target)
                return value
            record["arguments"] = {k: stage(v) if k in {"image_url", "images_list", "video_url", "audio_url"} else v
                                   for k, v in arguments.items()}
            self.store.save(record)  # Durable intent before any network operation.
            self.records[record["job_id"]] = record
            self._start(record, client, submit=True)
        return record

    def resume(self, job_id, client, request_id=None):
        with self.lock:
            record = self.records[job_id]
            if scope_for(client.server, client.key, client.scope_identity) != record["scope"]:
                raise ValueError("Select the original server and API key to recover this job")
            if job_id in self.running or self.closed:
                raise ValueError("Job is still stopping or running")
            if request_id:
                if record.get("request_id") or record.get("result"):
                    raise ValueError("This job already has a request ID or result")
                self.update(record, request_id=request_id.strip())
            if not record.get("request_id") and record.get("result") is None:
                raise ValueError("No request ID. Find the request in MuAPI history before recovery")
            self.update(record, status="queued", error=None, auto_import=False,
                        result=None if record.get("request_id") else record.get("result"))
            self._start(record, client, submit=False)

    def recover(self, item, client, output_dir, kind):
        """Adopt an existing cloud request; this path never submits generation."""
        request_id = str(item.get("request_id") or "").strip()
        if not request_id or kind not in EXTENSIONS:
            raise ValueError("This history entry is not a supported media request")
        scope = scope_for(client.server, client.key, client.scope_identity)
        with self.lock:
            existing = next((r for r in self.records.values() if r.get("scope") == scope and r.get("request_id") == request_id), None)
            if existing:
                if existing["job_id"] not in self.running:
                    self.resume(existing["job_id"], client)
                return existing
            if self.closed:
                raise ValueError("MuAPI is shutting down")
            record = dict(version=1, job_id=uuid.uuid4().hex, endpoint=item.get("model") or "cloud-history",
                          arguments={}, label=item.get("model") or request_id, kind=kind,
                          server=client.server, scope=scope, output_dir=str(Path(output_dir).resolve()),
                          download_keys=MODEL_KEYS if kind == "model_3d" else [], status="queued",
                          request_id=request_id, result=None, downloaded_files={}, error=None,
                          application="pending", auto_import=False, estimate=None, actual_cost=None,
                          created=time.time(), updated=time.time(), remote_created_at=item.get("created_at"))
            self.store.save(record)
            self.records[record["job_id"]] = record
            self._start(record, client, submit=False)
            return record

    def _start(self, record, client, submit):
        stop = threading.Event()
        self.running[record["job_id"]] = stop
        self.executor.submit(self._run, record, client, stop, submit)

    def pause(self, job_id):
        with self.lock:
            stop = self.running.get(job_id)
            if stop:
                stop.set()

    def close(self):
        with self.lock:
            self.closed = True
            for stop in self.running.values():
                stop.set()
        # Workers finish bounded I/O and persist their final state without bpy.
        self.executor.shutdown(wait=False)

    @staticmethod
    def check(stop):
        if stop.is_set():
            raise Stopped()

    def _run(self, record, client, stop, submit):
        try:
            self.check(stop)
            if submit:
                self.update(record, status="uploading")
                def prepare(value):
                    self.check(stop)
                    if isinstance(value, list):
                        return [prepare(item) for item in value]
                    if isinstance(value, str) and not value.startswith(("https://", "http://")) and Path(value).is_file():
                        return client.upload(value)
                    return value
                # Only file-bearing fields may be interpreted as filesystem paths.
                args = {k: prepare(v) if k in {"image_url", "images_list", "video_url", "audio_url"} else v
                        for k, v in record["arguments"].items()}
                self.check(stop)
                self.update(record, status="submitting")
                result = client.request(record["endpoint"], args)  # Never retry POST.
                if isinstance(result, dict) and isinstance(result.get("cost"), dict):
                    self.update(record, actual_cost=result["cost"])
                request_id = result.get("request_id") if isinstance(result, dict) else None
                if request_id:
                    self.update(record, request_id=str(request_id), status="polling")
                else:
                    self.update(record, result=result, status="downloading")
            if record.get("result") is None:
                self.update(record, status="polling")
                failures = 0
                while True:
                    self.check(stop)
                    try:
                        result = client.request("predictions/" + urllib.parse.quote(record["request_id"], safe="") + "/result")
                        failures = 0
                    except (ApiError, OSError) as error:
                        if isinstance(error, ApiError) and error.failed:
                            self.update(record, status="failed", error="Generation failed on MuAPI; inspect the request in your account")
                            return
                        failures += 1
                        if failures >= 5 or isinstance(error, ApiError) and error.code not in {408, 429, 500, 502, 503, 504}:
                            raise
                        if stop.wait(min(30, self.poll_interval * 2 ** failures)):
                            raise Stopped()
                        continue
                    status = str(result.get("status", "completed")).lower() if isinstance(result, dict) else "completed"
                    if status in {"failed", "error", "cancelled"}:
                        self.update(record, status="failed", error="Generation failed on MuAPI; inspect the request in your account")
                        return
                    if status in {"completed", "complete", "succeeded", "success"}:
                        if isinstance(result, dict) and isinstance(result.get("cost"), dict):
                            self.update(record, actual_cost=result["cost"])
                        self.update(record, result=result, status="downloading")
                        break
                    if stop.wait(self.poll_interval):
                        raise Stopped()
            self.check(stop)
            self.update(record, status="downloading")
            self._download(record, client, stop)
            self.check(stop)
            self.update(record, status="complete", error=None)
        except Stopped:
            uncertain = record["status"] == "submitting" and not record.get("request_id")
            self.update(record, status="unknown" if uncertain else "paused",
                        auto_import=False, error="Local processing stopped. Remote generation may continue and incur charges.")
        except Exception as error:
            uncertain = record["status"] == "submitting" and not record.get("request_id")
            message = str(error) if isinstance(error, (ApiError, ValueError)) else type(error).__name__
            self.update(record, status="unknown" if uncertain else "error", error=message)
        finally:
            with self.lock:
                self.running.pop(record["job_id"], None)
                self.events.put(record["job_id"])

    def _download(self, record, client, stop):
        urls = result_files(record["result"], record["kind"], record["download_keys"])
        if not urls:
            raise ValueError("MuAPI returned no supported result URL; the result is saved for recovery")
        directory = Path(record["output_dir"]) / ("muapi_" + record["job_id"])
        directory.mkdir(parents=True, exist_ok=True)
        for index, (key, url) in enumerate(urls):
            self.check(stop)
            suffix = Path(urllib.parse.urlsplit(url).path).suffix.lower()
            target = directory / ("model" + suffix if record["kind"] == "model_3d" else f"result_{index:02d}{suffix}")
            partial = target.with_suffix(target.suffix + ".part")
            try:
                with urllib.request.urlopen(url, timeout=client.timeout) as response, partial.open("wb") as stream:
                    size = 0
                    while True:
                        self.check(stop)
                        chunk = response.read(1024 * 256)
                        if not chunk:
                            break
                        stream.write(chunk)
                        size += len(chunk)
                    expected = response.headers.get("Content-Length")
                    if not size or expected and size != int(expected):
                        raise ValueError("Incomplete result download; retry download without generating again")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(partial, target)
                self.update(record, downloaded_files={**record["downloaded_files"], key: str(target)})
            finally:
                partial.unlink(missing_ok=True)
