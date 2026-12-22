# v2 (Rev B) plan

v2 starts from Rev A as ordered (main at `9675518`). It replaces the earlier
two-hub / mezzanine design on the `board-stacking` branch.

## Decided

| Topic | Decision | Why |
|---|---|---|
| Hub | **USB5807C** (C628616), replacing the TUSB8041 | 7 × USB 3.2 Gen 1 ports, and LCSC stocks it. The USB5806C would need JLC global sourcing. |
| I²C for the RGB LEDs | **MCP2221A** USB-to-I²C bridge on a spare hub port | The USB5807C's SMBus is slave only, with no USB-to-I²C bridge (DS00003182A, SMBus pin description and §3.5.1 CFG_STRAP). The MCP2221A is a USB HID device, so it needs no driver on macOS, Windows or Linux. |
| Chain output | **USB-C** downstream port | One cable type everywhere, and power can pass to the next board. |
| Power input | **USB-C power input at 5 V / 3 A** replaces the barrel jack | A second USB-C port, sink only. Host VBUS stays as the other input to the TPS2121 power path. No new regulator. |
| Chain power | **Each board has its own power supply** | Chain-out supplies 5 V VBUS advertising **default USB current** (TPS2552 limit about 1 A). The VBUS is only there so the next board detects the link. Chains of any length up to the hub limit. |
| Power input CC | **5.1 kΩ Rd on CC1/CC2, plus a CH224K footprint left DNP** | Resistors get 5 V from any charger. Fit the CH224K (set for 5 V) later if a charger only offers 3 A through PD. |
| LED controller | **IS31FL3236A-QFLS2-TR** (C246443, QFN-44) | 36 current-sink channels: 8 RGB LEDs use 24, leaving 12 spare. One chip, one I²C address. |
| RGB LEDs | **SZYY1615RGB-B** (C3029071), 1.6 × 1.5 mm, **common anode**, one next to each socket | Pin 4 = common anode, 1 = R, 2 = G, 3 = B (datasheet p. 2). About $0.05, about 88k in stock. Anodes to +5 V so blue and green have headroom above their ~3 V Vf. |
| Rev A LEDs | **Keep** the 4 green ACT LEDs (GL3224 `LED_DRV`) and the PWR LED | They work with no host software. The IS31FL3236A starts in shutdown, so the RGB LEDs stay dark until the host program runs. |
| Chain-out VBUS switch | **TPS2552DBVR** (C46506, SOT-23-6) | USB-C sources must keep VBUS off until a sink is detected. The second HD3SS3220's ID pin (open drain, low on attach) drives the active-low EN directly. Resistor-set current limit (about 1 A, for the default current advertised), reverse-current blocking, FAULT output. |
| Host power only | **Refuse to start** | Hold the hub's RESET_N low unless the power input is present OR the upstream host advertises 1.5 A or more (HD3SS3220 OUT1/OUT2). Draw is estimated at 1–1.6 A, over a basic USB 3 port's 900 mA. |
| Chain-out VBUS on host power | **Off** | VBUS is only enabled when this board's own power input is present, so a chain never loads the computer's port. |
| Board size | **Keep 172 × 84 mm**, Rev A's outline and mounting holes | Rev A's top-left and top-right areas (about 60 × 35 mm each) are empty, so the new circuits fit without growing the board. Enclosures and stands fit both revisions. |
| Port placement | **All three USB-C ports on the top edge**: power in, upstream, chain-out | Cables all leave one side, and cards insert from the bottom edge. Upstream stays near Rev A's J1, so its USB 3 routing barely changes. |
| Spare LED channels | **1 RGB status LED** (a 9th SZYY1615RGB-B, near the top edge). The remaining 9 channels are unused. | The host program can show board-level state: which board in a chain is which, errors, power source. Unused outputs left open or tied off as the IS31FL3236A datasheet says. |
| Old stacking work | **Archived on `board-stacking`** (commit 8f72955) | `stacking.kicad_sch` and `tools/build_stacking.py` were untracked. They're now committed there and removed from the working tree. |
| Chain length | **Up to 5 boards** on a host root port | Each board is one hub tier. Fewer if an external hub sits in between. |

### Hub port map (draft)

| Port | Use |
|---|---|
| 1–4 | GL3224 readers (as Rev A) |
| 5 | Chain out (USB-C, USB 3 + USB 2) |
| 6 | MCP2221A (USB 2 only) |
| 7 | Spare, or disabled with the PRT_DIS straps |

## Features to add

1. **USB5807C hub.** 100-pin VQFN 12 × 12 mm, 0.4 mm pitch. Needs:
   - a 25 MHz crystal
   - 3.3 V and **1.2 V** rails: Rev A's buck makes 1.1 V, so change its feedback divider
   - CFG_STRAP, PRT_DIS and CFG_BC_EN straps
   - a new KiCad symbol and the `VQFN-100-1EP_12x12mm_P0.4mm_EP8x8mm` footprint

   The upstream USB-C side keeps the HD3SS3220.
