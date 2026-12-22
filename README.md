# multi-sd-card-reader

8-slot microSD reader on one USB-C (USB 3.0, 5 Gbps) link. KiCad 10.

**Rev A** was ordered from JLCPCB on 2026-11-19 (the date on the silkscreen). The
assembled boards were tested on 2026-12-22: see [Rev A test results](#rev-a-test-results).
Rev B is planned on the `v2` branch, in `docs/v2-plan.md`.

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
TUSB8041 reset require.

Power budget at 5 V (estimated, not yet measured):

- **All 8 cards busy:** about 1.2–1.6 A (6–8 W). That's more than a USB 3 port's
  default 900 mA, so use aux power unless the host advertises 3 A (`HOST_CUR_OUT2` low).
- **Worst case by spec:** about 3 A (15 W): hub about 0.3 A, 4 × GL3224 about 0.6–1.0 A,
  8 cards at the SD default 0.72 W limit about 1.75 A. All but the 1.1 V hub core are
  powered through linear regulators, so 5 V current ≈ load current.
- **Hard limit:** the TPS2121's current limit (44.2 kΩ ILM, about 2.5 A) caps the board
  below that worst case.

## Board layout

172 × 83.6 mm, 4-layer, with an M3 mounting hole in each corner.

- **Bottom edge:** all eight sockets in one row. Each reader's two sockets sit side by side,
  with its activity LED between them. From left to right the sockets are J102, J101, J202,
  J201, J302, J301, J402, J401.
- **Middle row:** the four GL3224 readers on a 40 mm pitch, each above its socket pair.
- **Centre:** the TUSB8041 hub, turned 45° so its port sides face the left and right
  pairs of readers. Its ports leave in reader order, so no pairs cross.
- **Top edge:** USB-C (J1) above the hub, the 5 V barrel jack (J2) beside it, and the power
  section (TPS2121, TLV62569 buck, AP2112K LDO) to the right of the hub.

`tools/floorplan.py` holds the placement rules.

## Adding slots

The layout is built for repetition. Every reader is one instance of `reader.kicad_sch`.
Its references are numbered by block (U101…, U201…), and each instance has a PCB
**placement rule area** ("Reader N") sourced from its sheet.

To add a reader:

1. **Schematic:** copy a Reader sheet symbol on the root sheet and paste it. Wire its
   six pins to a free hub port. A 4-port hub is full at 8 slots, so beyond 8 add a
   second `hub.kicad_sch` instance on one downstream port: 3 + 4 readers = 14 slots.
   Annotate.
2. **PCB:** *Update PCB from Schematic*, then widen the Edge.Cuts outline by 40 mm.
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
formula gives JLC's 50 Ω single-ended width (0.35 mm). Rev A was ordered with
impedance control. The pairs are routed on F.Cu with *Route → Differential Pair* (6).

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

## Rev A test results

Tested on 2026-12-22 on a Mac, with four cards on three readers.

**Bring-up:**

- The TUSB8041 (0451:8140) and all four GL3224 readers (05e3:0749) enumerate at 5 Gb/s.
- Each GL3224 shows both slots, so the mask-ROM firmware defaults to dual-LUN.
  The SPI flash footprints can stay unfitted.
- Card detect works in every slot that has had a card.
- The readers run UHS-I SDR104: a 64 GB card reads at 91 MB/s on two different readers.

**Read speed** (128 MiB file, uncached, median of 3 runs, MB/s):

| Test | Read |
|---|---|
| Fastest card (64 GB) alone | 91 |
| 256 GB card alone | 46 (the card's own limit, same in two readers) |
| 256 GB + 16 GB cards, same reader | 23 + 23 |
| 64 GB + 8 GB cards, same reader | 18 + 18 |
| 64 GB + 256 GB cards, different readers | 91 + 46 |
| Four cards on three readers at once | 170 total |

- **Cards on different readers don't affect each other.** Each keeps its solo speed.
- **Two cards on one reader take turns.** The GL3224 has one USB mass-storage
  (Bulk-Only Transport) pipe for both slots, so each card gets 1 / (1/a + 1/b), where
  a and b are the two cards' solo speeds. For the most throughput, fill one slot per
  reader before the second.
- **Write speeds** were card-limited: 5–36 MB/s alone.

**Not yet tested:**

- The reader on hub port 1 hasn't had a card in.
- The hub's roughly 400 MB/s ceiling, which needs four fast cards on four readers.
- The power draw. The figures above are estimates.

**Known issues:**

- J1's LCSC field on the PCB is still `C5119948`. The schematic and the JLC BOM have the
  current part (`C3197666`). DRC's schematic parity check flags it.
- DRC on the board as ordered: no unconnected items. It flags 3 footprints that differ
  from the library, 2 copper-to-edge clearances and 2 silkscreen-to-edge clearances.
