"""Generate KiCad 10 schematics from a Python description.

Every pin is connected by a short wire stub ending in a label, power symbol or
no-connect flag, so connectivity is explicit and checkable via the netlist.
"""
import math
import os
import uuid as _uuid
from collections import Counter

from .sexpr import S, Sym, dumps, find, find_all, parse

KICAD_SYM_DIR = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols"
GRID = 1.27
STUB = 2.54

POWER_NETS = {"GND", "+5V", "+3V3", "+1V1", "VBUS", "+5VA"}
POWER_SYMBOL = {"GND": "power:GND", "+5V": "power:+5V", "+3V3": "power:+3V3",
                "+1V1": "power:+1V1", "VBUS": "power:VBUS", "+5VA": "power:+5VA"}


def new_uuid(seed=None):
    if seed is None:
        return str(_uuid.uuid4())
    return str(_uuid.uuid5(_uuid.NAMESPACE_URL, "multi-sd-card-reader/" + seed))


def snap(v):
    return round(v / GRID) * GRID


def _key(p):
    return (round(p[0], 2), round(p[1], 2))


class SymbolLibrary:
    """Loads and flattens symbols from stock and project libraries."""

    def __init__(self, extra_libs=None):
        self.extra = extra_libs or {}
        self._libs = {}
        self._cache = {}

    def _lib(self, name):
        if name not in self._libs:
            path = self.extra.get(name) or os.path.join(KICAD_SYM_DIR, name + ".kicad_sym")
            tree = parse(open(path, encoding="utf-8").read())
            self._libs[name] = {s[1]: s for s in find_all(tree, "symbol")}
        return self._libs[name]

    def get(self, lib_id):
        if lib_id in self._cache:
            return self._cache[lib_id]
        lib, name = lib_id.split(":", 1)
        node = self._flatten(lib, name)
        node = [Sym("symbol"), lib_id] + node[2:]
        self._cache[lib_id] = node
        return node

    def _flatten(self, lib, name):
        syms = self._lib(lib)
        node = [list(x) if isinstance(x, list) else x for x in syms[name]]
        ext = find(node, "extends")
        if not ext:
            return node
        base = self._flatten(lib, ext[1])
        base_name = base[1]
        out = [Sym("symbol"), name]
        derived_props = {p[1]: p for p in find_all(node, "property")}
        for item in base[2:]:
            if isinstance(item, list) and item[0] == "property" and item[1] in derived_props:
                out.append(derived_props.pop(item[1]))
            elif isinstance(item, list) and item[0] == "symbol":
                sub = list(item)
                sub[1] = name + sub[1][len(base_name):]
                out.append(sub)
            else:
                out.append(item)
        # Properties only on the derived symbol go before the first sub-unit.
        idx = next(i for i, x in enumerate(out) if isinstance(x, list) and x[0] == "symbol")
        for p in derived_props.values():
            out.insert(idx, p)
            idx += 1
        return out

    def body(self, lib_id):
        """Bounding box of the symbol's rectangle graphics (lib coords), or None."""
        xs, ys = [], []
        for sub in find_all(self.get(lib_id), "symbol"):
            for g in find_all(sub, "rectangle"):
                for k in ("start", "end"):
                    e = find(g, k)
                    xs.append(float(e[1])); ys.append(float(e[2]))
        return (min(xs), min(ys), max(xs), max(ys)) if xs else None

    def pins(self, lib_id, unit=1):
        """Return list of dicts: number, name, type, x, y, angle (lib coords, y up)."""
        node = self.get(lib_id)
        name = lib_id.split(":", 1)[1]
        res = []
        for sub in find_all(node, "symbol"):
            parts = sub[1][len(name) + 1:].split("_")
            u = int(parts[0])
            if u not in (0, unit):
                continue
            for p in find_all(sub, "pin"):
                at = find(p, "at")
                res.append(dict(type=str(p[1]), x=float(at[1]), y=float(at[2]),
                                angle=float(at[3]) if len(at) > 3 else 0.0,
                                name=find(p, "name")[1], number=find(p, "number")[1],
                                length=float(find(p, "length")[1])))
        return res

    def bbox(self, lib_id, unit=1):
        xs, ys = [], []
        name = lib_id.split(":", 1)[1]
        for sub in find_all(self.get(lib_id), "symbol"):
            for g in sub[2:]:
                if not isinstance(g, list):
                    continue
                if g[0] == "rectangle":
                    for k in ("start", "end"):
                        e = find(g, k)
                        xs.append(float(e[1])); ys.append(float(e[2]))
                elif g[0] == "polyline":
                    for xy in find_all(find(g, "pts"), "xy"):
                        xs.append(float(xy[1])); ys.append(float(xy[2]))
        for p in self.pins(lib_id, unit):
            xs.append(p["x"]); ys.append(p["y"])
        if not xs:
            return (-2.54, -2.54, 2.54, 2.54)
        return (min(xs), min(ys), max(xs), max(ys))


