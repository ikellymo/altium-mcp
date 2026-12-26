"""Layout plans: one JSON file with everything Altium has to do for an area of a board.

A plan is made outside Altium (the pcb_layout toolkit in altium-automation writes them) and applied here in one
undo step. Lengths are millimetres from the board origin; layers are Altium layer ids (Top 1, Bottom 32,
mid layers 2-31).

{"version": 2, "board": full path of the .PcbDoc,
 "delete":  {"tracks": [[layer, x1, y1, x2, y2], ...], "vias": [[x, y], ...], "pours": ["name or prefix*", ...]},
 "moves":   [{"ref", "side": "top" | "bottom", "pin1", "x1", "y1", "pin2", "x2", "y2"}, ...],
 "tracks":  [[net, layer, width, x, y, x, y, ...], ...],
 "vias":    [[net, diameter, hole, x, y, x, y, ...], ...],
 "pours":   [{"name", "net", "layer", "points": [[x, y], ...]}, ...]}

"delete" names each object by its place, exactly as the saved file has it. When one of them is no longer there,
the board has changed since the plan was made and nothing is touched. A move gives the target centres of two
pads, so the script can check that the part really landed there.

This module only checks a plan and writes the DelphiScript; it needs no Altium.
"""
import json

UNIT = 2.54e-6          # Altium's internal unit in mm
VERSION = 2
LINE = 200              # DelphiScript string literals stay well under 255 characters


class PlanError(ValueError):
    pass


def _num(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) > 3000:
        raise PlanError(f"{what}: {v!r} is not a length in mm")
    return float(v)


def _layer(v, what):
    if not (isinstance(v, int) and 1 <= v <= 32):
        raise PlanError(f"{what}: {v!r} is not a signal layer id (1-32)")
    return v


def _name(v, what):
    v = str(v)
    if not v or any(c in v for c in "|;'\n\r") or not v.isascii():
        raise PlanError(f"{what}: name {v!r} can't be used")
    return v


