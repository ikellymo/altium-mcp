"""library_file: SchLib / PcbLib readers and the pin-vs-pad check (no Altium).

Run from server/:  python -m unittest tests.test_library_file -v
"""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import library_file as L  # noqa: E402


def pascal(text):
    b = text.encode("cp1252")
    return bytes([len(b)]) + b


def binary_pin(designator, name, part=1, hidden=False):
    body = (struct.pack("<i", 2) + b"\x00" + struct.pack("<h", part) + b"\x00" + b"\x00" * 4 +
            pascal("") + bytes([1, 4, 0x32 | (0x04 if hidden else 0)]) +
            struct.pack("<hhh", 30, 30, -10) + struct.pack("<i", 0) + pascal(name) + pascal(designator) +
            b"\x00\x03|&|\x00")
    return struct.pack("<I", len(body) | (1 << 24)) + body


def text_record(text):
    body = text.encode("cp1252") + b"\x00"
    return struct.pack("<I", len(body)) + body


def block(data):
    return struct.pack("<I", len(data)) + data


def footprint_data(name, pads, extra_tracks=1):
    out = block(pascal(name))
    for _ in range(extra_tracks):
        out += b"\x04" + block(b"\x00" * 45)
    for p in pads:
        out += b"\x02" + block(pascal(p)) + block(b"\x00" * 4) + block(b"|&|0") + block(b"") + \
               block(b"\x00" * 120) + block(b"")
    out += b"\x05" + block(b"\x00" * 30) + block(b"\x03abc")
    return out


class BinaryRecordsTest(unittest.TestCase):
    def test_pin(self):
        rec = binary_pin("12", "VIN", part=2, hidden=True)
        pin = L.parse_binary_pin(rec[4:])
        self.assertEqual((pin["designator"], pin["name"], pin["part"], pin["hidden"]), ("12", "VIN", 2, True))
        self.assertEqual((pin["x"], pin["y"], pin["length"]), (300, -100, 300))

    def test_symbol(self):
        data = (text_record("|RECORD=1|LibReference=U_TEST|PartCount=2|ComponentDescription=Test") +
                text_record("|RECORD=41|Name=Category|Text=Power") +
                binary_pin("1", "A") + binary_pin("2", "B") +
                text_record("|RECORD=34|Text=U?|Name=Designator") +
                text_record("|RECORD=45|ModelName=SOT23|ModelType=PCBLIB|IsCurrent=T"))
        sym = L.parse_symbol(data)
        self.assertEqual(sym["name"], "U_TEST")
        self.assertEqual(sym["part_count"], 1)
        self.assertEqual(sym["designator"], "U?")
        self.assertEqual(sym["parameters"], {"Category": "Power"})
        self.assertEqual([p["designator"] for p in sym["pins"]], ["1", "2"])
        self.assertEqual(sym["footprints"][0]["name"], "SOT23")
        self.assertTrue(sym["footprints"][0]["current"])

    def test_footprint_pads(self):
        fp = L.parse_footprint_pads(footprint_data("SOT23", ["1", "2", "3"]))
        self.assertEqual(fp["pads"], ["1", "2", "3"])
        self.assertTrue(fp["complete"])
        self.assertEqual(fp["primitive_counts"], {4: 1, 2: 3, 5: 1})

    def test_unknown_primitive_marks_incomplete(self):
        fp = L.parse_footprint_pads(footprint_data("X", ["1"]) + b"\x63" + block(b""))
        self.assertFalse(fp["complete"])


def sym(name, pins, footprints, params=None, designator="U?"):
    return {"name": name, "designator": designator, "parameters": params if params is not None else {"Category": "x"},
            "pins": [{"designator": d, "part": 1} for d in pins],
            "footprints": [{"name": f, "current": i == 0} for i, f in enumerate(footprints)]}


