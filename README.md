# multi-sd-card-reader

8-slot microSD reader on one USB-C (USB 3.0, 5 Gbps) link. KiCad 10.

![board](docs/board-top.png)

## Architecture

```
USB-C ──ESD── HD3SS3220 (CC + SS 2:1 mux) ──┐
                                             TUSB8041 4-port USB3 hub
            ┌───────────┬───────────┬────────┴──┬───────────┐
         Reader 1    Reader 2    Reader 3    Reader 4      (reader.kicad_sch ×4)
       GL3224 +     GL3224 +    GL3224 +    GL3224 +
       2× microSD   2× microSD  2× microSD  2× microSD
```

Each GL3224 exposes two LUNs (its SD1 and SD2 interfaces), so one reader sheet
gives two slots and the 4-port hub covers 8 slots with no cascading.

| Sheet | Contents |
|---|---|
| `multi-sd-card-reader.kicad_sch` | USB-C, HD3SS3220, ESD, power path, regulators, sheet symbols |
| `hub.kicad_sch` | TUSB8041, 24 MHz crystal, straps, decoupling |
| `reader.kicad_sch` | GL3224, 25 MHz crystal, 2× Hirose DM3AT microSD, SS AC caps, optional SPI flash (DNP) |

Power: 5 V aux (barrel jack, priority) or USB-C VBUS → TPS2121 → `+5V`.
GL3224s run straight from `+5V` (internal 3.3/1.2 V regulators). `+1V1`
(TLV62569 buck, hub core ≈0.8 A) starts first; the `+3V3` LDO (AP2112K) is
RC-delayed so VDD5/VDD come up before VCC33, which the HD3SS3220 and
TUSB8041 reset require. Expect ~1.2–1.6 A at 5 V with all cards busy: more
than a USB3 port's default 900 mA, so use aux power unless the host
advertises 3 A (`HOST_CUR_OUT2` low).

## Adding slots

The layout is built for repetition:

- Every reader is one instance of `reader.kicad_sch`. Its references are numbered by
  block (U101…, U201…), and each instance has a PCB **placement rule area**
  ("Reader N") sourced from its sheet.
- Each reader is a 37 mm block with its two sockets on the front edge, 4.3 mm apart, with its activity LED between them. The 163 × 83.6 mm
  board puts all eight slots in one row, with the hub centred behind the readers and
  turned 45° so its port sides face the left and right pairs. USB-C is on the back
  edge, behind the hub. `tools/floorplan.py` holds the placement rules.

To add a reader:

1. **Schematic:** copy a Reader sheet symbol on the root sheet and paste it. Wire its
   six pins to a free hub port. A 4-port hub is full at 8 slots, so beyond 8 add a
   second `hub.kicad_sch` instance on one downstream port: 3 + 4 readers = 14 slots.
   Annotate.
2. **PCB:** *Update PCB from Schematic*, then widen the Edge.Cuts outline by 34 mm.
3. **Repeat the layout:**
   - *Tools → Multi-Channel → Generate Rule Areas* creates the new area.
   - *Repeat Layout* (source: Reader 1) copies Reader 1's placement and routing into it.

Lay out and route **Reader 1** carefully, then repeat it to the other blocks.

## Routing rules (JLCPCB JLC04161H-7628, 4-layer 1.6 mm)

Stackup: F.Cu signal · In1.Cu GND plane · In2.Cu +5V plane · B.Cu signal + GND pour.

| Net class | Nets | Track | Clearance | Diff pair |
|---|---|---|---|---|
| `USB_SS` | `*SSTX_*`, `*SSRX_*`, `C_/M_TX*`, `C_RX*`, `*/TXAC_*`, `*/RXAC_*` | 0.27 mm | 0.20 mm | 0.27 / 0.18 mm |
| `USB2` | `USB_DP/DN`, `*_D_P/N` | 0.27 mm | 0.20 mm | 0.27 / 0.18 mm |
| `Power_HC` | `VBUS`, `+5VA` | 0.40 mm | 0.15 mm | — |
| `Power` | `+5V`, `+3V3`, `+1V1`, `GND`, `SW_1V1` | 0.30 mm | 0.15 mm | — |
| `Default` | everything else | 0.15 mm | 0.15 mm | — |