def validate(plan):
    """Checks a plan and returns its counts. Raises PlanError with the entry at fault."""
    if not isinstance(plan, dict) or plan.get("version") != VERSION:
        raise PlanError(f"not a version {VERSION} layout plan")
    if not str(plan.get("board", "")).lower().endswith(".pcbdoc"):
        raise PlanError("board must be the full path of a .PcbDoc")
    _name(plan["board"], "board")
    known = {"version", "board", "delete", "moves", "tracks", "vias", "pours", "note"}
    if set(plan) - known:
        raise PlanError(f"unknown entries: {', '.join(sorted(set(plan) - known))}")
    d = plan.get("delete") or {}
    if set(d) - {"tracks", "vias", "pours"}:
        raise PlanError("delete takes tracks, vias and pours")
    for k, t in enumerate(d.get("tracks") or []):
        if len(t) != 5:
            raise PlanError(f"delete.tracks[{k}] must be [layer, x1, y1, x2, y2]")
        _layer(t[0], f"delete.tracks[{k}]")
        [_num(v, f"delete.tracks[{k}]") for v in t[1:]]
    for k, v in enumerate(d.get("vias") or []):
        if len(v) != 2:
            raise PlanError(f"delete.vias[{k}] must be [x, y]")
        [_num(c, f"delete.vias[{k}]") for c in v]
    for p in d.get("pours") or []:
        if len(_name(p, "delete.pours").rstrip("*")) < 2:
            raise PlanError(f"delete.pours: {p!r} would match too much")
    seen = set()
    for k, m in enumerate(plan.get("moves") or []):
        r = _name(m.get("ref", ""), f"moves[{k}]")
        if r in seen:
            raise PlanError(f"moves: {r} is moved twice")
        seen.add(r)
        if m.get("side") not in ("top", "bottom"):
            raise PlanError(f"moves[{k}] {r}: side must be top or bottom")
        if _name(m.get("pin1", ""), r) == _name(m.get("pin2", ""), r):
            raise PlanError(f"moves[{k}] {r}: pin1 and pin2 must be two pads")
        for c in ("x1", "y1", "x2", "y2"):
            _num(m.get(c), f"moves[{k}] {r} {c}")
    segs = 0
    for k, t in enumerate(plan.get("tracks") or []):
        if len(t) < 7 or len(t) % 2 == 0:
            raise PlanError(f"tracks[{k}] must be [net, layer, width, x, y, x, y, ...]")
        _name(t[0], f"tracks[{k}]"), _layer(t[1], f"tracks[{k}]")
        if not 0.05 <= _num(t[2], f"tracks[{k}] width") <= 50:
            raise PlanError(f"tracks[{k}]: width {t[2]} mm")
        p = [(_num(x, f"tracks[{k}]"), _num(y, f"tracks[{k}]")) for x, y in zip(t[3::2], t[4::2])]
        if any(a == b for a, b in zip(p, p[1:])):
            raise PlanError(f"tracks[{k}]: a segment without length at {p[0]}")
        segs += len(p) - 1
    nv = 0
    for k, v in enumerate(plan.get("vias") or []):
        if len(v) < 5 or len(v) % 2 == 0:
            raise PlanError(f"vias[{k}] must be [net, diameter, hole, x, y, ...]")
        _name(v[0], f"vias[{k}]")
        if not 0.05 <= _num(v[2], "hole") < _num(v[1], "diameter") <= 10:
            raise PlanError(f"vias[{k}]: diameter {v[1]}, hole {v[2]}")
        [_num(c, f"vias[{k}]") for c in v[3:]]
        nv += (len(v) - 3) // 2
    names = set()
    for k, p in enumerate(plan.get("pours") or []):
        n = _name(p.get("name", ""), f"pours[{k}]")
        if n in names:
            raise PlanError(f"pours: two are named {n}")
        names.add(n)
        _name(p.get("net", ""), n), _layer(p.get("layer"), n)
        if len(p.get("points") or []) < 3:
            raise PlanError(f"pours[{k}] {n}: fewer than three points")
        [_num(c, n) for q in p["points"] for c in q]
    c = dict(delete_tracks=len(d.get("tracks") or []), delete_vias=len(d.get("vias") or []), delete_pours=len(d.get("pours") or []),
             moves=len(seen), segments=segs, vias=nv, pours=len(names))
    if not any(c.values()):
        raise PlanError("the plan is empty")
    return c


def load(path):
    with open(path, encoding="utf-8") as f:
        try:
            plan = json.load(f)
        except ValueError as e:
            raise PlanError(f"not JSON: {e}")
    return plan, validate(plan)


def _iu(v):
    return int(round(v / UNIT))


def _um(v):
    return int(round(v * 1000))


def _adds(name, parts):
    """Pascal lines that fill string list `name`; short entries share a line, split again at ';'."""
    out, cur = [], ""
    for p in parts:
        if len(p) > LINE:
            raise PlanError(f"entry too long: {p[:60]}...")
        if cur and len(cur) + len(p) + 1 > LINE:
            out.append(cur)
            cur = ""
        cur += (";" if cur else "") + p
    if cur:
        out.append(cur)
    return "".join(f"Put({name}, '{s}');\n" for s in out)


def _runs(head, pts, room=LINE):
    """Entries 'head x y x y ...' that repeat the last point when they are split."""
    out, cur = [], [pts[0]]
    for q in pts[1:]:
        if len(head) + sum(len(f" {x} {y}") for x, y in cur + [q]) > room:
            out.append(cur)
            cur = [cur[-1]]
        cur.append(q)
    out.append(cur)
    return [head + "".join(f" {x} {y}" for x, y in c) for c in out]


