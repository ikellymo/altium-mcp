"""Read symbols and footprints from saved .SchLib / .PcbLib files, without Altium.

Opening a large library in Altium can block it for minutes (a JLCPCB SchLib
holds up to 14,000 symbols), and Altium's footprint index can go stale after a
library is edited. Reading the saved file answers "what is really in this
library" quickly and without touching the running Altium.

Both files are OLE compound files with one storage per symbol / footprint.

SchLib: each symbol storage has a "Data" stream of records, a 4-byte header
(length in the low 24 bits, a type byte on top) and then either |KEY=VALUE|
text (type 0) or a binary record (type 1). Pins are binary records; their
layout (record id 2):

    int32 2, u8 0, int16 owner part, u8 display mode, 4 x u8 pin symbols,
    pascal description, u8 formal type, u8 electrical type, u8 flags,
    int16 length, int16 x, int16 y, int32 colour, pascal name,
    pascal designator, ...

flags: bits 0-1 orientation, 0x04 hidden.

PcbLib: each footprint storage has a "Parameters" stream (|PATTERN=<name>|..)
and a "Data" stream: a name block, then primitives, each a type byte and a
fixed number of length-prefixed blocks. A pad (type 2) has six blocks; the
first holds its name (designator) as a pascal string.

Only the standard library is used.
"""

import ntpath
import struct
from collections import Counter
from pathlib import Path

from schdoc_reader import CompoundFile, parse_records

_NOSTREAM = 0xFFFFFFFF

# PcbLib primitive type -> number of length-prefixed blocks that follow it
_PCB_BLOCKS = {
    1: 1,    # arc
    2: 6,    # pad
    3: 1,    # via
    4: 1,    # track
    5: 2,    # text (properties, then the string)
    6: 1,    # fill
    11: 1,   # region
    12: 1,   # component body (3D)
}
_PCB_PAD = 2


class OleTree(CompoundFile):
    """CompoundFile that also knows the directory tree (storages and their
    children), so streams of the same name in different storages can be told
    apart."""

    def __init__(self, data: bytes):
        super().__init__(data)
        dir_data = self._chain(struct.unpack_from("<I", data, 48)[0])
        self.links = []
        for off in range(0, len(dir_data), 128):
            left, right, child = struct.unpack_from("<III", dir_data, off + 68)
            self.links.append((left, right, child))

    def children(self, index: int) -> list:
        """Indices of the direct children of the storage at `index`."""
        out, stack = [], [self.links[index][2]] if index < len(self.links) else []
        seen = set()
        while stack:
            i = stack.pop()
            if i == _NOSTREAM or i in seen or i >= len(self.entries):
                continue
            seen.add(i)
            out.append(i)
            left, right, _ = self.links[i]
            stack.extend((left, right))
        return out

    def read_entry(self, index: int) -> bytes:
        _name, _type, start, size = self.entries[index]
        raw = self._mini_chain(start) if size < self.mini_cutoff else self._chain(start)
        return raw[:size]

    def storages(self) -> dict:
        """{storage name: {stream name: bytes}} for the root's child storages."""
        out = {}
        for i in self.children(0):
            name, obj_type, _s, _z = self.entries[i]
            if obj_type != 1:
                continue
            streams = {}
            for j in self.children(i):
                sname, stype, _s2, _z2 = self.entries[j]
                if stype == 2:
                    streams[sname] = self.read_entry(j)
            out[name] = streams
        return out


def _pascal(buf: bytes, off: int):
    n = buf[off]
    return buf[off + 1:off + 1 + n].decode("cp1252", "replace"), off + 1 + n


def _split_records(stream: bytes):
    """(kind, body) for every record of a SchLib Data stream."""
    off = 0
    while off + 4 <= len(stream):
        header = struct.unpack_from("<I", stream, off)[0]
        length, kind = header & 0xFFFFFF, header >> 24
        yield kind, stream[off + 4:off + 4 + length]
        off += 4 + length


def parse_binary_pin(body: bytes) -> dict:
    """Decode a binary pin record; None when it is not one."""
    if len(body) < 8 or struct.unpack_from("<i", body, 0)[0] != 2:
        return None
    off = 4 + 1
    owner_part = struct.unpack_from("<h", body, off)[0]
    off += 2 + 1 + 4
    description, off = _pascal(body, off)
    _formal, electrical, flags = body[off], body[off + 1], body[off + 2]
    off += 3
    length, x, y = struct.unpack_from("<hhh", body, off)
    off += 6 + 4
    name, off = _pascal(body, off)
    designator, off = _pascal(body, off)
    return {"designator": designator, "name": name, "part": owner_part,
            "electrical": electrical, "hidden": bool(flags & 0x04),
            "x": x * 10, "y": y * 10, "length": length * 10, "description": description}