The 0.27/0.18 mm pair is an IPC-2141 estimate of 90 Ω on L1 over In1 (7628
prepreg, 0.2104 mm, εr 4.4): about 92 Ω bare, about 90 Ω under solder mask. The same
formula gives JLC's 50 Ω single-ended width (0.35 mm). Confirm it in JLC's
impedance calculator and order with impedance control. Route the pairs on F.Cu
with *Route → Differential Pair* (6).

## Schematic layout

Each passive is drawn beside the IC pin it serves and wired to it:

- AC-coupling caps and series parts sit inline on the pin's wire.
- Decoupling hangs from a rail off the power pins.
- Crystals and dividers bridge their two pins.

The USB-C front end on the root sheet is wired end to end: J1 → TPD4E05U06 ESD arrays
(their NC pins tied to the line, as the flow-through layout runs the trace across them) →
AC caps → HD3SS3220 → hub sheet. Each of those wires carries one label that names its net,
which the net classes match on. Other nets that cross between sheets or ICs, such as the
hub ports and the SD bus to the sockets, use labels.

## Regenerating

`tools/` contains the generators that bootstrapped the design:

- `build_schematic.py` writes the schematic. Its layout engine is `kigen/layout.py`.
- `build_pcb.py` builds the initial PCB placement (run it with KiCad's bundled Python).
- `autoroute.py export` / `import` runs the Freerouting round trip.

These scripts overwrite the KiCad files, so don't rerun them once you've edited in KiCad.

## Status and things to verify before ordering

- [ ] **Unrouted.** The board was re-floorplanned (front-row slots, central hub), so all
      tracks and vias are gone. Placement is rough inside each block and needs a pass
      before routing:
      - Tuck each reader's crystal and caps clear of its USB pins.
      - Tidy the hub's support parts.

      Then route the `USB_SS`/`USB2` classes by hand with the diff-pair router, and
      route the rest. The board from before the floorplan change is in `backups/`.
- [ ] **Net classes live in `.kicad_pro`.** A KiCad window that had the project open
      before they were added rewrites them away. After quitting KiCad, run
      `python3 tools/apply_rules.py` once before reopening.
- [ ] **HD3SS3220 is "not recommended for new designs"** with low LCSC stock — check
      availability or plan an alternate (HD3SS3212 + separate CC logic).
- [ ] **GL3224 dual-LUN default** in mask-ROM firmware isn't stated in the datasheet.
      Bring up one reader first; the SPI flash footprint (U102 etc., DNP) is there in
      case firmware must be loaded.
- [ ] **DM3AT card-detect polarity:** GL3224 CDZ must read low with a card inserted.
- [ ] Socket card-entry position vs. board edge and USB-C/barrel jack overhang:
      check against the Hirose/Amphenol/CUI drawings.
- [ ] GL3224 RTERM is 680 Ω per datasheet (an open reference design uses 1 kΩ).
- [ ] TUSB8041 ports report as removable (OTP default); a 24C02 EEPROM on
      SDA/SCL would change that.
- [ ] TPS2121 ILIM (44.2 kΩ ≈ 2.5 A) and OV (≈6.1 V) thresholds.
- [ ] Custom symbols (`multi-sd-card-reader.kicad_sym`: HD3SS3220RNHR,
      TPS2121RUX) were drawn from the TI datasheet pin tables — double-check.
- Remaining DRC items are silkscreen overlaps (cosmetic), +5V plane islands, and an
  NPTH-to-pad clearance inside the stock Amphenol USB-C footprint.
