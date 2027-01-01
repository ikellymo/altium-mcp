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

## 2026-12-25 (NXP carrier, run_altium_script)

- **Pads of a script-made part lose their net on save.** A component built with Replicate or PCBObjectFactory whose pad nets were set
  after AddPCBObject read back correctly in Altium, but the saved file had no net. Set `Pad.Net` before `Comp.AddPCBObject(Pad)`.
  Only a read of the saved PcbDoc showed it. Want: `verify_saved_nets`, live board against file.
- **Ratsnest goes stale after scripted moves.** SendMessageToRobots(Begin/EndModify) on the component is not enough. Use
  `C.BeginModify; ...; C.EndModify;`, then `Board.AnalyzeNet(Net)` for each net and `Board.ConnectivelyValidateNets`. Read the connection
  objects in a second script; in the same run they read as zero.
- `IPCB_ObjectClass.IsMember` returned False for real members; preview_eco and the file showed the truth.
- A small pour with relief-connected pads comes out empty, with no warning. Check the region count after Rebuild.
- check_objects_drc reports every via against internal plane regions as a clearance hit (730 false entries for one room).
- `Near` is a reserved word in DelphiScript.
- Large geometry has to be pasted inline since 0.8.1 blocks file reads: about 25,000 characters for one room. Checksums in the script
  caught copy errors before any change. Want: a data-file argument limited to one folder.

## 2026-12-25 (evening): power area re-placed and re-routed by script
- **Now a tool: `apply_layout_plan(plan_file)`** (package 0.8.1-ikm.6, not installed yet). Until now 739 segments, 310
  vias and 33 pours were pasted into run_altium_script by hand with checksums. The tool reads a JSON plan and writes
  the same script. The generated script was tested on the NXP board through run_altium_script: a plan with an object
  that isn't there changed nothing; a plan that removes and re-adds 18 objects, 2 parts and a pour gave the same board
  (checked from the saved file). Not tested yet: the tool itself inside the installed extension.
- **Pour settings that lost copper.** A pour made by script gets RemoveIslandsByArea with 2500 sq mils (1.6 mm2): two
  wanted small pours came out empty. Use 0.5 mm2.
- **Polygon connect rules by part name go stale.** The direct-connect rule listed parts; new input capacitors weren't in
  it, got thermal spokes, and where no spoke fitted the pad stayed open. After any pour: compare poured copper with
  the plan per pad (toolkit: `PcbDoc.poured()`), not only the DRC.
- **Ghost ratsnest lines.** Parts made by Replicate (L102, L103 from L101) leave connection objects on the old net at
  the old place, until the file is opened again. No copper is wrong. get_unrouted_connections lists them too.
- **Area property.** `Region.Area` overflows an Integer when converted with CoordToMMs; count regions instead.
- Words refused as names: `at` (reserved). ResultText isn't empty at the start: set it to '' first.
- Wanted next: arcs and blind vias in plans; a stray-part check (`pcb_layout.touchup.strays`) as a tool.

## 2026-12-25/26 (night): approved schematic changes put on the board, undo trap
- **Undo removed a finished batch.** Between two scripts the board went back to its state from before the batch (parts, nets, tracks), most
  likely Undo pressed in Altium; the rule change stayed, because rules aren't in the undo group. The next script saved that state. Found only by
  comparing the saved file with the plan. Wanted: `apply_layout_plan` and SaveDoc check a marker (for example one part from the last batch)
  before writing, and warn.
- **`Pad.Net :=` on a pad that had no net** shows in Altium and in preview_eco, but isn't saved: `InNet` stays False. Set `P.InNet := True`, then
  `P.Net := N`, between BeginModify and EndModify. The pour also ignores the pad until then. preview_eco said "no differences" in that state.
- **Renaming a Replicate copy** (`C.Name.Text := 'R167'`) renames the original's entry in its component classes. Repair: `Kls.RemoveMember(Comp)`
  for the copies, then `AddMemberByName` for original and copy. `RemoveMemberByName` doesn't exist.
- **Library footprint edited by script:** `FP.AddPCBObject` on the footprint that is current in the editor isn't saved. Make another footprint current
  first (`PL.SetState_CurrentComponent(Other)`), then add with coordinates from 0,0. Mechanical lines copied with a wrong layer id end up
  on "No Layer" without a message.
- **The compiler dropped one part** (R103) after edit_schematic changed its neighbours; the file was right. Nudging its designator with
  BeginModify/EndModify and compiling again brought it back.
- A hand-made short version of the plan script forgot to flip a part to the other side. Use apply_layout_plan, not a rewrite of it.
- New in `layout/`: `tile.py` (one sub-circuit offline), `placer.py`, and `AGENTS.md` (several agents).