class CheckLibraryTest(unittest.TestCase):
    FPS = [{"name": "SOT23", "pads": ["1", "2", "3"], "complete": True},
           {"name": "IPL1-112", "pads": ["1", "2", "3", "4", "05"], "complete": True},
           {"name": "DPAK", "pads": ["1", "2", "3", "3", "0"], "complete": True}]

    def kinds(self, symbols, **kw):
        r = L.check_library(symbols, self.FPS, **kw)
        return sorted((i["object"], i["issue"]) for i in r["issues"]), r

    def test_clean(self):
        kinds, r = self.kinds([sym("Q", ["1", "2", "3"], ["SOT23"])])
        self.assertEqual(kinds, [])
        self.assertEqual(r["info"][0]["info"], "duplicate_pad_name")  # DPAK 3

    def test_pad_name_mismatch_is_found(self):
        # the IPL1-112 bug: pad 05 never connects to pin 5
        kinds, r = self.kinds([sym("J", ["1", "2", "3", "4", "5"], ["IPL1-112"])])
        self.assertEqual(kinds, [("J", "pad_without_pin"), ("J", "pin_without_pad")])
        self.assertIn("5", r["issues"][0]["detail"] + r["issues"][1]["detail"])

    def test_nc_pad_and_mechanical(self):
        kinds, _ = self.kinds([sym("D", ["1", "3"], ["SOT23"])], nc_pins={"D": ["2"]})
        self.assertEqual(kinds, [])
        kinds, _ = self.kinds([sym("M", ["1", "2", "3"], ["DPAK"])])
        self.assertEqual(kinds, [])  # pad 0 is mechanical

    def test_missing_things(self):
        s = [sym("A", ["1"], ["NOPE"]), sym("B", ["1"], [], params={}, designator="B1")]
        kinds, _ = self.kinds(s)
        self.assertEqual(kinds, [("A", "missing_footprint"), ("B", "designator_not_set"),
                                 ("B", "missing_parameter"), ("B", "no_footprint")])

    def test_parameter_alternatives(self):
        s = [sym("Q", ["1", "2", "3"], ["SOT23"], params={"Category": "x", "Manufacturer Part Number": "Y"})]
        kinds, _ = self.kinds(s, required_parameters=("Category", "MPN|Manufacturer Part Number"))
        self.assertEqual(kinds, [])

    def test_names_filter(self):
        _, r = self.kinds([sym("A", ["9"], ["SOT23"]), sym("B", ["1", "2", "3"], ["SOT23"])], names=["b"])
        self.assertEqual(r["symbols_checked"], 1)
        self.assertEqual(r["issues_total"], 0)


class ProjectTest(unittest.TestCase):
    def test_documents_and_components(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            prj = os.path.join(d, "P.PrjPcb")
            with open(prj, "w") as f:
                f.write("[Document1]\nDocumentPath=A.SchDoc\n[Document2]\nDocumentPath=B.PcbDoc\n")
            docs = L.project_documents(prj)
            self.assertEqual([os.path.basename(x.replace("\\", "/")) for x in docs], ["A.SchDoc", "B.PcbDoc"])
            records = [{"RECORD": "31"},                                   # header (index -1)
                       {"RECORD": "1", "LIBREFERENCE": "Q"},               # component 0
                       {"RECORD": "2", "OWNERINDEX": "0", "DESIGNATOR": "1"},
                       {"RECORD": "2", "OWNERINDEX": "0", "DESIGNATOR": "2"},
                       {"RECORD": "2", "OWNERINDEX": "0", "DESIGNATOR": "3"},
                       {"RECORD": "34", "OWNERINDEX": "0", "TEXT": "Q1"},
                       {"RECORD": "44", "OWNERINDEX": "0"},                # implementation list = 5
                       {"RECORD": "45", "OWNERINDEX": "5", "MODELNAME": "SOT23", "MODELTYPE": "PCBLIB",
                        "ISCURRENT": "T"}]
            comps = L.sheet_components(records)
            self.assertEqual(comps[0]["designator"], "Q1")
            self.assertEqual(comps[0]["footprints"][0]["name"], "SOT23")
            self.assertEqual(comps[0]["pins"], ["1", "2", "3"])
            orig = L.read_pcblib
            try:
                L.read_pcblib = lambda p: [{"name": "SOT23", "pads": ["1", "2", "3"], "complete": True}]
                out = L.check_project_footprints(prj, ["lib.PcbLib"], lambda p: records)
            finally:
                L.read_pcblib = orig
            self.assertEqual(out["components"], 1)
            self.assertEqual(out["issues_total"], 0)


@unittest.skipUnless(os.environ.get("ALTIUM_TEST_SCHLIB"), "set ALTIUM_TEST_SCHLIB / ALTIUM_TEST_PCBLIB")
class RealLibraryTest(unittest.TestCase):
    def test_reads(self):
        symbols = L.read_schlib(os.environ["ALTIUM_TEST_SCHLIB"])
        footprints = L.read_pcblib(os.environ["ALTIUM_TEST_PCBLIB"])
        self.assertTrue(symbols and footprints)
        self.assertTrue(all(f["complete"] for f in footprints))


if __name__ == "__main__":
    unittest.main()
