#!/usr/bin/env python3
"""Write the net classes and design rules into multi-sd-card-reader.kicad_pro.

Run this with KiCad closed: an open KiCad project rewrites the .kicad_pro from
memory and would put the old rules back.

Stackup JLC04161H-7628: the 0.27/0.18 mm USB pairs are an IPC-2141 estimate of
90 ohm differential on L1 over In1 (0.2104 mm 7628 prepreg, er 4.4).
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRO = os.path.join(ROOT, "multi-sd-card-reader.kicad_pro")

CLASSES = [
    # name,      track, clearance, diff width, diff gap, priority
    ("USB_SS",   0.27, 0.20, 0.27, 0.18, 0),
    ("USB2",     0.27, 0.20, 0.27, 0.18, 1),
    ("Power_HC", 0.40, 0.15, None, None, 2),
    ("Power",    0.30, 0.15, None, None, 3),
]
PATTERNS = {
    "USB_SS": ["*SSTX_*", "*SSRX_*", "/C_TX?_*", "/C_RX?_*", "/M_TX?_*", "*/TXAC_*", "*/RXAC_*"],
    "USB2": ["/USB_D?", "*_D_P", "*_D_N"],
    "Power_HC": ["VBUS", "+5VA"],
    "Power": ["+5V", "+3V3", "+1V1", "GND", "/SW_1V1",
              # GL3224 regulator outputs and card supplies, one set per reader sheet
              "*/V33", "*/V12", "*/CARD?_VDD", "*/VUHS?"],
}


def main():
    with open(PRO, encoding="utf-8") as f:
        d = json.load(f)
    ns = d["net_settings"]
    default = next(c for c in ns["classes"] if c["name"] == "Default")
    default.update(track_width=0.15, clearance=0.15, diff_pair_width=0.27, diff_pair_gap=0.18)
    classes = [default]
    for name, track, clearance, dw, dg, prio in CLASSES:
        c = dict(default)
        c.update(name=name, track_width=track, clearance=clearance, priority=prio)
        if dw:
            c.update(diff_pair_width=dw, diff_pair_gap=dg)
        classes.append(c)
    ns["classes"] = classes
    ns["netclass_patterns"] = [{"netclass": c, "pattern": p} for c, ps in PATTERNS.items() for p in ps]
    rules = d["board"]["design_settings"]["rules"]
    rules.update(min_track_width=0.15, min_clearance=0.15, min_through_hole_diameter=0.2)
    with open(PRO, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    print(f"wrote {len(classes)} net classes, {len(ns['netclass_patterns'])} patterns to {os.path.basename(PRO)}")


if __name__ == "__main__":
    main()