def _text_pin(rec: dict) -> dict:
    """Pin stored as a text record (RECORD=2), as older files do."""
    return {"designator": rec.get("DESIGNATOR", ""), "name": rec.get("NAME", ""),
            "part": int(rec.get("OWNERPARTID", "1") or 1),
            "electrical": int(rec.get("ELECTRICAL", "0") or 0),
            "hidden": rec.get("ISHIDDEN", "").upper() == "T",
            "x": int(rec.get("LOCATION.X", 0) or 0) * 10,
            "y": int(rec.get("LOCATION.Y", 0) or 0) * 10,
            "length": int(rec.get("PINLENGTH", 0) or 0) * 10, "description": ""}


def parse_symbol(data: bytes) -> dict:
    """One SchLib symbol's Data stream -> name, designator, parameters,
    footprint models and pins."""
    sym = {"name": "", "description": "", "part_count": 1, "designator": "",
           "parameters": {}, "footprints": [], "pins": []}
    for kind, body in _split_records(data):
        if kind == 1:
            pin = parse_binary_pin(body)
            if pin is not None:
                sym["pins"].append(pin)
            continue
        rec = parse_records(struct.pack("<I", len(body)) + body)[0]
        if not rec:
            continue
        r = rec.get("RECORD")
        if r == "1":
            sym["name"] = rec.get("LIBREFERENCE", "") or rec.get("DESIGNITEMID", "")
            sym["description"] = rec.get("COMPONENTDESCRIPTION", "")
            # PartCount counts one extra (the "part 0" of Altium's numbering)
            sym["part_count"] = max(1, int(rec.get("PARTCOUNT", "2") or 2) - 1)
        elif r == "2":
            sym["pins"].append(_text_pin(rec))
        elif r == "34":
            sym["designator"] = rec.get("TEXT", "")
        elif r == "41":
            name = rec.get("NAME", "")
            if name:
                sym["parameters"][name] = rec.get("TEXT", "")
        elif r == "45" and rec.get("MODELTYPE", "").upper() == "PCBLIB":
            sym["footprints"].append({
                "name": rec.get("MODELNAME", ""),
                "current": rec.get("ISCURRENT", "").upper() == "T",
                "library": rec.get("MODELDATAFILEENTITY0", "") and rec.get("MODELDATAFILEKIND0", ""),
                "library_path": rec.get("LIBRARYPATH", "") or rec.get("DATAFILELIBRARYPATH", ""),
            })
    return sym


def read_schlib(path) -> list:
    """Every symbol of a .SchLib, in file order of storages."""
    tree = OleTree(Path(path).read_bytes())
    out = []
    for storage, streams in tree.storages().items():
        if "Data" not in streams:
            continue
        sym = parse_symbol(streams["Data"])
        sym["name"] = sym["name"] or storage
        out.append(sym)
    return out


def parse_footprint_pads(data: bytes) -> dict:
    """Pad names of one PcbLib footprint Data stream. 'complete' is False when
    an unknown primitive type stopped the walk (pads after it are missing)."""
    off = 0
    if len(data) >= 4:
        off = 4 + struct.unpack_from("<I", data, 0)[0]   # name block
    pads, counts, complete = [], Counter(), True
    while off < len(data):
        kind = data[off]
        off += 1
        blocks = _PCB_BLOCKS.get(kind)
        if blocks is None:
            complete = False
            break
        counts[kind] += 1
        for b in range(blocks):
            if off + 4 > len(data):
                complete = False
                break
            n = struct.unpack_from("<I", data, off)[0]
            block = data[off + 4:off + 4 + n]
            if kind == _PCB_PAD and b == 0 and block:
                pads.append(_pascal(block, 0)[0])
            off += 4 + n
    return {"pads": pads, "primitive_counts": dict(counts), "complete": complete}


def read_pcblib(path) -> list:
    """Every footprint of a .PcbLib with its pad names."""
    tree = OleTree(Path(path).read_bytes())
    out = []
    for storage, streams in tree.storages().items():
        if "Data" not in streams or storage in ("Library", "Models", "Textures", "ModelsNoEmbed"):
            continue
        name = storage
        params = streams.get("Parameters", b"")
        if params:
            rec = parse_records(params[4:] if len(params) > 4 and params[3] == 0 and
                                params[4:5] == b"|" else params)
            for r in rec:
                if r and r.get("PATTERN"):
                    name = r["PATTERN"]
                    break
        fp = parse_footprint_pads(streams["Data"])
        fp["name"] = name
        out.append(fp)
    return out


# ---------------------------------------------------------------- checking

# The library README requires only Category. Callers can ask for more; "A|B"
# accepts either name (libraries mix "Manufacturer_Part_Number" and
# "Manufacturer Part Number").
REQUIRED_PARAMETERS = ("Category",)