def script(plan, dry_run=False, save=False, island_mm2=0.5):
    """The DelphiScript that applies a plan. It first finds everything it needs and stops, with nothing changed,
    when a net, a part or an object to delete is missing."""
    counts = validate(plan)
    d = plan.get("delete") or {}
    keys = []
    for l, x1, y1, x2, y2 in d.get("tracks") or []:
        a, b = sorted([(_iu(x1), _iu(y1)), (_iu(x2), _iu(y2))])
        keys.append(f"T {l} {a[0]} {a[1]} {b[0]} {b[1]}")
    keys += [f"V {_iu(x)} {_iu(y)}" for x, y in d.get("vias") or []]
    nets = sorted({t[0] for t in plan.get("tracks") or []} | {v[0] for v in plan.get("vias") or []} | {p["net"] for p in plan.get("pours") or []})
    ix = {n: k for k, n in enumerate(nets)}
    T, V = [], []
    for t in plan.get("tracks") or []:
        T += _runs(f"{ix[t[0]]} {t[1]} {_um(t[2])}", [(_um(x), _um(y)) for x, y in zip(t[3::2], t[4::2])])
    for v in plan.get("vias") or []:
        for x, y in zip(v[3::2], v[4::2]):
            V.append(f"{ix[v[0]]} {_um(v[1])} {_um(v[2])} {_um(x)} {_um(y)}")
    M = [f"{m['ref']}|{'32' if m['side'] == 'bottom' else '1'}|{m['pin1']}|{m['pin2']}|" + "|".join(str(_um(m[c])) for c in ("x1", "y1", "x2", "y2"))
         for m in plan.get("moves") or []]
    P = []                                      # a header entry, then its points in as many entries as needed
    for p in plan.get("pours") or []:
        P.append(f"N {ix[p['net']]} {p['layer']} {len(p['points'])} {p['name'].replace(' ', '_')}")
        q = " ".join(f"{_um(x)} {_um(y)}" for x, y in p["points"]).split(" ")
        P += ["P " + " ".join(q[k:k + 20]) for k in range(0, len(q), 20)]
    body = TEMPLATE
    for k, v in {"%BOARD%": plan["board"], "%DATA%": _adds("DK", keys) + _adds("DN", nets) + _adds("DT", T) + _adds("DV", V) + _adds("DM", M)
                 + _adds("DP", P) + _adds("DX", d.get("pours") or []),
                 "%NDEL%": str(len(set(keys))), "%DRY%": str(bool(dry_run)), "%SAVE%": str(bool(save)), "%ISLAND%": repr(float(island_mm2))}.items():
        body = body.replace(k, v)
    return body, counts


