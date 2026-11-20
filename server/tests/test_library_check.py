"""Offline tests for library_check (no Altium needed).

Run from server/:  python -m unittest tests.test_library_check -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import library_check as lc  # noqa: E402

LIB = "C:\\Users\\me\\projects\\lib\\Components.PcbLib"
INSTALLED = ["C:\\Users\\me\\projects\\lib\\Components.SchLib", LIB,
             "X:\\jlc\\jlcpcb_2025_04_capacitors_basic.schlib"]


def comp(designator, footprint="CAP-0402", found=LIB, symbol="Components.SchLib", path="", logical=None):
    return {"designator": designator, "logical_designator": logical or designator, "sheet": "A.SchDoc",
            "library_reference": "X", "symbol_library": symbol, "footprint": footprint,
            "footprint_path": path, "footprint_found_in": found}


def board(designator, footprint="CAP-0402", library="Components.PcbLib"):
    return {"designator": designator, "footprint": footprint, "footprint_library": library}


class SummarizeTests(unittest.TestCase):
    def test_clean_project_has_no_issues(self):
        links = {"project_path": "P.PrjPcb", "pcb_path": "B.PcbDoc", "pcb_open": True,
                 "components": [comp("C1"), comp("C2", symbol="jlcpcb_2025_04_capacitors_basic.schlib")],
                 "pcb_components": [board("C1"), board("C2")]}
        out = lc.summarize(links, INSTALLED)
        self.assertEqual(out["issues"], [])
        self.assertEqual(out["problems"], {})
        self.assertEqual(out["libraries"]["footprint_found_in"], {LIB: 2})
        self.assertEqual(out["libraries"]["pcb_footprint_library"], {"Components.PcbLib": 2})

    def test_schematic_side_issues(self):
        links = {"pcb_open": False, "pcb_path": "B.PcbDoc",
                 "components": [comp("U1", footprint="QFN", found=""),
                                comp("U2", footprint=""),
                                comp("U3", path="X:\\old\\SamacSys.PcbLib"),
                                comp("U4", symbol="SamacSys.SchLib"),
                                comp("U5", symbol="*"),
                                comp("Y2", symbol="Altium Content Vault")]}
        out = lc.summarize(links, INSTALLED)
        kinds = {(i["designator"], i["issue"]) for i in out["issues"]}
        self.assertEqual(kinds, {("U1", "footprint_not_found"), ("U2", "no_footprint"),
                                 ("U3", "footprint_path_pinned"), ("U4", "symbol_library_not_installed")})
        self.assertIn("note", out)  # board closed: its links were not checked

    def test_board_side_issues(self):
        links = {"pcb_open": True,
                 "components": [comp("C1"), comp("C2"), comp("C8_CAN1", logical="C8")],
                 "pcb_components": [board("C1", library="VCU_Power.PcbLib"),
                                    board("C8_CAN1", footprint="CAP-0603"),
                                    board("Z9")]}
        out = lc.summarize(links, INSTALLED)
        kinds = {(i["designator"], i["issue"]) for i in out["issues"]}
        self.assertEqual(kinds, {("C1", "pcb_library_not_installed"), ("C8_CAN1", "footprint_differs"),
                                 ("Z9", "not_in_schematic"), ("C2", "not_on_pcb")})
        self.assertEqual(out["problems"]["not_on_pcb"], 1)

    def test_vault_and_blank_board_libraries_are_not_checked(self):
        links = {"pcb_open": True, "components": [comp("Y2")],
                 "pcb_components": [board("Y2", library="Vault")]}
        self.assertEqual(lc.summarize(links, INSTALLED)["issues"], [])

    def test_installed_names_compare_without_case_or_folder(self):
        links = {"pcb_open": False, "components": [comp("C1", symbol="components.schlib")]}
        self.assertEqual(lc.summarize(links, ["d:/other/COMPONENTS.SCHLIB"])["issues"], [])

    def test_limit_keeps_the_counts(self):
        links = {"pcb_open": False, "components": [comp(f"U{i}", found="") for i in range(10)]}
        out = lc.summarize(links, INSTALLED, limit=3)
        self.assertEqual(len(out["issues"]), 3)
        self.assertEqual(out["issues_total"], 10)
        self.assertEqual(out["problems"], {"footprint_not_found": 10})

    def test_include_components(self):
        links = {"pcb_open": False, "components": [comp("C1")]}
        self.assertNotIn("component_links", lc.summarize(links, INSTALLED))
        self.assertEqual(len(lc.summarize(links, INSTALLED, include_components=True)["component_links"]), 1)


class InstalledTests(unittest.TestCase):
    def test_drive_kinds(self):
        remote = {"X:\\": lc.DRIVE_REMOTE, "C:\\": 3}
        get = remote.get
        self.assertEqual(lc.drive_kind("\\\\Mac\\Electronics\\a.SchLib", get), "network")
        self.assertEqual(lc.drive_kind("X:\\Libraries\\a.SchLib", get), "network")
        self.assertEqual(lc.drive_kind("C:/Users/me/a.SchLib", get), "local")
        self.assertEqual(lc.drive_kind("relative.SchLib", get), "unknown")

    def test_drive_type_failure_is_unknown(self):
        def boom(_):
            raise OSError("no")
        self.assertEqual(lc.drive_kind("C:\\a.SchLib", boom), "unknown")

    def test_annotate_installed(self):
        data = {"count": 2, "libraries": [{"path": "X:\\a\\SamacSys.PcbLib", "exists": True},
                                          {"path": "C:\\b\\Components.SchLib", "exists": False}]}
        out = lc.annotate_installed(data, {"X:\\": lc.DRIVE_REMOTE, "C:\\": 3}.get)
        self.assertEqual([l["kind"] for l in out["libraries"]], ["pcblib", "schlib"])
        self.assertEqual([l["drive"] for l in out["libraries"]], ["network", "local"])
        self.assertEqual(out["on_network_drive"], 1)
        self.assertEqual(out["missing_on_disk"], 1)


if __name__ == "__main__":
    unittest.main()