def _pin_key(designator: str) -> str:
    return designator.strip().upper()


def check_library(symbols: list, footprints: list, required_parameters=REQUIRED_PARAMETERS,
                  names=None, nc_pins=None, limit=500) -> dict:
    """Cross-check symbols against footprints.

    Per symbol (all of its PCBLIB footprint models, current and alternates):
      missing_footprint        the model names a footprint not in the PcbLib
      no_footprint             the symbol has no PCBLIB model at all
      no_current_footprint     models exist but none is marked current
      pin_without_pad          a pin designator has no pad of that name
      pad_without_pin          a pad name (not '' / '0', i.e. not mechanical)
                               has no pin, and is not declared NC
      duplicate_pin            one designator on two pins of the same part
      missing_parameter        a required parameter is absent or empty
      designator_not_set       designator is empty or has no '?'
    Per footprint:
      duplicate_pad_name       allowed for thermal / multi-pad pins, reported
                               as info
      unparsed_primitives      the walk stopped early; pad list may be short

    nc_pins: {symbol name: [pad names allowed without a pin]}.
    """
    nc_pins = {k: {_pin_key(p) for p in v} for k, v in (nc_pins or {}).items()}
    fp_by_name = {f["name"].upper(): f for f in footprints}
    wanted = {n.upper() for n in names} if names else None
    issues, info = [], []

    def issue(obj, kind, detail):
        issues.append({"object": obj, "issue": kind, "detail": detail})

    for f in footprints:
        dup = [p for p, c in Counter(_pin_key(p) for p in f["pads"] if p).items() if c > 1]
        if dup:
            info.append({"object": f["name"], "info": "duplicate_pad_name", "detail": ", ".join(sorted(dup))})
        if not f["complete"]:
            issue(f["name"], "unparsed_primitives", "pad list may be incomplete")

    checked = 0
    for s in symbols:
        if wanted is not None and s["name"].upper() not in wanted:
            continue
        checked += 1
        name = s["name"]
        for p in required_parameters:
            if not any((s["parameters"].get(alt.strip()) or "").strip() for alt in p.split("|")):
                issue(name, "missing_parameter", p)
        if "?" not in (s["designator"] or ""):
            issue(name, "designator_not_set", s["designator"] or "(empty)")
        per_part = Counter((pin["part"], _pin_key(pin["designator"])) for pin in s["pins"])
        dups = sorted({d for (part, d), c in per_part.items() if c > 1})
        if dups:
            issue(name, "duplicate_pin", ", ".join(dups))
        if not s["footprints"]:
            issue(name, "no_footprint", "")
            continue
        if not any(m["current"] for m in s["footprints"]):
            issue(name, "no_current_footprint", ", ".join(m["name"] for m in s["footprints"]))
        pins = {_pin_key(p["designator"]) for p in s["pins"] if p["designator"].strip()}
        for model in s["footprints"]:
            fp = fp_by_name.get(model["name"].upper())
            label = f"{model['name']}{' (current)' if model['current'] else ''}"
            if fp is None:
                issue(name, "missing_footprint", label)
                continue
            pads = {_pin_key(p) for p in fp["pads"]}
            mech = {"", "0"}
            no_pad = sorted(pins - pads, key=_natural)
            no_pin = sorted(pads - pins - mech - nc_pins.get(name, set()), key=_natural)
            if no_pad:
                issue(name, "pin_without_pad", f"{label}: {', '.join(no_pad)}")
            if no_pin:
                issue(name, "pad_without_pin", f"{label}: {', '.join(no_pin)}")
    return {
        "symbols": len(symbols), "symbols_checked": checked, "footprints": len(footprints),
        "problems": dict(Counter(i["issue"] for i in issues).most_common()),
        "issues_total": len(issues), "issues": issues[:max(0, limit)], "info": info[:max(0, limit)],
    }


def _natural(s: str):
    import re
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def footprint_in_file(pcblib_paths, footprint: str) -> str:
    """Path of the first PcbLib file whose saved content holds `footprint`
    ('' if none). Used to tell a stale Altium index from a missing footprint."""
    want = footprint.upper()
    for path in pcblib_paths:
        try:
            if any(f["name"].upper() == want for f in read_pcblib(path)):
                return str(path)
        except (OSError, ValueError, KeyError, IndexError, struct.error):
            continue
    return ""


def base(path: str) -> str:
    return ntpath.basename((path or "").replace("/", "\\"))


# ---------------------------------------------------------------- projects

def project_documents(prjpcb) -> list:
    """Full paths of the documents a .PrjPcb lists (DocumentPath= lines),
    resolved against the project folder."""
    root = ntpath.dirname(str(prjpcb).replace("/", "\\"))
    text = Path(prjpcb).read_text(encoding="utf-8", errors="replace")
    out = []
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip().lower() == "documentpath" and value.strip():
            v = value.strip()
            full = v if ntpath.isabs(v) else ntpath.normpath(ntpath.join(root, v))
            out.append(full)
    return out


