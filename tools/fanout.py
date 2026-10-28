#!/usr/bin/env python3
"""Prepare the board for a second autorouting pass (run with KiCad's bundled Python).

    .../Python.framework/Versions/Current/bin/python3 tools/fanout.py [drc_report]

1. Adds a +1V1 region on In2 under the hub, notched into the +5V plane from the
   bottom edge so +5V stays continuous from the power section to the readers.
2. Removes tracks/vias that break edge or hole clearance, and the hub's
   stranded +1V1 stubs.
3. Drops a via (plus a short stub) from every GND / +5V / +1V1 pad the DRC
   report lists as unconnected down to its plane, and puts thermal vias in
   the GL3224 exposed pads. New items are locked so Freerouting keeps them.
"""
import math
import os
import re
import sys

import pcbnew

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PCB = os.path.join(ROOT, "multi-sd-card-reader.kicad_pcb")
mm, tomm = pcbnew.FromMM, pcbnew.ToMM

PLANE = {"GND": pcbnew.In1_Cu, "+5V": pcbnew.In2_Cu, "+1V1": pcbnew.In2_Cu}
ISLAND = (41.0, 13.0, 59.5, 50.0)          # +1V1 region on In2 (x0, y0, x1, y1) mm
EDGE_CLEAR, HOLE_CLEAR, CLEAR = 0.5, 0.25, 0.2   # NPTH holes count as board edge
VIAS = [(0.6, 0.3), (0.5, 0.25)]           # (diameter, drill), tried in order
STUB_W = 0.3


