"""Background jobs for the MCP server: a long analysis runs here while the chat goes on.

Chat apps stop waiting for a tool after a minute or so. A job returns its id at once, reports its
stage and percentage, and can be cancelled. Jobs run one after another (every run fixes the global
random seeds, so two at the same time could change each other's results). Each job's state is a
small JSON file, so another server on this computer, or this one after a restart, can report it.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

log = logging.getLogger("s3bib")

ACTIVE = ("queued", "running")
FINISHED = ("completed", "failed", "cancelled")
HEARTBEAT = 5.0     # seconds between "still alive" writes of an active job
STALE_AFTER = 60.0  # an active job not written for this long belongs to a server that stopped


def bar(pct: float, stage: str = "", width: int = 20) -> str:
    """One line of text a chat can show: █████████░░░░░░░░░░░ 45% · Threshold scan t=0.80"""
    done = int(width * max(0.0, min(100.0, pct)) / 100)
    return f"{'█' * done}{'░' * (width - done)} {int(pct)}%" + (f" · {stage}" if stage else "")


class Cancelled(BaseException):
    """Raised at a progress point of a cancelled job. A BaseException, so that no
    `except Exception` inside the analysis can swallow it."""


class Jobs:
    """One queue and one worker thread; states in `folder`/<job_id>.json."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._own: Dict[str, Dict[str, Any]] = {}  # jobs of this server
        self._work: Dict[str, Callable] = {}
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._lock = threading.RLock()
        self._threads: List[threading.Thread] = []

    # ---- used by the tools -------------------------------------------------
    def start(self, run_id: Optional[str], work: Callable[[Callable[[str, float], None]], Optional[dict]],
              info: Optional[Dict[str, Any]] = None, kind: str = "run", key: Optional[str] = None) -> Dict[str, Any]:
        """Queue work(progress) and return the job's state at once; what work returns (a small dict)
        is kept as the job's result. A second start with the same key (default: the run_id) while
        the first is queued or running returns the job it has."""
        key = key or run_id
        with self._lock:
            for job in self.all():
                if job.get("key", job["run_id"]) == key and job["status"] in ACTIVE and not job["cancel_requested"]:
                    return job
            now = time.time()
            job = {"job_id": f"job_{uuid.uuid4().hex[:12]}", "kind": kind, "key": key, "run_id": run_id, "status": "queued",
                   "stage": "Waiting to start", "progress_pct": 0, "cancel_requested": False,
                   "created": now, "started": None, "finished": None, "updated": now, "error": None, "result": None,
                   **(info or {})}
            self._own[job["job_id"]] = job
            self._work[job["job_id"]] = work
            self._write(job)
            self._queue.put(job["job_id"])
            if not self._threads:
                for target in (self._run_jobs, self._beat):
                    t = threading.Thread(target=target, name=f"s3bib-{target.__name__}", daemon=True)
                    t.start()
                    self._threads.append(t)
            return dict(job)

    def get(self, job_id: str) -> Dict[str, Any]:
        with self._lock:
            if job_id in self._own:
                job = dict(self._own[job_id])
                job["cancel_requested"] = job["cancel_requested"] or self._cancel_file(job_id).exists()
                return job
        f = self.folder / f"{job_id}.json"
        if not re.fullmatch(r"job_[0-9a-f]{12}", job_id) or not f.exists():
            raise ValueError(f"Unknown job_id '{job_id}'.")
        job = json.loads(f.read_text(encoding="utf-8"))
        job["cancel_requested"] = self._cancel_file(job_id).exists()
        if job["status"] in ACTIVE and time.time() - job["updated"] > STALE_AFTER:
            job.update(status="failed", finished=job["updated"],
                       error="The S3 server stopped before the run finished (the app was closed or "
                             "restarted). Start the run again; finished embeddings are reused.")
        return job

    def all(self) -> List[Dict[str, Any]]:
        """Every known job, newest first."""
        out = []
        for f in self.folder.glob("job_*.json"):
            try:
                out.append(self.get(f.stem))
            except (ValueError, KeyError, OSError):  # not a job file, or being replaced right now
                continue
        return sorted(out, key=lambda j: j["created"], reverse=True)

    def cancel(self, job_id: str) -> Dict[str, Any]:
        """Ask a job to stop: a queued job stops now, a running one at its next progress point.
        The request is a file, so it also reaches a job of another server on this computer."""
        with self._lock:
            job = self.get(job_id)
            if job["status"] not in ACTIVE:
                return job
            self._cancel_file(job_id).touch()
            if job_id in self._own and self._own[job_id]["status"] == "queued":
                self._finish(job_id, "cancelled")
        return self.get(job_id)

    def busy(self) -> Optional[Dict[str, Any]]:
        """The job this server is working on or has queued, if any."""
        with self._lock:
            return next((dict(j) for j in self._own.values() if j["status"] in ACTIVE), None)

    # ---- worker ------------------------------------------------------------
    def _run_jobs(self) -> None:
        while True:
            job_id = self._queue.get()
            with self._lock:
                work = self._work.pop(job_id)
                if self._own[job_id]["status"] != "queued":  # cancelled while waiting
                    continue
                self._update(job_id, status="running", started=time.time(), stage="Starting")

            def progress(stage: str, fraction: float) -> None:
                if self._cancel_file(job_id).exists():
                    raise Cancelled()
                log.info("%s (%.0f%%)", stage, 100 * fraction)
                pct = min(99, int(100 * max(0.0, fraction)))  # 100 only once the run is saved
                self._update(job_id, stage=stage, progress_pct=max(pct, self._own[job_id]["progress_pct"]))

            try:
                progress("Starting", 0.0)
                result = work(progress)
            except Cancelled:
                self._finish(job_id, "cancelled")
            except BaseException as ex:  # the worker must survive any failure and report it
                log.exception("Job %s failed", job_id)
                self._finish(job_id, "failed", error=str(ex) or type(ex).__name__)
            else:
                self._finish(job_id, "completed", stage="Done", progress_pct=100, result=result)

    def _beat(self) -> None:
        while True:
            time.sleep(HEARTBEAT)
            with self._lock:
                for job_id in [i for i, j in self._own.items() if j["status"] in ACTIVE]:
                    if self._own[job_id]["status"] == "queued" and self._cancel_file(job_id).exists():
                        self._finish(job_id, "cancelled")  # asked by another server
                    else:
                        self._update(job_id)

    def _finish(self, job_id: str, status: str, **changes: Any) -> None:
        self._update(job_id, status=status, finished=time.time(), **changes)
        self._cancel_file(job_id).unlink(missing_ok=True)

    def _update(self, job_id: str, **changes: Any) -> None:
        with self._lock:
            self._own[job_id].update(changes, updated=time.time())
            self._write(self._own[job_id])

    def _cancel_file(self, job_id: str) -> Path:
        return self.folder / f"{job_id}.cancel"

    def _write(self, job: Dict[str, Any]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        f = self.folder / f"{job['job_id']}.json"
        tmp = f.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(job, indent=2), encoding="utf-8")
            os.replace(tmp, f)  # readers never see half a file
        except OSError as ex:  # e.g. Windows, while another server reads it: the next write follows
            log.warning("Could not write %s: %s", f, ex)
