"""Per-call timing log for every MCP tool, and per-goal reports.

Every tool registered through main._tool() is wrapped by `timed()`: one JSON
line per call goes to ~/.altium-mcp/call_timing.jsonl with the tool name, how
long it took, whether it succeeded, how many dialogs were dismissed, and the
goal that was active (set_goal). Work done outside this server (computer use,
manual steps) is recorded with `log_external()` so a goal's total includes it.

The point is to find the processes worth optimising: rank goals by total
time x how often they recur, and see which tools and which external steps
the time went into.

Plain Python, no Altium: testable anywhere.
"""

import asyncio
import contextvars
import functools
import inspect
import json
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# Tools that call other tools: only the outer call counts toward totals
_depth: contextvars.ContextVar = contextvars.ContextVar("call_timing_depth", default=0)

_state: Dict[str, Any] = {"goal": "", "goal_id": "", "goal_started": 0.0, "log_file": None}

# Results longer than this are only scanned at the head for a failure marker
_SCAN_CHARS = 4000


def configure(log_file: Path) -> None:
    _state["log_file"] = Path(log_file)


def log_file() -> Optional[Path]:
    return _state["log_file"]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _append(record: Dict[str, Any]) -> None:
    """One JSON line; never raises (timing is best effort)."""
    path = _state["log_file"]
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        if path.stat().st_size > 20_000_000:  # keep the newest half
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            path.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")
    except OSError:
        pass


# ------------------------------------------------------------------ goals

def set_goal(goal: str, note: str = "") -> Dict[str, Any]:
    """Start a goal; calls from now on carry its name and id. An empty goal
    ends the current one."""
    previous = end_goal() if _state["goal"] else None
    if not goal:
        return {"ended": previous}
    _state.update(goal=goal, goal_id=uuid.uuid4().hex[:8], goal_started=time.time())
    _append({"time": _now_iso(), "event": "goal_start", "goal": goal, "goal_id": _state["goal_id"],
             "note": note})
    return {"goal": goal, "goal_id": _state["goal_id"], "previous": previous}


def end_goal(outcome: str = "") -> Optional[Dict[str, Any]]:
    if not _state["goal"]:
        return None
    rec = {"time": _now_iso(), "event": "goal_end", "goal": _state["goal"],
           "goal_id": _state["goal_id"], "wall_s": round(time.time() - _state["goal_started"], 1),
           "outcome": outcome}
    _append(rec)
    _state.update(goal="", goal_id="", goal_started=0.0)
    return rec


def current_goal() -> Dict[str, str]:
    return {"goal": _state["goal"], "goal_id": _state["goal_id"]}


def log_external(kind: str, seconds: float, actions: int = 0, note: str = "",
                 painful: bool = False) -> Dict[str, Any]:
    """Record work done outside this server (kind: computer_use, manual, ...)."""
    rec = {"time": _now_iso(), "event": "external", "kind": kind, "seconds": round(float(seconds), 2),
           "actions": int(actions), "note": note, "painful": bool(painful), **current_goal()}
    _append(rec)
    return rec


# --------------------------------------------------------------- wrapping

def _outcome(result: Any) -> Dict[str, Any]:
    """success / error / dialogs from a tool's result, read cheaply."""
    out: Dict[str, Any] = {"success": True}
    text = result if isinstance(result, str) else None
    if text is None and isinstance(result, (list, tuple)):
        text = next((r for r in result if isinstance(r, str)), None)
    if not text:
        return out
    head = text.lstrip()[:1]
    if head in "{[":
        try:
            data = json.loads(text) if len(text) < 2_000_000 else None
        except ValueError:
            data = None
        if isinstance(data, dict):
            if data.get("success") is False:
                out["success"] = False
                err = data.get("error") or data.get("message") or ""
                out["error"] = str(err)[:200]
            dd = data.get("dialogs_dismissed")
            if isinstance(dd, int) and dd:
                out["dialogs"] = dd
                titles = data.get("dismissed_dialog_titles")
                if titles:
                    out["dialog_titles"] = titles[:5]
            return out
    scan = text[:_SCAN_CHARS].lower()
    if '"success": false' in scan or scan.startswith("error"):
        out["success"] = False
    return out


