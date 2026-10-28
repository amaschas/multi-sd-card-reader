"""Project symbol library for parts missing from KiCad's stock libraries."""
from .sexpr import S, Sym, dumps

LIB_NAME = "multi-sd-card-reader"


def _eff(hide=False, justify=None):
    e = [S("font", S("size", 1.27, 1.27))]
    if justify:
        e.append(S("justify", Sym(justify)))
    if hide:
        e.append(S("hide", Sym("yes")))
    return S("effects", *e)


def make_symbol(name, ref, footprint, datasheet, description, left, right, top=(), bottom=(), width=20.32):
    """left/right/top/bottom: lists of (number, name, type) or None for a gap."""
    rows = max(len(left), len(right))
    h = 2.54 * (rows + 1)
    y0 = h / 2
    w = width
    pins = []

    def add(side, items):
        for i, it in enumerate(items):
            if it is None:
                continue
            num, pname, ptype = it
            if side in ("L", "R"):
                y = y0 - 2.54 * (i + 1)
                x = -w / 2 - 5.08 if side == "L" else w / 2 + 5.08
                ang = 0 if side == "L" else 180
            else:
                x = -2.54 * (len(items) - 1) / 2 + 2.54 * i
                y = y0 + 5.08 if side == "T" else -y0 - 5.08
                ang = 270 if side == "T" else 90
            hidden = ptype == "passive_hidden"
            pins.append(S("pin", Sym("passive" if hidden else ptype), Sym("line"),
                          S("at", round(x, 3), round(y, 3), ang), S("length", 5.08),
                          *([S("hide", Sym("yes"))] if hidden else []),
                          S("name", pname, _eff()), S("number", num, _eff())))

    add("L", left); add("R", right); add("T", top); add("B", bottom)
    return S("symbol", name,
             S("exclude_from_sim", Sym("no")), S("in_bom", Sym("yes")), S("on_board", Sym("yes")),
             S("property", "Reference", ref, S("at", -w / 2, y0 + 1.27, 0), _eff(justify="left")),
             S("property", "Value", name, S("at", w / 2, y0 + 1.27, 0), _eff(justify="right")),
             S("property", "Footprint", footprint, S("at", 0, 0, 0), _eff(True)),
             S("property", "Datasheet", datasheet, S("at", 0, 0, 0), _eff(True)),
             S("property", "Description", description, S("at", 0, 0, 0), _eff(True)),
             S("symbol", f"{name}_0_1",
               S("rectangle", S("start", -w / 2, y0), S("end", w / 2, -y0),
                 S("stroke", S("width", 0.254), S("type", Sym("default"))),
                 S("fill", S("type", Sym("background"))))),
             S("symbol", f"{name}_1_1", *pins),
             S("embedded_fonts", Sym("no")))


def symbols():
    hd = make_symbol(
        "HD3SS3220RNHR", "U",
        "Package_DFN_QFN:Texas_RNH0030A_WQFN-30-1EP_2.5x4.5mm_P0.4mm_EP1.2x3.2mm_ThermalVias",
        "https://www.ti.com/lit/ds/symlink/hd3ss3220.pdf",
        "USB Type-C DRP port controller with integrated 10 Gbps SuperSpeed 2:1 mux, WQFN-30",
        left=[("30", "VDD5", "power_in"), ("8", "VCC33", "power_in"), None,
              ("6", "TXp", "bidirectional"), ("7", "TXn", "bidirectional"),
              ("9", "RXp", "bidirectional"), ("10", "RXn", "bidirectional"), None,
              ("5", "VBUS_DET", "input"), ("4", "PORT", "input"), ("3", "CURRENT_MODE", "input"),
              ("22", "ADDR", "input"), ("29", "ENn_CC", "input"), ("12", "ENn_MUX", "input")],
        right=[("2", "CC1", "bidirectional"), ("1", "CC2", "bidirectional"), None,
               ("17", "TX1p", "bidirectional"), ("16", "TX1n", "bidirectional"),
               ("15", "RX1p", "bidirectional"), ("14", "RX1n", "bidirectional"),
               ("21", "TX2p", "bidirectional"), ("20", "TX2n", "bidirectional"),
               ("19", "RX2p", "bidirectional"), ("18", "RX2n", "bidirectional"), None,
               ("11", "DIR", "open_collector"), ("25", "SDA/OUT1", "bidirectional"),
               ("26", "SCL/OUT2", "bidirectional"), ("23", "INT_N/OUT3", "open_collector"),
               ("24", "VCONN_FAULT_N", "open_collector"), ("27", "ID", "open_collector")],
        bottom=[("13", "GND", "power_in"), ("28", "GND", "power_in"), ("31", "EP", "power_in")],
        width=25.4)
    tps = make_symbol(
        "TPS2121RUX", "U", "Package_DFN_QFN:Texas_VQFN-HR-12_2x2.5mm_P0.5mm",
        "https://www.ti.com/lit/ds/symlink/tps2121.pdf",
        "2.8-22 V, 4.5 A, 56 mOhm dual-input power multiplexer with priority, VQFN-HR-12",
        left=[("7", "IN1", "power_in"), ("2", "IN2", "power_in"), None,
              ("6", "PR1", "input"), ("3", "CP2", "input"), ("5", "OV1", "input"), ("4", "OV2", "input")],
        right=[("1", "OUT", "power_out"), ("8", "OUT", "passive"), None,
               ("9", "ST", "open_collector"), ("10", "ILIM", "passive"), ("11", "SS", "passive")],
        bottom=[("12", "GND", "power_in")],
        width=15.24)
    return [hd, tps]


def write(path):
    tree = S("kicad_symbol_lib", S("version", 20251024), S("generator", "kigen"),
             S("generator_version", "10.0"), *symbols())
    with open(path, "w", encoding="utf-8") as f:
        f.write(dumps(tree) + "\n")
