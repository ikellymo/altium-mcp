"""Make sense of a project's library links (no Altium needed).

get_library_links (Altium side) lists, for every component of the compiled
project, the symbol library it was placed from, its footprint, the library
path the footprint link names (normally none) and the installed library
Altium actually takes that footprint from; and, when the board is open, each
board component's footprint and the footprint library it names. This module
turns that into the questions a library clean-up asks: does every footprint
resolve, which libraries does the design really use, and does the board
still name libraries that are no longer installed.
"""

import ntpath
import sys
from collections import Counter

# Symbol "libraries" that are not files and so are never installed
_NOT_A_FILE = ("", "*")
_LIBRARY_EXTENSIONS = (".schlib", ".intlib", ".dblib", ".svndblib", ".pcblib", ".pcb3dlib")

DRIVE_REMOTE = 4


def _base(path):
    return ntpath.basename((path or "").replace("/", "\\")).lower()


def _is_library_file(name):
    return (name or "").lower().endswith(_LIBRARY_EXTENSIONS)


def drive_kind(path, get_drive_type=None):
    """'network' for a UNC path or a mapped network drive, 'local' for another
    drive letter, 'unknown' when the drive type can't be read (not Windows)."""
    p = (path or "").replace("/", "\\")
    if p.startswith("\\\\"):
        return "network"
    drive, _ = ntpath.splitdrive(p)
    if not drive or not drive.endswith(":"):
        return "unknown"
    if get_drive_type is None:
        if sys.platform != "win32":
            return "unknown"
        import ctypes
        get_drive_type = ctypes.windll.kernel32.GetDriveTypeW
    try:
        return "network" if get_drive_type(drive + "\\") == DRIVE_REMOTE else "local"
    except Exception:
        return "unknown"


def annotate_installed(data, get_drive_type=None):
    """Add each installed library's kind and drive type, and the count of
    libraries on network drives (Parallels shares, mapped drives)."""
    libraries = data.get("libraries", [])
    for lib in libraries:
        lib["kind"] = ntpath.splitext(lib.get("path", ""))[1].lstrip(".").lower()
        lib["drive"] = drive_kind(lib.get("path", ""), get_drive_type)
    data["on_network_drive"] = sum(1 for lib in libraries if lib["drive"] == "network")
    data["missing_on_disk"] = sum(1 for lib in libraries if lib.get("exists") is False)
    return data


def summarize(links, installed_paths, include_components=False, limit=200):
    """Summary of get_library_links' data: library usage counts, problem
    counts and the first `limit` issues.

    Issue kinds:
      footprint_not_found     the footprint is not in any installed library
      no_footprint            the component has no current footprint model
      footprint_path_pinned   the footprint link names a library path, so it
                              does not resolve by name from installed libraries
      symbol_library_not_installed  the library the part was placed from is
                              not installed (only checked for library files)
      not_on_pcb / not_in_schematic / footprint_differs   schematic and board
                              disagree (only with the board open)
      pcb_library_not_installed  the board component names a footprint
                              library that is not installed
    """
    installed = {_base(p) for p in installed_paths}
    components = links.get("components", [])
    board = links.get("pcb_components", [])
    issues = []

    def issue(designator, kind, detail):
        issues.append({"designator": designator, "issue": kind, "detail": detail})

    sch_by_designator = {}
    for c in components:
        d = c.get("designator", "")
        sch_by_designator[d] = c
        fp = c.get("footprint", "")
        if not fp:
            issue(d, "no_footprint", c.get("library_reference", ""))
        elif not c.get("footprint_found_in"):
            issue(d, "footprint_not_found", fp)
        if c.get("footprint_path"):
            issue(d, "footprint_path_pinned", c["footprint_path"])
        lib = c.get("symbol_library", "")
        if lib not in _NOT_A_FILE and _is_library_file(lib) and _base(lib) not in installed:
            issue(d, "symbol_library_not_installed", lib)

    if links.get("pcb_open"):
        board_designators = set()
        for b in board:
            d = b.get("designator", "")
            board_designators.add(d)
            s = sch_by_designator.get(d)
            if s is None:
                issue(d, "not_in_schematic", b.get("footprint", ""))
            elif s.get("footprint") and b.get("footprint") != s.get("footprint"):
                issue(d, "footprint_differs", f"board {b.get('footprint')} / schematic {s.get('footprint')}")
            lib = b.get("footprint_library", "")
            if lib and _is_library_file(lib) and _base(lib) not in installed:
                issue(d, "pcb_library_not_installed", lib)
        for d in sch_by_designator:
            if d not in board_designators:
                issue(d, "not_on_pcb", sch_by_designator[d].get("footprint", ""))

    out = {
        "project_path": links.get("project_path", ""),
        "pcb_path": links.get("pcb_path", ""),
        "pcb_open": bool(links.get("pcb_open")),
        "components": len(components),
        "pcb_components": len(board),
        "libraries": {
            "symbol": dict(Counter(c.get("symbol_library", "") for c in components).most_common()),
            "footprint_found_in": dict(Counter(c.get("footprint_found_in", "") for c in components).most_common()),
            "pcb_footprint_library": dict(Counter(b.get("footprint_library", "") for b in board).most_common()),
        },
        "problems": dict(Counter(i["issue"] for i in issues).most_common()),
        "issues_total": len(issues),
        "issues": issues[:max(0, limit)],
    }
    for key in ("unsaved_in_altium", "missing_on_disk"):
        if key in links:
            out[key] = links[key]
    if not out["pcb_open"] and out["pcb_path"]:
        out["note"] = "The board is not open in Altium, so board links were not checked; open it and check again."
    if include_components:
        out["component_links"] = components
    return out