def _param_summary(kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """Small, non-sensitive hints about the call: sizes, not contents."""
    s: Dict[str, Any] = {}
    for k, v in kwargs.items():
        if k == "ctx" or v is None:
            continue
        if isinstance(v, str):
            if len(v) > 80:
                s[k] = f"<{len(v)} chars>"
            elif k in ("command", "board_path", "path", "sheet_path", "unit", "layer", "net"):
                s[k] = v
        elif isinstance(v, (list, tuple, dict)):
            s[k] = f"<{len(v)} items>"
        elif isinstance(v, (int, float, bool)):
            s[k] = v
    return s


def timed(fn: Callable) -> Callable:
    """Wrap a tool so each call is timed and logged. Keeps the signature so
    FastMCP sees the same parameters."""
    name = fn.__name__

    def _record(t0: float, kwargs: Dict[str, Any], result: Any = None, exc: Optional[BaseException] = None,
                nested: bool = False):
        rec = {"time": _now_iso(), "event": "call", "tool": name,
               "seconds": round(time.perf_counter() - t0, 3), **current_goal(),
               "params": _param_summary(kwargs)}
        if nested:
            rec["nested"] = True
        if exc is not None:
            rec.update(success=False, error=f"{type(exc).__name__}: {exc}"[:200])
        else:
            rec.update(_outcome(result))
        _append(rec)

    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            t0 = time.perf_counter()
            nested = _depth.get() > 0
            token = _depth.set(_depth.get() + 1)
            try:
                result = await fn(*args, **kwargs)
            except BaseException as e:  # noqa: BLE001 - re-raised
                if not isinstance(e, asyncio.CancelledError):
                    _record(t0, kwargs, exc=e, nested=nested)
                raise
            finally:
                _depth.reset(token)
            _record(t0, kwargs, result, nested=nested)
            return result
    else:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            t0 = time.perf_counter()
            nested = _depth.get() > 0
            token = _depth.set(_depth.get() + 1)
            try:
                result = fn(*args, **kwargs)
            except BaseException as e:  # noqa: BLE001 - re-raised
                _record(t0, kwargs, exc=e, nested=nested)
                raise
            finally:
                _depth.reset(token)
            _record(t0, kwargs, result, nested=nested)
            return result
    return wrapper


# ---------------------------------------------------------------- reports

def read_records(since: str = "") -> List[Dict[str, Any]]:
    path = _state["log_file"]
    if path is None:
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if since and rec.get("time", "") < since:
            continue
        out.append(rec)
    return out


def report(since: str = "", goal: str = "", top_tools: int = 8) -> Dict[str, Any]:
    """Per-goal totals: calls, failures, tool seconds, external seconds and
    actions, wall time, and the slowest tools. Calls outside any goal are
    grouped under "(no goal)". Goals with the same name are merged, with
    `runs` counting how often the goal was started."""
    recs = read_records(since)
    goals: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
        "runs": 0, "calls": 0, "failures": 0, "tool_s": 0.0, "external_s": 0.0,
        "external_actions": 0, "painful_notes": [], "wall_s": 0.0, "dialogs": 0,
        "by_tool": defaultdict(lambda: {"calls": 0, "seconds": 0.0, "failures": 0})})
    for r in recs:
        g = r.get("goal") or "(no goal)"
        if goal and goal.lower() not in g.lower():
            continue
        G = goals[g]
        ev = r.get("event")
        if ev == "goal_start":
            G["runs"] += 1
        elif ev == "goal_end":
            G["wall_s"] += float(r.get("wall_s") or 0)
        elif ev == "external":
            G["external_s"] += float(r.get("seconds") or 0)
            G["external_actions"] += int(r.get("actions") or 0)
            if r.get("painful") or r.get("note"):
                G["painful_notes"].append(f"{r.get('kind')}: {r.get('note', '')}"[:160])
        elif ev == "call" and not r.get("nested"):
            s = float(r.get("seconds") or 0)
            G["calls"] += 1
            G["tool_s"] += s
            G["dialogs"] += int(r.get("dialogs") or 0)
            T = G["by_tool"][r.get("tool", "?")]
            T["calls"] += 1
            T["seconds"] += s
            if r.get("success") is False:
                G["failures"] += 1
                T["failures"] += 1
    out = []
    for name, G in goals.items():
        tools = sorted(G["by_tool"].items(), key=lambda kv: -kv[1]["seconds"])[:top_tools]
        out.append({
            "goal": name, "runs": G["runs"], "calls": G["calls"], "failures": G["failures"],
            "dialogs_dismissed": G["dialogs"],
            "tool_seconds": round(G["tool_s"], 1), "external_seconds": round(G["external_s"], 1),
            "external_actions": G["external_actions"],
            "total_seconds": round(G["tool_s"] + G["external_s"], 1),
            "wall_seconds": round(G["wall_s"], 1),
            "slowest_tools": [{"tool": t, "calls": v["calls"], "seconds": round(v["seconds"], 1),
                               "failures": v["failures"]} for t, v in tools],
            "notes": G["painful_notes"][:10],
        })
    out.sort(key=lambda g: -g["total_seconds"])
    return {"log_file": str(_state["log_file"]), "since": since, "goals": out}
