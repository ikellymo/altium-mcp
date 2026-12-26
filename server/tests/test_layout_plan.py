"""layout_plan: checking a plan and writing its script (no Altium)."""
import copy
import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import layout_plan as lp
import sandbox

PLAN = {
    "version": 2, "board": r"C:\proj\my board\A.PcbDoc", "note": "test",
    "delete": {"tracks": [[1, 10.0, 5.0, 2.0, 5.0], [32, 1, 1, 2, 2]], "vias": [[3.5, 4.5]], "pours": ["PWR_*"]},
    "moves": [{"ref": "R1", "side": "bottom", "pin1": "1", "x1": 1, "y1": 2, "pin2": "2", "x2": 2.45, "y2": 2}],
    "tracks": [["GND", 1, 0.2, 1, 1, 2, 2, 2, 5], ["5V0", 32, 0.4, 0, 0, 0, 7.5]],
    "vias": [["GND", 0.6, 0.3, 1, 1, 9, 9]],
    "pours": [{"name": "PWR_GND_1", "net": "GND", "layer": 1, "points": [[0, 0], [10, 0], [10, 10], [0, 10]]}],
}


def entries(script, name):
    return [e for line in re.findall(rf"^Put\({name}, '(.*)'\);$", script, re.M) for e in line.split(";")]


class LayoutPlanTest(unittest.TestCase):
    def bad(self, change, text):
        p = copy.deepcopy(PLAN)
        change(p)
        with self.assertRaisesRegex(lp.PlanError, text):
            lp.script(p)

    def test_counts(self):
        self.assertEqual(lp.validate(PLAN), dict(delete_tracks=2, delete_vias=1, delete_pours=1, moves=1, segments=3, vias=2, pours=1))

    def test_bad_plans(self):
        self.bad(lambda p: p.update(version=1), "version 2")
        self.bad(lambda p: p.update(board="x.txt"), "PcbDoc")
        self.bad(lambda p: p.update(extra=1), "unknown entries: extra")
        self.bad(lambda p: p["tracks"].append(["GND", 1, 0.2, 1, 1, 1, 1]), "without length")
        self.bad(lambda p: p["tracks"].append(["GND", 40, 0.2, 1, 1, 1, 2]), "signal layer")
        self.bad(lambda p: p["vias"].append(["GND", 0.3, 0.6, 1, 1]), "diameter")
        self.bad(lambda p: p["moves"].append(p["moves"][0]), "moved twice")
        self.bad(lambda p: p["pours"].append(p["pours"][0]), "two are named")
        self.bad(lambda p: p["delete"].update(pours=["*"]), "match too much")
        self.bad(lambda p: p["tracks"].append(["a'b", 1, 0.2, 1, 1, 1, 2]), "can't be used")
        self.bad(lambda p: p["vias"][0].__setitem__(3, float("nan")), "not a length")

    def test_delete_keys_are_exact_and_ordered(self):
        s, _ = lp.script(PLAN)
        k = entries(s, "DK")
        self.assertIn(f"T 1 {round(2 / lp.UNIT)} {round(5 / lp.UNIT)} {round(10 / lp.UNIT)} {round(5 / lp.UNIT)}", k)
        self.assertIn("n := 3 - Seen.Count", s)

    def test_script_passes_the_servers_own_checks(self):
        for dry in (False, True):
            s, _ = lp.script(PLAN, dry_run=dry, save=True)
            self.assertNotIn("%", s.replace("%%", ""))
            split = sandbox.split_var_block(s)
            names = sandbox.declared_names(split.decls) + [r.name for r in sandbox.routines(split)]
            self.assertEqual(sandbox.check_declarations(split), [])
            self.assertEqual(sandbox.check_routines(split), [])
            self.assertEqual(sandbox.check_script(split.body, names, split.body_offset), [])
            self.assertEqual(sandbox.host_access_problems(s), [])
            self.assertEqual(list(sandbox.lint_script(s)), [])

    def test_long_track_and_pour_are_split_without_gaps(self):
        p = copy.deepcopy(PLAN)
        pts = [(k * 0.5, (k % 2) * 123.4567) for k in range(200)]
        p["tracks"] = [["GND", 3, 0.2] + [c for q in pts for c in q]]
        p["pours"][0]["points"] = [[x, y] for x, y in pts]
        s, c = lp.script(p)
        self.assertEqual(c["segments"], 199)
        self.assertLess(max(map(len, re.findall(r"'([^']*)'", s))), 255)
        got, last = [], None
        for e in entries(s, "DT"):
            v = list(map(int, e.split()))[3:]
            q = list(zip(v[::2], v[1::2]))
            if last:
                self.assertEqual(q[0], last)
            got += list(zip(q, q[1:]))
            last = q[-1]
        self.assertEqual(len(got), 199)
        pour = [e for e in entries(s, "DP") if e.startswith("P ")]
        self.assertEqual(sum(len(e.split()) - 1 for e in pour), 400)
        self.assertTrue(all(len(e.split()) % 2 == 1 for e in pour))

    def test_load(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "p.json")
            with open(f, "w", encoding="utf-8") as h:
                json.dump(PLAN, h)
            self.assertEqual(lp.load(f)[1]["moves"], 1)
            with open(f, "w", encoding="utf-8") as h:
                h.write("{")
            with self.assertRaisesRegex(lp.PlanError, "not JSON"):
                lp.load(f)


class ApplyToolTest(unittest.TestCase):
    """The tool around it, with run_altium_script replaced."""

    def run_tool(self, answer, plan=PLAN, **kw):
        import asyncio
        import main
        calls = []

        async def fake(ctx, script, timeout_seconds=120, skip_lint=False, snapshot=None, background=False, result_file=""):
            calls.append((script, snapshot))
            return json.dumps(answer)

        old, main.run_altium_script = main.run_altium_script, fake
        try:
            with tempfile.TemporaryDirectory() as d:
                f = os.path.join(d, "p.json")
                with open(f, "w", encoding="utf-8") as h:
                    json.dump(plan, h)
                return json.loads(asyncio.run(main.apply_layout_plan(None, f, **kw))), calls
        finally:
            main.run_altium_script = old

    def test_applies_with_a_snapshot(self):
        out, calls = self.run_tool({"success": True, "result": "DONE: moved 1", "snapshot": {"run_id": "x"}}, save=True)
        self.assertTrue(out["success"])
        self.assertEqual(out["counts"]["segments"], 3)
        self.assertEqual(calls[0][1], [PLAN["board"]])
        self.assertIn("Sav := True", calls[0][0])

    def test_stop_and_misplaced_parts_are_failures(self):
        self.assertFalse(self.run_tool({"success": True, "result": "STOP, nothing changed: no net X"})[0]["success"])
        self.assertFalse(self.run_tool({"success": True, "result": "DONE: NOT WHERE PLANNED: R1; "})[0]["success"])

    def test_dry_run_takes_no_snapshot(self):
        out, calls = self.run_tool({"success": True, "result": "DRY RUN, nothing changed: "}, dry_run=True)
        self.assertTrue(out["success"])
        self.assertEqual(calls[0][1], [])

    def test_bad_plan_never_reaches_altium(self):
        out, calls = self.run_tool({}, plan={**PLAN, "version": 1})
        self.assertFalse(out["success"])
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
