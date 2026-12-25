"""mcp_extras: action log, read-only check, result spill, jobs, stale index.

Run from server/:  python -m unittest tests.test_mcp_extras -v
"""
import asyncio
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import mcp_extras as X  # noqa: E402


class ActionLogTest(unittest.TestCase):
    def test_append_and_filter(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "a" / "log.jsonl"
            X.append_action(log, {"command": "edit_schematic", "documents": [r"C:\x\Power.SchDoc"]})
            X.append_action(log, {"command": "create_vias", "documents": [r"C:\x\B.PcbDoc"]})
            self.assertEqual(len(X.read_actions(log)), 2)
            self.assertEqual([a["command"] for a in X.read_actions(log, document="power.schdoc")],
                             ["edit_schematic"])
            self.assertEqual(len(X.read_actions(log, command="create_vias")), 1)
            self.assertEqual(X.read_actions(Path(d) / "none.jsonl"), [])

    def test_documents_in(self):
        self.assertEqual(X.documents_in({"sheet_path": "a", "save": True, "path": "a"}), ["a"])


class LastCommandTest(unittest.TestCase):
    def test_running_then_finished_or_given_up(self):
        import time
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "last.json"
            X.write_last_command(f, "get_library_links", {"project_path": "C:/p.PrjPcb"}, time.time())
            self.assertEqual(X.read_last_command(f)["state"], "running")
            X.end_last_command(f, "get_library_links", time.time(), {"success": True})
            self.assertEqual(X.read_last_command(f)["state"], "finished")
            X.write_last_command(f, "x", {}, time.time())
            X.end_last_command(f, "x", time.time(), {"success": False, "error": "No response from Altium after 120 s"})
            self.assertTrue(X.read_last_command(f)["state"].startswith("gave_up"))
            self.assertEqual(X.read_last_command(Path(d) / "none"), {})

    def test_reads_filtered(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "log.jsonl"
            X.append_action(log, {"command": "compile", "changes": False})
            X.append_action(log, {"command": "edit_schematic", "changes": True})
            X.append_action(log, {"command": "old_entry"})
            self.assertEqual([a["command"] for a in X.read_actions(log)], ["edit_schematic", "old_entry"])
            self.assertEqual(len(X.read_actions(log, changes_only=False)), 3)

    def test_installed_cache(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "inst.json"
            X.save_installed(f, {"libraries": [{"path": "C:/a.PcbLib"}]})
            self.assertEqual(X.load_installed(f)["libraries"][0]["path"], "C:/a.PcbLib")
            self.assertIn("saved", X.load_installed(f))


class ReadOnlyTest(unittest.TestCase):
    def test_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.SchDoc"
            p.write_text("x")
            self.assertEqual(X.read_only_files([p, Path(d) / "missing"]), [])
            os.chmod(p, stat.S_IREAD)
            try:
                self.assertEqual(X.read_only_files([p]), [str(p)])
                self.assertIn("git lfs lock", X.read_only_message([str(p)]))
            finally:
                os.chmod(p, stat.S_IREAD | stat.S_IWRITE)

    def test_spec_targets(self):
        self.assertEqual(X.spec_targets("LIBRARY|C:\\a.SchLib\nSYMBOL|x\nFPLIB| C:\\b.PcbLib \n"),
                         ["C:\\a.SchLib", "C:\\b.PcbLib"])


class SpillTest(unittest.TestCase):
    def test_small_inline(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(X.spill("abc", Path(d), "r"), ("abc", ""))

    def test_large_and_target(self):
        with tempfile.TemporaryDirectory() as d:
            text = "x" * (X.SPILL_CHARS + 10)
            short, path = X.spill(text, Path(d), "r")
            self.assertTrue(path and Path(path).read_text() == text)
            self.assertLess(len(short), X.HEAD_CHARS + 200)
            target = str(Path(d) / "sub" / "out.txt")
            same, path = X.spill("abc", Path(d), "r", target)
            self.assertEqual((same, path), ("abc", target))


class JobsTest(unittest.TestCase):
    def test_lifecycle(self):
        async def run():
            jobs = X.Jobs()
            seen = {}

            async def work():
                seen["in_job"] = X.IN_JOB.get()
                await asyncio.sleep(0.05)
                return json.dumps({"success": True, "n": 1})
            started = jobs.start("t", work, progress=lambda: ["step 1"])
            self.assertTrue(started["success"])
            self.assertFalse(jobs.start("t2", work)["success"])  # one at a time
            running = jobs.describe(jobs.active())
            self.assertEqual(running["progress"], ["step 1"])
            self.assertEqual(X.IN_JOB.get(), "")  # the caller is not in the job
            done = await jobs.wait(started["job_id"], 2)
            self.assertEqual(done["status"], "done")
            self.assertEqual(done["result"]["n"], 1)
            self.assertEqual(seen["in_job"], started["job_id"])
            self.assertIsNone(jobs.active())
            self.assertIsNone(await jobs.wait("nope", 0))

            async def boom():
                raise ValueError("bad")
            failed = jobs.start("b", boom)
            out = await jobs.wait(failed["job_id"], 2)
            self.assertEqual(out["status"], "failed")
            self.assertIn("bad", out["result"]["error"])
        asyncio.run(run())


class StaleIndexTest(unittest.TestCase):
    def test_relabel(self):
        with tempfile.TemporaryDirectory() as d:
            lib = Path(d) / "C.PcbLib"
            lib.write_text("x")
            summary = {"problems": {"footprint_not_found": 2},
                       "issues": [{"designator": "R1", "issue": "footprint_not_found", "detail": "RES-0805"},
                                  {"designator": "R2", "issue": "footprint_not_found", "detail": "GONE"}]}
            out = X.mark_stale_index(summary, [str(lib)], lambda p: [{"name": "res-0805"}])
            self.assertEqual(out["problems"], {"footprint_not_found": 1, "footprint_stale_index": 1})
            self.assertEqual(out["issues"][0]["issue"], "footprint_stale_index")
            self.assertIn("Restart Altium", out["stale_index_note"])


if __name__ == "__main__":
    unittest.main()
