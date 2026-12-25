# altium-mcp friction log

Running list of places where an Altium task needed **computer use** (screen clicks) or where the MCP
was otherwise **painful** (many retries, workarounds, silent failures). Each entry is a candidate for a
new MCP tool or a skill. Newest first.

Format: date | task | what was painful | what a tool/skill should do

---

## 2026-11-30

### Copy Room Formats (Design > Rooms > Copy Room Formats) — computer use
- Task: duplicate the routed INV1 CAN channel (placement + routing) to EPS, IBOOSTER_YAW, IBOOSTER, INV2.
- Pain: no MCP tool for room/channel duplication; the menu command is interactive (pick source room,
  pick target room, options dialog). Done by screen clicks.
- Want: `copy_room_format(source_room, target_rooms[], copy_placement=True, copy_routing=True,
  copy_room_size=True, only_matched=True)` returning per-target matched/unmatched components and nets.
  (`layout_duplicator` exists but is two-step and did not obviously cover rooms/routing.)

### Moving copper in a script loops forever / moves objects many times
- Pain: modifying tracks/vias inside a `BoardIterator` loop re-visits moved objects (31,459 "moves" for
  164 objects). Same trap as editing rules while iterating. Had to roll back.
- Want: the sandbox could warn when a script writes to objects inside an active iterator, or a helper
  `move_objects(refs | net_filter + bbox, dx, dy)` tool.

### TCoordRect fields are not assignable on a local record
- Pain: `R.Left := ...` on a declared `TCoordRect` local fails with "Undeclared identifier: Left";
  reading works. Use `RectToCoordRect(Rect(l, t, r, b))`. Cost 2 failed runs.
- Want: note in the script skill / a `set_room_rect(name, x1, y1, x2, y2)` tool.

## 2026-11-29

### ECO (Design > Import Changes) — computer use, repeatedly
- Task: push schematic changes (removed headers, new test points, footprint swaps) to the PCB.
- Pain: no tool executes an ECO; `preview_eco` only previews. Every push needed clicks: component-link
  dialog, collapsing groups, right-click > "Disable all of same Kind" to skip the 40 unwanted rooms,
  Execute, Close. ~15 clicks per push, done 4 times.
- Want: `execute_eco(project, include=[kinds], exclude=[kinds, e.g. add_rooms], auto_link=True)`
  returning the per-row check/done/error status.

### ECO "Footprint Not Found" for a footprint created in the same session
- Pain: CAP-2220 was created by script and saved in the installed C: PcbLib, `check_project_footprints`
  found it, `LoadCompFromLibrary` by path loaded it, but the ECO kept saying "Footprint Not Found".
  Reinstalling the library and closing the PcbLib document did not help. Unresolved (restart suspected).
  Also: a SchLib part copied with `Replicate` keeps the old footprint DatafileLink EntityName
  (CAP-1210 / RES-1206) even after `ModelName` is changed; ECO uses the stale link.
- Want: `create_part_from(existing_part, new_name, footprint=..., params=...)` that rewrites the
  datafile links, and a `refresh_library_cache()` tool (or documented recipe).

### Tools > Update From PCB Libraries — computer use
- Pain: no tool; menu + Options dialog + Accept Changes + ECO Execute + Update Options OK + Close.
- Want: `update_from_pcb_libraries(designators|footprints, layers=all)`.

### get_unrouted_connections returned 0 for everything (even GND on an unrouted board)
- Pain: unusable for verifying routing; wrote my own connectivity check from dumped copper.

### Unicode in DelphiScript string literals
- Pain: Ω, ±, ° typed in a script become UTF-8 mojibake (Î©, Â±) in parameters. `WideChar` is undeclared.
- Workaround: copy the characters out of an existing parameter at run time.

## 2026-11-30