## 2026-12-26 (night): whole NXP board applied by plan (27,010 pieces out, 1,429 parts moved, 7,452 tracks, 2,701 vias, 177 pours in)
- `apply_layout_plan` (ikm.6) works as an installed tool. Times: 400 moves 32 s, 2,500 tracks + 2,701 vias 94 s, 177 pours 54 s, deleting 7,000 pieces 13 s.
- **Altium restarted** during the third large deletion in a row (20,000 pieces, not saved in between; undo memory is my guess, not confirmed). The call
  timed out and the server came back with PCBServer = nil. Nothing lost, because nothing was saved. Wanted: get_server_status says "Altium restarted
  since the last command", and scripts report "no PCB open" instead of "Undeclared identifier: GetPCBBoardByPath".
- **Delete lists go stale**: analyzing nets joins collinear tracks, so batch 2 stopped with "6 objects not on the board any more". Correct
  behaviour, but a plan needs a way to say "all free copper in this area except these". Done by a short script this time.
- **Side of through-hole parts** was wrong in the plan (toolkit fault, fixed). The tool reported "NOT WHERE PLANNED" for 2 of 4; two-pin headers
  look the same mirrored, so the other 2 passed. Wanted: check the layer after the move too.
- **Parts with one pad** (test points) can't be moved by a plan (pin1 and pin2 must differ). 246 went through a script. Wanted: allow one pad.
- `RebuildSplitBoardRegions` kept the nets of the split planes after the border moved; no need to set them again.
- Rooms: `PCBRuleFactory(eRule_ConfinementConstraint)` with Name, scopes, Kind, Layer and BoundingRect works: 71 made in one run. Rectangles only.
- Violations can be read without a DRC run: iterate `eViolationObject`; `.Rule.Name`, `.Primitive1`, `.Primitive2`. Worth a tool `get_violations`.
- Files over 25 MB can't be committed to the PC; zipped they can.

## 2026-12-26 (morning): outlines on "No Layer", drawn black on every layer
- **Symptom:** black part outlines in every layer view, in 2D and 3D. They were tracks and arcs with layer 0 (eNoLayer).
- **Extent:** 180 of 293 footprints in `Components.PcbLib` (1,461 pieces) and 221 parts on the NXP board (1,859 pieces). Body outline (0.1 mm)
  and courtyard (0.05 mm) were affected; pads, overlay and copper were not.
- **Likely cause, not confirmed:** the footprints were made by script with mechanical layer names that `String2Layer` answers with eNoLayer without
  complaint ("Mechanical 13" instead of "Mechanical Layer 13"). `FootprintLayer` in `pcb_utils.pas` now handles both names and refuses unknown ones.
- **Fix:** 0.05 mm tracks to Mechanical 15, 0.1 mm tracks and pin-1 arcs to Mechanical 13. In a library, make another footprint current first.
  Read back from the saved library: 0 left.
- **Finding them:** board and spatial iterators skip layer 0, also with `AllLayers` or `MkSet(eNoLayer)`. Go through each component or footprint with
  `GroupIterator_Create`. Loose pieces on layer 0 only show in the saved file.
- Wanted: `check_library` and `check_project_footprints` report pieces on "No Layer".

## 2026-12-26 (morning): 4 plane layers turned into signal layers with polygons
- **Works by script:** remove the objects on the plane layer, `LS.InsertLayer(eMidLayerN)`, `LS.RemoveFromStack(NL)`, `LS.InsertInStackBelow(PL, NL)`, copy
  CopperThickness, Dielectric.* and Name, `LS.RemoveFromStack(PL)`. Then remove the eSplitPlaneObject leftovers. 3 s for 4 layers.
- **Save, close and open the board before pouring on a new layer.** Until then thermal reliefs come out as a gap without spokes, "remove dead copper"
  deletes the whole pour, and `get_unrouted_connections` still says 0 open. 61 ground pins were open; only the saved file showed it.
- **Pour order:** lower PourIndex pours first. A GND polygon that is already poured blocks a power polygon added later, whatever the index (0 pieces):
  take the GND polygon out, pour power first, add GND again.
- **RemoveNarrowNecks** also removes spokes when the strip between two pins is narrower than the limit.
- 6 full-board polygons over 3,000 vias pour in about 12 s (ArcApproximation 0.025 mm). The hang of 7 December did not come back.
- The toolkit's `PcbDoc` needs all 8 layers in layer_map for this board: {1:0, 2:1, 3:2, 4:3, 5:4, 6:5, 7:6, 32:7}. `plane_ok2` in the NXP job scripts is out of date.
- `get_unrouted_connections` can miss real opens at plane borders too: a via 0.05 mm into the 5V0 area counted as connected.