def _rot(dx, dy, rot):
    """Rotate a screen-space vector by a symbol rotation (degrees, CCW on screen)."""
    r = math.radians(rot)
    c, s = round(math.cos(r)), round(math.sin(r))
    return (dx * c + dy * s, -dx * s + dy * c)


class Placed:
    def __init__(self, sheet, lib_id, ref, value, at, rot, footprint, props, unit, dnp):
        self.sheet, self.lib_id, self.ref, self.value = sheet, lib_id, ref, value
        self.at, self.rot, self.footprint, self.props = at, rot, footprint, props or {}
        self.unit, self.dnp = unit, dnp
        self.uuid = new_uuid(f"{sheet.name}/{ref}")
        self.nets = {}
        self.wired = set()     # pin numbers connected by layout wires (no stub/label)
        self.fields = None     # ((x, y, justify) for Reference, (x, y, justify) for Value)

    def pin_list(self):
        return self.sheet.lib.pins(self.lib_id, self.unit)

    def _match(self, key):
        pins = self.pin_list()
        hits = [p for p in pins if p["number"] == key]
        if not hits:
            hits = [p for p in pins if p["name"] == key]
        if not hits:
            raise KeyError(f"{self.ref} ({self.lib_id}) has no pin {key!r}")
        return hits

    def connect(self, mapping=None, **kw):
        for k, net in {**(mapping or {}), **kw}.items():
            for p in self._match(k):
                self.nets[p["number"]] = net
        return self

    def pin_tip(self, p):
        dx, dy = _rot(p["x"], -p["y"], self.rot)
        return (self.at[0] + dx, self.at[1] + dy)

    def pin_outward(self, p):
        a = math.radians(p["angle"] + self.rot + 180)
        return (round(math.cos(a)), -round(math.sin(a)))


