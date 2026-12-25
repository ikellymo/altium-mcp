import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import call_timing  # noqa: E402


def test_timed_logs_calls_goals_and_external(tmp_path):
    call_timing.configure(tmp_path / "t.jsonl")

    @call_timing.timed
    async def ok_tool(ctx=None, n: int = 1) -> str:
        return json.dumps({"success": True, "dialogs_dismissed": 1})

    @call_timing.timed
    async def bad_tool(ctx=None) -> str:
        return json.dumps({"success": False, "error": "boom"})

    @call_timing.timed
    async def outer(ctx=None) -> str:
        return await ok_tool()

    @call_timing.timed
    def sync_tool(x: str = "a") -> str:
        return "fine"

    call_timing.set_goal("copy rooms")
    asyncio.run(ok_tool(n=3))
    asyncio.run(bad_tool())
    asyncio.run(outer())
    sync_tool()
    call_timing.log_external("computer_use", 42.0, actions=25, note="Copy Room Formats", painful=True)
    call_timing.end_goal("done")
    asyncio.run(ok_tool())  # no goal

    rep = call_timing.report()
    goals = {g["goal"]: g for g in rep["goals"]}
    g = goals["copy rooms"]
    assert g["runs"] == 1
    assert g["calls"] == 4          # nested ok_tool inside outer not counted
    assert g["failures"] == 1
    assert g["dialogs_dismissed"] == 2  # ok_tool + outer (which returns its result)
    assert g["external_seconds"] == 42.0 and g["external_actions"] == 25
    assert goals["(no goal)"]["calls"] == 1
    lines = [json.loads(l) for l in (tmp_path / "t.jsonl").read_text().splitlines()]
    assert any(l.get("nested") for l in lines)


def test_signature_kept_for_fastmcp():
    import inspect

    async def tool(ctx, board_path: str = "", limit: int = 5) -> str:
        """doc"""
        return "x"
    w = call_timing.timed(tool)
    assert list(inspect.signature(w).parameters) == ["ctx", "board_path", "limit"]
    assert w.__doc__ == "doc" and w.__name__ == "tool"
