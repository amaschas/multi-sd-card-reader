#!/usr/bin/env python3
"""Add an "LCSC" part-number field to every fitted part, keyed by value and footprint.

Parts marked DNP are skipped (e.g. J2, the aux barrel jack, which is fitted by hand).

Edits the schematic sheets in place (run with the schematic closed, or File > Revert after).
Parts already carrying an LCSC field are updated. Run again after changing a value.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHEETS = ["multi-sd-card-reader.kicad_sch", "hub.kicad_sch", "reader.kicad_sch"]
C0402, C0805, R0402 = "C_0402_1005Metric", "C_0805_2012Metric", "R_0402_1005Metric"

# (value, footprint suffix) -> LCSC part number. Checked on lcsc.com 2026-11-18.
PARTS = {
    ("100nF", C0402): "C1525",        # Samsung CL05B104KO5NNNC 16V X7R (Basic)
    ("4.7uF", C0805): "C1779",        # Samsung CL21A475KAQNNNE 25V X5R (Basic)
    ("1uF", C0402): "C52923",         # Samsung CL05A105KA5NQNC 25V X5R (Basic)
    ("22uF", C0805): "C602037",       # Samsung CL21A226MAYNNNE 25V X5R
    ("10uF", C0805): "C15850",        # Samsung CL21A106KAYNNNE 25V X5R (Basic)
    ("12pF", C0402): "C1547",         # FH 0402CG120J500NT 50V C0G (Basic)
    ("18pF", C0402): "C1549",         # FH 0402CG180J500NT 50V C0G (Basic)
    ("SMAJ6.0A", "D_SMA"): "C223993",  # Littelfuse SMAJ6.0A
    ("PWR", "LED_0603_1608Metric"): "C2286",   # KENTO KT-0603R red (Basic)
    ("ACT", "LED_0603_1608Metric"): "C2286",
    ("USB-C 3.x", "USB_C_Receptacle_Amphenol_12401610E4-2A"): "C3197666",  # 12401598E4#2A: same land pattern as 12401610E4#2A
    ("microSD A", "microSD_HC_Hirose_DM3AT-SF-PEJM5"): "C114218",
    ("microSD B", "microSD_HC_Hirose_DM3AT-SF-PEJM5"): "C114218",
    ("2.2uH", "L_Cenker_CKCS4020"): "C5291811",  # Cenker CKCS4020-2.2uH/N, Isat 3.4A
    ("909k", R0402): "C25799",
    ("200k", R0402): "C25764",
    ("100k", R0402): "C25741",
    ("100k 1%", R0402): "C25741",
    ("32.4k", R0402): "C26974",
    ("10k", R0402): "C25744",
    ("10k 1%", R0402): "C25744",
    ("47.5k", R0402): "C25896",
    ("44.2k", R0402): "C25895",
    ("120k 1%", R0402): "C25750",
    ("1k", R0402): "C11702",
    ("680 1%", R0402): "C137948",     # Yageo RC0402FR-07680RL
    ("1M", R0402): "C26083",
    ("9.53k 1%", R0402): "C96273",
    ("90.9k 1%", R0402): "C26989",
    ("HD3SS3220", "Texas_RNH0030A_WQFN-30-1EP_2.5x4.5mm_P0.4mm_EP1.2x3.2mm_ThermalVias"): "C165155",
    ("ESD7104MUTAG", "USON-10_2.5x1.0mm_P0.5mm"): "C328026",  # onsemi; same pinout as TI TPD4E05U06 (C138714)
    ("TPS2121", "Texas_VQFN-HR-12_2x2.5mm_P0.5mm"): "C485916",
    ("TLV62569", "SOT-23-5"): "C141836",
    ("AP2112K-3.3", "SOT-23-5"): "C51118",
    ("GL3224", "QFN-48-1EP_7x7mm_P0.5mm_EP5.15x5.15mm"): "C157358",
    ("TUSB8041", "QFN-64-1EP_9x9mm_P0.5mm_EP6x6mm_ThermalVias"): "C486066",
    ("25MHz", "Crystal_SMD_3225-4Pin_3.2x2.5mm"): "C479202",  # JGHC S3225000081040, 8pF
    ("24MHz", "Crystal_SMD_3225-4Pin_3.2x2.5mm"): "C70590",   # YXC X322524MOB4SI, 12pF
}
RENAME = {("900k", R0402): "909k"}    # 900k is not an E96 value; 909k is within 1%


def close(s, i):
    depth = 0
    j = i
    while True:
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


def prop(block, name):
    m = re.search(r'\(property "%s" "((?:[^"\\]|\\.)*)"' % re.escape(name), block)
    return m.group(1) if m else None


def process(text):
    out, pos, missing, n = [], 0, set(), 0
    for m in re.finditer(r"\n\t\(symbol\n\t\t\(lib_id \"([^\"]+)\"\)", text):
        if m.start() < pos:
            continue
        start = m.start() + 1
        end = close(text, start)
        block = text[start:end]
        ref, val, fp = prop(block, "Reference"), prop(block, "Value"), prop(block, "Footprint") or ""
        if ref.startswith("#") or not fp or re.search(r"\(dnp yes\)", block):
            continue           # power symbols, holes and parts not fitted by the assembler
        fpn = fp.split(":")[-1]
        if (val, fpn) in RENAME:
            new = RENAME[(val, fpn)]
            block = block.replace(f'(property "Value" "{val}"', f'(property "Value" "{new}"', 1)
            val = new
        lcsc = PARTS.get((val, fpn))
        if not lcsc:
            missing.add((ref, val, fpn))
        else:
            if prop(block, "LCSC") is not None:
                block = re.sub(r'\(property "LCSC" "[^"]*"', f'(property "LCSC" "{lcsc}"', block, count=1)
            else:
                fm = re.search(r'\n(\t\t)\(property "Footprint" ', block)
                fe = close(block, fm.start() + 1 + len(fm.group(1)))
                at = re.search(r'\(at ([-0-9.]+) ([-0-9.]+)', block[fm.start():]).groups()
                field = (f'\n\t\t(property "LCSC" "{lcsc}"\n\t\t\t(at {at[0]} {at[1]} 0)\n'
                         f'\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1.27 1.27)\n\t\t\t\t)\n'
                         f'\t\t\t\t(hide yes)\n\t\t\t)\n\t\t)')
                block = block[:fe] + field + block[fe:]
            n += 1
        out.append(text[pos:start])
        out.append(block)
        pos = end
    out.append(text[pos:])
    return "".join(out), n, missing


if __name__ == "__main__":
    for name in SHEETS:
        path = os.path.join(ROOT, name)
        text, n, missing = process(open(path, encoding="utf-8").read())
        open(path, "w", encoding="utf-8").write(text)
        print(f"{name}: {n} parts tagged; no LCSC for: {sorted(missing)}")
