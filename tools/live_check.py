#!/usr/bin/env python3
"""Check the KiCad API link: run with .venv/bin/python while the board is open in pcbnew.

Needs Preferences > Plugins > Enable KiCad API (kicad_common.json: api.enable_server).
"""
from kipy import KiCad

kicad = KiCad(timeout_ms=15000)  # the first reply can take a few seconds
print("KiCad", kicad.get_version())
board = kicad.get_board()
print("board:", board.name)
areas = [z for z in board.get_zones() if z.is_rule_area()]
print(len(board.get_footprints()), "footprints,", len(areas), "rule areas")