## 2026-12-26: thermal reliefs by design rule
- `Brd.FindDominantRuleForObjectPair(Pad, Polygon, eRule_PolygonConnectStyle)` gives the rule that wins. 4,479 pads took about 60 s. Counting pads per
  rule and comparing with a separate calculation finds a wrong scope at once. Wanted: this as a tool, for any rule kind.
- A new rule gets priority 1, so create them from the most general to the most special.
- Scopes that work: `InComponent('U*')`, `HasFootprint('...')`, `InComponentClass('...')`, `PadXSize_AllLayers >= AsMM(1.2)`.
- Repouring all 218 polygons in pour order took about 20 s.
- New in `layout/`: `check.pour_joints` counts the spokes per pad and layer in the saved file.

## 2026-12-26: clearance rule by script
- `PCBRuleFactory(eRule_Clearance)` with NetScope := eNetScope_AnyNet and Gap works. Adding it started the live check of the whole board and took longer than 55 s:
  the call timed out, but the rule was complete. Run rule changes with background=True. Undo still worked afterwards (tested).

## 2026-12-29: schematic edits by script
- `Doc.RemoveSchObject(List1.Objects[k])` does nothing, without an error: an object kept in a TStringList isn't the object any more. Find it again with an iterator and remove it at once.
- **Unique IDs:** `Replicate` keeps the ID of the original, so set a new one before registering. An ID that another sheet of the project already uses is refused silently. A copied
  sheet file gets new IDs when it is added to the project, so its placed parts lose their link to the board; repair by setting `SourceUniqueId` on the PCB parts.
- `SchServer.LoadComponentFromLibrary(ref, path)` works for our library. Set `SourceLibraryName` afterwards ("*" otherwise).
- **Values on repeated sheets can come from sheet-symbol parameters** (`=R1_VAL`). The library reference then shows the wrong value: read the Comment or the part number, never the
  library reference. This caused one wrong finding (ABS_ADC_TAP) and one needless change, undone.
- `preview_eco` after every sheet found all of this before anything was saved. Wanted: `max_per_kind=0` for the summary alone; its full lists are long.

## 2026-12-30: Update PCB on the NXP board, then a new arrangement (Claude)
- **Copied parts keep their hidden ID.** Parts copied on the board by script keep the original's `UniqueId`. The real Update PCB then wants to delete and re-add them (D106, MH16, R167, R168), and
  `preview_eco` doesn't notice. Fix: give the copy a new `UniqueId`. Wanted: `preview_eco` reports two parts with one ID.
- **Compile stays old after scripted changes.** Parts removed or footprints changed by script stay in the compile until the sheet is closed and opened again. `preview_eco` is right after that.
- **"Footprint Not Found" right after a new footprint.** Altium looks parts up in a list that is only read when a library is installed. Installing a copy under another path helps; so does a restart.
- **Update PCB renames loose copper.** When a pad grows and touches old tracks, those tracks take its net (VBAT_PWR became PIN_TP_KL15 on 69 pieces). Take the right nets from the file saved before the update.
- The update dialogs had to be clicked by hand (Manual Component Links, Perform Update, Validate, Execute). Wanted: `execute_eco(project, exclude=["add_rooms"])`.
- Notes on sheets: a script with (id, old text, new text) that counts its hits before saving changed 17 notes on 4 sheets in 2 seconds. Worth a tool `edit_notes`.

### Toolkit (`layout/pcb_layout`)
- **Whole-board routing was slow** (5 minutes a pass) because each cell was visited up to 9 times. `router_core.cpp` now expands a state once and enters a cell at most twice; a pass takes
  60 to 120 s for 289 nets. `BigRouter(window=...)` limits how far a net may stray; `straight=True` looks for the path with the fewest bends.
- The faster search leaves many small jogs. A second pass over every net alone, with bends expensive, removes them.
- `boardcheck` has a new check, `loose_vias`: vias that touch copper on one layer only.
- A setting in the shared search library (`setwin`) stayed active after a run and would have limited the next, larger board. `tests/test_touchup.py` found it. Settings are now reset after every search.
- Parts with several pads and no unique pin (mounting holes) can't be placed by "first pad": MH17 / MH18 landed 2.4 mm off. Use the big hole, and compare every part with the plan afterwards.
- `get_screenshot` on the board timed out while the DRC markers were on it.
- **"Selective solder" distance wasn't part of the placement check.** Small capacitors ended up 0.26 mm from connector pins. Check it before routing.

## 2026-12-30, evening: spacing, silkscreen and covered vias on the NXP board (Claude)
- **Covering vias:** `SetState_IsTenting_Top` and `IsTenting_Top := True` have no effect, without an error. A SolderMaskExpansion rule for `IsVia And Not InAnyComponent` with expansion -1 mm
  works. Check with `FindDominantRuleForObject`.