class Sheet:
    _pwr_global = 0

    def __init__(self, lib, name, title, paper="A3", hier_ports=None):
        self.lib, self.name, self.title, self.paper = lib, name, title, paper
        self.uuid = new_uuid(f"sheet/{name}")
        self.symbols = []
        self.items = []        # extra s-expr nodes (wires, labels, text...)
        self.hier_ports = hier_ports or {}   # net -> shape
        self.subsheets = []
        self.instance_paths = [("", None)]   # (path, ref_prefix_fn)
        self.deferred = []     # ("power"|"label", net, x, y, ox, oy) emitted at build time
        self.net_wires = {}    # net -> [(a, b)] wires drawn by Layout
        self._ends = Counter()  # wire endpoints, for automatic junctions
        self._junctions = set()

    def find(self, ref):
        return next(s for s in self.symbols if s.ref == ref)

    def wire(self, a, b, net=None):
        if (round(a[0], 3), round(a[1], 3)) != (round(b[0], 3), round(b[1], 3)):
            self.items.append(self._wire(a, b))
            if net:
                self.net_wires.setdefault(net, []).append((a, b))

    def junction(self, x, y):
        self._junctions.add(_key((x, y)))

    def net_end(self, net, x, y, ox, oy):
        """Power symbol or label for `net` at (x, y), facing (ox, oy)."""
        self.deferred.append(("power" if net in POWER_NETS else "label", net, x, y, ox, oy))

    def add(self, lib_id, ref, value=None, at=(0, 0), rot=0, footprint="", props=None, unit=1, dnp=False):
        sym = Placed(self, lib_id, ref, value or lib_id.split(":")[1], (snap(at[0]), snap(at[1])),
                     rot, footprint, props, unit, dnp)
        self.symbols.append(sym)
        return sym

    def text(self, s, at, size=1.27):
        self.items.append(S("text", s, S("exclude_from_sim", Sym("no")), S("at", at[0], at[1], 0),
                            S("effects", S("font", S("size", size, size)), S("justify", Sym("left"))),
                            S("uuid", new_uuid())))

    # -- emission -------------------------------------------------------------

    def _label_node(self, net, x, y, ox, oy):
        angle = {(1, 0): 0, (-1, 0): 180, (0, -1): 90, (0, 1): 270}[(ox, oy)]
        just = "left" if angle in (0, 90) else "right"
        eff = S("effects", S("font", S("size", 1.27, 1.27)), S("justify", Sym(just)))
        if net in self.hier_ports:
            return S("hierarchical_label", net, S("shape", Sym(self.hier_ports[net])),
                     S("at", x, y, angle), eff, S("uuid", new_uuid()))
        return S("label", net, S("at", x, y, angle), eff, S("uuid", new_uuid()))

    def _power_node(self, net, x, y, ox, oy, paths):
        Sheet._pwr_global += len(paths)
        base = Sheet._pwr_global - len(paths)
        lib_id = POWER_SYMBOL[net]
        self.lib.get(lib_id)
        # Point the symbol along its stub: GND hangs, supplies stand, both turn sideways on side stubs.
        if net == "GND":
            rot = {(0, 1): 0, (1, 0): 90, (-1, 0): 270, (0, -1): 180}[(ox, oy)]
        else:
            rot = {(0, -1): 0, (1, 0): 270, (-1, 0): 90, (0, 1): 180}[(ox, oy)]
        uid = new_uuid()
        if oy:
            vx, vy, vj = x, (y + 3.81 * oy) + (1.27 * oy if net == "GND" else 0), None
        else:
            vx, vy, vj = x + ox * 4.45, y, "left" if ox > 0 else "right"
        ref_val_y = vy
        return S("symbol", S("lib_id", lib_id), S("at", x, y, rot), S("unit", 1),
                 S("exclude_from_sim", Sym("no")), S("in_bom", Sym("yes")), S("on_board", Sym("yes")),
                 S("dnp", Sym("no")), S("uuid", uid),
                 S("property", "Reference", f"#PWR{base + 1:04d}", S("at", x, y, 0),
                   S("effects", S("font", S("size", 1.27, 1.27)), S("hide", Sym("yes")))),
                 S("property", "Value", net, S("at", vx, ref_val_y, 0 if rot in (0, 180) else (360 - rot) % 360),
                   S("effects", S("font", S("size", 1.27, 1.27)), *([S("justify", Sym(vj))] if vj else []))),
                 S("property", "Footprint", "", S("at", x, y, 0),
                   S("effects", S("font", S("size", 1.27, 1.27)), S("hide", Sym("yes")))),
                 S("property", "Datasheet", "", S("at", x, y, 0),
                   S("effects", S("font", S("size", 1.27, 1.27)), S("hide", Sym("yes")))),
                 S("pin", "1", S("uuid", new_uuid())),
                 S("instances", S("project", self.project_name,
                                  *[S("path", path, S("reference", f"#PWR{base + i:04d}"), S("unit", 1))
                                    for i, (path, _) in enumerate(paths, 1)])))

    def _name_wired_nets(self):
        """Label nets that are now only wires, so they keep their names."""
        named = {d[1] for d in self.deferred}
        for sym in self.symbols:
            for p in sym.pin_list():
                net = sym.nets.get(p["number"])
                if net and p["number"] not in sym.wired:
                    named.add(net)
        out = []
        for net, segs in sorted(self.net_wires.items()):
            if net in named or net in POWER_NETS:
                continue
            horiz = [s for s in segs if abs(s[0][1] - s[1][1]) < 1e-6
                     and abs(s[0][0] - s[1][0]) >= 1.1 * len(net) + 1.27]
            horiz = horiz or [s for s in segs if abs(s[0][1] - s[1][1]) < 1e-6] or segs
            a, b = horiz[0]
            if abs(a[1] - b[1]) < 1e-6:
                x = snap(min(a[0], b[0]) + 1.27)
                out.append(S("label", net, S("at", x, a[1], 0),
                             S("effects", S("font", S("size", 1.27, 1.27)), S("justify", Sym("left"), Sym("bottom"))),
                             S("uuid", new_uuid())))
            else:
                y = snap(min(a[1], b[1]) + 1.27)
                out.append(S("label", net, S("at", a[0], y, 90),
                             S("effects", S("font", S("size", 1.27, 1.27)), S("justify", Sym("left"), Sym("bottom"))),
                             S("uuid", new_uuid())))
        return out

    def _wire(self, a, b):
        self._ends[_key(a)] += 1
        self._ends[_key(b)] += 1
        return S("wire", S("pts", S("xy", a[0], a[1]), S("xy", b[0], b[1])),
                 S("stroke", S("width", 0), S("type", Sym("default"))), S("uuid", new_uuid()))

    def _symbol_node(self, sym, paths):
        x, y = sym.at
        bb = self.lib.bbox(sym.lib_id, sym.unit)
        top = y - bb[3] - 1.27 if sym.rot in (0, 180) else y - 5.08
        bot = y - bb[1] + 1.27 if sym.rot in (0, 180) else y + 5.08
        eff = lambda hide=False: S("effects", S("font", S("size", 1.27, 1.27)),
                                   *( [S("hide", Sym("yes"))] if hide else []))
        if not sym.footprint:
            fp = [x for x in self.lib.get(sym.lib_id) if isinstance(x, list) and x[0] == "property"
                  and x[1] == "Footprint"]
            sym.footprint = fp[0][2] if fp else ""
        if sym.fields:
            (rx, ry, rj), (vx, vy, vj) = sym.fields
            jeff = lambda j: S("effects", S("font", S("size", 1.27, 1.27)), *([S("justify", Sym(j))] if j else []))
            # KiCad draws fields relative to the symbol: cancel 90/270, and for 180 keep 0 but
            # mirror the justification (the symbol flip mirrors it back).
            ang = 0 if sym.rot in (0, 180) else (360 - sym.rot) % 360
            flip = {"left": "right", "right": "left", None: None}
            if sym.rot == 180:
                rj, vj = flip[rj], flip[vj]
            ref_p = S("property", "Reference", sym.ref, S("at", rx, ry, ang), jeff(rj))
            val_p = S("property", "Value", sym.value, S("at", vx, vy, ang), jeff(vj))
        elif sym.rot == 0 and self.lib.body(sym.lib_id) and len(sym.pin_list()) > 3:
            bx0, by0, bx1, by1 = self.lib.body(sym.lib_id)
            right = S("effects", S("font", S("size", 1.27, 1.27)), S("justify", Sym("right")))
            ref_p = S("property", "Reference", sym.ref, S("at", x + bx1, y - by1 - 1.27, 0), right)
            val_p = S("property", "Value", sym.value, S("at", x + bx1, y - by0 + 1.27, 0), right)
        else:
            ref_p = S("property", "Reference", sym.ref, S("at", x, top, 0), eff())
            val_p = S("property", "Value", sym.value, S("at", x, bot, 0), eff())
        props = [ref_p, val_p,
                 S("property", "Footprint", sym.footprint, S("at", x, y, 0), eff(True)),
                 S("property", "Datasheet", sym.props.pop("Datasheet", ""), S("at", x, y, 0), eff(True))]
        for k, v in sym.props.items():
            props.append(S("property", k, v, S("at", x, y, 0), eff(True)))
        pins = [S("pin", p["number"], S("uuid", new_uuid(f"{sym.uuid}/{p['number']}")))
                for p in sym.pin_list()]
        flag = find(self.lib.get(sym.lib_id), "in_bom")
        in_bom = str(flag[1]) if flag else "yes"
        insts = [S("path", path, S("reference", fn(sym.ref) if fn else sym.ref), S("unit", sym.unit))
                 for path, fn in paths]
        return S("symbol", S("lib_id", sym.lib_id), S("at", x, y, sym.rot), S("unit", sym.unit),
                 S("exclude_from_sim", Sym("no")), S("in_bom", Sym(in_bom)), S("on_board", Sym("yes")),
                 S("dnp", Sym("yes" if sym.dnp else "no")), S("fields_autoplaced", Sym("yes")),
                 S("uuid", sym.uuid), *props, *pins,
                 S("instances", S("project", self.project_name, *insts)))

    def build(self, project_name, paths):
        """paths: list of (instance_path, ref_fn)."""
        self.project_name = project_name
        body = []
        for sym in self.symbols:
            body.append(self._symbol_node(sym, paths))
            seen_tips = {}
            for p in sym.pin_list():
                tip = sym.pin_tip(p)
                key = (round(tip[0], 2), round(tip[1], 2))
                if p["number"] in sym.wired:
                    seen_tips.setdefault(key, sym.nets.get(p["number"]))
                    continue
                net = sym.nets.get(p["number"], "__unset__")
                if net == "__unset__":
                    raise ValueError(f"{self.name}: {sym.ref} pin {p['number']} ({p['name']}) not assigned")
                if key in seen_tips:
                    # Stacked pins (e.g. several GND pins at one spot) share one stub.
                    if seen_tips[key] != net:
                        raise ValueError(f"{sym.ref} pin {p['number']} overlaps pin on net {seen_tips[key]}")
                    continue
                seen_tips[key] = net
                if net is None:
                    body.append(S("no_connect", S("at", tip[0], tip[1]), S("uuid", new_uuid())))
                    continue
                ox, oy = sym.pin_outward(p)
                end = (tip[0] + ox * STUB, tip[1] + oy * STUB)
                body.append(self._wire(tip, end))
                if net in POWER_NETS:
                    body.append(self._power_node(net, end[0], end[1], ox, oy, paths))
                else:
                    body.append(self._label_node(net, end[0], end[1], ox, oy))
        body += self.items
        body += self._name_wired_nets()
        for kind, net, x, y, ox, oy in self.deferred:
            body.append(self._power_node(net, x, y, ox, oy, paths) if kind == "power"
                        else self._label_node(net, x, y, ox, oy))
        for sub in self.subsheets:
            body += sub.nodes(self)
        hits = Counter(self._ends)
        for sym in self.symbols:
            for tip in {_key(sym.pin_tip(p)) for p in sym.pin_list()}:
                hits[tip] += 1
        for kind, net, x, y, ox, oy in self.deferred:
            if kind == "power":
                hits[_key((x, y))] += 1
        for pt in sorted(self._junctions | {k for k, n in hits.items() if n >= 3}):
            body.append(S("junction", S("at", pt[0], pt[1]), S("diameter", 0), S("color", 0, 0, 0, 0),
                          S("uuid", new_uuid())))
        lib_syms = {s.lib_id for s in self.symbols}
        lib_syms |= {POWER_SYMBOL[n] for s in self.symbols for n in s.nets.values() if n in POWER_NETS}
        lib_syms |= {POWER_SYMBOL[d[1]] for d in self.deferred if d[0] == "power"}
        tree = S("kicad_sch", S("version", 20260306), S("generator", "eeschema"),
                 S("generator_version", "10.0"), S("uuid", self.uuid), S("paper", self.paper),
                 S("title_block", S("title", self.title), S("company", "")),
                 S("lib_symbols", *[self.lib.get(l) for l in sorted(lib_syms)]),
                 *body)
        return tree

    def write(self, path, project_name, paths, root=False, pages=None):
        tree = self.build(project_name, paths)
        if root:
            tree.append(S("sheet_instances", S("path", "/", S("page", "1"))))
        tree.append(S("embedded_fonts", Sym("no")))
        with open(path, "w", encoding="utf-8") as f:
            f.write(dumps(tree) + "\n")


