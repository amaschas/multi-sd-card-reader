#!/usr/bin/env python3
"""Board floorplan (run with KiCad's bundled Python, KiCad's PCB editor closed).

    .../Python.framework/Versions/Current/bin/python3 tools/floorplan.py         # scratch copy
    .../Python.framework/Versions/Current/bin/python3 tools/floorplan.py apply   # the real board

Reads multi-sd-card-reader.kicad_pcb. Without arguments it writes a study copy
to build/floorplan/floorplan.kicad_pcb (USB links drawn on User.1); with
"apply" it rewrites the board itself (back it up first):

- all eight microSD sockets in one row on the front (bottom) edge;
- each GL3224 above its socket pair, USB pins facing back toward the hub, SD2
  straight down to its socket and SD1 sideways to the next one, with the
  Reader 4 block (current board) as the local template for all four readers;
- hub centred behind the readers and turned 45 degrees so DN1/DN2 face the
  left pair of readers and DN3/DN4 the right pair; readers go into the slots in
  the order their ports leave the hub, so no pairs cross;
- USB-C on the back edge just behind the hub (USB parts of the root sheet turned
  as a group), the power section left where it is in the back-left corner.

All tracks and vias are dropped. In the study copy zones and rule areas go too;
with "apply" they are reshaped instead: GND/+5V planes and pours to the new
outline, the +1V1 island on In2 under the hub with a strip to the buck, and
each Reader placement rule area around its slot. Straight-line USB lengths
are printed either way.
"""
import math
import os
import shutil
import sys

import pcbnew

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "multi-sd-card-reader.kicad_pcb")
OUT_DIR = os.path.join(ROOT, "build", "floorplan")
OUT = os.path.join(OUT_DIR, "floorplan.kicad_pcb")
mm, to_mm = pcbnew.FromMM, pcbnew.ToMM

APPLY = sys.argv[1:] == ["apply"]
W, H = 143.0, 84.0              # board outline
SOCK_IN = 9.0                   # socket centre to its board edge (as on the current board)
SOCK_X0, SOCK_PITCH = 12.0, 17.0  # socket row along the front edge
GL_UP = 29.0                    # GL3224 centre above the front edge
GL_DX = 4.0                     # GL3224 centre right of its SD2 socket
HUB = (72.0, 37.0, 45.0)        # x, y, orientation: DN1/2 face down-left, DN3/4 down-right
MUX = (67.0, 25.0)              # HD3SS3220; the root sheet's USB parts turn with it, J1 to the back edge
POWER_DX = -5.0                 # power section (template y < 16): shifted only
TEMPLATE = 4                    # reader block whose local placement is copied
AREA_DEPTH = 39.5               # Reader rule areas: front edge back to here (clear of U901)
AREA_OVERHANG = 6.0             # ...and past the front edge, to take in the overhanging sockets
# +1V1 island on In2: under the hub, with a strip back to the buck (U6/L1).
ISLAND_1V1 = [(36, 2), (52, 2), (52, 24), (86, 24), (86, 49), (58, 49), (58, 30), (36, 30)]
# Hub support parts, relative to a hub at 90 degrees (rotated with it; the
# board's own hub cluster is spread out mid-edit). Left side: upstream (upper),
# crystal and USB_R1 (lower); top side: straps and decoupling.
HUB_LOCAL = {
    "Y901": (-9.5, 4.5, 0), "C901": (-13.2, 2.6, 0), "C902": (-13.2, 6.4, 0),
    "R901": (-9.5, 7.6, 0), "R902": (-6.6, 8.6, 90),
    "C903": (-3.0, -7.5, 90), "R903": (-5.4, -7.5, 90), "R904": (-7.8, -7.5, 90),
    "R905": (-0.6, -7.5, 90),
    "C905": (1.8, -7.5, 90), "C906": (3.8, -7.5, 90), "C907": (5.8, -7.5, 90),
    "C908": (7.8, -7.5, 90), "C909": (1.8, -10.5, 90), "C910": (3.8, -10.5, 90),
    "C911": (5.8, -10.5, 90), "C912": (7.8, -10.5, 90), "C914": (-0.6, -10.5, 90),
    "C915": (-3.0, -10.5, 90), "C916": (-5.4, -10.5, 90), "C917": (-7.8, -10.5, 90),
    "C904": (2.8, -13.5, 0), "C913": (7.0, -13.5, 0),
}