2. **ESD on the SD lines.** 2 × ESD7104 per slot covers CLK, CMD, DAT0–3 and card detect. That's 16 parts in total.
3. **RGB LEDs.** The MCP2221A (C130462, TSSOP-14) drives an IS31FL3236A over I²C. That drives 8 common-anode 1615 RGB LEDs, one per slot. A host program sets the colours.
   - Set the IS31FL3236A's channel current with its R_EXT resistor, and its I²C address with AD.
   - Pull-ups on SDA/SCL.
   - Spare MCP2221A GP pins: the IS31FL3236A's SDB (hardware shutdown), and possibly an I²C activity LED.
   - Channels 25–27 drive an RGB status LED near the top edge. Channels 28–36 are unused (bring a few out to test pads if it's free).
4. **USB-C chain output.**
   - A second HD3SS3220 with PORT set for DFP handles CC and the SuperSpeed mux.
   - A TPS2552 VBUS switch: EN from the HD3SS3220's ID pin, with a pull-up to +3V3 so VBUS stays off when nothing is attached. ILIM set to about 1 A. FAULT could go to a test point or an MCP2221A GP pin.
   - Set the HD3SS3220's CURRENT_MODE strap to advertise default current (check the strap values in its datasheet).
   - The TPS2552's EN is gated: it turns on only when a board is attached (ID low) AND this board's own power input is present.
5. **USB-C power input (5 V / 3 A).** A sink-only USB-C port into the existing dual-input power path (TPS2121). The power input takes priority over host VBUS.
   - 5.1 kΩ Rd on CC1/CC2 gets 5 V from any charger. The charger's Rp says whether 3 A is allowed.
   - A CH224K footprint, DNP, set for 5 V. Fitting it gets 3 A from chargers that only offer it through PD. The Rd resistors and the CH224K must not both load CC: put the Rd resistors on 0 Ω-selectable pads, or use the CH224K's own Rd.
6. **Start-up power check.**
   - `PWR_OK` = power input present OR the host advertises 1.5 A or more.
     - Power input present: a divider on the power-input VBUS, or the TPS2121 ST output.
     - Host current: from the HD3SS3220's OUT1/OUT2. Check their encoding in the datasheet.
   - While `PWR_OK` is low, an open-drain driver holds the USB5807C's RESET_N low.
   - A small logic gate or two transistors does this.
   - Light a red or amber "NEED POWER" LED while held in reset. Otherwise the board looks dead apart from the PWR LED.
   - The power-input-present signal on its own (not `PWR_OK`) gates the chain-out TPS2552's EN.
7. **Test points.**
   - Rails: VBUS, +5V, +3V3, +1V2, the power-path input and output.
   - Status signals: PWR_ST, CC_DIR, HOST_CUR_OUT1/2, hub RESET_N.
   - Reader 1: V33, V12, VUHS1/2, CARD1/2_VDD, A_CD/B_CD.
   - Several GND points.

   Use `TestPoint_Pad_D1.0mm`/`D1.5mm` pads, plus Keystone 5015 loops for GND and the main rails. No test points on high-speed lines or crystals.

### Floor plan (draft)

| Area | Contents |
|---|---|
| Top edge, centre | Upstream USB-C (J1) and HD3SS3220 (U1), as Rev A. USB-C power input in place of the barrel jack (J2), next to it. |
| Centre | USB5807C in the TUSB8041's place, with the TPS2121 / buck / LDO power section around it as Rev A |
| Top-right | Chain-out USB-C on the top edge, second HD3SS3220, TPS2552 |
| Top-left | MCP2221A, IS31FL3236A, PWR_OK logic, the NEED POWER LED and the RGB status LED |
| Bottom half | Readers and sockets as Rev A. ESD7104s between each socket and its reader. RGB LEDs in the gaps between sockets, next to the ACT LEDs. |

## Still to decide

| # | Decision | Options / notes |
|---|---|---|
| 1 | Power budget | Measure Rev A (4 readers + 8 cards + hub) to confirm 5 V / 3 A is enough with margin. Estimate so far: about 1.2–1.6 A with all cards busy, about 3 A worst case by spec (see the README's power section). Rev B adds the USB5807C, MCP2221A, IS31FL3236A and up to 9 RGB LEDs. |
| 2 | Readers per slot | Keep 2 slots per GL3224, or move to one single-slot GL3224 (QFN-32, C157357) per slot. See "Rev A findings" below. |

## Rev A findings (2026-12-22)

- **Two slots on one GL3224 take turns.** Each card gets 1 / (1/a + 1/b) of the two
  solo speeds: two 91 MB/s cards would get about 45 MB/s each. Cards on different readers
  are independent.
- **A full board is limited by its 5 Gb/s upstream link either way** (about 400 MB/s,
  about 4 cards at full speed). One reader per slot only helps when some slots are
  empty, or to stop one slow or failing card holding up its neighbour.
- **Getting all 8 slots to full speed needs a 10 Gb/s hub** (USB7206C / USB7216C),
  which JLC barely stocks (0–14 pieces).
- **The current upload station uses one reader per slot.** Each of its two 10-slot boxes
  has three VIA Labs VL817 hubs (2109:0817) and ten Genesys 05e3:0764 single-slot readers
  on one 5 Gb/s link to a Raspberry Pi 5. The exact reader chip isn't confirmed.
- **The station's uploads are network-bound.** The overnight PG&E upload averaged about
  15 MB/s (317.84 GB in 5 h 54 min over Wi-Fi), well below what one Rev A board reads.

## To check before layout

- Stock checked 2026-12-04 (JLC parts search): IS31FL3236A C246443 4,303; MCP2221A-I/ST C130462 342; SZYY1615RGB-B C3029071 87,923; ESD7104MUTAG C2987068 51,582; **CH224K C970725 0** (DNP, so OK for now).
- Also checked: HD3SS3220RNHR C165155 562 (2 per board now); TPS2552DBVR C46506 7,775.
- USB5807C reference schematic: decoupling, VBUS_DET, RESET_N, SUSP_IND.
- The MCP2221A's GP pins: spare GPIO, or an I²C activity indicator.