- **Reading `Rule.Priority` inside a rule iterator never ends.** Collect the rules first.
- **DelphiScript doesn't distinguish `b` and `B`:** two variables became one and the script didn't compile. The lint could report it.
- **Moving designators:** set size and rotation first, with BeginModify / EndModify and NameAutoPosition on manual, and only then move by the middle of the BoundingRectangle, in two passes.
  In one step, 126 of them landed in the wrong place.
- **`Polygon.CopperPourInvalidate` doesn't exist.** `Poured := False`, then `Rebuild` in the order of PourIndex. Start at 0: small pours can have an index of 1 to 42.
- **Deleting many tracks joins their neighbours.** Altium merges collinear tracks and one piece can get lost. Compare the copper of the saved file with the plan and add what is missing.
- **Text and silkscreen lines aren't part of a layout plan.** 671 labels and 391 lines had to be typed into scripts. Wanted: `texts` and `silk_lines` in `apply_layout_plan`.
- **Minimum solder mask sliver rule:** the property is `MinSolderMaskSliver` (found by trying names; it isn't in our notes). `create_pcb_rule` doesn't offer this kind.
- **A script that moves labels should count its hits** and list every text with its box afterwards, so the result can be checked against pads and the isolation gap outside Altium.

### Toolkit (`layout/pcb_layout`)
- New: `silkscreen.py` (places labels on a copy of the board), `rework.py` (routes again only what has to move), `assembly.py` (assembly drawing as PDF). Tests for the first two.
- The clearance class for fine-pitch pins comes from the caller. Forgetting it blocked every pin of the ICs and looked like a lack of room.
- New check in `boardcheck`: `vias_in_pads`. One via had ended up in a pad after the parts moved, and neither Altium's DRC nor `boardcheck` reported it.
- **Read what the net antenna rule lists.** Two of its "stubs" were 8 to 10 mm of dead trace to a header that no longer exists.
- `Min` and `Max` seem to round to whole numbers in DelphiScript: a comparison with them in mm failed, the same one in internal units worked. Not looked into further.
- Straightening made two power tracks narrower. Compare widths before and after.

## 2026-12-31 (afternoon), replacing a part and changing nets by script
- **A pad that changes its net keeps its old place in Altium's connection list.** The saved file is right, but DRC reports it as unrouted under the old net. Setting the net again, `CleanNet` and `AnalyzeNet` don't help. Save, close and open the board: then it is right.
- **After changing a pad's net, check the old copper around that pad too**, not only the new tracks. A via that was allowed at 0.1 mm (same net) became a clearance error in seven cells. `boardcheck` on the saved file found it.
- **Footprint swap without Update PCB:** remove the old primitives from the component, `Replicate` those of a part with the wanted footprint, turn and move them, set the pad nets, then Pattern, SourceLibReference, FootprintDescription and Comment. The component keeps its unique ID, so `preview_eco` shows no difference.
- **Moving a designator:** `ChangeNameAutoposition(eAutoPos_Manual)`, then `MoveToXY` on `Comp.Name` between BeginModify and EndModify. Setting NameAutoPosition and XLocation / YLocation looked right in the script but came back at the automatic place after reopening.
- **Variants can't be written by script** (no method found). Save the project from Altium, edit the `[ProjectVariant]` section, close the project and its documents by script, open it again. When Altium shortens the list it lowers `VariationCount` but leaves the old rows behind: remove them.
- **`run_drc` returns every rule each time**, about 40 kB even with a filter: an option for "only rules with violations" would help.
- **`edit_schematic` `replace_component`** with a .SchLib worked well: unique ID, place and wires stayed.

## 2026-12-31 (evening), moving 145 parts on a copy and routing again
- **"No conflicts" from `rework` wasn't the whole truth.** A net whose pads are joined by a pour has nothing to route, so its loose vias were neither routed
  nor treated as obstacles: new tracks went through the HS_SMALL ground vias. Fixed in `rework.py`, with a test that fails on the old version.
- **The router only answers for the nets it moves.** Copied cell copper on other pads, pours that touch, and plane pads without a via only showed up in a check
  of all copper. New: `copycheck.compare(before, after)`.
- **Wide nets came back at 0.2 mm** (11 nets, for example 3V3_GATE and BRAKE_A_FEED). Pass today's width in `width=`, and put the original path back where it still fits.
  `copycheck.thinner()` reports it.
- **Parts that move lose their plane vias.** New: `planevias.add_vias()`.
- **Copying a cell at a pitch equal to its width leaves no gap between neighbouring pours.** Trim the pours of the cell before copying.
- **Two fine-pitch pins side by side deadlock the router** when a pad sits close above them: on the 0.1 mm grid there is one legal solution it doesn't find.
  Lock the original exits or draw them by hand. `rework` now names the last nets in conflict and stops when 80 passes bring nothing.
- Body-to-body checks of a placement miss pads on other pads and pads on high-current copper. Check both before routing.