def rot(dx, dy, deg):
    """Rotate a board-space offset by deg, counter-clockwise as seen on screen (y down)."""
    a = math.radians(deg)
    return dx * math.cos(a) + dy * math.sin(a), -dx * math.sin(a) + dy * math.cos(a)


def place(fp, x, y, orient):
    fp.SetOrientationDegrees(orient)
    fp.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))


def pos(fp):
    p = fp.GetPosition()
    return to_mm(p.x), to_mm(p.y)


def move_group(fps, refs, anchor_ref, x, y, orient):
    """Rigidly move footprints so anchor_ref lands at (x, y, orient)."""
    a = fps[anchor_ref]
    ax, ay = pos(a)
    d = orient - a.GetOrientationDegrees()
    for r in refs:
        f = fps[r]
        fx, fy = pos(f)
        ox, oy = rot(fx - ax, fy - ay, d)
        place(f, x + ox, y + oy, f.GetOrientationDegrees() + d)


def clashes(fps, ref):
    """Other footprints whose front courtyard overlaps ref's."""
    me = fps[ref].GetCourtyard(pcbnew.F_CrtYd)
    out = []
    for r, f in fps.items():
        c = f.GetCourtyard(pcbnew.F_CrtYd)
        if r == ref or not c.OutlineCount() or not me.BBox().Intersects(c.BBox()):
            continue
        both = me.CloneDropTriangulation()
        both.BooleanIntersection(c)
        if both.Area() > 0:
            out.append(r)
    return out


