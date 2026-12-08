#!/usr/bin/env python3

import argparse
import json
import threading
import time
import traceback
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import requests

from importer import (
    ImportCancelled,
    Importer,
    SOURCE_MODE_X_API,
    SOURCE_MODE_X_ARCHIVE,
    normalize_api_token,
)
from notion_utils import extract_notion_database_id, extract_notion_database_id_candidates
from selection_policy import DEFAULT_SELECTION_POLICY_YAML, validate_policy_yaml

JOB_STATES = {"queued", "running", "succeeded", "failed", "cancelled"}
NOTION_VERSION = "2022-06-28"


class JobStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._jobs = {}
        self._active_job_id = None

    def create_job(self):
        with self._lock:
            if self._active_job_id:
                active = self._jobs.get(self._active_job_id)
                if active and active["state"] in {"queued", "running"}:
                    raise RuntimeError("Another import is already running")

            job_id = str(uuid.uuid4())
            job = {
                "job_id": job_id,
                "state": "queued",
                "progress_logs": [],
                "result": None,
                "error": None,
                "created_at": time.time(),
                "updated_at": time.time(),
                "cancel_event": threading.Event(),
            }
            self._jobs[job_id] = job
            self._active_job_id = job_id
            return job

    def get(self, job_id):
        with self._lock:
            return self._jobs.get(job_id)

    def update_state(self, job_id, state, *, result=None, error=None):
        if state not in JOB_STATES:
            raise ValueError(f"Invalid job state: {state}")
        with self._lock:
            job = self._jobs[job_id]
            job["state"] = state
            job["updated_at"] = time.time()
            if result is not None:
                job["result"] = result
            if error is not None:
                job["error"] = error
            if state in {"succeeded", "failed", "cancelled"} and self._active_job_id == job_id:
                self._active_job_id = None

    def append_log(self, job_id, message):
        with self._lock:
            job = self._jobs[job_id]
            job["progress_logs"].append(str(message))
            job["updated_at"] = time.time()

    def cancel(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return False
            job["cancel_event"].set()
            return True

    def snapshot(self, job_id, since_index=0):
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            logs = job["progress_logs"][since_index:]
            return {
                "job_id": job["job_id"],
                "state": job["state"],
                "progress_logs": list(logs),
                "next_log_index": len(job["progress_logs"]),
                "result": job["result"],
                "error": job["error"],
            }


JOB_STORE = JobStore()


def validate_run_import_payload(body):
    source_mode = str(body.get("source_mode", SOURCE_MODE_X_API)).strip() or SOURCE_MODE_X_API
    if source_mode not in {SOURCE_MODE_X_API, SOURCE_MODE_X_ARCHIVE}:
        raise ValueError(f"Invalid source_mode: {source_mode}")

    required_common = ["notion_token", "database_url"]
    missing = [key for key in required_common if not str(body.get(key, "")).strip()]
    if source_mode == SOURCE_MODE_X_API:
        for key in ("x_bearer_token", "username"):
            if not str(body.get(key, "")).strip():
                missing.append(key)
    elif source_mode == SOURCE_MODE_X_ARCHIVE:
        if not str(body.get("archive_path", "")).strip():
            missing.append("archive_path")

    if missing:
        raise ValueError(f"Missing required fields: {', '.join(sorted(set(missing)))}")

    return source_mode


def run_job(job_id, payload):
    def log_func(message):
        JOB_STORE.append_log(job_id, message)

    cancel_event = JOB_STORE.get(job_id)["cancel_event"]
    JOB_STORE.update_state(job_id, "running")

    try:
        database_id = resolve_accessible_database_id(
            payload.get("database_url", ""),
            payload.get("notion_token", ""),
        )
        importer = Importer(
            notion_token=payload["notion_token"],
            x_bearer_token=payload.get("x_bearer_token", ""),
            database_id=database_id,
            username=payload.get("username", ""),
            log_func=log_func,
            cancel_event=cancel_event,
            selection_policy_yaml=payload.get("selection_policy_yaml"),
            source_mode=payload.get("source_mode", SOURCE_MODE_X_API),
            archive_path=payload.get("archive_path", ""),
        )
        result = importer.run(
            date_from=payload.get("date_from", ""),
            date_to=payload.get("date_to", ""),
            dry_run=payload.get("dry_run", False),
        )
        JOB_STORE.update_state(job_id, "succeeded", result=result)
    except ImportCancelled as exc:
        JOB_STORE.update_state(job_id, "cancelled", error=str(exc))
    except Exception as exc:  # pragma: no cover - top-level safety
        JOB_STORE.append_log(job_id, traceback.format_exc())
        JOB_STORE.update_state(job_id, "failed", error=str(exc))


def resolve_accessible_database_id(database_url, notion_token):
    candidates = extract_notion_database_id_candidates(database_url)
    normalized_token = normalize_api_token(notion_token)
    headers = {
        "Authorization": f"Bearer {normalized_token}",
        "Notion-Version": NOTION_VERSION,
    }
    last_error = None

    for candidate in candidates:
        try:
            response = requests.get(
                f"https://api.notion.com/v1/databases/{candidate}",
                headers=headers,
                timeout=20,
            )
            if response.status_code == 200:
                return candidate
            last_error = f"status {response.status_code}: {response.text[:200]}"
        except Exception as exc:  # pragma: no cover - network edge
            last_error = str(exc)

    if len(candidates) == 1:
        # Preserve prior behavior if URL has only one candidate.
        return candidates[0]

    raise RuntimeError(
        "Could not resolve an accessible Notion database from the provided URL. "
        "Please ensure the URL is for the database itself and that your integration "
        "has access. Last error: "
        + (last_error or "unknown")
    )


class APIHandler(BaseHTTPRequestHandler):
    server_version = "x2notionBackend/1.0"

    def log_message(self, fmt, *args):
        return

    def _read_json_body(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            raise ValueError("Invalid JSON body")

    def _send_json(self, status, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_error(self, status, message):
        self._send_json(status, {"error": message})

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self._send_json(HTTPStatus.OK, {"status": "ok"})
            return
        if parsed.path == "/selection-policy/default":
            self._send_json(
                HTTPStatus.OK,
                {"selection_policy_yaml": DEFAULT_SELECTION_POLICY_YAML},
            )
            return

        if parsed.path.startswith("/jobs/"):
            parts = parsed.path.strip("/").split("/")
            if len(parts) != 2:
                self._send_error(HTTPStatus.NOT_FOUND, "Unknown endpoint")
                return

            job_id = parts[1]
            query = parse_qs(parsed.query)
            since_index = 0
            if "since_index" in query:
                try:
                    since_index = max(0, int(query["since_index"][0]))
                except ValueError:
                    self._send_error(HTTPStatus.BAD_REQUEST, "since_index must be an integer")
                    return

            snapshot = JOB_STORE.snapshot(job_id, since_index=since_index)
            if not snapshot:
                self._send_error(HTTPStatus.NOT_FOUND, "Job not found")
                return

            self._send_json(HTTPStatus.OK, snapshot)
            return

        self._send_error(HTTPStatus.NOT_FOUND, "Unknown endpoint")

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/validate-notion-url":
            try:
                body = self._read_json_body()
                database_id = extract_notion_database_id(body.get("database_url", ""))
                self._send_json(HTTPStatus.OK, {"database_id": database_id})
            except ValueError as exc:
                self._send_error(HTTPStatus.BAD_REQUEST, str(exc))
            return
        if parsed.path == "/validate-selection-policy":
            try:
                body = self._read_json_body()
                normalized = validate_policy_yaml(body.get("selection_policy_yaml", ""))
                self._send_json(HTTPStatus.OK, {"ok": True, "normalized": normalized})
            except ValueError as exc:
                self._send_error(HTTPStatus.BAD_REQUEST, str(exc))
            return

        if parsed.path == "/run-import":
            try:
                body = self._read_json_body()
            except ValueError as exc:
                self._send_error(HTTPStatus.BAD_REQUEST, str(exc))
                return

            try:
                source_mode = validate_run_import_payload(body)
                if not isinstance(body.get("dry_run", False), bool):
                    raise ValueError("dry_run must be a boolean")
            except ValueError as exc:
                self._send_error(HTTPStatus.BAD_REQUEST, str(exc))
                return

            body["source_mode"] = source_mode
            try:
                validate_policy_yaml(body.get("selection_policy_yaml", ""))
            except ValueError as exc:
                self._send_error(HTTPStatus.BAD_REQUEST, str(exc))
                return

            try:
                job = JOB_STORE.create_job()
            except RuntimeError as exc:
                self._send_error(HTTPStatus.CONFLICT, str(exc))
                return

            thread = threading.Thread(target=run_job, args=(job["job_id"], body), daemon=True)
            thread.start()
            self._send_json(HTTPStatus.OK, {"job_id": job["job_id"]})
            return

        if parsed.path.startswith("/jobs/") and parsed.path.endswith("/cancel"):
            parts = parsed.path.strip("/").split("/")
            if len(parts) != 3:
                self._send_error(HTTPStatus.NOT_FOUND, "Unknown endpoint")
                return

            job_id = parts[1]
            if not JOB_STORE.cancel(job_id):
                self._send_error(HTTPStatus.NOT_FOUND, "Job not found")
                return

            self._send_json(HTTPStatus.OK, {"job_id": job_id, "state": "cancelling"})
            return

        self._send_error(HTTPStatus.NOT_FOUND, "Unknown endpoint")


def main():
    parser = argparse.ArgumentParser(description="x2notion backend API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), APIHandler)
    host, port = server.server_address
    print(
        json.dumps(
            {"event": "server_started", "host": host, "port": port},
            separators=(",", ":"),
        ),
        flush=True,
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