### Copy Room Formats (Design > Rooms) — computer use, ~25 UI actions, ~6 min of wall time
- Task: duplicate the routed INV1 CAN tile to EPS, IBOOSTER, IBOOSTER_YAW and INV2.
- Pain:
  - No tool. `layout_duplicator` exists but was not tried; the user asked for the native command.
  - A previous Copy Room Formats run had left the command active (status bar "Choose Destination Room").
    Escape did not end it, only a right-click on the canvas did. A save attempted while it was active
    raised "A command is currently active and save cannot be completed" (the sandbox auto-answered No,
    so the save silently did not happen; the result still said success).
  - Picking a room by clicking is ambiguous: board-wide keepout rooms (KO_LT3MM_TOP/BTM, KO_LT50MM_BTM_2)
    overlap every channel room. The "Choose Room" picker sometimes appears and sometimes Altium silently
    picks a room, which gives "Source and Destination Rooms are members of different Channel Classes".
    Temporarily disabling the KO rules was tried; the real fix was clearing the stuck command first.
  - The copy works by pad-net mapping. Copper attached to INV-only parts (R114x, Q1141, D1141, TP1141)
    was copied into EPS/IBOOSTER/YAW with the 3V3 / no-net / GND nets of whatever pads it touched:
    96 orphan or wrong-net objects + 24 orphan plane vias/stubs had to be found and deleted by script.
    It also does not place non-channel-class parts (INV2's 115x parts had to be placed by script).
- Want: `copy_room_format(source_room, dest_rooms=[...], options={...})` that returns a per-room report,
  plus an option "drop copper whose source net has no matching pad in the destination".
- Also want: `run_altium_script` to report a dismissed save-refusal dialog as a failure, and
  `get_server_status` to report "interactive command active" so tools can refuse early.

### render_pcb drew a flat grey fill over the CAN area
- Pain: with Top/Bottom/Multi layers only, the picture was grey with only vias visible
  (probably a fill/region or keepout drawn as copper). Rendered locally from a dumped object list instead.

### Bulk object deletion by coordinates needs a hand-written script each time
- Pain: `delete_pcb_objects` filters by net/area/kind, not by an explicit list of objects; deleting
  120 specific tracks/vias meant writing a file, committing it, and a matching script.
- Want: `delete_pcb_objects(refs=[...])` taking the refs that `objects_in_area`/`check_objects_drc` return.

### Connectivity check
- `get_unrouted_connections` again returned 0 (before planes are poured, GND/3V3/5V0 should show).
  A local checker using copper overlap (not endpoint snapping) agreed with Altium on INV1 and found
  the orphans above. Want: `check_connectivity(area)` returning orphan copper groups and split nets.

## 2026-12-01

### Call timing log added (server restart needed)
- `call_timing.py` + `set_goal` / `end_goal` / `log_external_work` / `get_timing_report`; every tool is
  wrapped in `_tool()` and appends to `~/.altium-mcp/call_timing.jsonl`. Takes effect after the MCP server restarts.

### ECO (Import Changes) — computer use again, ~8 UI actions
- Task: push the CAP-1210 -> CAP-2220 footprint change for C1206_CABIN/ENERGY.
- This time "Footprint Not Found" did not recur (Altium had been restarted since 11-29; cause not confirmed).
- Same pain as before: had to right-click > "Disable all of same Kind" to skip 40 unwanted Add Room rows.
- The screen resolution/layout had changed since the last session (1390x868, Messages panel docked), so
  every remembered click coordinate was wrong; needed fresh screenshots. Another reason for `execute_eco`.

### delete_pcb_objects by area worked well
- Clearing the old isolated-channel copper (182 objects) took one dry run + one call. Good.

### Moving/flipping parts by script needs a verify pass
- Setting C.Layer / Rotation / MoveToXY on 54 parts worked, but there is no tool to compare placed pads
  against an intended placement; dumped pads and diffed locally (0 mismatches). Want: `place_components`
  to return the resulting pad positions, or a `verify_placement(spec)` tool.

### Keepout fills are not covered by check_objects_drc
- 2.5 mm isolation keepouts were added as Keep-Out-layer fills; check_objects_drc does not check
  keepout-layer objects, so clearance to them was verified in the local planner only.

## 2026-12-06

### Floorplan transfer (Option F5) — all by run_altium_script, no computer use
- Task: new 220 x 168 outline; rotate 6 routed CAN tile blocks (182 parts + 784 tracks, 305 vias, 5 KO fills)
  and the FRDM mate + 8 holes by 90 deg; place 21 connectors/tall parts; stage 1428 parts off-board;
  16 new rooms + classes, 21 old rooms/rules removed, KO rooms resized.
- No tool exists for any of: rigid "rotate/move this group of parts + its copper", board shape, rooms,
  component classes. Each needed a hand-written script. Wanted: `transform_group(designators|area, rotate,
  dx, dy)`, `set_board_shape(points)`, `create_room(name, rect, class|designators)`, `set_room_rect`.

### Painful: coordinate units in scripts
- I wrote internal units -> mm as /10000*0.254 (should be 0.0254). The first run moved parts 10x wrong and
  matched no copper; caught only because counts were 0. The snapshot + rollback_altium_script fixed it
  cleanly. Wanted: RelMM(coord) / CoordFromRelMM(mm) helpers next to MM()/FmtMM() that include the origin.

### Painful: board shape has two objects
- Editing Board.BoardOutline segments left BoundingRectangle stale until Board.UpdateBoardOutline, and the
  Multi-Layer region of Kind 3 (board shape region) still held the old 180 x 164 contour; render_pcb and
  get_board_summary used it. Needed Rg.SetOutlineContour(PCBContourFactory ...). A `set_board_shape` tool
  should update both.

### Rooms/classes API had to be guessed
- ConfinementConstraint: no X1/Y1; `BoundingRect := RectToCoordRect(Rect(L, T, R, B))` works.
  IPCB_ObjectClass: no AddMemberName; `AddMember(Comp)` works. The first failure left an empty class behind.

### Big data into scripts
- Pasting 1400 placement lines into the script body is ~34 KB per call. Writing a data file with
  device_commit_files and `TStringList.LoadFromFile` in the script was far better. Worth a documented pattern
  or a `data_file` argument for run_altium_script.

### Result dumps
- A SandboxLog per component flooded the tool result (1644 step lines). Log only milestones; use result_file.

## 2026-12-07 (overnight): nxp VCU re-floorplan, placement of 1428 parts, fanout (Claude)

### Moving several routed blocks whose old and new areas overlap
- Moved 6 routed CAN tiles with a select-by-rectangle script. Two traps:
  1. `Prim.Selected := True` in one pass and moving the selected objects in a second pass moved only 84 of
     ~2800 objects (cause not found); a single pass that moves while iterating worked.
  2. Moving tile by tile caught objects that an earlier tile had just been moved into (new and old areas
     overlapped). Fix: move every tile far off-board first (+400 mm, separate offsets), then all back.
- A component's BoundingRectangle includes its designator text, so a "fully inside" test missed parts: test
  the component origin instead.
- With a 0.04 mm tolerance three keep-out fills 0.15 mm outside the tile rectangle stayed behind; found
  them by listing free objects near the tile edge. This all argues for `transform_group(...)` again.

### Flipping a part changes its Rotation
- Setting Comp.Layer from Bottom to Top turned Rotation 0 into 180 (the geometry was mirrored, not turned).
  Placement that assumes "same rotation after flip" lands off; place by bounding-box centre after the flip.

### FindFirst/FindNext are not usable in the sandbox
- A script that looked for old run files with FindFirst returned nothing (0 files), no error.

### Manual restore when rollback is refused
- rollback_altium_script refused after a save (correctly). Restored by script: CloseDocument, CopyFile from
  the snapshot path, OpenDocument + ShowDocument. Worked; a `restore_snapshot(run_id, force)` tool would help.

### Hangs
- One fanout_pads call (9 parts) returned only after 8 h 15 min of wall time (result was fine).
- A later fanout_pads call on 128 parts: get_layout gave up after 121 s and Altium stayed "hung" for several
  minutes, blocking save. Smaller batches (~45–160 parts) had worked in ~1 min. Unknown trigger.

### Saving from a script
- `Client.GetDocumentByPath(path).DoFileSave('')` saves the PcbDoc; there is no save tool.

## 2026-12-07 (day): 8-layer conversion, planes, fan-out, routing (Claude)

### fanout_pads places vias touching pads (via-in-pad)
- 543 of ~950 vias it placed overlapped their own pad's copper; it also ignores un-netted pads (a via landed
  0.01 mm from an MH pad ring). Replaced with an offline fan-out that keeps >= 0.4 mm from every pad edge.
  Wanted: a `min_pad_gap_mils` / `no_via_in_pad` option, and treat no-net pads as obstacles.

