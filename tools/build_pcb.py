#!/usr/bin/env python3
"""Bootstrap the PCB from the schematic netlist (run with KiCad's bundled Python).

    /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 tools/build_pcb.py

Places every footprint with its nets, a 4-layer stackup, the board outline,
ground/5 V planes, and one placement rule area per reader sheet so KiCad's
multichannel "Repeat Layout" tool can copy Reader 1's layout to the others.
Tracks are not routed. Like build_schematic.py this is a one-shot bootstrap:
it overwrites the .kicad_pcb.
"""
import os
import subprocess
import sys
import tempfile

import pcbnew

sys.path.insert(0, os.path.dirname(__file__))
from kigen.sexpr import find, find_all, parse  # noqa: E402

PROJECT = "multi-sd-card-reader"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FP_DIR = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"
CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"

LEFT_W = 80.0          # USB-C, power and hub area
BLOCK_W = 34.0         # one reader (GL3224 + 2 microSD)
H = 50.0
MARGIN_R = 8.0
CLEAR = 0.4

mm = pcbnew.FromMM


def netlist():
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "net.net")
        subprocess.run([CLI, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", out,
                        os.path.join(ROOT, f"{PROJECT}.kicad_sch")], check=True, capture_output=True)
        tree = parse(open(out, encoding="utf-8").read())
    comps = []
    for c in find_all(find(tree, "components"), "comp"):
        sp = find(c, "sheetpath")
        props = {find(p, "name")[1]: (find(p, "value") or [None, ""])[1] for p in find_all(c, "property")}
        fields = {}
        for f in find_all(find(c, "fields") or [], "field"):
            vals = [x for x in f[1:] if not isinstance(x, list)]
            fields[find(f, "name")[1]] = vals[0] if vals else ""
        comps.append(dict(ref=find(c, "ref")[1], value=find(c, "value")[1],
                          footprint=(find(c, "footprint") or [None, ""])[1],
                          sheetname=find(sp, "names")[1], sheetpath=find(sp, "tstamps")[1],
                          uuid=find(c, "tstamps")[1], dnp="dnp" in props,
                          no_bom="exclude_from_bom" in props, fields=fields))
    nets = {}
    for n in find_all(find(tree, "nets"), "net"):
        name = find(n, "name")[1]
        for node in find_all(n, "node"):
            nets[(find(node, "ref")[1], find(node, "pin")[1])] = name
    return comps, nets


class Packer:
    """Greedy placement into regions, avoiding already-occupied rectangles."""

    def __init__(self):
        self.boxes = []

    @staticmethod
    def bbox(fp):
        bb = fp.GetBoundingBox(False)
        return [pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom())]

    def occupy(self, fp):
        self.boxes.append(self.bbox(fp))

    def free(self, b):
        return all(b[2] + CLEAR <= o[0] or b[0] >= o[2] + CLEAR or b[3] + CLEAR <= o[1] or b[1] >= o[3] + CLEAR
                   for o in self.boxes)

    def place(self, fp, x, y, rot=0):
        fp.SetOrientationDegrees(rot)
        fp.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
        self.occupy(fp)

    def pack_near(self, fp, region, target, step=0.5):
        """Place fp in region at the free spot closest to target (x, y)."""
        x0, y0, x1, y1 = region
        fp.SetPosition(pcbnew.VECTOR2I(0, 0))
        b = self.bbox(fp)
        w, h = b[2] - b[0], b[3] - b[1]
        cands = [(x0 + i * step, y0 + j * step)
                 for i in range(int((x1 - x0 - w) / step) + 1) for j in range(int((y1 - y0 - h) / step) + 1)]
        cands.sort(key=lambda c: (c[0] + w / 2 - target[0]) ** 2 + (c[1] + h / 2 - target[1]) ** 2)
        for x, y in cands:
            cand = [x, y, x + w, y + h]
            if self.free(cand):
                fp.SetPosition(pcbnew.VECTOR2I(mm(x - b[0]), mm(y - b[1])))
                self.boxes.append(cand)
                return True
        return False

    def pack(self, fp, region, step=0.5):
        x0, y0, x1, y1 = region
        fp.SetPosition(pcbnew.VECTOR2I(0, 0))
        b = self.bbox(fp)
        w, h = b[2] - b[0], b[3] - b[1]
        y = y0
        while y + h <= y1:
            x = x0
            while x + w <= x1:
                cand = [x, y, x + w, y + h]
                if self.free(cand):
                    fp.SetPosition(pcbnew.VECTOR2I(mm(x - b[0]), mm(y - b[1])))
                    self.boxes.append(cand)
                    return True
                x += step
            y += step
        return False


