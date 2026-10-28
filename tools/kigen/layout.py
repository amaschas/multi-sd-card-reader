"""Pin-attached schematic layout.

Puts each passive next to the IC pin it serves and joins them with wires.
Everything belonging to one IC is collected in a Group so the whole IC ends up
with a single GND symbol and, where it can be wired without crossing parts, a
single symbol per supply net:

* side(group, "L"/"R", {pin: [items]}) fans the listed pins out into horizontal
  tracks. Items along a track are inline ("series"), hang to ground ("down"),
  stand up to a supply ("up"), tap a power symbol ("tap"), or bridge to the
  next track ("bridge", e.g. a crystal between XI and XO). Free side pins tied
  to GND become ground tracks automatically.
* rail(group, [pins], "left"/"right", level, [items]) joins top-edge power pins
  onto a rail that runs out to a bank of decoupling caps.
* tie(group, [pins]) joins bottom-edge ground pins.
* group.finish() draws the ground plumbing: each track's grounds share a rail
  along the part bottoms, rails run out to a spine on each side, the spines
  drop to a bus under the IC, and the bus carries the one GND symbol.

Pull-ups ("up") sit in a band of their own columns next to the pins. Each one
rises to a same-net track above it when there is one, otherwise pull-ups to the
same net share one rail and symbol.

Kinds are inferred from the far net (GND -> down, supply -> up, else series)
unless an item is given as (kind, ref[, other_pin]).
"""
from .sch import POWER_NETS, _rot, snap

G = 2.54
SHUNT_PITCH = 10.16
BAND_PITCH = 10.16
BRIDGE_PITCH = 15.24
RAIL_BASE = 15.24
RAIL_STEP = 20.32
PART_LEN = 7.62

# (above, below) the track; "down" stops at its ground rail, "up" includes a symbol
EXTENT = {"series": (5.08, 5.08), "down": (1.27, PART_LEN + 1.27), "up": (15.24, 1.27),
          "riser": (PART_LEN + 1.27, 1.27), "tap": (7.62, 1.27), "bridge": (1.27, 1.27),
          "gnd": (1.27, 1.27)}


def _ceil_grid(v, g=G):
    n = int(v / g)
    return (n + (1 if n * g < v - 1e-6 else 0)) * g


def _label_len(net):
    if net is None:
        return 0.0
    if net in POWER_NETS:
        return 4.5 + 1.1 * len(net)     # sideways symbol plus its text
    return 1.1 * len(net) + 1.0


def side_of(sym, pin):
    return {(-1, 0): "L", (1, 0): "R", (0, -1): "T", (0, 1): "B"}[sym.pin_outward(pin)]


class Group:
    """Ground plumbing (and bookkeeping) for one IC and the parts around it."""

    def __init__(self, lay, ic):
        self.lay, self.sh, self.ic = lay, lay.sh, ic
        self.lines = {"L": [], "R": []}      # (x, y): ground rail ends to run out to the spine
        self.outer = {}                      # side -> outermost x used
        self.ties = []                       # (x, y): points that drop straight to the bus
        self.max_y = max(ic.pin_tip(p)[1] for p in ic.pin_list()) + 1.27
        for side in ("L", "R"):
            pins = [p for p in ic.pin_list() if side_of(ic, p) == side]
            if pins:
                s = -1 if side == "L" else 1
                tip = ic.pin_tip(pins[0])[0]
                self.extent(side, tip + s * (G + max(_label_len(ic.nets.get(p["number"])) for p in pins)))

    def extent(self, side, x):
        cur = self.outer.get(side)
        self.outer[side] = x if cur is None else (min(cur, x) if side == "L" else max(cur, x))

    def bottom(self, y):
        self.max_y = max(self.max_y, y)

    def finish(self):
        sh = self.sh
        bus_y = snap(self.max_y + 5.08)
        xs = []
        for side, lines in self.lines.items():
            if not lines:
                continue
            s = -1 if side == "L" else 1
            spine = snap(self.outer[side] + s * 5.08)
            for x, y in lines:
                sh.wire((x, y), (spine, y), "GND")
            ys = sorted({y for _, y in lines} | {bus_y})
            for a, b in zip(ys, ys[1:]):
                sh.wire((spine, a), (spine, b), "GND")
            xs.append(spine)
        for x, y in self.ties:
            sh.wire((x, y), (x, bus_y), "GND")
            xs.append(x)
        x_sym = self.ic.at[0]
        xs = sorted(set(xs) | {x_sym})
        for a, b in zip(xs, xs[1:]):
            sh.wire((a, bus_y), (b, bus_y), "GND")
        sh.wire((x_sym, bus_y), (x_sym, bus_y + G), "GND")
        sh.net_end("GND", x_sym, bus_y + G, 0, 1)