def sheet_components(records: list) -> list:
    """Components of a sheet from read_schdoc records: designator, library
    reference, symbol library, footprint models and pin designators.
    Children point at their owner by OWNERINDEX (the record number minus
    one); footprint models hang under an implementation list, so the owner
    chain is followed up to the component."""
    comps = {i - 1: {"designator": "", "library_reference": r.get("LIBREFERENCE", ""),
                     "symbol_library": r.get("SOURCELIBRARYNAME", ""), "footprints": [], "pins": []}
             for i, r in enumerate(records) if r and r.get("RECORD") == "1"}

    def owner(rec):
        try:
            return int(rec.get("OWNERINDEX", "") or -9)
        except ValueError:
            return -9

    def component_of(index):
        for _ in range(6):
            if index in comps:
                return index
            if not 0 <= index + 1 < len(records) or not records[index + 1]:
                return None
            index = owner(records[index + 1])
        return None

    for r in records:
        if not r:
            continue
        c = component_of(owner(r))
        if c is None:
            continue
        kind = r.get("RECORD")
        if kind == "34":
            comps[c]["designator"] = r.get("TEXT", "")
        elif kind == "45" and r.get("MODELTYPE", "").upper() == "PCBLIB":
            comps[c]["footprints"].append({"name": r.get("MODELNAME", ""),
                                           "current": r.get("ISCURRENT", "").upper() == "T",
                                           "library_path": r.get("MODELDATAFILEENTITY0", "")})
        elif kind == "2":
            comps[c]["pins"].append(r.get("DESIGNATOR", ""))
    return list(comps.values())


def check_project_footprints(prjpcb, pcblib_paths, read_schdoc, include_components=False, limit=200) -> dict:
    """Resolve every schematic component's current footprint by name against
    the given PcbLib files, the way Altium resolves an unpinned link (first
    library in the list wins), and compare pins with pads. Works from the
    saved files only; Altium is not used.

    Issues: no_footprint, footprint_not_found (in none of the libraries),
    pin_without_pad, pad_without_pin (pads '' and '0' are mechanical),
    sheet_unreadable, sheet_missing."""
    libraries = []
    for path in pcblib_paths:
        try:
            libraries.append((path, {f["name"].upper(): f for f in read_pcblib(path)}))
        except Exception as e:  # report and go on
            libraries.append((path, None))
    issues, components, used = [], [], Counter()

    def issue(sheet, designator, kind, detail):
        issues.append({"sheet": ntpath.basename(sheet), "designator": designator, "issue": kind, "detail": detail})

    sheets = [d for d in project_documents(prjpcb) if d.lower().endswith(".schdoc")]
    for sheet in sheets:
        try:
            records = read_schdoc(sheet)
        except FileNotFoundError:
            issue(sheet, "", "sheet_missing", sheet)
            continue
        except Exception as e:
            issue(sheet, "", "sheet_unreadable", f"{type(e).__name__}: {e}")
            continue
        for c in sheet_components(records):
            d = c["designator"]
            models = c["footprints"]
            current = [m for m in models if m["current"]] or models[:1]
            entry = {"sheet": ntpath.basename(sheet), **c, "footprint": "", "found_in": ""}
            components.append(entry)
            if not current:
                issue(sheet, d, "no_footprint", c["library_reference"])
                continue
            name = current[0]["name"]
            entry["footprint"] = name
            hit = next(((p, lib[name.upper()]) for p, lib in libraries if lib and name.upper() in lib), None)
            if hit is None:
                issue(sheet, d, "footprint_not_found", name)
                continue
            entry["found_in"] = hit[0]
            used[hit[0]] += 1
            pads = {p.strip().upper() for p in hit[1]["pads"]} - {"", "0"}
            pins = {p.strip().upper() for p in c["pins"] if p.strip()}
            if pins - pads:
                issue(sheet, d, "pin_without_pad", f"{name}: {', '.join(sorted(pins - pads, key=_natural))}")
            if pins and pads - pins:
                issue(sheet, d, "pad_without_pin", f"{name}: {', '.join(sorted(pads - pins, key=_natural))}")
    out = {
        "project": str(prjpcb), "sheets": len(sheets), "components": len(components),
        "libraries_read": [{"path": p, "footprints": len(lib) if lib else None,
                            "error": None if lib is not None else "unreadable"} for p, lib in libraries],
        "footprints_found_in": dict(used.most_common()),
        "problems": dict(Counter(i["issue"] for i in issues).most_common()),
        "issues_total": len(issues), "issues": issues[:max(0, limit)],
    }
    if include_components:
        out["component_links"] = components
    return out