class SheetRef:
    """A hierarchical sheet symbol placed on a parent sheet."""

    def __init__(self, name, file, at, size, pins, page, port_nets):
        self.name, self.file, self.at, self.size = name, file, at, size
        self.pins, self.page, self.port_nets = pins, page, port_nets
        self.uuid = new_uuid(f"sheetref/{name}")

    def nodes(self, parent):
        x, y = self.at
        w, h = self.size
        out = []
        pin_nodes = []
        left = [p for p in self.pins if p[2] == "left"]
        right = [p for p in self.pins if p[2] == "right"]
        for side, plist in (("left", left), ("right", right)):
            for i, (pname, shape, _) in enumerate(plist):
                py = y + 2.54 * (i + 1)
                px = x if side == "left" else x + w
                ang = 180 if side == "left" else 0
                pin_nodes.append(S("pin", pname, Sym(shape), S("at", px, py, ang), S("uuid", new_uuid()),
                                   S("effects", S("font", S("size", 1.27, 1.27)),
                                     S("justify", Sym("left" if side == "left" else "right")))))
                net = self.port_nets.get(pname, pname)
                ox = -1 if side == "left" else 1
                end = (px + ox * STUB * 2, py)
                out.append(parent._wire((px, py), end))
                if net in POWER_NETS:
                    out.append(parent._power_node(net, end[0], end[1], ox, 0, [("/" + parent.uuid, None)]))
                else:
                    out.append(parent._label_node(net, end[0], end[1], ox, 0))
        sheet = S("sheet", S("at", x, y), S("size", w, h), S("exclude_from_sim", Sym("no")),
                  S("in_bom", Sym("yes")), S("on_board", Sym("yes")), S("dnp", Sym("no")),
                  S("fields_autoplaced", Sym("yes")),
                  S("stroke", S("width", 0.1524), S("type", Sym("solid"))),
                  S("fill", S("color", 0, 0, 0, 0.0)), S("uuid", self.uuid),
                  S("property", "Sheetname", self.name, S("at", x, y - 0.7116, 0),
                    S("effects", S("font", S("size", 1.27, 1.27)), S("justify", Sym("left"), Sym("bottom")))),
                  S("property", "Sheetfile", self.file, S("at", x, y + h + 0.5846, 0),
                    S("effects", S("font", S("size", 1.27, 1.27)), S("justify", Sym("left"), Sym("top")))),
                  *pin_nodes,
                  S("instances", S("project", parent.project_name,
                                   S("path", "/" + parent.uuid, S("page", str(self.page))))))
        return [sheet] + out
