#!/usr/bin/env python3
"""Bootstrap generator for the multi-sd-card-reader schematic.

Writes the root sheet, one hub sheet and one reader sheet (each reader = one
GL3224 + two microSD slots). The reader sheet is instantiated NUM_READERS times
from the root, so every reader shares one source file.

This is a one-shot bootstrap: once you edit the schematic in KiCad, keep
working there (copy/paste a reader sheet symbol to add slots) instead of
re-running this script, which would overwrite your edits.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from kigen import customsyms  # noqa: E402
from kigen.layout import Layout  # noqa: E402
from kigen.sch import Sheet, SheetRef, SymbolLibrary  # noqa: E402

PROJECT = "multi-sd-card-reader"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NUM_READERS = 4          # 2 microSD slots each; TUSB8041 has 4 downstream ports

R0402 = "Resistor_SMD:R_0402_1005Metric"
C0402 = "Capacitor_SMD:C_0402_1005Metric"
C0805 = "Capacitor_SMD:C_0805_2012Metric"
LED0603 = "LED_SMD:LED_0603_1608Metric"
XTAL3225 = "Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm"
L4020 = "Inductor_SMD:L_Cenker_CKCS4020"
MICROSD = "Connector_Card:microSD_HC_Hirose_DM3AT-SF-PEJM5"
USBC = "Connector_USB:USB_C_Receptacle_Amphenol_12401610E4-2A"
JACK = "Connector_BarrelJack:BarrelJack_CUI_PJ-063AH_Horizontal"


def grid(x0, y0, cols, dx=12.7, dy=30.48):
    i = 0
    while True:
        yield (x0 + (i % cols) * dx, y0 + (i // cols) * dy)
        i += 1


class Parts:
    """Helpers that place two-terminal parts with their nets."""

    def __init__(self, sheet, positions):
        self.sh, self.pos = sheet, positions
        self.n = {}

    def _ref(self, prefix):
        self.n[prefix] = self.n.get(prefix, 0) + 1
        return f"{prefix}{self.n[prefix]}"

    def C(self, value, a, b="GND", fp=C0402, **kw):
        # position is a placeholder: Layout moves every part it is told about
        return self.sh.add("Device:C", self._ref("C"), value, footprint=fp, **kw).connect({"1": a, "2": b})

    def R(self, value, a, b, fp=R0402, **kw):
        return self.sh.add("Device:R", self._ref("R"), value, footprint=fp, **kw).connect({"1": a, "2": b})

    def LED(self, value, anode, cathode):
        return self.sh.add("Device:LED", self._ref("D"), value, footprint=LED0603).connect({"A": anode, "K": cathode})

    def flags(self, *nets):
        """PWR_FLAG on nets driven by passives or internal regulators."""
        for net in nets:
            self.sh.add("power:PWR_FLAG", self._ref("#FLG"), "PWR_FLAG", next(self.pos)).connect({"1": net})

    def ref(self, prefix):
        return self._ref(prefix)


# ---------------------------------------------------------------------------
# Reader sheet: GL3224 + 2x microSD
# ---------------------------------------------------------------------------

READER_PORTS = {"D_P": "bidirectional", "D_N": "bidirectional",
                "SSTX_P": "output", "SSTX_N": "output", "SSRX_P": "input", "SSRX_N": "input"}


def reader_sheet(lib):
    sh = Sheet(lib, "reader", "microSD reader (GL3224, 2 slots)", hier_ports=READER_PORTS)
    p = Parts(sh, grid(30.48, 50.8, 4, dx=20.32, dy=12.7))
    u = sh.add("Interface_USB:GL3224-ONY", "U1", "GL3224", (170.18, 152.4),
               props={"Datasheet": "https://datasheet.lcsc.com/datasheet/pdf/bcc30acc280a436d90dfe05cf15d360b.pdf"})
    p.n["U"] = 1
    u.connect({
        "VBUS": "+5V", "GND": "GND",
        "AVDD33": "V33", "DVDD33": "V33", "AVDD12": "V12", "DVDD12": "V12",
        "DP": "D_P", "DM": "D_N",
        "TXP": "TXAC_P", "TXN": "TXAC_N", "RXP": "RXAC_P", "RXN": "RXAC_N",
        "X1": "XI", "X2": "XO", "RTERM": "RTERM", "LED": "LED_DRV",
        "SPI_MISO": "SPI_MISO", "SPI_MOSI": "SPI_MOSI", "SPI_CK": "SPI_CK", "SPI_CS": "SPI_CS",
        "S1M1_VCC": "CARD1_VDD", "S2M2_VCC": "CARD2_VDD",
        "VUHS_1": "VUHS1", "VUHS_2": "VUHS2",
        # microSD slot A on interface SD1 (4-bit; D4..D7 are MMC-only)
        "S1CK_M1D0": "A_CLK", "S1CM_M1D2": "A_CMD", "S1D0_M1D1": "A_D0", "S1D1_M1BS": "A_D1",
        "S1D2_M1CK": "A_D2", "S1D3_M1D3": "A_D3", "SD1_CDZ": "A_CD",
        "S1D4_M1D7": None, "S1D5_M1D6": None, "S1D6_M1D5": None, "S1D7_M1D4": None,
        # microSD slot B on interface SD2
        "S2CK_M2D0": "B_CLK", "S2CM_M2D2": "B_CMD", "S2D0_M2D1": "B_D0", "S2D1_M2BS": "B_D1",
        "S2D2_M2CK": "B_D2", "S2D3_M2D3": "B_D3", "SD2_CDZ": "B_CD",
        # WP is active high with internal pull-up; microSD has no WP switch.
        "MS1_INS/SD1_WP": "GND", "MS2_INS/SD2_WP": "GND",
    })

    for slot, card_vdd, y in (("A", "CARD1_VDD", 127.0), ("B", "CARD2_VDD", 193.04)):
        j = sh.add("Connector:Micro_SD_Card_Det_Hirose_DM3AT", p.ref("J"), f"microSD {slot}", (335.28, y),
                   footprint=MICROSD)
        j.connect({"CLK": f"{slot}_CLK", "CMD": f"{slot}_CMD", "DAT0": f"{slot}_D0", "DAT1": f"{slot}_D1",
                   "DAT2": f"{slot}_D2", "DAT3/CD": f"{slot}_D3", "VDD": card_vdd, "VSS": "GND",
                   "DET_A": f"{slot}_CD", "DET_B": "GND", "SHIELD": "GND"})

    sh.add("Device:Crystal_GND24", p.ref("Y"), "25MHz", footprint=XTAL3225,
           props={"Tolerance": "±30ppm, CL=8pF"}).connect({"1": "XI", "3": "XO", "2": "GND", "4": "GND"})
    p.C("12pF", "XI")
    p.C("12pF", "XO")
    p.R("680 1%", "RTERM", "GND")

    # AC coupling: each transmitter gets its own pair of caps on this sheet.
    p.C("100nF", "TXAC_P", "SSTX_P")
    p.C("100nF", "TXAC_N", "SSTX_N")
    p.C("100nF", "SSRX_P", "RXAC_P")
    p.C("100nF", "SSRX_N", "RXAC_N")

    p.C("10uF", "+5V", fp=C0805)
    p.C("100nF", "+5V")
    p.C("10uF", "V33", fp=C0805)
    for _ in range(5):
        p.C("100nF", "V33")
    p.C("1uF", "V12")
    p.C("100nF", "V12")
    p.C("100nF", "V12")
    p.C("100nF", "VUHS1")
    p.C("100nF", "VUHS2")
    for vdd in ("CARD1_VDD", "CARD2_VDD"):
        p.C("10uF", vdd, fp=C0805)
        p.C("100nF", vdd)

    p.flags("V33", "V12")
    p.R("1k", "LED_DRV", "LED_A")
    p.LED("ACT", "LED_A", "GND")

    # Optional firmware flash; the GL3224 boots from mask ROM without it.
    fl = sh.add("Memory_Flash:W25X20CLSN", p.ref("U"), "W25X20CLSN", (78.74, 248.92), dnp=True)
    fl.connect({"~{CS}": "SPI_CS", "DO/IO_{1}": "SPI_MISO", "DI/IO_{0}": "SPI_MOSI", "CLK": "SPI_CK",
                "~{WP}": "SPI_WP", "~{HOLD}": "SPI_HOLD", "VCC": "V33", "GND": "GND"})
    p.C("100nF", "V33", dnp=True)
    p.R("10k", "SPI_CS", "V33", dnp=True)
    p.R("10k", "SPI_WP", "V33", dnp=True)
    p.R("10k", "SPI_HOLD", "V33", dnp=True)

    sh.text("One GL3224 = 2 microSD slots (two LUNs). Instantiated once per hub port.\n"
            "V33 / V12 / VUHS are the GL3224's internal regulator outputs: do not tie to board rails.\n"
            "Flash U2 is optional (DNP): fit it only if mask-ROM firmware needs replacing.\n"
            "Check DM3AT detect switch polarity: CDZ must read 0 with a card inserted.",
            (25.4, 20.32))

    lay = Layout(sh)
    g = lay.group(u)
    lay.side(g, "L", {"RXN": ["C6"], "RXP": ["C5"], "TXN": ["C4"], "TXP": ["C3"], "RTERM": ["R1"],
                      "X1": [("bridge", "Y1", "X2"), "C1"], "X2": ["C2"]})
    lay.side(g, "R", {"S1M1_VCC": ["C20", "C21"], "VUHS_1": ["C18"],
                      "S2M2_VCC": ["C22", "C23"], "VUHS_2": ["C19"], "LED": ["R2", "D1"]})
    lay.rail(g, ["VBUS"], "left", 1, ["C7", "C8"])
    lay.rail(g, ["AVDD12", "DVDD12"], "left", 2, ["C15", "C16", "C17"])
    lay.rail(g, ["AVDD33", "DVDD33"], "right", 1, ["C9", "C10", "C11", "C12", "C13", "C14"], base=30.48)
    lay.tie(g, ["GND"])
    g.finish()
    gf = lay.group(fl)
    lay.side(gf, "L", {"~{CS}": [("up", "R3")], "~{WP}": [("up", "R4")], "~{HOLD}": [("up", "R5")]})
    lay.rail(gf, ["VCC"], "right", 1, ["C24"])
    lay.tie(gf, ["GND"])
    gf.finish()
    for ref in ("J1", "J2"):
        gj = lay.group(sh.find(ref))
        lay.side(gj, "L", {})
        lay.side(gj, "R", {})
        gj.finish()
    return sh


# ---------------------------------------------------------------------------
# Hub sheet: TUSB8041
# ---------------------------------------------------------------------------

def hub_ports():
    ports = {"UP_D_P": "bidirectional", "UP_D_N": "bidirectional",
             "UP_SSTX_P": "output", "UP_SSTX_N": "output", "UP_SSRX_P": "input", "UP_SSRX_N": "input",
             "VBUS_SENSE": "input"}
    for n in range(1, 5):
        ports.update({f"DN{n}_D_P": "bidirectional", f"DN{n}_D_N": "bidirectional",
                      f"DN{n}_SSTX_P": "output", f"DN{n}_SSTX_N": "output",
                      f"DN{n}_SSRX_P": "input", f"DN{n}_SSRX_N": "input"})
    return ports


def hub_sheet(lib):
    sh = Sheet(lib, "hub", "USB 3.0 hub (TUSB8041)", hier_ports=hub_ports())
    p = Parts(sh, grid(30.48, 50.8, 4, dx=20.32, dy=12.7))
    u = sh.add("Interface_USB:TUSB8041", "U1", "TUSB8041", (165.1, 165.1),
               props={"Datasheet": "http://www.ti.com/lit/ds/symlink/tusb8041.pdf"})
    p.n["U"] = 1
    m = {"VDD": "+1V1", "VDD33": "+3V3", "VSS": "GND",
         "USB_DP_UP": "UP_D_P", "USB_DM_UP": "UP_D_N",
         "USB_SSTXP_UP": "UP_SSTX_P", "USB_SSTXM_UP": "UP_SSTX_N",
         "USB_SSRXP_UP": "UP_SSRX_P", "USB_SSRXM_UP": "UP_SSRX_N",
         "USB_VBUS": "VBUS_DIV", "USB_R1": "USB_R1", "XI": "XI", "XO": "XO", "GRSTz": "GRSTZ",
         "FULLPWRMGMTz/SMBA1/SS_UP": "FULLPWRMGMTZ", "TEST": "GND", "NC": None}
    for n in range(1, 5):
        m.update({f"USB_DP_DN{n}": f"DN{n}_D_P", f"USB_DM_DN{n}": f"DN{n}_D_N",
                  f"USB_SSTXP_DN{n}": f"DN{n}_SSTX_P", f"USB_SSTXM_DN{n}": f"DN{n}_SSTX_N",
                  f"USB_SSRXP_DN{n}": f"DN{n}_SSRX_P", f"USB_SSRXM_DN{n}": f"DN{n}_SSRX_N",
                  f"PWRCTL{n}/BATEN{n}": None, f"OVERCUR{n}z": None})
    # Straps left open use the internal pulls (see datasheet SLLSEE4E, terminal functions).
    m.update({"SDA/SMBDAT": None, "SCL/SMBCLK": None, "SMBUSz/SS_SUSPEND": None,
              "PWRCTL_POL": None, "GANGED/SMBA2/HS_UP": None, "AUTOENz/HS_SUSPEND": None})
    u.connect(m)

    sh.add("Device:Crystal_GND24", p.ref("Y"), "24MHz", footprint=XTAL3225,
           props={"Tolerance": "±100ppm, CL=12-24pF, ESR<=50R"}).connect({"1": "XI", "3": "XO", "2": "GND", "4": "GND"})
    p.C("18pF", "XI")
    p.C("18pF", "XO")
    p.R("1M", "XI", "XO")
    p.R("9.53k 1%", "USB_R1", "GND")
    p.R("90.9k 1%", "VBUS_SENSE", "VBUS_DIV")
    p.R("10k 1%", "VBUS_DIV", "GND")
    p.C("1uF", "GRSTZ")
    p.R("10k", "FULLPWRMGMTZ", "+3V3")
    p.C("10uF", "+1V1", fp=C0805)
    for _ in range(8):
        p.C("100nF", "+1V1")
    p.C("10uF", "+3V3", fp=C0805)
    for _ in range(4):
        p.C("100nF", "+3V3")
    sh.text("Downstream SS AC-coupling caps live on each reader sheet.\n"
            "GRSTz: 1uF + internal pull-up is valid because +1V1 is up before +3V3 (see power sequencing on root).\n"
            "Ports report as removable (OTP default); add a 24C02 EEPROM on SDA/SCL to change that.",
            (25.4, 20.32))

    lay = Layout(sh)
    g = lay.group(u)
    lay.side(g, "L", {"USB_VBUS": ["R4", "R3"], "GRSTz": ["C3"],
                      "XI": [("bridge", "R1", "XO"), ("bridge", "Y1", "XO"), "C1"], "XO": ["C2"],
                      "USB_R1": ["R2"], "FULLPWRMGMTz/SMBA1/SS_UP": ["R5"]}, min_y=111.76)
    lay.rail(g, ["VDD"], "right", 1, ["C4"] + [f"C{n}" for n in range(5, 13)])
    lay.rail(g, ["VDD33"], "left", 1, ["C13", "C14", "C15", "C16", "C17"], base=30.48)
    lay.tie(g, ["VSS"])
    g.finish()
    return sh


# ---------------------------------------------------------------------------
# Root sheet: USB-C, mux, power, sheet symbols
# ---------------------------------------------------------------------------

def root_sheet(lib, hub, reader):
    sh = Sheet(lib, "root", "Multi microSD card reader", paper="A2", hier_ports={})
    p = Parts(sh, grid(30.48, 365.76, 4, dx=20.32, dy=15.24))

    j = sh.add("Connector:USB_C_Receptacle", p.ref("J"), "USB-C 3.x", (60.96, 266.7), footprint=USBC)
    j.connect({"VBUS": "VBUS", "GND": "GND", "SHIELD": "GND", "CC1": "CC1", "CC2": "CC2",
               "D+": "USB_DP", "D-": "USB_DN", "SBU1": None, "SBU2": None,
               "TX1+": "C_TX1_P", "TX1-": "C_TX1_N", "RX1+": "C_RX1_P", "RX1-": "C_RX1_N",
               "TX2+": "C_TX2_P", "TX2-": "C_TX2_N", "RX2+": "C_RX2_P", "RX2-": "C_RX2_N"})

    mux = sh.add(f"{customsyms.LIB_NAME}:HD3SS3220RNHR", p.ref("U"), "HD3SS3220", (254.0, 266.7))
    mux.connect({"VDD5": "+5V", "VCC33": "+3V3", "GND": "GND", "EP": "GND",
                 "TXp": "UP_SSTX_P", "TXn": "UP_SSTX_N", "RXp": "UP_SSRX_P", "RXn": "UP_SSRX_N",
                 "VBUS_DET": "VBUS_DET", "PORT": "GND", "CURRENT_MODE": None, "ADDR": None,
                 "ENn_CC": "GND", "ENn_MUX": "GND", "CC1": "CC1", "CC2": "CC2",
                 "TX1p": "M_TX1_P", "TX1n": "M_TX1_N", "RX1p": "C_RX1_P", "RX1n": "C_RX1_N",
                 "TX2p": "M_TX2_P", "TX2n": "M_TX2_N", "RX2p": "C_RX2_P", "RX2n": "C_RX2_N",
                 "DIR": "CC_DIR", "SDA/OUT1": "HOST_CUR_OUT1", "SCL/OUT2": "HOST_CUR_OUT2",
                 "INT_N/OUT3": None, "VCONN_FAULT_N": None, "ID": None})
    # UFP transmit AC caps on the connector side of the mux (HD3SS3220 Fig. 7-3).
    for pair in ("TX1_P", "TX1_N", "TX2_P", "TX2_N"):
        p.C("100nF", f"M_{pair}", f"C_{pair}")
    p.R("900k", "VBUS", "VBUS_DET")
    p.R("200k", "CC_DIR", "+3V3")
    p.R("100k", "HOST_CUR_OUT1", "+3V3")
    p.R("100k", "HOST_CUR_OUT2", "+3V3")
    p.C("100nF", "+5V")
    p.C("100nF", "+3V3")

    e1 = sh.add("Power_Protection:TPD4E05U06DQA", p.ref("U"), "TPD4E05U06", (139.7, 228.6))
    e1.connect({"D1+": "C_TX1_P", "D1-": "C_TX1_N", "D2+": "C_RX1_P", "D2-": "C_RX1_N", "GND": "GND", "NC": None})
    e2 = sh.add("Power_Protection:TPD4E05U06DQA", p.ref("U"), "TPD4E05U06", (139.7, 266.7))
    e2.connect({"D1+": "C_TX2_P", "D1-": "C_TX2_N", "D2+": "C_RX2_P", "D2-": "C_RX2_N", "GND": "GND", "NC": None})
    e3 = sh.add("Power_Protection:TPD4E05U06DQA", p.ref("U"), "TPD4E05U06", (139.7, 304.8))
    e3.connect({"D1+": "USB_DP", "D1-": "USB_DN", "D2+": "CC1", "D2-": "CC2", "GND": "GND", "NC": None})

    # Power path: aux (IN1) has priority over USB VBUS (IN2).
    sh.add("Diode:SMAJ6.0A", p.ref("D"), "SMAJ6.0A").connect({"1": "VBUS", "2": "GND"})
    p.C("4.7uF", "VBUS", fp=C0805)
    jack = sh.add("Connector:Barrel_Jack", p.ref("J"), "5V AUX", (25.4, 106.68), footprint=JACK)
    jack.connect({"1": "+5VA", "2": "GND"})
    sh.add("Diode:SMAJ6.0A", p.ref("D"), "SMAJ6.0A").connect({"1": "+5VA", "2": "GND"})
    pm = sh.add(f"{customsyms.LIB_NAME}:TPS2121RUX", p.ref("U"), "TPS2121", (152.4, 106.68))
    pm.connect({"IN1": "+5VA", "IN2": "VBUS", "OUT": "+5V", "GND": "GND", "PR1": "PR1", "CP2": "GND",
                "OV1": "OV1", "OV2": "OV2", "ST": "PWR_ST", "ILIM": "ILIM", "SS": "SS"})
    p.R("32.4k", "+5VA", "PR1")
    p.R("10k", "PR1", "GND")
    p.R("47.5k", "+5VA", "OV1")
    p.R("10k", "OV1", "GND")
    p.R("47.5k", "VBUS", "OV2")
    p.R("10k", "OV2", "GND")
    p.R("44.2k", "ILIM", "GND")
    p.C("100nF", "SS")
    p.R("10k", "PWR_ST", "+3V3")
    p.C("1uF", "+5VA")
    p.C("1uF", "VBUS")
    p.C("22uF", "+5V", fp=C0805)

    # +1V1 buck starts as soon as +5V is up; +3V3 LDO is delayed by an RC on EN.
    b = sh.add("Regulator_Switching:TLV62569DBV", p.ref("U"), "TLV62569", (271.78, 106.68))
    b.connect({"VIN": "+5V", "EN": "+5V", "GND": "GND", "SW": "SW_1V1", "FB": "FB_1V1"})
    sh.add("Device:L", p.ref("L"), "2.2uH", footprint=L4020,
           props={"Rating": "Isat>2.5A"}).connect({"1": "SW_1V1", "2": "+1V1"})
    p.C("4.7uF", "+5V", fp=C0805)
    p.C("10uF", "+1V1", fp=C0805)
    p.C("10uF", "+1V1", fp=C0805)
    p.R("100k 1%", "+1V1", "FB_1V1")
    p.R("120k 1%", "FB_1V1", "GND")

    ldo = sh.add("Regulator_Linear:AP2112K-3.3", p.ref("U"), "AP2112K-3.3", (403.86, 106.68))
    ldo.connect({"VIN": "+5V", "EN": "EN_3V3", "GND": "GND", "VOUT": "+3V3", "NC": None})
    p.R("100k", "+5V", "EN_3V3")
    p.C("1uF", "EN_3V3")
    p.C("1uF", "+5V")
    p.C("1uF", "+3V3")
    p.R("1k", "+3V3", "PWR_LED_A")
    p.LED("PWR", "PWR_LED_A", "GND")

    p.flags("VBUS", "+5VA", "GND", "+1V1")
    for i in range(4):
        sh.add("Mechanical:MountingHole", f"H{i + 1}", "M3", next(p.pos),
               footprint="MountingHole:MountingHole_3.2mm_M3_Pad_Via")

    # Hierarchy
    hub_pins = [(k, v, "left") for k, v in hub_ports().items() if k.startswith("UP") or k == "VBUS_SENSE"]
    hub_pins += [(k, v, "right") for k, v in hub_ports().items() if k.startswith("DN")]
    port_nets = {"UP_D_P": "USB_DP", "UP_D_N": "USB_DN", "VBUS_SENSE": "VBUS"}
    sh.subsheets.append(SheetRef("USB hub", "hub.kicad_sch", (370.84, 233.68), (38.1, 66.04),
                                 hub_pins, 2, port_nets))
    for n in range(1, NUM_READERS + 1):
        pins = [(k, v, "left") for k, v in READER_PORTS.items()]
        nets = {k: f"DN{n}_{k}" if not k.startswith("SS") else
                f"DN{n}_{'SSRX' if k.startswith('SSTX') else 'SSTX'}_{k[-1]}" for k in READER_PORTS}
        sh.subsheets.append(SheetRef(f"Reader {n}", "reader.kicad_sch",
                                     (459.74 + (n - 1) % 2 * 63.5, 233.68 + (n - 1) // 2 * 30.48),
                                     (30.48, 17.78), pins, 2 + n, nets))

    sh.text("Power: USB-C VBUS or 5V aux (aux wins) -> TPS2121 -> +5V. GL3224s run straight from +5V.\n"
            "+1V1 (hub core, ~0.8A) comes up first; +3V3 LDO EN is RC-delayed so VDD5/VDD come up before VCC33.\n"
            "HOST_CUR_OUT1/OUT2 report the host's Type-C current advert (OUT2 low = 3A).\n"
            "To add slots: add a Reader sheet per free hub port, or a second hub sheet on a downstream port.",
            (25.4, 20.32))

    lay = Layout(sh)
    g = lay.group(j)
    lay.side(g, "R", {"VBUS": ["D1", "C7"]})
    lay.tie(g, ["GND", "SHIELD"])
    g.finish()
    g = lay.group(mux)
    lay.side(g, "L", {"VDD5": ["C5"], "VCC33": ["C6"], "VBUS_DET": ["R1"]})
    lay.side(g, "R", {"TX1p": ["C1"], "TX1n": ["C2"], "TX2p": ["C3"], "TX2n": ["C4"],
                        "DIR": ["R2"], "SDA/OUT1": ["R3"], "SCL/OUT2": ["R4"]})
    lay.tie(g, ["GND", "EP"])
    g.finish()
    g = lay.group(jack)
    lay.side(g, "R", {"1": ["D2"]})
    g.finish()
    g = lay.group(pm)
    lay.side(g, "L", {"IN1": ["C9"], "IN2": ["C10"], "PR1": ["R5", "R6"], "OV1": ["R7", "R8"],
                       "OV2": ["R9", "R10"]})
    lay.side(g, "R", {"1": ["C11"], "ST": ["R12"], "ILIM": ["R11"], "SS": ["C8"]}, join={"1": ["8"]})
    lay.tie(g, ["GND"])
    g.finish()
    g = lay.group(b)
    lay.side(g, "L", {"VIN": ["C12"]}, join={"VIN": ["EN"]})
    lay.side(g, "R", {"SW": [("series", "L1"), "C13", "C14"], "FB": ["R14", "R13"]})
    lay.tie(g, ["GND"])
    g.finish()
    g = lay.group(ldo)
    lay.side(g, "L", {"VIN": ["C16"], "EN": ["R15", "C15"]})
    lay.side(g, "R", {"VOUT": ["C17", ("tap", "+3V3"), "R16", "D3"]})
    lay.tie(g, ["GND"])
    g.finish()
    return sh


def check_placed(sheet):
    """Every part except flags and holes must have been placed by Layout."""
    lost = [s.ref for s in sheet.symbols if s.at == (0, 0)]
    if lost:
        raise SystemExit(f"{sheet.name}: no layout for {', '.join(lost)}")


def main():
    lib_path = os.path.join(ROOT, f"{PROJECT}.kicad_sym")
    customsyms.write(lib_path)
    lib = SymbolLibrary({customsyms.LIB_NAME: lib_path})

    reader = reader_sheet(lib)
    hub = hub_sheet(lib)
    root = root_sheet(lib, hub, reader)
    for sheet in (reader, hub, root):
        check_placed(sheet)

    root_paths = [("/" + root.uuid, None)]
    root.write(os.path.join(ROOT, f"{PROJECT}.kicad_sch"), PROJECT, root_paths, root=True)

    hub_ref = next(s for s in root.subsheets if s.file == "hub.kicad_sch")
    hub.write(os.path.join(ROOT, "hub.kicad_sch"), PROJECT,
              [(f"/{root.uuid}/{hub_ref.uuid}", lambda r: _renumber(r, 9))])

    reader_refs = [s for s in root.subsheets if s.file == "reader.kicad_sch"]
    reader.write(os.path.join(ROOT, "reader.kicad_sch"), PROJECT,
                 [(f"/{root.uuid}/{s.uuid}", (lambda k: lambda r: _renumber(r, k))(i))
                  for i, s in enumerate(reader_refs, 1)])


def _renumber(ref, block):
    """U3 on sheet block 2 -> U203."""
    prefix = ref.rstrip("0123456789")
    return f"{prefix}{block}{int(ref[len(prefix):]):02d}"


if __name__ == "__main__":
    main()