def settle(fps, ref, anchor, offsets):
    """Put ref at the first offset from anchor where it overlaps nothing."""
    ax, ay = pos(fps[anchor])
    for dx, dy in offsets:
        place(fps[ref], ax + dx, ay + dy, 0.0)
        if not clashes(fps, ref):
            return
    print(f"  {ref}: no free spot near {anchor}")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    board = pcbnew.LoadBoard(SRC)
    fps = {f.GetReference(): f for f in board.Footprints()}
    # Old tracks, zones and outline go last: after Remove() the SWIG proxies go stale.
    zones = list(board.Zones())
    stale = list(board.GetTracks()) + ([] if APPLY else zones) + \
        [d for d in board.GetDrawings() if d.GetLayer() == pcbnew.Edge_Cuts]
    block = lambda n: [r for r in fps if len(r) > 3 and r[-3:].isdigit() and r[-3] == str(n)]
    root = [r for r in fps if not (len(r) > 3 and r[-3:].isdigit())]

    # Root sheet: power stays in the back-left corner; the USB parts turn as a
    # group so J1 faces the back edge, then the HD3SS3220 is flipped so its
    # hub side faces the hub and its AC caps move to the connector side.
    power = [r for r in root if not r.startswith("H") and pos(fps[r])[1] < 16]
    usb = [r for r in root if not r.startswith("H") and r not in power]
    for r in power:
        x, y = pos(fps[r])
        place(fps[r], x + POWER_DX, y, fps[r].GetOrientationDegrees())
    move_group(fps, usb, "U1", *MUX, -90.0)
    ux, uy = pos(fps["U1"])
    place(fps["U1"], ux, uy, 90.0)
    # Turning the group crowds the area between J1 and the mux: AC caps in a
    # row (P/N side by side), bulk and strap parts moved to the free sides.
    for r, (dx, dy, o) in {"C2": (-1.5, -4.4, -90), "C1": (0.0, -4.4, -90), "C3": (1.5, -4.4, -90),
                           "C4": (3.0, -4.4, -90), "C6": (-3.0, -4.4, -90),
                           "C12": (-7.5, -4.2, 0), "C11": (-11.0, -4.2, 0),
                           "R4": (-6.5, 2.5, -90), "R15": (-6.8, 0.0, -90),
                           "C7": (7.5, -16.0, -90), "D1": (11.0, -16.0, 90)}.items():
        place(fps[r], ux + dx, uy + dy, o)
    holes = ((4, 4), (W - 4, 4), (4, 34), (W - 4, 34))   # side pair sits behind the outer readers
    for r, (x, y) in zip(("H1", "H2", "H3", "H4"), holes):
        place(fps[r], x, y, 0.0)

    # Hub block: its own parts, rotated with it.
    move_group(fps, block(9), "U901", *HUB)
    for r, (dx, dy, o) in HUB_LOCAL.items():
        ox, oy = rot(dx, dy, HUB[2] - 90)
        place(fps[r], HUB[0] + ox, HUB[1] + oy, o + HUB[2] - 90)

    # Slot order: readers left to right in the order their hub ports sit.
    def port_x(n):
        xs = [to_mm(p.GetPosition().x) for p in fps["U901"].Pads() if p.GetNetname().startswith(f"/DN{n}_")]
        return sum(xs) / len(xs)
    order = sorted(range(1, 5), key=port_x)
    readers = {}
    for slot, n in enumerate(order):
        sd2_x = SOCK_X0 + SOCK_PITCH * 2 * slot
        readers[n] = ((sd2_x + GL_DX, H - GL_UP, -90.0),
                      (sd2_x, H - SOCK_IN, 0.0), (sd2_x + SOCK_PITCH, H - SOCK_IN, 0.0))

    # Readers: copy the template block's local placement, then place sockets.
    t = fps[f"U{TEMPLATE}01"]
    tx, ty = pos(t)
    t_or = t.GetOrientationDegrees()
    local = {}
    for r in block(TEMPLATE):
        if r.startswith("J"):
            continue
        f = fps[r]
        fx, fy = pos(f)
        if math.hypot(fx - tx, fy - ty) > 16:     # stragglers (LED etc.): park next to the chip
            fx, fy = tx + 9, ty - 9
        local[r[:-3] + r[-2:]] = (fx - tx, fy - ty, f.GetOrientationDegrees() - t_or)
    for n, ((gx, gy, go), sd2, sd1) in readers.items():
        for key, (dx, dy, do) in local.items():
            ref = f"{key[:-2]}{n}{key[-2:]}"
            ox, oy = rot(dx, dy, go - t_or)
            place(fps[ref], gx + ox, gy + oy, go + do)
        place(fps[f"J{n}02"], *sd2)                 # SD2 socket ("B")
        place(fps[f"J{n}01"], *sd1)                 # SD1 socket ("A")
        # Parts the template had spread out: AC caps side by side, P then N, on
        # the USB side (toward the hub); activity LED just behind the SD1 socket.
        for i, c in enumerate(("C{}03", "C{}04", "C{}05", "C{}06")):
            place(fps[c.format(n)], gx - 3.3 + 2.2 * i + (0.6 if i > 1 else 0), gy - 8.5, 90.0)
        place(fps[f"D{n}01"], sd1[0] - 2.5, H - 23.0, 0.0)
        place(fps[f"R{n}02"], sd1[0] + 1.5, H - 23.0, 0.0)
        # Flash decoupling: first spot beside the (DNP) flash that is free.
        settle(fps, f"C{n}24", f"U{n}02", [(dx, dy) for dy in (-4.5, 4.5, 0, -6.5) for dx in (0, 4.0, -4.0, 6.0, -6.0)])

    # Outline.
    rect = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_RECT)
    rect.SetLayer(pcbnew.Edge_Cuts)
    rect.SetWidth(mm(0.1))
    rect.SetStart(pcbnew.VECTOR2I(0, 0))
    rect.SetEnd(pcbnew.VECTOR2I(mm(W), mm(H)))
    board.Add(rect)

    if APPLY:
        def outline(z, pts):
            o = z.Outline()
            o.RemoveAllContours()
            o.NewOutline()
            for x, y in pts:
                o.Append(mm(x), mm(y))
        box = [(0, 0), (W, 0), (W, H), (0, H)]
        slot_x = {n: sd2[0] for n, (_, sd2, _) in readers.items()}
        for z in zones:
            name = z.GetZoneName()
            if z.GetIsRuleArea() and name.startswith("Reader "):
                x0 = slot_x[int(name.split()[1])] - SOCK_PITCH / 2
                outline(z, [(x0, H - AREA_DEPTH), (x0 + 2 * SOCK_PITCH, H - AREA_DEPTH),
                            (x0 + 2 * SOCK_PITCH, H + AREA_OVERHANG), (x0, H + AREA_OVERHANG)])
            elif not z.GetIsRuleArea():
                outline(z, ISLAND_1V1 if z.GetNetname() == "+1V1" else box)

    # USB pair centroids, drawn on User.1, with straight-line lengths.
    pads = {}
    for f in fps.values():
        for p in f.Pads():
            pads.setdefault(p.GetNetname(), []).append((f.GetReference(), p))
    def centroid(ref, nets):
        pts = [p.GetPosition() for n in nets for r, p in pads.get(n, []) if r == ref]
        return sum(to_mm(q.x) for q in pts) / len(pts), sum(to_mm(q.y) for q in pts) / len(pts)
    def line(a, b):
        if APPLY:
            return math.dist(a, b)
        s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.User_1)
        s.SetWidth(mm(0.4))
        s.SetStart(pcbnew.VECTOR2I(mm(a[0]), mm(a[1])))
        s.SetEnd(pcbnew.VECTOR2I(mm(b[0]), mm(b[1])))
        board.Add(s)
        return math.dist(a, b)
    print("pair                     straight   manhattan (mm)")
    print("front slots, left to right: Readers", order)
    for n in readers:
        g = f"U{n}01"
        hub_ss = centroid("U901", [f"/DN{n}_SSTX_P", f"/DN{n}_SSTX_N", f"/DN{n}_SSRX_P", f"/DN{n}_SSRX_N"])
        hub_d = centroid("U901", [f"/DN{n}_D_P", f"/DN{n}_D_N"])
        gl_ss = centroid(g, [f"/Reader {n}/TXAC_P", f"/Reader {n}/TXAC_N", f"/Reader {n}/RXAC_P", f"/Reader {n}/RXAC_N"])
        gl_d = centroid(g, [f"/DN{n}_D_P", f"/DN{n}_D_N"])
        for name, a, b in (("SS", hub_ss, gl_ss), ("USB2", hub_d, gl_d)):
            d = line(a, b)
            print(f"  DN{n} -> Reader {n} {name:5} {d:8.1f}   {abs(a[0]-b[0]) + abs(a[1]-b[1]):8.1f}")
    up = centroid("U901", ["/UP_SSTX_P", "/UP_SSTX_N", "/UP_SSRX_P", "/UP_SSRX_N"])
    mux = centroid("U1", ["/UP_SSTX_P", "/UP_SSTX_N", "/UP_SSRX_P", "/UP_SSRX_N"])
    conn = centroid("J1", ["/C_TX1_P", "/C_TX1_N", "/C_RX1_P", "/C_RX1_N", "/C_TX2_P", "/C_TX2_N", "/C_RX2_P", "/C_RX2_N"])
    print(f"  upstream hub -> mux       {line(up, mux):8.1f}")
    print(f"  mux -> USB-C              {line(mux, conn):8.1f}")

    off = [r for r, f in fps.items() if not (0 <= pos(f)[0] <= W and 0 <= pos(f)[1] <= H)]
    clash = sorted({"/".join(sorted((r, o))) for r in fps for o in clashes(fps, r)})
    print("courtyard overlaps:", " ".join(clash) or "none")
    for item in stale:
        board.Remove(item)
    if APPLY:
        board.Save(SRC)
        board = pcbnew.LoadBoard(SRC)          # fresh proxies for the fill
        pcbnew.ZONE_FILLER(board).Fill(list(board.Zones()))
        board.Save(SRC)
    else:
        board.Save(OUT)
        shutil.copy(os.path.join(ROOT, "multi-sd-card-reader.kicad_pro"), os.path.join(OUT_DIR, "floorplan.kicad_pro"))
    print("wrote", os.path.relpath(SRC if APPLY else OUT, ROOT), "| off-board:", off or "none")


if __name__ == "__main__":
    main()
