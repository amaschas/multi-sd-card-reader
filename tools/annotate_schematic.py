#!/usr/bin/env python3
"""Draw section boxes, titles and notes on the schematic sheets, and fill in the title blocks.

Graphics only: no symbol, wire or label is touched, so the netlist is unchanged.
Each box is fitted around whatever lies inside its rough "seed" area, so it follows
small edits. Safe to re-run: items it drew earlier (recognised by their uuid) are replaced.

    python3 tools/annotate_schematic.py            # edit the sheets in place
    python3 tools/annotate_schematic.py OUT_DIR    # write annotated copies to OUT_DIR
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from kigen import customsyms  # noqa: E402
from kigen.sch import SymbolLibrary, _rot, new_uuid  # noqa: E402
from kigen.sexpr import S, Sym, dumps, find, find_all, parse  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = "multi-sd-card-reader"
REV, DATE = "A", "2026-11-19"
PAD, TITLE_H, NOTE_H = 3.0, 6.0, 2.3

# sheet file -> (general notes, [(key, title, seed (x0, y0, x1, y1), [note lines], options)], [(caption, x, y, big)])
# options: notes="top" puts the notes under the title; title="bottom" puts the title in the bottom-left
# corner (for boxes with no room above); pad_top / pad_bottom override the padding on that edge.
SHEETS = {
    f"{PROJECT}.kicad_sch": (
        "NOTES\n"
        "1. Power: USB-C VBUS or 5 V aux (aux wins) -> TPS2121 -> +5V. The GL3224 readers run straight from +5V.\n"
        "2. Sequencing: +1V1 (hub core, ~0.8 A) comes up first; the +3V3 LDO enable is RC-delayed so VDD5/VDD rise before VCC33.\n"
        "3. To add slots: add a Reader sheet per free hub port, or a second hub sheet on a downstream port.",
        [
            ("aux", "AUX 5 V INPUT", (15, 95, 66, 130), [], {}),
            ("mux", "POWER SOURCE SELECT - TPS2121", (68, 64, 216, 172),
             ["Aux 5 V has priority over USB VBUS.", "Current limit: R11 (44.2k) = approx. 2.5 A."], {"notes": "top"}),
            ("buck", "+1V1 BUCK - TLV62569", (236, 85, 350, 142),
             ["Vout = 0.6 V x (1 + R13/R14) = 1.10 V. Hub core supply."], {}),
            ("ldo", "+3V3 LDO - AP2112K-3.3", (366, 92, 447, 140),
             ["EN delayed by R15/C16 (about 100 ms)."], {}),
            ("usbc", "USB-C RECEPTACLE AND ESD", (46, 180, 159, 330),
             ["U4: ESD on D+/D-. U2, U3: ESD on the SuperSpeed pairs.", "D1: VBUS TVS."], {}),
            ("tcpc", "TYPE-C PORT CONTROLLER AND SS MUX - HD3SS3220", (160, 232, 353.5, 330),
             ["C1-C4: TX AC coupling.",
              "HOST_CUR_OUT1/OUT2: host Type-C current advert (OUT2 low = 3 A)."], {}),
            ("misc", "POWER FLAGS AND MOUNTING HOLES", (18, 356, 102, 390), [], {}),
        ],
        [("USB HUB (sheet 2) AND READERS 1-4 (sheets 3-6)", 370.84, 226.0, True)],
    ),
    "hub.kicad_sch": (
        "NOTES\n"
        "1. Downstream SuperSpeed AC-coupling capacitors are on each reader sheet.\n"
        "2. GRSTz: 1 uF with the internal pull-up is valid because +1V1 is up before +3V3 (see sheet 1).\n"
        "3. Ports report as removable (OTP default); add a 24C02 EEPROM on SDA/SCL to change that.",
        [("hub", "4-PORT USB 3 HUB - TUSB8041", (30, 72, 310, 245), [], {})],
        [("+3V3 decoupling", 84.0, 77.5, False), ("+1V1 core decoupling", 201.0, 92.5, False),
         ("VBUS detect divider", 60.0, 106.0, False), ("24 MHz crystal", 36.5, 163.5, False)],
    ),
    "reader.kicad_sch": (
        "NOTES\n"
        "1. One GL3224 serves two microSD slots (two LUNs). This sheet is used once per hub port.\n"
        "2. V33 / V12 / VUHS are the GL3224's internal regulator outputs: do not tie them to board rails.\n"
        "3. The SPI flash is optional (not fitted): fit it only if the mask-ROM firmware needs replacing.\n"
        "4. Check the DM3AT detect-switch polarity: the CD pins must read 0 with a card inserted.",
        [
            ("ctrl", "CARD READER CONTROLLER - GL3224", (84, 64, 264, 220), [], {"pad_bottom": 1.5}),
            ("slota", "microSD SLOT A", (288, 104, 376, 160), [], {}),
            ("slotb", "microSD SLOT B", (288, 170, 376, 226), [], {}),
            ("flash", "OPTIONAL FIRMWARE FLASH (NOT FITTED)", (8, 219, 104, 284), [], {"title": "bottom", "pad_top": 1.0}),
            ("flags", "POWER FLAGS", (18, 42, 62, 58), [], {}),
        ],
        [],
    ),
}


def extents(tree, lib):
    """[(points)] for every symbol, wire, label, junction and no-connect on a sheet."""
    out = []
    for n in tree[1:]:
        if not isinstance(n, list):
            continue
        k = str(n[0])
        if k == "symbol":
            at = find(n, "at")
            x, y, r = float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 else 0
            try:
                x0, y0, x1, y1 = lib.bbox(str(find(n, "lib_id")[1]), 1)
            except Exception:
                x0, y0, x1, y1 = -3, -3, 3, 3
            cs = [_rot(a, -b, r) for a in (x0, x1) for b in (y0, y1)]
            pts = [(x + c[0], y + c[1]) for c in cs]
            for p in find_all(n, "property"):
                eff = find(p, "effects") or []
                hidden = find(p, "hide") or any(isinstance(e, list) and str(e[0]) == "hide" for e in eff)
                if not hidden and p[2]:
                    a, half = find(p, "at"), len(str(p[2])) * 1.0
                    pts += [(float(a[1]) - half, float(a[2]) - 1.5), (float(a[1]) + half, float(a[2]) + 1.5)]
            out.append(pts)
        elif k == "wire":
            out.append([(float(p[1]), float(p[2])) for p in find(n, "pts")[1:]])
        elif k in ("label", "global_label", "hierarchical_label"):
            a = find(n, "at")
            x, y, length = float(a[1]), float(a[2]), len(str(n[1])) * 1.05 + 2
            dx, dy = {0: (1, 0), 90: (0, -1), 180: (-1, 0), 270: (0, 1)}[int(float(a[3])) % 360]
            out.append([(x, y - 1.5), (x + dx * length, y + dy * length + 1.5)])
        elif k in ("junction", "no_connect"):
            a = find(n, "at")
            out.append([(float(a[1]), float(a[2]))])
    return out


def fit(seed, items):
    """Tight box around the items that lie wholly inside the seed area."""
    x0, y0, x1, y1 = seed
    inside = [p for pts in items if all(x0 <= px <= x1 and y0 <= py <= y1 for px, py in pts) for p in pts]
    if not inside:
        return seed
    return (min(p[0] for p in inside), min(p[1] for p in inside),
            max(p[0] for p in inside), max(p[1] for p in inside))


def text(sheet, key, s, x, y, size, bold=False, italic=False, just=("left", "bottom")):
    font = [S("size", size, size)] + ([S("bold", Sym("yes"))] if bold else []) + ([S("italic", Sym("yes"))] if italic else [])
    return S("text", s, S("exclude_from_sim", Sym("no")), S("at", round(x, 2), round(y, 2), 0),
             S("effects", S("font", *font), S("justify", *[Sym(j) for j in just])),
             S("uuid", new_uuid(f"annot/{sheet}/{key}")))


def annotate(name, out_dir):
    path = os.path.join(ROOT, name)
    src = open(path, encoding="utf-8").read()
    tree = parse(src)
    lib = SymbolLibrary({customsyms.LIB_NAME: os.path.join(ROOT, f"{PROJECT}.kicad_sym")})
    items = extents(tree, lib)
    notes, sections, captions = SHEETS[name]
    nodes = [text(name, "notes", notes, 25.4, 15.0, 1.5, just=("left", "top"))]
    for key, title, seed, lines, opt in sections:
        x0, y0, x1, y1 = fit(seed, items)
        note_h = NOTE_H * len(lines) + (1.0 if lines else 0)
        top_title, top_notes = opt.get("title") != "bottom", opt.get("notes") == "top"
        x0, x1 = max(x0 - PAD, 13.97), x1 + PAD        # stay clear of the sheet frame
        y0 -= opt.get("pad_top", PAD) + (TITLE_H if top_title else 0) + (note_h if top_notes else 0)
        y1 += opt.get("pad_bottom", PAD) + (0 if top_notes else note_h)
        x1 = max(x1, x0 + len(title) * 1.75 + 4)          # room for the title
        x0, y0, x1, y1 = [round(v / 1.27) * 1.27 for v in (x0, y0, x1, y1)]
        nodes.append(S("rectangle", S("start", x0, y0), S("end", x1, y1),
                       S("stroke", S("width", 0.25), S("type", Sym("dash"))), S("fill", S("type", Sym("none"))),
                       S("uuid", new_uuid(f"annot/{name}/{key}/box"))))
        nodes.append(text(name, f"{key}/title", title, x0 + 1.5, y0 + 4.2 if top_title else y1 - 1.5, 2.0, bold=True))
        if lines and top_notes:
            nodes.append(text(name, f"{key}/notes", "\n".join(lines), x0 + 1.5, y0 + 5.5, 1.27, italic=True,
                              just=("left", "top")))
        elif lines:
            nodes.append(text(name, f"{key}/notes", "\n".join(lines), x0 + 1.5, y1 - 1.3, 1.27, italic=True))
    for i, (cap, x, y, big) in enumerate(captions):
        nodes.append(text(name, f"caption{i}", cap, x, y, 2.0 if big else 1.27, bold=big, italic=not big))

    # drop what an earlier run drew, and the old free-text notes this replaces
    mine = {str(find(n, "uuid")[1]) for n in nodes}
    out = src
    for kind in ("rectangle", "text"):
        for m in list(re.finditer(rf"\n\t\({kind}\b", out))[::-1]:
            end = _close(out, m.start() + 2)
            block = out[m.start():end]
            uid = re.search(r'\(uuid "([^"]+)"\)', block)
            old_note = kind == "text" and re.search(r"\(at 25\.4 20\.32 0\)", block)
            if (uid and uid.group(1) in mine) or old_note:
                out = out[:m.start()] + out[end:]
    # title block: revision and date
    tb = re.search(r"\t\(title_block\n(.*?)\n\t\)\n", out, re.S)
    body = re.sub(r'\n\t\t\((date|rev) "[^"]*"\)', "", "\n" + tb.group(1))[1:]
    out = out[:tb.start()] + f'\t(title_block\n{body}\n\t\t(date "{DATE}")\n\t\t(rev "{REV}")\n\t)\n' + out[tb.end():]
    # graphics go just before the first symbol instance
    i = out.index("\n\t(symbol\n\t\t(lib_id") if "\n\t(symbol\n\t\t(lib_id" in out else out.rindex("\n)")
    out = out[:i] + "".join("\n" + "\n".join("\t" + ln for ln in dumps(n).splitlines()) for n in nodes) + out[i:]
    dst = os.path.join(out_dir, name)
    open(dst, "w", encoding="utf-8").write(out)
    print(f"{name}: {len(sections)} sections, {len(captions)} captions")


def _close(s, i):
    """Index just past the parenthesis that closes the one opening at s[i]."""
    depth, j, n = 0, i, len(s)
    while j < n:
        c = s[j]
        if c == '"':
            j += 1
            while s[j] != '"':
                j += 2 if s[j] == "\\" else 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    raise ValueError("unbalanced")


if __name__ == "__main__":
    out_dir = sys.argv[1] if len(sys.argv) > 1 else ROOT
    for sheet in SHEETS:
        annotate(sheet, out_dir)