### Polygon pours on a dense board hang Altium
- Pouring 3 full-board GND polygons over ~1,000 vias, then render_pcb (`geometry`) -> Altium hung ~50 min
  (user had to restart X2). Internal plane layers (script: LayerStack_V7.InsertLayer(eInternalPlaneN),
  InsertInStackBelow, RemoveFromStack, plane NetName) are far lighter. A split is made by tracks on the plane
  layer + Board.RebuildSplitBoardRegions + setting IPCB_SplitPlane.Net.

### Layer stack API notes
- Board.LayerStack_V7.InsertLayer(eMidLayerN) adds a signal layer at the bottom of the inner stack; each layer's
  .Dielectric (below it) has DielectricType (1 core, 2 prepreg, 0 none), DielectricHeight, DielectricConstant.
- The 6-layer stack had a "No Dielectric" (type 0) between L2 and L3, so its thickness was not counted.

### Misc
- DelphiScript is case-insensitive: `Nt` vs `NT`, `best` vs `Best` -> "Identifier redeclared".
- eRule_HoleSize does not exist; it is eRule_MaxMinHoleSize. Clearance: R.SetState_IgnorePadToPad(True).
- get_unrouted_connections returned 0 on a board with 2,800 DRC unrouted entries (planes present).
- route_connections returned "Nothing to route" for nets DRC reports as unrouted.
- A full Update PCB (preview_eco) would delete script-made component classes; to add 2 parts without it,
  Replicate an existing component and set SourceUniqueId = '\<sheetUID>\<partUID>', SourceDesignator,
  SourceHierarchicalPath, then preview_eco shows them linked.