class Layout:
    def __init__(self, sheet):
        self.sh = sheet

    def group(self, ic):
        return Group(self, ic)

    # -- placement primitives ---------------------------------------------

    @staticmethod
    def _orient(sym, near, far, direction):
        for rot in (0, 90, 180, 270):
            n = _rot(near["x"], -near["y"], rot)
            f = _rot(far["x"], -far["y"], rot)
            d = (f[0] - n[0], f[1] - n[1])
            length = abs(d[0]) + abs(d[1])
            if length and (round(d[0] / length), round(d[1] / length)) == direction:
                return rot, n, f
        raise ValueError(f"{sym.ref}: cannot orient pins along {direction}")

    def place2(self, sym, near, far, point, direction, text_side=1):
        """Rotate/move sym so `near` pin tip sits on `point` and `far` lies along direction.
        text_side: +1 puts a vertical part's text to its right, -1 to its left."""
        rot, n, f = self._orient(sym, near, far, direction)
        sym.rot = rot
        sym.at = (snap(point[0] - n[0]), snap(point[1] - n[1]))
        cx, cy = sym.at
        if direction[0] == 0:      # vertical part: text beside it
            x0, y0, x1, y1 = self.sh.lib.bbox(sym.lib_id, sym.unit)
            half_w = max(max(abs(c[0]) for c in (_rot(x, -y, rot) for x in (x0, x1) for y in (y0, y1))), 1.27)
            off = snap(min(half_w, 3.81) + 1.27)
            just = "left" if text_side > 0 else "right"
            sym.fields = ((cx + text_side * off, cy - 1.27, just), (cx + text_side * off, cy + 1.27, just))
        else:                      # horizontal part: text above / below
            sym.fields = ((cx, cy - 3.81, None), (cx, cy + 3.81, None))
        sym.wired.add(near["number"])
        return (cx + f[0], cy + f[1])

    def _two(self, sym, net):
        """(near, far) pins of a 2-terminal part relative to `net`."""
        pins = [p for p in sym.pin_list() if sym.nets.get(p["number"]) is not None]
        if sym.lib_id.startswith("Device:Crystal"):
            pins = [p for p in pins if p["number"] in ("1", "3")]
        near = [p for p in pins if sym.nets[p["number"]] == net]
        if not near:
            raise ValueError(f"{sym.ref} has no pin on net {net}")
        far = [p for p in pins if p is not near[0]]
        return near[0], far[0]

    def _mark_ic_pin(self, ic, pin):
        tip = ic.pin_tip(pin)
        for p in ic.pin_list():
            t = ic.pin_tip(p)
            if abs(t[0] - tip[0]) < 1e-6 and abs(t[1] - tip[1]) < 1e-6:
                ic.wired.add(p["number"])

    def _needs_end(self, net, wired_pins):
        if net in POWER_NETS or net in self.sh.hier_ports:
            return True
        for s in self.sh.symbols:
            for num, n in s.nets.items():
                if n == net and (s.ref, num) not in wired_pins:
                    return True
        return False

    def _items(self, specs, net, wired):
        """Normalise item specs along a track; returns (items, net at the far end)."""
        out = []
        for spec in specs:
            kind, other = None, None
            if isinstance(spec, tuple):
                kind, ref = spec[0], spec[1]
                other = spec[2] if len(spec) > 2 else None
            else:
                ref = spec
            if kind == "tap":
                out.append(dict(kind="tap", net=ref))
                continue
            sym = self.sh.find(ref)
            near, far = self._two(sym, net)
            far_net = sym.nets[far["number"]]
            if kind is None:
                kind = "down" if far_net == "GND" else "up" if far_net in POWER_NETS else "series"
            out.append(dict(kind=kind, sym=sym, near=near, far=far, net=net, far_net=far_net, other=other))
            wired.add((sym.ref, near["number"]))
            if kind in ("series", "bridge") or (kind == "down" and far_net == "GND"):
                wired.add((sym.ref, far["number"]))
            if kind == "series":
                net = far_net
        return out, net

    # -- side fan-out -------------------------------------------------------

    def side(self, grp, side, spec, join=None, min_y=None):
        """join: {pin: [other pins on the same net]} wired into that pin's track.
        min_y: keep every track at or below this sheet y (to clear things above)."""
        ic, sh = grp.ic, self.sh
        join = dict(join or {})
        spec = dict(spec)
        s = -1 if side == "L" else 1
        side_pins = sorted((p for p in ic.pin_list() if side_of(ic, p) == side),
                           key=lambda p: ic.pin_tip(p)[1])
        # free pins tied to GND become ground tracks; runs separated only by NC pins share one
        listed = {q["number"] for k in list(spec) + [x for v in join.values() for x in v]
                  for q in ic._match(k) if side_of(ic, q) == side}
        run = []
        for p in side_pins + [None]:
            net = ic.nets.get(p["number"]) if p else "__end__"
            if p and p["number"] not in listed and net == "GND":
                run.append(p)
            elif p is None or net is not None:
                if run:
                    spec[run[0]["number"]] = [("gnd",)]
                    if len(run) > 1:
                        join[run[0]["number"]] = [q["number"] for q in run[1:]]
                    run = []

        tracks = []
        for key, items in spec.items():
            pin = next(p for p in ic._match(key) if side_of(ic, p) == side)
            wired = {(ic.ref, q["number"]) for q in ic.pin_list() if ic.pin_tip(q) == ic.pin_tip(pin)}
            extra = [next(p for p in ic._match(k) if side_of(ic, p) == side) for k in join.get(key, [])]
            for q in extra:
                wired |= {(ic.ref, r["number"]) for r in ic.pin_list() if ic.pin_tip(r) == ic.pin_tip(q)}
            net = ic.nets[pin["number"]]
            if items == [("gnd",)]:
                its, end_net = [dict(kind="gnd")], net
            else:
                its, end_net = self._items(items, net, wired)
            tracks.append(dict(key=key, pin=pin, tip=ic.pin_tip(pin), net=net, items=its,
                               end_net=end_net, wired=wired, extra=extra))
        if not tracks:
            return
        tracks.sort(key=lambda t: t["tip"][1])
        tip_x = tracks[0]["tip"][0]

        # pull-ups: rise to a same-net track above, share a rail with same-net neighbours, or keep a symbol
        ups = [(i, it) for i, t in enumerate(tracks) for it in t["items"]
               if it["kind"] == "up" and it["net"] == t["net"]]
        for i, it in ups:
            target = next((j for j in range(i - 1, -1, -1) if tracks[j]["net"] == it["far_net"]), None)
            if target is not None:
                it["mode"], it["target"] = "riser", target
            elif sum(1 for _, o in ups if o["far_net"] == it["far_net"]) > 1:
                it["mode"] = "urail"
            else:
                it["mode"] = "usym"
        top_of_urail = {}
        for i, it in ups:
            if it["mode"] == "urail":
                top_of_urail.setdefault(it["far_net"], (i, it))

        attached_tips = {t["tip"] for t in tracks} | {ic.pin_tip(q) for t in tracks for q in t["extra"]}
        free = [p for p in side_pins if ic.pin_tip(p) not in attached_tips]
        lane0 = _ceil_grid(G + max([_label_len(ic.nets.get(p["number"])) for p in free] + [0]) + G)

        # vertical extents and gaps
        for t in tracks:
            ups_here = [EXTENT["up"][0] if it.get("mode") == "usym" or top_of_urail.get(it["far_net"], (None, None))[1] is it
                        else EXTENT["riser"][0] for it in t["items"] if it["kind"] == "up"]
            t["up"] = max([EXTENT[i["kind"]][0] for i in t["items"] if i["kind"] != "up"] + ups_here + [1.27])
            t["down"] = max([EXTENT[i["kind"]][1] for i in t["items"]] + [1.27])
        gaps = []
        for a, b in zip(tracks, tracks[1:]):
            g = max(G, a["down"] + b["up"] + 1.27)
            for it in a["items"]:
                if it["kind"] == "bridge":
                    if it["other"] != b["key"]:
                        raise ValueError(f"bridge {it['sym'].ref} must join adjacent tracks")
                    n, f = it["near"], it["far"]
                    g = max(g, abs(n["x"] - f["x"]) + abs(n["y"] - f["y"]) + 2 * G)
            gaps.append(_ceil_grid(g))

        # least-displacement packing (isotonic regression on shifted targets)
        offs = [0.0]
        for g in gaps:
            offs.append(offs[-1] + g)
        blocks = []
        for i, t in enumerate(tracks):
            blocks.append([t["tip"][1] - offs[i], 1, [i]])
            while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
                b = blocks.pop()
                blocks[-1][0] += b[0]
                blocks[-1][1] += b[1]
                blocks[-1][2] += b[2]
        for total, count, idx in blocks:
            z = snap(total / count)
            if min_y is not None:
                z = max(z, min_y)
            for i in idx:
                tracks[i]["y"] = z + offs[i]

        # lanes for the jogs
        ups_j = sorted([t for t in tracks if t["y"] < t["tip"][1] - 1e-6], key=lambda t: t["tip"][1])
        downs_j = sorted([t for t in tracks if t["y"] > t["tip"][1] + 1e-6], key=lambda t: -t["tip"][1])
        for grp_j in (ups_j, downs_j):
            for k, t in enumerate(grp_j):
                t["lane"] = lane0 + k * G
        n_lanes = max(len(ups_j), len(downs_j))
        band0 = lane0 + n_lanes * G + (G if n_lanes else 0) + (5.08 if ups else 0)
        for k, (i, it) in enumerate(ups):
            it["u"] = band0 + k * BAND_PITCH
        u_parts = max(band0 + len(ups) * BAND_PITCH, 7.62)

        P = lambda u, y: (tip_x + s * u, y)

        # bridge columns shared by a track pair
        bridge_u = {}
        for i, t in enumerate(tracks):
            k = 0
            for it in t["items"]:
                if it["kind"] == "bridge":
                    it["u"] = u_parts + k * BRIDGE_PITCH
                    bridge_u.setdefault(i, []).append(it["u"])
                    bridge_u.setdefault(i + 1, []).append(it["u"])
                    k += 1
        riser_u = {}
        for i, it in ups:
            if it["mode"] == "riser":
                riser_u.setdefault(it["target"], []).append(it["u"])

        outer_u = 0.0
        for i, t in enumerate(tracks):
            Y = t["y"]
            net = t["net"]
            self._mark_ic_pin(ic, t["pin"])
            start = 0.0
            for q in t["extra"]:
                # tie same-net neighbour pins into this track just outside the pins
                self._mark_ic_pin(ic, q)
                qt = ic.pin_tip(q)
                sh.wire(qt, P(G, qt[1]), net)
                sh.wire(P(G, qt[1]), P(G, t["tip"][1]), net)
            if t["extra"]:
                sh.wire(t["tip"], P(G, t["tip"][1]), net)
                start = G
            if "lane" in t:
                sh.wire(P(start, t["tip"][1]), P(t["lane"], t["tip"][1]), net)
                sh.wire(P(t["lane"], t["tip"][1]), P(t["lane"], Y), net)
                cur = t["lane"]
            else:
                cur = start
            if t["items"] and t["items"][0]["kind"] == "gnd":
                # the whole track is ground: it runs straight out to the spine
                grp.lines[side].append(P(max(cur, u_parts), Y))
                sh.wire(P(cur, Y), P(max(cur, u_parts), Y), net)
                grp.bottom(Y)
                continue

            # stops on this track that belong to the band or to bridges
            stops = sorted(set(bridge_u.get(i, []) + riser_u.get(i, [])
                               + [it["u"] for it in t["items"] if it["kind"] == "up" and "u" in it]))
            for u in stops:
                sh.wire(P(cur, Y), P(u, Y), net)
                cur = u
            seq_start = max([cur + G, u_parts] + [u + 22.86 for u in bridge_u.get(i, [])])
            grounds, prev, first = [], ("bridge" if bridge_u.get(i) else None), True
            for it in t["items"]:
                kind = it["kind"]
                if kind == "up" and "u" in it:
                    top = self.place2(it["sym"], it["near"], it["far"], P(it["u"], Y), (0, -1), s)
                    it["top"] = top
                    if it["mode"] != "usym":
                        it["sym"].wired.add(it["far"]["number"])
                    continue
                if kind == "bridge":
                    n, f = it["near"], it["far"]
                    span = abs(n["x"] - f["x"]) + abs(n["y"] - f["y"])
                    Y2 = tracks[i + 1]["y"]
                    top = snap(Y + (Y2 - Y - span) / 2)
                    x = P(it["u"], Y)[0]
                    far_pt = self.place2(it["sym"], n, f, (x, top), (0, 1), s)
                    it["sym"].wired.add(f["number"])
                    sh.wire((x, Y), (x, top), net)
                    sh.wire(far_pt, (x, Y2), tracks[i + 1]["net"])
                    # crystal case pins go to this track's ground rail
                    for g in it["sym"].pin_list():
                        if it["sym"].nets.get(g["number"]) == "GND" and g["number"] not in it["sym"].wired:
                            gt = it["sym"].pin_tip(g)
                            if (gt[0] - x) * s > 0:
                                it["sym"].wired.add(g["number"])
                                grounds.append((gt, "pin"))
                    continue
                if first:
                    u = seq_start
                elif kind in ("down", "tap", "up"):
                    u = cur + (SHUNT_PITCH if prev in ("down", "up", "tap") else 5.08)
                else:
                    u = cur + (7.62 if prev in ("down", "up", "tap") else 5.08)
                first = False
                sh.wire(P(cur, Y), P(u, Y), net)
                if kind == "series":
                    far_pt = self.place2(it["sym"], it["near"], it["far"], P(u, Y), (s, 0))
                    it["sym"].wired.add(it["far"]["number"])
                    cur = u + abs(far_pt[0] - P(u, Y)[0])
                    net = it["far_net"]
                elif kind == "tap":
                    sh.wire(P(u, Y), (P(u, Y)[0], Y - G), net)
                    sh.net_end(it["net"], P(u, Y)[0], Y - G, 0, -1)
                    cur = u
                elif kind == "up":           # pull-up behind a series part: keeps its own symbol
                    self.place2(it["sym"], it["near"], it["far"], P(u, Y), (0, -1), s)
                    cur = u
                else:
                    bot = self.place2(it["sym"], it["near"], it["far"], P(u, Y), (0, 1), s)
                    if it["far_net"] == "GND":
                        it["sym"].wired.add(it["far"]["number"])
                        grounds.append((bot, "part"))
                    cur = u
                prev = kind
            end_u = cur
            if self._needs_end(t["end_net"], t["wired"]):
                end_u = cur + (5.08 if prev in ("down", "up", "tap", "bridge") else G)
                sh.wire(P(cur, Y), P(end_u, Y), net)
                sh.net_end(t["end_net"], *P(end_u, Y), s, 0)
                outer_u = max(outer_u, end_u + _label_len(t["end_net"]))
            outer_u = max(outer_u, cur + 10.16)

            # ground rail along the part bottoms, then out to the spine
            if grounds:
                rail_y = max(pt[1] for pt, kind in grounds if kind == "part") if any(
                    k == "part" for _, k in grounds) else snap(Y + PART_LEN)
                pts = []
                for pt, kind in grounds:
                    if abs(pt[1] - rail_y) > 1e-6:
                        sh.wire(pt, (pt[0], rail_y), "GND")
                    pts.append(pt[0])
                pts = sorted(set(pts), key=lambda x: s * x)
                for a, b in zip(pts, pts[1:]):
                    sh.wire((a, rail_y), (b, rail_y), "GND")
                grp.lines[side].append((pts[-1], rail_y))
                grp.bottom(rail_y)
            grp.bottom(Y + 1.27)

        # pull-ups: risers into their target tracks, or a shared rail per net
        for i, it in ups:
            x, ytop = it["top"]
            if it["mode"] == "riser":
                sh.wire((x, ytop), (x, tracks[it["target"]]["y"]), it["far_net"])
        for net_name, (i0, it0) in top_of_urail.items():
            members = [it for _, it in ups if it["mode"] == "urail" and it["far_net"] == net_name]
            y_rail = it0["top"][1]
            for it in members:
                if abs(it["top"][1] - y_rail) > 1e-6:
                    sh.wire(it["top"], (it["top"][0], y_rail), net_name)
            cols = sorted({it["top"][0] for it in members})
            for a, b in zip(cols, cols[1:]):
                sh.wire((a, y_rail), (b, y_rail), net_name)
            x0 = it0["top"][0]
            sh.wire((x0, y_rail), (x0, y_rail - G), net_name)
            sh.net_end(net_name, x0, y_rail - G, 0, -1)
        grp.extent(side, tip_x + s * outer_u)

    # -- tie same-net pins on the bottom edge ---------------------------------

    def tie(self, grp, keys):
        """Join bottom-edge pins (e.g. several GND pads) and hand them to the group's bus,
        or give them one symbol when grp is a bare symbol rather than a Group."""
        sym = grp.ic if isinstance(grp, Group) else grp
        pins = [p for k in keys for p in sym._match(k) if side_of(sym, p) == "B"]
        tips = sorted({sym.pin_tip(p) for p in pins})
        net = sym.nets[pins[0]["number"]]
        y = tips[0][1] + G
        for p in pins:
            self._mark_ic_pin(sym, p)
        for x, ty in tips:
            self.sh.wire((x, ty), (x, y), net)
        for a, b in zip(tips, tips[1:]):
            self.sh.wire((a[0], y), (b[0], y), net)
        mid = tips[len(tips) // 2][0]
        if isinstance(grp, Group):
            grp.ties.append((mid, y))
            grp.bottom(y)
        else:
            self.sh.wire((mid, y), (mid, y + G), net)
            self.sh.net_end(net, mid, y + G, 0, 1)

    # -- top-edge power rails ------------------------------------------------

    def rail(self, grp, keys, direction, level, items, base=RAIL_BASE):
        ic = grp.ic
        d = -1 if direction == "left" else 1
        side = "L" if d < 0 else "R"
        pins = [p for k in keys for p in ic._match(k) if side_of(ic, p) == "T"]
        tips = sorted({ic.pin_tip(p) for p in pins}, key=lambda t: t[0])
        net = ic.nets[pins[0]["number"]]
        y_tip = tips[0][1]
        Y = y_tip - (base + (level - 1) * RAIL_STEP)
        wired = set()
        for p in pins:
            self._mark_ic_pin(ic, p)
        for q in ic.pin_list():
            if q["number"] in ic.wired:
                wired.add((ic.ref, q["number"]))
        for x, y in tips:
            self.sh.wire((x, y), (x, Y), net)
        xs = [t[0] for t in tips]
        order = sorted(xs, reverse=(d < 0))   # walk the rail toward the bank
        for a, b in zip(order, order[1:]):
            self.sh.wire((a, Y), (b, Y), net)
        side_tips = [ic.pin_tip(p)[0] for p in ic.pin_list() if side_of(ic, p) == side]
        edge = (min(side_tips) if d < 0 else max(side_tips)) if side_tips else order[-1]
        its, end_net = self._items(items, net, wired)
        cur = order[-1]
        u = edge + d * 5.08
        bottoms = []
        for k, it in enumerate(its):
            if k:
                u = cur + d * SHUNT_PITCH
            self.sh.wire((cur, Y), (u, Y), net)
            bottoms.append(self.place2(it["sym"], it["near"], it["far"], (u, Y), (0, 1)))
            it["sym"].wired.add(it["far"]["number"])
            cur = u
        outer = cur + d * 10.16
        if self._needs_end(end_net, wired):
            end = cur + d * 5.08
            self.sh.wire((cur, Y), (end, Y), net)
            self.sh.net_end(end_net, end, Y, d, 0)
            outer = end + d * _label_len(end_net)
        # bank grounds: one rail along the cap bottoms, out to the spine
        if bottoms:
            rail_y = max(b[1] for b in bottoms)
            xs_b = sorted({b[0] for b in bottoms}, key=lambda x: d * x)
            for a, b in zip(xs_b, xs_b[1:]):
                self.sh.wire((a, rail_y), (b, rail_y), "GND")
            grp.lines[side].append((xs_b[-1], rail_y))
        grp.extent(side, outer)