def V(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def poly_zone(board, layer, net, pts, priority, name):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    o = z.Outline()
    o.NewOutline()
    for x, y in pts:
        o.Append(mm(x), mm(y))
    z.SetNet(board.FindNet(net))
    z.SetAssignedPriority(priority)
    z.SetZoneName(name)
    board.Add(z)
    return z


def split_in2(board, zones, width, height):
    for z in zones:
        if z.GetLayer() == pcbnew.In2_Cu and not z.GetIsRuleArea():
            board.Remove(z)
    x0, y0, x1, y1 = ISLAND
    poly_zone(board, pcbnew.In2_Cu, "+5V",
              [(0, 0), (width, 0), (width, height), (x1, height), (x1, y0), (x0, y0), (x0, height), (0, height)],
              0, "+5V")
    poly_zone(board, pcbnew.In2_Cu, "+1V1", [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], 1, "+1V1")


def in_island(x, y):
    x0, y0, x1, y1 = ISLAND
    return x0 + 0.6 < x < x1 - 0.6 and y0 + 0.6 < y < y1 - 0.6


def parse_drc(path):
    """(ref, pad number) for unconnected pads, and (x, y) of edge/hole violators."""
    text = open(path, encoding="utf-8").read()
    pads, bad_pts = set(), []
    for block in re.split(r"\n(?=\[)", text):
        head = block.split(":", 1)[0]
        if head == "[unconnected_items]":
            for num, net, ref in re.findall(r"Pad (\S+) \[([^\]]*)\] of (\S+)", block):
                if net in PLANE:
                    pads.add((ref, num))
        elif head in ("[copper_edge_clearance]", "[hole_clearance]"):
            for x, y, kind in re.findall(r"@\(([-\d.]+) mm, ([-\d.]+) mm\): (Track|Via)", block):
                bad_pts.append((float(x), float(y)))
    return pads, bad_pts


class Obstacles:
    def __init__(self, footprints, tracks):
        self.items = []      # (netname, layer, shape, bbox) for copper
        self.holes = []      # (x, y, radius_mm) for drilled holes
        for fp in footprints:
            for pad in fp.Pads():
                self._add(pad, pad.GetNetname())
                if pad.HasHole():
                    p = pad.GetPosition()
                    r = tomm(max(pad.GetDrillSize().x, pad.GetDrillSize().y)) / 2
                    npth = pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH
                    self.holes.append((tomm(p.x), tomm(p.y), r + (EDGE_CLEAR - HOLE_CLEAR if npth else 0)))
        for t in tracks:
            self._add(t, t.GetNetname())
            if t.Type() == pcbnew.PCB_VIA_T:
                p = t.GetPosition()
                self.holes.append((tomm(p.x), tomm(p.y), tomm(t.GetDrillValue()) / 2))

    def _add(self, item, net):
        for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
            if item.IsOnLayer(layer):
                bb = item.GetBoundingBox()
                self.items.append((net, layer, item.GetEffectiveShape(layer),
                                   (tomm(bb.GetLeft()), tomm(bb.GetTop()), tomm(bb.GetRight()), tomm(bb.GetBottom())),
                                   item))

    def colliders(self, item, layer, net):
        """Other-net items on `layer` that `item` would violate."""
        out = []
        for onet, lay, shape, _, obj in self.items:
            if lay == layer and onet != net and item.GetEffectiveShape(layer).Collide(shape, mm(CLEAR)):
                out.append(obj)
        return out

    def remove(self, obj):
        self.items = [it for it in self.items if it[4] is not obj]

    def add_item(self, item):
        self._add(item, item.GetNetname())
        if item.Type() == pcbnew.PCB_VIA_T:
            p = item.GetPosition()
            self.holes.append((tomm(p.x), tomm(p.y), tomm(item.GetDrillValue()) / 2))

    def clear(self, item, layers, net, box, ignore=()):
        bx0, by0, bx1, by1 = box
        for onet, layer, shape, (x0, y0, x1, y1), obj in self.items:
            if layer not in layers or obj in ignore:
                continue
            if x1 < bx0 - 1 or x0 > bx1 + 1 or y1 < by0 - 1 or y0 > by1 + 1:
                continue
            if onet == net and obj.Type() != pcbnew.PCB_PAD_T:
                continue                     # same-net copper may touch
            if item.GetEffectiveShape(layer).Collide(shape, mm(CLEAR if onet != net else 0.05)):
                return False
        return True


def try_fanout(board, obs, pad, w, h):
    net = pad.GetNetname()
    layer = pcbnew.F_Cu if pad.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu
    pc = pad.GetPosition()
    px, py = tomm(pc.x), tomm(pc.y)
    fc = pad.GetParentFootprint().GetPosition()
    out = math.atan2(py - tomm(fc.y), px - tomm(fc.x)) if (pc.x, pc.y) != (fc.x, fc.y) else 0.0
    cands = []
    for k in range(16):
        a = k * math.pi / 8
        dev = abs((a - out + math.pi) % (2 * math.pi) - math.pi)
        for d10 in range(5, 46):
            cands.append((d10 / 10 + 0.6 * dev, a, d10 / 10))
    cands.sort()
    for _, a, d in cands:
        vx, vy = px + d * math.cos(a), py + d * math.sin(a)
        if net == "+1V1" and not in_island(vx, vy):
            continue
        for dia, drill in VIAS:
            r = dia / 2
            if not (EDGE_CLEAR + r <= vx <= w - EDGE_CLEAR - r and EDGE_CLEAR + r <= vy <= h - EDGE_CLEAR - r):
                continue
            if any(math.hypot(vx - hx, vy - hy) < r + hr + HOLE_CLEAR for hx, hy, hr in obs.holes):
                continue
            via = pcbnew.PCB_VIA(board)
            via.SetViaType(pcbnew.VIATYPE_THROUGH)
            via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
            via.SetPosition(V(vx, vy))
            via.SetWidth(mm(dia))
            via.SetDrill(mm(drill))
            via.SetNet(pad.GetNet())
            vbox = (vx - r, vy - r, vx + r, vy + r)
            if not obs.clear(via, (pcbnew.F_Cu, pcbnew.B_Cu), net, vbox):
                continue
            trk = pcbnew.PCB_TRACK(board)
            trk.SetStart(pc)
            trk.SetEnd(V(vx, vy))
            trk.SetWidth(mm(STUB_W))
            trk.SetLayer(layer)
            trk.SetNet(pad.GetNet())
            tbox = (min(px, vx), min(py, vy), max(px, vx), max(py, vy))
            if not obs.clear(trk, (layer,), net, tbox, ignore=(pad,)):
                continue
            for it in (via, trk):
                it.SetLocked(True)
                board.Add(it)
                obs.add_item(it)
            return True
    return False


def thermal_vias(board, obs, pad, kept):
    """3x3 vias inside a large same-net exposed pad; B.Cu signal tracks in the way are ripped up."""
    pc = pad.GetPosition()
    sx, sy = tomm(pad.GetSize(pcbnew.F_Cu).x), tomm(pad.GetSize(pcbnew.F_Cu).y)
    n = 0
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            x, y = tomm(pc.x) + i * sx / 3, tomm(pc.y) + j * sy / 3
            if any(math.hypot(x - hx, y - hy) < 0.3 + hr + 0.2 for hx, hy, hr in obs.holes):
                continue
            via = pcbnew.PCB_VIA(board)
            via.SetViaType(pcbnew.VIATYPE_THROUGH)
            via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
            via.SetPosition(V(x, y))
            via.SetWidth(mm(0.6))
            via.SetDrill(mm(0.3))
            via.SetNet(pad.GetNet())
            hits = obs.colliders(via, pcbnew.B_Cu, pad.GetNetname()) + obs.colliders(via, pcbnew.F_Cu, pad.GetNetname())
            if any(h.Type() != pcbnew.PCB_TRACE_T or h.IsLocked() for h in hits):
                continue
            for h in hits:
                board.Remove(h)
                obs.remove(h)
                if h in kept:
                    kept.remove(h)
            via.SetLocked(True)
            board.Add(via)
            obs.add_item(via)
            n += 1
    return n


def main():
    report = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "build", "drc.rpt")
    board = pcbnew.LoadBoard(PCB)
    # Snapshot first: iterating the board after Remove() yields dead SWIG proxies.
    footprints = list(board.Footprints())
    tracks = list(board.GetTracks())
    zones = list(board.Zones())
    bb = board.GetBoardEdgesBoundingBox()
    w, h = tomm(bb.GetRight()), tomm(bb.GetBottom())
    targets, bad_pts = parse_drc(report)

    first_pass = not any(z.GetNetname() == "+1V1" for z in zones)
    if first_pass:
        split_in2(board, zones, w, h)

    removed = 0
    kept = []
    for t in tracks:
        if t.IsLocked():
            continue
        s, e = t.GetStart(), t.GetEnd()
        pts = [(tomm(s.x), tomm(s.y)), (tomm(e.x), tomm(e.y))]
        mid = ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
        near_bad = any(min(math.hypot(px - bx, py - by) for px, py in pts + [mid]) < 0.6 for bx, by in bad_pts)
        stranded = first_pass and t.GetNetname() == "+1V1" and all(in_island(*p) for p in pts)
        if near_bad or stranded:
            board.Remove(t)
            removed += 1
        else:
            kept.append(t)

    obs = Obstacles(footprints, kept)
    pads = {(fp.GetReference(), p.GetNumber()): p for fp in footprints for p in fp.Pads()}
    if first_pass:
        # every +1V1 pad in the island gets its own via; GL3224 exposed pads get thermal vias
        for (ref, num), p in pads.items():
            pos = p.GetPosition()
            if p.GetNetname() == "+1V1" and in_island(tomm(pos.x), tomm(pos.y)):
                targets.add((ref, num))
    ep_vias = 0
    if first_pass:
        for fp in footprints:
            if fp.GetValue() == "GL3224":
                ep = [p for p in fp.Pads() if p.GetNumber() == "49" and p.GetSize(pcbnew.F_Cu).x > mm(3)]
                if ep:
                    ep_vias += thermal_vias(board, obs, ep[0], kept)

    done, failed = 0, []
    for key in sorted(targets):
        p = pads.get(key)
        if p is None or p.HasHole() or p.GetNetname() not in PLANE:
            continue
        if p.GetSize(pcbnew.F_Cu).x > mm(3) and p.GetSize(pcbnew.F_Cu).y > mm(3):
            continue                         # exposed pads handled above
        if try_fanout(board, obs, p, w, h):
            done += 1
        else:
            failed.append(f"{key[0]}.{key[1]} [{p.GetNetname()}]")

    pcbnew.ZONE_FILLER(board).Fill(list(board.Zones()))
    board.Save(PCB)
    print(f"removed {removed} tracks/vias, fanned out {done} pads, {ep_vias} EP thermal vias")
    if failed:
        print(f"no room for {len(failed)}: {', '.join(failed)}")


if __name__ == "__main__":
    main()