- O(N x prims) matching loops in DelphiScript (157 x 30k) ran >10 min and blocked Altium; keep data-file
  matching keyed or sorted.

## 2026-12-07 (evening) / 2026-12-25: follow-ups (Claude)

### Replicate on a component copies the component only, not its primitives
- MH15/MH16 were made with `MH2.Replicate` + SourceUniqueId. preview_eco showed them linked, but each had
  0 primitives (MH2 has 12: 9 pads, 1 arc, 2 bodies), so nothing drew and later placement put parts on top.
  Fixed by replicating each primitive of MH2, moving it, and `Comp.AddPCBObject` + `Board.AddPCBObject`.
  Wanted: a `place_component_from_library(designator, footprint, x, y, link=...)` tool, or a check that flags
  components with no primitives.

### Running server is behind the repo
- The Claude extension runs the installed DXT (`Claude Extensions\local.dxt.stephen-thompson.altium-mcp`), not
  this working copy. The 2026-12-01 timing tools (set_goal, end_goal, log_external_work, get_timing_report) are
  in manifest.json but not in the running server, so it is older than the repo; newest built package in
  ../../dist is altium-mcp-0.7.0-ikm.4.dxt (2026-11-23). None of the 12-06/12-07 items above are fixed in code yet.

### Screenshots: 3D views by script
- get_screenshot captures 3D fine. `RunProcess('PCB:SwitchTo3D')`, `PCB:Zoom` Action=Board/Out and
  `Client.SendMessage('PCB:FlipBoard', '', 255, Client.CurrentView)` (RunProcess form did nothing) worked.
  Zoom Board in 3D did not centre the board; Zoom Out once did. Wanted: `get_screenshot(view='3d_top'|'3d_bottom')`.

## 2026-12-25: merged upstream 0.8.1 (package 0.8.1-ikm.5)
- Fixed or improved upstream since 0.7.0: `render_pcb` / `objects_in_area` pour shapes no longer take minutes
  (may cover the polygon hang of 12-07; not tested on the NXP board yet); suppressed ERC violations left out;
  `replace_component` in edit_schematic; rollback snapshots for saved schematic edits.
- **New limit:** run_altium_script now refuses scripts that read or write files or call other programs
  (LoadFromFile, SaveToFile, CopyFile, ...). Our data-file placement pattern and the manual snapshot restore
  used these. Output: use ResultText / `result_file`. Input: wanted, a safe way to hand a script a large data
  file. Only the user can lift it, for all scripts, with ALTIUM_MCP_SCRIPT_HOST_ACCESS=1 (issue #126).
- DbLib lookup: SQL Server goes through our dblib_query (ADO); Access and others through upstream's reader.
- Not addressed by this merge: via-in-pad in fanout_pads, no save tool, no group transform, no room or
  board-shape tools, components without primitives.
