"""Helpers for visibility and robustness that need no Altium: the action log,
background jobs, read-only file checks, spilling large results to a file,
and telling a stale footprint index from a missing footprint.

Everything here is plain Python so it can be tested anywhere.
"""

import asyncio
import contextvars
import json
import os
import stat
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

# ------------------------------------------------------------- action log

# Parameters that name the document a command changes
_DOC_KEYS = ("sheet_path", "path", "document", "pcb_path", "project_path", "library", "spec_file",
             "outjob_path", "board_path", "schlib", "pcblib")


def documents_in(params: Optional[Dict[str, Any]]) -> List[str]:
    """Document paths named by a command's parameters (top level only)."""
    out = []
    for key in _DOC_KEYS:
        value = (params or {}).get(key)
        if isinstance(value, str) and value and value not in out:
            out.append(value)
    return out


def append_action(log_file: Path, record: Dict[str, Any]) -> None:
    """Append one JSON line; never raises (the log is best effort)."""
    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        record = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record}
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        _trim(log_file)
    except OSError:
        pass


def _trim(log_file: Path, max_bytes: int = 2_000_000, keep_lines: int = 5000) -> None:
    if log_file.stat().st_size <= max_bytes:
        return
    lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-keep_lines:]
    log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_actions(log_file: Path, limit: int = 50, document: str = "", command: str = "",
                 changes_only: bool = True) -> List[dict]:
    """The last `limit` actions, newest last, optionally only those naming a
    document (any part of its path, any case) or a command. changes_only
    skips commands that only read (entries without "changes" predate the
    read entries and are changes)."""
    try:
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    doc = document.lower()
    for line in reversed(lines):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if doc and not any(doc in d.lower() for d in rec.get("documents", [])):
            continue
        if command and rec.get("command") != command:
            continue
        if changes_only and not rec.get("changes", True):
            continue
        out.append(rec)
        if len(out) >= max(1, limit):
            break
    return list(reversed(out))


# ------------------------------------------------------------- last command

