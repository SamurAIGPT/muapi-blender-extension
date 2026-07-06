from __future__ import annotations

import tempfile
import time
import traceback
import uuid
import urllib.request
import urllib.error
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import bpy

from .utils import requires_internet_access

_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="muapi")


def _format_error(e: Exception) -> str:
    error_type = type(e).__name__
    msg = str(e)

    if isinstance(e, urllib.error.HTTPError):
        try:
            body = json.loads(e.read().decode("utf-8"))
            if isinstance(body, dict):
                detail = body.get("detail")
                if isinstance(detail, dict):
                    err_msg = detail.get("error") or detail.get("msg")
                    if err_msg:
                        return f"HTTP {e.code}: {err_msg}"
                elif isinstance(detail, str):
                    return f"HTTP {e.code}: {detail}"
            return f"HTTP {e.code}: {body}"
        except Exception:
            return f"HTTP {e.code}: {msg}"

    return f"{error_type}: {msg}"


class MuapiJob:
    """
    Tracks a single MuAPI request running in a background thread.
    """

    def __init__(
        self,
        endpoint: str,
        arguments: dict[str, Any],
        on_complete: Callable[["MuapiJob"], None],
        *,
        job_id: str | None = None,
        label: str = "",
        download_keys: list[str] | None = None,
    ) -> None:
        self.job_id = job_id or uuid.uuid4().hex[:12]
        self.endpoint = endpoint
        self.arguments = arguments
        self.on_complete = on_complete
        self.label = label or endpoint
        self.download_keys = download_keys or []

        self.status: str = "pending"  # pending | running | complete | error
        self.progress: float = 0.0
        self.progress_message: str = ""
        self.result: dict[str, Any] | None = None
        self.downloaded_files: dict[str, str] = {}  # key → local path
        self.error: str | None = None
        self.request_id: str | None = None
        self.start_time: float | None = None
        self.end_time: float | None = None
        self._future = None
        self._api_key: str | None = None
        self._server_url: str = "https://api.muapi.ai"

    @requires_internet_access
    def submit(self) -> None:
        from .preferences import get_api_key, get_server_url

        self._api_key = get_api_key()
        self._server_url = get_server_url()
        if not self._api_key:
            self.error = "No MuAPI key configured. Set it in Addon Preferences."
            self.status = "error"
            print(f"MuAPI: {self.error}")
            return

        self.status = "running"
        self.start_time = time.time()
        self._future = _executor.submit(self._run)

    def _run(self) -> None:
        """
        Execute in background thread - no bpy calls allowed here!
        """
        try:
            import os
            from .utils import upload_file

            # Pre-process arguments to upload files
            processed_args = {}
            for k, v in self.arguments.items():
                if isinstance(v, str) and os.path.exists(v) and os.path.isfile(v):
                    print(f"MuAPI: Uploading local file {v} before generation...")
                    s3_url = upload_file(v)
                    processed_args[k] = s3_url
                    if "muapi_tmp_" in os.path.basename(v):
                        try:
                            os.remove(v)
                        except Exception:
                            pass
                elif isinstance(v, list):
                    uploaded_list = []
                    for item in v:
                        if isinstance(item, str) and os.path.exists(item) and os.path.isfile(item):
                            print(f"MuAPI: Uploading local file in list {item} before generation...")
                            s3_url = upload_file(item)
                            uploaded_list.append(s3_url)
                            if "muapi_tmp_" in os.path.basename(item):
                                try:
                                    os.remove(item)
                                except Exception:
                                    pass
                        else:
                            uploaded_list.append(item)
                    processed_args[k] = uploaded_list
                else:
                    processed_args[k] = v

            # Step 1: Submit generation job
            url = f"{self._server_url}/api/v1/{self.endpoint.lstrip('/')}"
            req_data = json.dumps(processed_args).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=req_data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self._api_key}",
                },
                method="POST"
            )

            print(f"MuAPI: Submitting to {url}")
            with urllib.request.urlopen(req) as resp:
                resp_json = json.loads(resp.read().decode("utf-8"))

            self.request_id = resp_json.get("request_id")
            if not self.request_id:
                # If it completed synchronously
                self.result = resp_json
                self._download_results(resp_json)
                self.status = "complete"
                self.end_time = time.time()
                return

            print(f"MuAPI: Job {self.endpoint} submitted with ID: {self.request_id}")

            # Step 2: Poll status
            poll_url = f"{self._server_url}/api/v1/predictions/{self.request_id}/result"
            poll_req = urllib.request.Request(
                poll_url,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                },
                method="GET"
            )

            poll_count = 0
            while True:
                time.sleep(2.0)
                poll_count += 1
                try:
                    with urllib.request.urlopen(poll_req) as poll_resp:
                        poll_json = json.loads(poll_resp.read().decode("utf-8"))
                except urllib.error.HTTPError as he:
                    # Check if error message is inside the response
                    try:
                        err_json = json.loads(he.read().decode("utf-8"))
                        if isinstance(err_json, dict) and "detail" in err_json:
                            detail = err_json["detail"]
                            if isinstance(detail, dict) and detail.get("status") == "failed":
                                self.error = detail.get("error") or "Generation failed"
                                self.status = "error"
                                self.end_time = time.time()
                                return
                    except Exception:
                        pass
                    raise he

                status = poll_json.get("status") if isinstance(poll_json, dict) else None
                
                # If there is no 'status' key or status is completed, we are done
                # Note: Completed prediction results might return raw output dict directly without status envelope
                if not isinstance(poll_json, dict) or status is None or status == "completed":
                    self.result = poll_json
                    self._download_results(poll_json)
                    self.status = "complete"
                    self.end_time = time.time()
                    print(f"MuAPI: Job {self.request_id} completed successfully")
                    return
                elif status == "failed":
                    self.error = poll_json.get("error") or "Generation failed"
                    self.status = "error"
                    self.end_time = time.time()
                    return
                else:
                    self.progress_message = f"Processing... ({poll_count * 2}s)"
                    print(f"MuAPI: Polling {self.request_id} - status: {status}")

        except Exception as e:
            self.error = _format_error(e)
            self.status = "error"
            if self.request_id:
                self.error = f"[{self.request_id}] {self.error}"
            self.end_time = time.time()
            print(f"MuAPI: Job {self.job_id} [{self.request_id or '?'}] failed: {self.error}")
            traceback.print_exc()

    @requires_internet_access
    def _download_results(self, result: dict[str, Any]) -> None:
        for key in self.download_keys:
            url = self._extract_url(result, key)
            if not url:
                continue

            ext = Path(url.split("?")[0]).suffix or ".bin"
            tmp = tempfile.NamedTemporaryFile(
                prefix=f"muapi_{self.job_id}_",
                suffix=ext,
                delete=False,
            )
            tmp.close()

            try:
                urllib.request.urlretrieve(url, tmp.name)
                self.downloaded_files[key] = tmp.name
                print(f"MuAPI: Downloaded {key} to {tmp.name}")
            except Exception as e:
                print(f"MuAPI: Failed to download {key} ({url}): {e}")

    @staticmethod
    def _extract_url(data: Any, key: str) -> str | None:
        parts = key.split(".")
        current = data
        for part in parts:
            if current is None:
                return None
            if isinstance(current, dict):
                current = current.get(part)
            elif isinstance(current, (list, tuple)):
                try:
                    current = current[int(part)]
                except (IndexError, ValueError):
                    return None
            else:
                return None
        return current if isinstance(current, str) else None

    @property
    def is_done(self) -> bool:
        return self.status in ("complete", "error")

    @property
    def duration_seconds(self) -> float | None:
        if self.start_time is None:
            return None
        end = self.end_time or time.time()
        return end - self.start_time

    @property
    def duration_str(self) -> str:
        dur = self.duration_seconds
        if dur is None:
            return ""
        if dur < 60:
            return f"{dur:.1f}s"
        mins = int(dur // 60)
        secs = int(dur % 60)
        return f"{mins}m {secs}s"

    @property
    def start_time_str(self) -> str:
        if self.start_time is None:
            return ""
        dt = datetime.fromtimestamp(self.start_time)
        return f"{dt.hour % 12 or 12}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'}"

    @property
    def endpoint_short(self) -> str:
        return self.endpoint.strip("/").split("/")[-1]


class JobManager:
    """
    Manages active MuAPI jobs, polls completion via bpy.app.timers.
    """

    _instance: JobManager | None = None

    def __init__(self) -> None:
        self.jobs: dict[str, MuapiJob] = {}
        self.history: list[MuapiJob] = []
        self._timer_running = False
        self._max_history = 20

    @classmethod
    def get(cls) -> JobManager:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        cls._instance = None

    def submit(self, job: MuapiJob) -> MuapiJob:
        self.jobs[job.job_id] = job
        job.submit()
        if not self._timer_running:
            bpy.app.timers.register(self._poll, first_interval=0.5)
            self._timer_running = True
        return job

    def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if job and job._future:
            job._future.cancel()
            job.status = "error"
            job.error = "Cancelled"
            return True
        return False

    def _poll(self) -> float | None:
        done_ids = []

        for job_id in list(self.jobs):
            job = self.jobs.get(job_id)
            if job is None or not job.is_done:
                continue
            done_ids.append(job_id)
            self.history.append(job)
            if len(self.history) > self._max_history:
                self.history.pop(0)
            try:
                job.on_complete(job)
            except Exception as e:
                print(f"MuAPI: Error in completion handler: {e}")
                traceback.print_exc()

        for jid in done_ids:
            self.jobs.pop(jid, None)

        if self.jobs:
            try:
                for window in bpy.context.window_manager.windows:
                    for area in window.screen.areas:
                        if area.type == "VIEW_3D":
                            area.tag_redraw()
            except Exception:
                pass
            return 0.5
        else:
            self._timer_running = False
            return None

    @property
    def active_count(self) -> int:
        return len(self.jobs)

    @property
    def active_jobs(self) -> list[MuapiJob]:
        return list(self.jobs.values())