TEMPLATE = r"""var
  Brd : IPCB_Board; It : IPCB_BoardIterator; GI : IPCB_GroupIterator; O : IPCB_Primitive; C : IPCB_Component;
  T : IPCB_Track; V : IPCB_Via; P : IPCB_Polygon; Seg : TPolySegment;
  DK, DN, DT, DV, DM, DP, DX, A, NetL, PourL, Gone, Done, Seen : TStringList;
  Ox, Oy, i, j, k, m, n, px, py, qx, qy, ax, ay, bx, by, wx, wy, tx, ty, got, bad, nt, nv, np, nm : Integer;
  Dry, Sav, Hit : Boolean; ky, s, nn : String; th : Double;
procedure Put(L : TStringList; Txt : String);
var
  h : Integer;
begin
  h := Pos(';', Txt);
  while h > 0 do
  begin
    L.Add(Copy(Txt, 1, h - 1));
    Txt := Copy(Txt, h + 1, 255);
    h := Pos(';', Txt);
  end;
  L.Add(Txt);
end;
function Um(Txt : String) : Integer;
begin
  Result := MMsToCoord(StrToInt(Txt) / 1000);
end;
procedure Pads(Cmp : IPCB_Component; N1 : String; N2 : String);
begin
  got := 0;
  GI := Cmp.GroupIterator_Create;
  GI.AddFilter_ObjectSet(MkSet(ePadObject));
  O := GI.FirstPCBObject;
  while O <> nil do
  begin
    if O.Name = N1 then begin ax := O.X; ay := O.Y; got := got + 1; end;
    if O.Name = N2 then begin bx := O.X; by := O.Y; got := got + 1; end;
    O := GI.NextPCBObject;
  end;
  Cmp.GroupIterator_Destroy(GI);
end;
ResultText := '';
Dry := %DRY%; Sav := %SAVE%;
DK := TStringList.Create; DN := TStringList.Create; DT := TStringList.Create; DV := TStringList.Create; DM := TStringList.Create;
DP := TStringList.Create; DX := TStringList.Create; A := TStringList.Create; NetL := TStringList.Create; PourL := TStringList.Create;
Gone := TStringList.Create; Done := TStringList.Create; Seen := TStringList.Create;
A.Delimiter := ' '; Seen.Sorted := True; Seen.Duplicates := dupIgnore;
%DATA%
DK.Sorted := True;
Brd := PCBServer.GetPCBBoardByPath('%BOARD%');
if Brd = nil then begin ResultText := 'STOP: open the board in Altium first'; Exit; end;
Ox := Brd.XOrigin; Oy := Brd.YOrigin;
bad := 0; got := 0; nt := 0; nv := 0; np := 0; nm := 0;
SandboxLog('find nets and pours');
It := Brd.BoardIterator_Create;
It.AddFilter_ObjectSet(MkSet(eNetObject, ePolyObject));
It.AddFilter_LayerSet(AllLayers);
It.AddFilter_Method(eProcessAll);
O := It.FirstPCBObject;
while O <> nil do
begin
  if O.ObjectId = eNetObject then List1.AddObject(O.Name, O)
  else
    for i := 0 to DX.Count - 1 do
    begin
      s := DX.Strings[i];
      if Copy(s, Length(s), 1) = '*' then Hit := Copy(O.Name, 1, Length(s) - 1) = Copy(s, 1, Length(s) - 1)
      else Hit := O.Name = s;
      if Hit then Gone.AddObject('P', O);
    end;
  O := It.NextPCBObject;
end;
Brd.BoardIterator_Destroy(It);
np := Gone.Count;
for i := 0 to DN.Count - 1 do
begin
  k := List1.IndexOf(DN.Strings[i]);
  if k < 0 then begin bad := bad + 1; ResultText := ResultText + 'no net ' + DN.Strings[i] + '; '; NetL.Add(''); end
  else NetL.AddObject(DN.Strings[i], List1.Objects[k]);
end;
SandboxLog('find copper to delete');
if DK.Count > 0 then
begin
  It := Brd.BoardIterator_Create;
  It.AddFilter_ObjectSet(MkSet(eTrackObject, eViaObject));
  It.AddFilter_LayerSet(AllLayers);
  It.AddFilter_Method(eProcessAll);
  O := It.FirstPCBObject;
  while O <> nil do
  begin
    if O.ObjectId = eViaObject then ky := 'V ' + IntToStr(O.X - Ox) + ' ' + IntToStr(O.Y - Oy)
    else
    begin
      px := O.X1 - Ox; py := O.Y1 - Oy; qx := O.X2 - Ox; qy := O.Y2 - Oy;
      if (px > qx) or ((px = qx) and (py > qy)) then
      begin
        i := px; px := qx; qx := i; i := py; py := qy; qy := i;
      end;
      ky := 'T ' + IntToStr(O.Layer) + ' ' + IntToStr(px) + ' ' + IntToStr(py) + ' ' + IntToStr(qx) + ' ' + IntToStr(qy);
    end;
    if DK.IndexOf(ky) >= 0 then
    begin
      Hit := True;
      if O.InComponent then Hit := False;
      if Hit then
      begin
        Gone.AddObject(ky, O); Seen.Add(ky);
        if O.Net <> nil then if List2.IndexOf(O.Net.Name) < 0 then List2.AddObject(O.Net.Name, O.Net);
      end;
    end;
    O := It.NextPCBObject;
  end;
  Brd.BoardIterator_Destroy(It);
  n := %NDEL% - Seen.Count;
  if n > 0 then
  begin
    bad := bad + 1; k := 0;
    ResultText := ResultText + IntToStr(n) + ' objects to delete are not on the board any more, for example ';
    for i := 0 to DK.Count - 1 do
      if (k < 5) and (Seen.IndexOf(DK.Strings[i]) < 0) then begin k := k + 1; ResultText := ResultText + '[' + DK.Strings[i] + '] '; end;
    ResultText := ResultText + '; ';
  end;
end;
SandboxLog('find parts');
A.Delimiter := '|';
for i := 0 to DM.Count - 1 do
begin
  A.DelimitedText := DM.Strings[i];
  C := Brd.GetPcbComponentByRefDes(A.Strings[0]);
  if C = nil then begin bad := bad + 1; ResultText := ResultText + 'no part ' + A.Strings[0] + '; '; end
  else
  begin
    Pads(C, A.Strings[2], A.Strings[3]);
    if got <> 2 then begin bad := bad + 1; ResultText := ResultText + A.Strings[0] + ': pads ' + A.Strings[2] + ' and ' + A.Strings[3] + ' must each exist once; '; end;
  end;
end;
A.Delimiter := ' ';
ResultText := ResultText + 'to delete ' + IntToStr(Gone.Count - np) + ' tracks and vias, ' + IntToStr(np) + ' pours; to move ' + IntToStr(DM.Count) + ' parts; ';
if bad > 0 then begin ResultText := 'STOP, nothing changed: ' + ResultText; Exit; end;
if Dry then begin ResultText := 'DRY RUN, nothing changed: ' + ResultText; Exit; end;
PCBServer.PreProcess;
SandboxLog('delete');
for i := 0 to Gone.Count - 1 do Brd.RemovePCBObject(Gone.Objects[i]);
SandboxLog('move');
for i := 0 to DM.Count - 1 do
begin
  A.Delimiter := '|';
  A.DelimitedText := DM.Strings[i];
  C := Brd.GetPcbComponentByRefDes(A.Strings[0]);
  if IntToStr(C.Layer) <> A.Strings[1] then
  begin
    C.BeginModify;
    if A.Strings[1] = '32' then C.Layer := eBottomLayer else C.Layer := eTopLayer;
    C.EndModify;
  end;
  tx := Um(A.Strings[4]); ty := Um(A.Strings[5]); wx := Um(A.Strings[6]) - tx; wy := Um(A.Strings[7]) - ty;
  for k := 0 to 3 do
  begin
    Pads(C, A.Strings[2], A.Strings[3]);
    if (Abs(bx - ax - wx) > MMsToCoord(0.03)) or (Abs(by - ay - wy) > MMsToCoord(0.03)) then
    begin
      C.BeginModify; C.Rotation := C.Rotation + 90; C.EndModify;
    end;
  end;
  Pads(C, A.Strings[2], A.Strings[3]);
  C.BeginModify; C.MoveByXY(Ox + tx - ax, Oy + ty - ay); C.EndModify;
  Pads(C, A.Strings[2], A.Strings[3]);
  if (Abs(ax - Ox - tx) > MMsToCoord(0.01)) or (Abs(ay - Oy - ty) > MMsToCoord(0.01)) or (Abs(bx - ax - wx) > MMsToCoord(0.03)) or (Abs(by - ay - wy) > MMsToCoord(0.03)) then
    ResultText := ResultText + 'NOT WHERE PLANNED: ' + A.Strings[0] + '; '
  else nm := nm + 1;
end;
A.Delimiter := ' ';
SandboxLog('tracks');
for i := 0 to DT.Count - 1 do
begin
  A.DelimitedText := DT.Strings[i];
  px := Um(A.Strings[3]); py := Um(A.Strings[4]);
  j := 5;
  while j < A.Count do
  begin
    qx := Um(A.Strings[j]); qy := Um(A.Strings[j + 1]);
    T := PCBServer.PCBObjectFactory(eTrackObject, eNoDimension, eCreate_Default);
    T.X1 := Ox + px; T.Y1 := Oy + py; T.X2 := Ox + qx; T.Y2 := Oy + qy;
    T.Layer := StrToInt(A.Strings[1]); T.Width := Um(A.Strings[2]); T.Net := NetL.Objects[StrToInt(A.Strings[0])];
    Brd.AddPCBObject(T);
    nt := nt + 1; px := qx; py := qy; j := j + 2;
  end;
end;
SandboxLog('vias');
for i := 0 to DV.Count - 1 do
begin
  A.DelimitedText := DV.Strings[i];
  V := PCBServer.PCBObjectFactory(eViaObject, eNoDimension, eCreate_Default);
  V.X := Ox + Um(A.Strings[3]); V.Y := Oy + Um(A.Strings[4]);
  V.Size := Um(A.Strings[1]); V.HoleSize := Um(A.Strings[2]); V.LowLayer := eTopLayer; V.HighLayer := eBottomLayer;
  V.Net := NetL.Objects[StrToInt(A.Strings[0])];
  Brd.AddPCBObject(V);
  nv := nv + 1;
end;
SandboxLog('pours');
th := %ISLAND%; th := th * 393700.787; th := th * 393700.787;
i := 0;
while i < DP.Count do
begin
  A.DelimitedText := DP.Strings[i]; i := i + 1;
  n := StrToInt(A.Strings[3]);
  P := PCBServer.PCBObjectFactory(ePolyObject, eNoDimension, eCreate_Default);
  P.Name := A.Strings[4]; P.Layer := StrToInt(A.Strings[2]);
  P.PolyHatchStyle := ePolySolid; P.PolygonType := eSignalLayerPolygon; P.PourOver := ePolygonPourOver_SameNet;
  P.RemoveDead := True; P.RemoveNarrowNecks := False; P.RemoveIslandsByArea := True; P.IslandAreaThreshold := th;
  P.PointCount := n;
  k := StrToInt(A.Strings[1]);
  m := 0;
  while m < n do
  begin
    A.DelimitedText := DP.Strings[i]; i := i + 1;
    j := 1;
    while j < A.Count do
    begin
      Seg := TPolySegment;
      Seg.Kind := ePolySegmentLine; Seg.vx := Ox + Um(A.Strings[j]); Seg.vy := Oy + Um(A.Strings[j + 1]);
      if m = 0 then P.Segments[n] := Seg;
      P.Segments[m] := Seg;
      m := m + 1; j := j + 2;
    end;
  end;
  P.Net := NetL.Objects[k];
  Brd.AddPCBObject(P);
  Done.AddObject(P.Name, P);
end;
PCBServer.PostProcess;
SandboxLog('repour');
for i := 0 to Done.Count - 1 do begin P := Done.Objects[i]; P.SetState_CopperPourInvalid; P.Rebuild; end;
for i := 0 to Done.Count - 1 do
begin
  P := Done.Objects[i]; n := 0;
  GI := P.GroupIterator_Create;
  GI.AddFilter_ObjectSet(MkSet(eRegionObject));
  O := GI.FirstPCBObject;
  while O <> nil do begin n := n + 1; O := GI.NextPCBObject; end;
  P.GroupIterator_Destroy(GI);
  if n <> 1 then ResultText := ResultText + 'POUR ' + P.Name + ' has ' + IntToStr(n) + ' pieces; ';
end;
SandboxLog('analyze');
for i := 0 to NetL.Count - 1 do if List2.IndexOf(NetL.Strings[i]) < 0 then List2.AddObject(NetL.Strings[i], NetL.Objects[i]);
for i := 0 to List2.Count - 1 do begin O := List2.Objects[i]; Brd.AnalyzeNet(O); end;
Brd.ConnectivelyValidateNets;
if Sav then begin SandboxLog('save'); Client.GetDocumentByPath('%BOARD%').DoFileSave(''); ResultText := ResultText + 'saved; '; end;
ResultText := 'DONE: ' + ResultText + 'moved ' + IntToStr(nm) + ', added ' + IntToStr(nt) + ' segments, ' + IntToStr(nv) + ' vias, ' + IntToStr(Done.Count) + ' pours';
"""
