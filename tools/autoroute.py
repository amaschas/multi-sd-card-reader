#!/usr/bin/env python3
"""Autoroute the board with Freerouting (run with KiCad's bundled Python).

    .../Python.framework/Versions/Current/bin/python3 tools/autoroute.py export
    java -jar freerouting-1.8.0.jar -de build/route.dsn -do build/route.ses -mp 30
    .../Python.framework/Versions/Current/bin/python3 tools/autoroute.py import

export: drops the B.Cu ground pour (Freerouting would treat it as a plane and
        refuse to route on B.Cu) and writes build/route.dsn.
import: loads build/route.ses, re-adds GND pours on F.Cu and B.Cu, refills.

Freerouting routes each half of a differential pair on its own; re-route the
USB_SS / USB2 net classes with KiCad's differential-pair router afterwards.
"""
import math
import os
import re
import sys

import pcbnew

PROJECT = "multi-sd-card-reader"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PCB = os.path.join(ROOT, f"{PROJECT}.kicad_pcb")
BUILD = os.path.join(ROOT, "build")
mm = pcbnew.FromMM


def outline_box(board):
    bb = board.GetBoardEdgesBoundingBox()
    return bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()


def gnd_pour(board, layer):
    x0, y0, x1, y1 = outline_box(board)
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    o = z.Outline()
    o.NewOutline()
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        o.Append(x, y)
    z.SetNet(board.FindNet("GND"))
    z.SetZoneName("GND")
    z.SetLocalClearance(mm(0.3))
    z.SetMinThickness(mm(0.2))
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    z.SetAssignedPriority(0)
    board.Add(z)


def _keepout(board, pts):
    """Track/via keepout on all copper layers (only ever added to the in-memory board)."""
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetLayerSet(pcbnew.LSET.AllCuMask())
    o = z.Outline()
    o.NewOutline()
    for x, y in pts:
        o.Append(mm(x), mm(y))
    z.SetDoNotAllowTracks(True)
    z.SetDoNotAllowVias(True)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    z.SetDoNotAllowZoneFills(False)
    board.Add(z)


def _problem_points(report):
    """Positions of dangling items and edge violators listed in a DRC report."""
    pts = []
    if not report or not os.path.exists(report):
        return pts
    text = open(report, encoding="utf-8").read()
    for block in re.split(r"\n(?=\[)", text):
        if block.startswith(("[track_dangling]", "[via_dangling]", "[copper_edge_clearance]")):
            pts += [(float(x), float(y)) for x, y in
                    re.findall(r"@\(([-\d.]+) mm, ([-\d.]+) mm\): (?:Track|Via)", block)]
    return pts


def export(report=None):
    board = pcbnew.LoadBoard(PCB)
    # Snapshot first: iterating the board after Remove() yields dead SWIG proxies.
    zones, tracks = list(board.Zones()), list(board.GetTracks())
    for z in zones:
        if not z.GetIsRuleArea() and z.GetLayer() in (pcbnew.F_Cu, pcbnew.B_Cu):
            board.Remove(z)
    bad = _problem_points(report)
    dropped = 0
    for t in tracks:
        ends = [t.GetPosition()] if t.Type() == pcbnew.PCB_VIA_T else [t.GetStart(), t.GetEnd(), t.GetPosition()]
        if any(abs(pcbnew.ToMM(p.x) - x) < 0.01 and abs(pcbnew.ToMM(p.y) - y) < 0.01 for p in ends for x, y in bad):
            board.Remove(t)
            dropped += 1
    board.Save(PCB)
    # Placement rule areas would be exported as F.Cu keepouts; leave them out of
    # the DSN only (they stay on the saved board for Repeat Layout).
    for z in zones:
        if z.GetIsRuleArea() and z.GetPlacementAreaEnabled():
            board.Remove(z)
    # Freerouting ignores KiCad's 0.5 mm edge and NPTH clearances: give it keepouts.
    x0, y0, x1, y1 = (pcbnew.ToMM(v) for v in outline_box(board))
    e = 0.6
    for pts in ([(x0, y0), (x1, y0), (x1, y0 + e), (x0, y0 + e)], [(x0, y1 - e), (x1, y1 - e), (x1, y1), (x0, y1)],
                [(x0, y0), (x0 + e, y0), (x0 + e, y1), (x0, y1)], [(x1 - e, y0), (x1, y0), (x1, y1), (x1 - e, y1)]):
        _keepout(board, pts)
    for fp in list(board.Footprints()):
        for pad in fp.Pads():
            if pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
                c = pad.GetPosition()
                r = pcbnew.ToMM(max(pad.GetDrillSize().x, pad.GetDrillSize().y)) / 2 + 0.55
                cx, cy = pcbnew.ToMM(c.x), pcbnew.ToMM(c.y)
                _keepout(board, [(cx + r * math.cos(a * math.pi / 4), cy + r * math.sin(a * math.pi / 4)) for a in range(8)])
    os.makedirs(BUILD, exist_ok=True)
    if not pcbnew.ExportSpecctraDSN(board, os.path.join(BUILD, "route.dsn")):
        raise SystemExit("DSN export failed")
    print(f"dropped {dropped} dangling/edge items; wrote build/route.dsn")


def do_import():
    board = pcbnew.LoadBoard(PCB)
    if not pcbnew.ImportSpecctraSES(board, os.path.join(BUILD, "route.ses")):
        raise SystemExit("SES import failed")
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        gnd_pour(board, layer)
    pcbnew.ZONE_FILLER(board).Fill(list(board.Zones()))
    board.Save(PCB)
    tracks = [t for t in board.GetTracks() if t.Type() == pcbnew.PCB_TRACE_T]
    vias = [t for t in board.GetTracks() if t.Type() == pcbnew.PCB_VIA_T]
    print(f"imported {len(tracks)} track segments, {len(vias)} vias")


if __name__ == "__main__":
    if sys.argv[1] == "export":
        export(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        do_import()