def rect_shape(board, x0, y0, x1, y1, layer):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_RECT)
    s.SetStart(pcbnew.VECTOR2I(mm(x0), mm(y0)))
    s.SetEnd(pcbnew.VECTOR2I(mm(x1), mm(y1)))
    s.SetLayer(layer)
    s.SetWidth(mm(0.1))
    board.Add(s)


def zone(board, x0, y0, x1, y1, layer, net=None):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    outline = z.Outline()
    outline.NewOutline()
    for x, y in pts:
        outline.Append(mm(x), mm(y))
    if net is not None:
        z.SetNet(net)
    board.Add(z)
    return z


def main():
    comps, pin_nets = netlist()
    pcb_path = os.path.join(ROOT, f"{PROJECT}.kicad_pcb")
    with tempfile.TemporaryDirectory() as d:
        blank = os.path.join(d, "blank.kicad_pcb")
        with open(blank, "w") as f:
            f.write('(kicad_pcb (version 20260206) (generator "pcbnew") (generator_version "10.0"))\n')
        board = pcbnew.LoadBoard(blank)
    board.SetCopperLayerCount(4)
    # QFN thermal vias are 0.2 mm; most 4-layer fabs support this.
    board.GetDesignSettings().m_MinThroughDrill = mm(0.2)

    net_objs = {}
    for name in sorted(set(pin_nets.values())):
        n = pcbnew.NETINFO_ITEM(board, name)
        board.Add(n)
        net_objs[name] = n

    fps = {}
    for c in comps:
        lib, name = c["footprint"].split(":", 1)
        fp = pcbnew.FootprintLoad(os.path.join(FP_DIR, lib + ".pretty"), name)
        if fp is None:
            raise SystemExit(f"{c['ref']}: footprint {c['footprint']} not found")
        fp.SetFPID(pcbnew.LIB_ID(lib, name))
        fp.SetReference(c["ref"])
        fp.SetValue(c["value"])
        fp.SetPath(pcbnew.KIID_PATH(c["sheetpath"] + c["uuid"]))
        fp.SetSheetname(c["sheetname"])
        fp.SetSheetfile("reader.kicad_sch" if c["sheetname"].startswith("/Reader") else
                        "hub.kicad_sch" if c["sheetname"].startswith("/USB hub") else f"{PROJECT}.kicad_sch")
        fp.SetDNP(c["dnp"])
        fp.SetExcludedFromBOM(c["no_bom"])
        for k, v in c["fields"].items():
            if k != "Footprint":
                fp.SetField(k, v)
                fp.GetField(k).SetVisible(False)
        for pad in fp.Pads():
            net = pin_nets.get((c["ref"], pad.GetNumber()))
            if net:
                pad.SetNet(net_objs[net])
        board.Add(fp)
        fps[c["ref"]] = (fp, c)

    readers = sorted({c["sheetname"] for c in comps if c["sheetname"].startswith("/Reader")},
                     key=lambda s: int(s.split()[1].rstrip("/")))
    width = LEFT_W + BLOCK_W * len(readers) + MARGIN_R
    pk = Packer()

    # Mounting holes in the corners.
    for ref, (x, y) in zip(("H1", "H2", "H3", "H4"),
                           ((4.0, 4.0), (width - 4.0, 4.0), (4.0, H - 4.0), (width - 4.0, H - 4.0))):
        pk.place(fps[ref][0], x, y)

    # --- left area: USB-C + power + hub ------------------------------------
    placed = {"H1", "H2", "H3", "H4"}

    def P(ref, x, y, rot=0):
        pk.place(fps[ref][0], x, y, rot)
        placed.add(ref)

    P("J1", 5.9, H / 2, 270)          # USB-C, mouth on the left board edge
    P("J2", 13.0, 13.5, 270)          # aux barrel jack, mouth on the left edge
    P("U2", 17.0, H / 2 - 4.5)
    P("U3", 17.0, H / 2 + 4.5)
    P("U4", 17.0, H / 2 + 10.0)
    P("U1", 26.0, H / 2)              # HD3SS3220
    P("U5", 32.0, 6.0)                # TPS2121
    P("U6", 44.0, 6.0)                # TLV62569 1V1
    P("L1", 50.0, 6.0)
    P("U7", 62.0, 6.0)                # AP2112K 3V3
    P("U901", 50.0, H / 2 + 2)       # TUSB8041
    P("Y901", 60.0, H / 2 + 9)

    def in_sheet(prefix):
        return [r for r, (_, c) in fps.items() if c["sheetname"] == prefix]

    def unplaced(refs):
        return sorted((r for r in refs if r not in placed),
                      key=lambda r: (r.rstrip("0123456789"), int(r[len(r.rstrip("0123456789")):] or 0)))

    def target(ref, default):
        """Centre of the biggest already-placed part sharing a signal or local power net."""
        mine = {n for (r, _), n in pin_nets.items() if r == ref and n not in ("GND",)}
        best = None
        for r in placed:
            if r.startswith("H") or r == ref or fps[r][1]["sheetname"] != fps[ref][1]["sheetname"]:
                continue
            fp = fps[r][0]
            if mine & {pad.GetNetname() for pad in fp.Pads()}:
                if best is None or fp.GetPadCount() > best.GetPadCount():
                    best = fp
        if best is None:
            return default
        c = best.GetPosition()
        return (pcbnew.ToMM(c.x), pcbnew.ToMM(c.y))

    for r in unplaced(in_sheet("/USB hub/")):
        if not pk.pack_near(fps[r][0], (34.0, 12.0, LEFT_W - 1, H - 1), target(r, (50.0, H / 2))):
            print("warning: no room for", r)
        placed.add(r)
    for r in unplaced(in_sheet("/")):
        if not pk.pack_near(fps[r][0], (8.0, 1.0, LEFT_W - 1, H - 1), target(r, (40.0, 10.0))):
            print("warning: no room for", r)
        placed.add(r)

    # --- reader blocks ---------------------------------------------------------
    for i, sheet in enumerate(readers):
        bx = LEFT_W + i * BLOCK_W
        refs = in_sheet(sheet)
        k = i + 1
        P(f"J{k}01", bx + 8.5, H - 9.0)    # microSD A, card entry on the bottom edge
        P(f"J{k}02", bx + 25.5, H - 9.0)   # microSD B
        P(f"U{k}01", bx + 17.0, 14.0)       # GL3224
        P(f"Y{k}01", bx + 6.0, 14.0)
        P(f"U{k}02", bx + 28.5, 22.5)       # optional flash (DNP)
        for r in unplaced(refs):
            if not pk.pack_near(fps[r][0], (bx + 1.0, 1.0, bx + BLOCK_W - 1.0, H - 18.0),
                                target(r, (bx + 17.0, 14.0))):
                print("warning: no room for", r)
        ra = zone(board, bx, 0, bx + BLOCK_W, H, pcbnew.F_Cu)
        ra.SetIsRuleArea(True)
        ra.SetDoNotAllowTracks(False)
        ra.SetDoNotAllowVias(False)
        ra.SetDoNotAllowPads(False)
        ra.SetDoNotAllowZoneFills(False)
        ra.SetDoNotAllowFootprints(False)
        ra.SetPlacementAreaEnabled(True)
        ra.SetPlacementAreaSourceType(pcbnew.PLACEMENT_SOURCE_T_SHEETNAME)
        ra.SetPlacementAreaSource(sheet)
        ra.SetZoneName(sheet.strip("/"))

    # --- outline and planes -------------------------------------------------------
    rect_shape(board, 0, 0, width, H, pcbnew.Edge_Cuts)
    gnd = net_objs["GND"]
    for layer in (pcbnew.In1_Cu, pcbnew.B_Cu):
        z = zone(board, 0, 0, width, H, layer, gnd)
        z.SetZoneName("GND")
    z = zone(board, 0, 0, width, H, pcbnew.In2_Cu, net_objs["+5V"])
    z.SetZoneName("+5V")
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())

    board.Save(pcb_path)
    print(f"placed {len(fps)} footprints on a {width:.0f} x {H:.0f} mm board, {len(readers)} reader blocks")


if __name__ == "__main__":
    main()