def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def write_last_command(path: Path, command: str, params, started: float) -> None:
    """Record a bridge command as running (best effort)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "command": command, "documents": documents_in(params), "pid": os.getpid(),
            "started": datetime.fromtimestamp(started).astimezone().isoformat(timespec="seconds"),
            "state": "running"}), encoding="utf-8")
    except OSError:
        pass


def end_last_command(path: Path, command: str, started: float, response: dict) -> None:
    """Mark it ended. A command the server stopped waiting for (timeout)
    may still be running in Altium: state says so."""
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rec = {"command": command}
    error = str(response.get("error", ""))
    low = error.lower()
    timed_out = not response.get("success") and any(k in low for k in (
        "no response from altium", "timed out", "timeout", "did not finish"))
    rec.update({"ended": _now(), "seconds": round(time.time() - started, 1),
                "state": "gave_up_waiting (may still run in Altium)" if timed_out else "finished",
                "success": bool(response.get("success")), "error": error[:300]})
    try:
        path.write_text(json.dumps(rec), encoding="utf-8")
    except OSError:
        pass


def read_last_command(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_installed(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"saved": _now(), **data}), encoding="utf-8")
    except (OSError, TypeError, ValueError):
        pass


def load_installed(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------- read-only files

def read_only_files(paths) -> List[str]:
    """The paths that exist and cannot be written (the Windows read-only
    attribute, which Git LFS sets on lockable files that are not locked)."""
    out = []
    for p in paths:
        try:
            st = os.stat(p)
        except (OSError, TypeError, ValueError):
            continue
        attrs = getattr(st, "st_file_attributes", 0)
        if attrs & getattr(stat, "FILE_ATTRIBUTE_READONLY", 1) or not (st.st_mode & stat.S_IWRITE):
            out.append(str(p))
    return out


def read_only_message(paths: List[str]) -> str:
    return ("Not saved: read-only on disk: " + ", ".join(paths) + ". Git LFS keeps a lockable file "
            "read-only until it is locked: run `git lfs lock <file>` in the repository (or clear the "
            "read-only attribute if the file is not under LFS), then retry.")


def spec_targets(text: str) -> List[str]:
    """Library paths a batch spec opens (LIBRARY| / FPLIB| records)."""
    out = []
    for line in text.splitlines():
        fields = line.split("|")
        if len(fields) >= 2 and fields[0].strip().upper() in ("LIBRARY", "FPLIB") and fields[1].strip():
            out.append(fields[1].strip())
    return out


# ------------------------------------------------------------- large results

SPILL_CHARS = 40_000
HEAD_CHARS = 4_000


def spill(text: str, folder: Path, name: str, target: str = "", limit: int = SPILL_CHARS):
    """Write `text` to a file when asked (target) or when it is over `limit`.
    Returns (text to return inline, path written or '')."""
    if not target and len(text) <= limit:
        return text, ""
    path = Path(target) if target else folder / f"{name}.txt"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as e:
        return text[:limit] + f"\n... [{len(text) - limit} more characters lost: could not write {path}: {e}]", ""
    if len(text) <= HEAD_CHARS:
        return text, str(path)
    return (text[:HEAD_CHARS] + f"\n... [{len(text) - HEAD_CHARS} more characters, full text in {path}]",
            str(path))


# ------------------------------------------------------------- background jobs

IN_JOB: contextvars.ContextVar = contextvars.ContextVar("altium_mcp_in_job", default="")


class Jobs:
    """Long tool calls run as asyncio tasks in the server process, so the
    caller gets a job id at once instead of waiting past a client or relay
    timeout (the remote bridge gives up after about 80 s). Only one job runs
    at a time: Altium runs one script at a time."""

    KEEP = 20

    def __init__(self):
        self._jobs: Dict[str, dict] = {}

    def active(self) -> Optional[dict]:
        for job in self._jobs.values():
            if job["status"] == "running":
                return job
        return None

    def start(self, label: str, factory: Callable[[], Awaitable[str]],
              progress: Optional[Callable[[], List[str]]] = None) -> dict:
        busy = self.active()
        if busy:
            return {"success": False, "error": f"not started: job {busy['id']} ({busy['label']}) is still "
                                               f"running; check it with get_job"}
        job_id = uuid.uuid4().hex[:8]
        job = {"id": job_id, "label": label, "status": "running", "started": time.time(),
               "finished": None, "result": None, "progress": progress}

        async def runner():
            IN_JOB.set(job_id)
            try:
                job["result"] = await factory()
                job["status"] = "done"
            except asyncio.CancelledError:
                job["status"] = "cancelled"
                raise
            except Exception as e:  # report, never lose it
                job["result"] = json.dumps({"success": False, "error": f"{type(e).__name__}: {e}"})
                job["status"] = "failed"
            finally:
                job["finished"] = time.time()

        job["task"] = asyncio.get_running_loop().create_task(runner())
        self._jobs[job_id] = job
        self._prune()
        return {"success": True, "job_id": job_id, "status": "running",
                "next": f"get_job(job_id='{job_id}', wait_seconds=50)"}

    def _prune(self):
        done = sorted((j for j in self._jobs.values() if j["status"] != "running"),
                      key=lambda j: j["started"])
        for j in done[:max(0, len(done) - self.KEEP)]:
            self._jobs.pop(j["id"], None)

    def describe(self, job: dict, include_result: bool = True) -> dict:
        end = job["finished"] or time.time()
        out = {"job_id": job["id"], "label": job["label"], "status": job["status"],
               "elapsed_s": round(end - job["started"], 1)}
        if job["status"] == "running" and job["progress"]:
            try:
                out["progress"] = job["progress"]()[-15:]
            except Exception as e:
                out["progress"] = [f"(progress unavailable: {e})"]
        if include_result and job["status"] != "running":
            result = job["result"]
            try:
                out["result"] = json.loads(result) if isinstance(result, str) else result
            except ValueError:
                out["result"] = result
        return out

    async def wait(self, job_id: str, wait_seconds: float) -> Optional[dict]:
        job = self._jobs.get(job_id)
        if job is None:
            return None
        if job["status"] == "running" and wait_seconds > 0:
            try:
                await asyncio.wait_for(asyncio.shield(job["task"]), timeout=wait_seconds)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                pass
        return self.describe(job)

    def list(self) -> List[dict]:
        return [self.describe(j, include_result=False) for j in self._jobs.values()]


def busy_error(job: dict) -> str:
    return (f"Not run: background job {job['id']} ({job['label']}) is using Altium, running for "
            f"{time.time() - job['started']:.0f} s. Check it with get_job(job_id='{job['id']}'); "
            f"tools that read saved files (check_library, check_schematic, render_sheet) still work.")


def tail_lines(path: Path, n: int = 15) -> List[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    except OSError:
        return []


# ------------------------------------------------------------- stale footprint index

def mark_stale_index(summary: dict, pcblib_paths: List[str], read_pcblib) -> dict:
    """Re-label footprint_not_found issues whose footprint IS in the saved
    file of an installed PcbLib: Altium's in-memory index is stale (seen
    after a library is edited; an Altium restart refreshes it)."""
    names = {}
    mtimes = {}
    for path in pcblib_paths:
        try:
            names[path] = {f["name"].upper() for f in read_pcblib(path)}
            mtimes[path] = datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds")
        except Exception:
            continue
    stale = 0
    for item in summary.get("issues", []):
        if item.get("issue") != "footprint_not_found":
            continue
        fp = (item.get("detail") or "").upper()
        hit = next((p for p, n in names.items() if fp in n), None)
        if hit:
            item["issue"] = "footprint_stale_index"
            item["detail"] = f"{item['detail']} is in {hit} (saved {mtimes[hit]}) but not in Altium's index"
            stale += 1
    if stale:
        problems = summary.setdefault("problems", {})
        problems["footprint_not_found"] = problems.get("footprint_not_found", 0) - stale
        if problems["footprint_not_found"] <= 0:
            problems.pop("footprint_not_found")
        problems["footprint_stale_index"] = stale
        summary["stale_index_note"] = (
            f"{stale} footprint(s) exist in the saved library file but Altium does not resolve them: its "
            "library index is stale. Restart Altium (reinstalling the library does not refresh it).")
    summary["pcblib_files_read"] = mtimes
    return summary
