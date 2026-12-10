"""REMS-DAQ-01 rev A: single source of truth for the electrical design.

Every component, every pin-to-net assignment, MPN, and selection rationale lives
here. The schematic (.kicad_sch), the PCB (.kicad_pcb) and the BOM are all
generated from this file, and checks.py verifies that every pin of every symbol
is either connected or explicitly marked no-connect.

Pin maps for ICs use the pin *names* from the KiCad 7 library symbol, which are
converted to pin numbers via the installed library (kicadlib.py). That way the
pinout is never typed by hand.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import kicadlib

NC = None  # explicit no-connect marker


@dataclass
class Part:
    ref: str
    sym: str                      # "Lib:Symbol"
    value: str
    fp: str                       # "Lib:Footprint"
    pins: dict                    # pin number -> net name (None = no-connect)
    sheet: str
    group: str
    mpn: str = ""
    mfr: str = ""
    desc: str = ""
    why: str = ""
    dnp: bool = False
    fields: dict = field(default_factory=dict)


PARTS: list[Part] = []
SHEETS = {
    "power": "Power entry, protection and regulation",
    "mcu": "MCU, clock, debug, USB, HMI",
    "afe": "Analog front end: thermocouples and ratiometric inputs",
    "comms": "CAN-FD, data-log flash, display, I2C expansion",
}

# --------------------------------------------------------------------------
# Generic passives
# --------------------------------------------------------------------------
_YAGEO = {
    "0603": "RC0603FR-07{code}L",
    "0805": "RC0805FR-07{code}L",
    "1206": "RC1206FR-07{code}L",
}


def _rcode(v: str) -> str:
    """'4.7k' -> '4K7', '10k' -> '10K', '1M' -> '1M', '60.4' -> '60R4', '1k' -> '1K'."""
    v = v.replace("Ω", "")
    for suf, letter in (("k", "K"), ("M", "M")):
        if v.endswith(suf):
            num = v[:-1]
            return num.replace(".", letter) if "." in num else num + letter
    return v.replace(".", "R") if "." in v else v + "R"


def R(ref, value, a, b, sheet, group, size="0603", mpn=None, desc=None, why="", **kw):
    fp = {"0603": "Resistor_SMD:R_0603_1608Metric", "0805": "Resistor_SMD:R_0805_2012Metric",
          "1206": "Resistor_SMD:R_1206_3216Metric"}[size]
    PARTS.append(Part(ref, "Device:R_Small", value, fp, {"1": a, "2": b}, sheet, group,
                      mpn=mpn or _YAGEO[size].format(code=_rcode(value)), mfr=kw.pop("mfr", "Yageo"),
                      desc=desc or f"Resistor {value} 1% {size}", why=why, **kw))


_CAPS = {
    # value: (size, mpn, mfr, desc)
    "100nF": ("0603", "CL10B104KB8NNNC", "Samsung Electro-Mechanics", "100 nF 50 V X7R 0603"),
    "1uF": ("0603", "CL10B105KA8NNNC", "Samsung Electro-Mechanics", "1 uF 25 V X7R 0603"),
    "4.7uF": ("0805", "CL21A475KAQNNNE", "Samsung Electro-Mechanics", "4.7 uF 25 V X5R 0805"),
    "10uF": ("0805", "CL21A106KAYNNNE", "Samsung Electro-Mechanics", "10 uF 25 V X5R 0805"),
    "22uF": ("0805", "CL21A226MAQNNNE", "Samsung Electro-Mechanics", "22 uF 25 V X5R 0805"),
    "10uF/50V": ("1210", "GRM32ER71H106KA12L", "Murata", "10 uF 50 V X7R 1210"),
    "10nF C0G": ("0603", "GRM1885C1H103JA01D", "Murata", "10 nF 50 V C0G 0603"),
    "4.7nF C0G": ("0603", "GRM1885C1H472JA01D", "Murata", "4.7 nF 50 V C0G 0603"),
    "8.2pF C0G": ("0603", "GRM1885C1H8R2CA01D", "Murata", "8.2 pF 50 V C0G 0603"),
    "100pF C0G": ("0603", "GRM1885C1H101JA01D", "Murata", "100 pF 50 V C0G 0603"),
    "4.7nF/2kV": ("1206", "1206B472K202NT", "Fenghua", "4.7 nF 2 kV X7R 1206 (shield RC)"),
}


def C(ref, value, a, b, sheet, group, why="", **kw):
    size, mpn, mfr, desc = _CAPS[value]
    fp = {"0603": "Capacitor_SMD:C_0603_1608Metric", "0805": "Capacitor_SMD:C_0805_2012Metric",
          "1206": "Capacitor_SMD:C_1206_3216Metric", "1210": "Capacitor_SMD:C_1210_3225Metric"}[size]
    PARTS.append(Part(ref, "Device:C_Small", value.split("/")[0].replace(" C0G", ""), fp, {"1": a, "2": b},
                      sheet, group, mpn=mpn, mfr=mfr, desc=desc, why=why, **kw))


def IC(ref, sym, value, sheet, group, mapping, nc=(), fp=None, mpn="", mfr="", desc="", why="", **kw):
    """Map pins by *name* from the KiCad library symbol (or '#<num>' for a number).

    Every pin must be mapped or listed in nc; otherwise this raises, so an
    unconnected pin can never slip through silently.
    """
    lib, name = sym.split(":")
    lib_pins = kicadlib.pins(lib, name)
    pins: dict = {}
    used = set()
    for p in lib_pins:
        key_num = "#" + p["number"]
        if key_num in mapping:
            pins[p["number"]] = mapping[key_num]
            used.add(key_num)
        elif p["name"] in mapping:
            pins[p["number"]] = mapping[p["name"]]
            used.add(p["name"])
        elif p["name"] in nc or key_num in nc or p["type"] == "no_connect":
            pins[p["number"]] = NC
        else:
            raise ValueError(f"{ref} ({sym}): pin {p['number']} '{p['name']}' not mapped")
    unused = set(mapping) - used
    if unused:
        raise ValueError(f"{ref}: mapping keys not found on symbol: {sorted(unused)}")
    fp = fp or kicadlib.prop(lib, name, "Footprint")
    PARTS.append(Part(ref, sym, value, fp, pins, sheet, group, mpn=mpn or value, mfr=mfr, desc=desc, why=why, **kw))


def TWO(ref, sym, value, fp, a, b, sheet, group, **kw):
    PARTS.append(Part(ref, sym, value, fp, {"1": a, "2": b}, sheet, group, **kw))


def TP(ref, net, sheet, group):
    PARTS.append(Part(ref, "Connector:TestPoint", net, "TestPoint:TestPoint_Keystone_5015_Micro-Minature",
                      {"1": net}, sheet, group, mpn="5015", mfr="Keystone Electronics",
                      desc="SMD test point, phosphor bronze", why="Probe point for validation procedures (TP list in test plan)."))


# ==========================================================================
# SHEET: power
# ==========================================================================
S = "power"
PARTS.append(Part("J1", "Connector_Generic:Conn_01x02", "PWR IN 9-24V",
                  "Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_2-G-5,08_1x02_P5.08mm_Horizontal",
                  {"1": "VIN_RAW", "2": "GND"}, S, "pwr_in", mpn="1757242", mfr="Phoenix Contact",
                  desc="MSTBA 2,5/2-G-5,08 pluggable header, 2 pos, 5.08 mm (mates with MSTB 2,5/2-ST-5,08, 1757019)",
                  why="Pluggable, polarised, rated well above 24 V / 1 A; standard on GSE and industrial bench equipment."))
TWO("F1", "Device:Polyfuse", "0.5A/60V PTC", "Fuse:Fuse_1812_4532Metric", "VIN_RAW", "VIN_F", S, "pwr_in",
    mpn="MF-MSMF050/60X-2", mfr="Bourns", desc="PTC resettable fuse 1812, Ihold 0.5 A, Itrip 1.0 A, Vmax 60 V",
    why="Resettable over-current protection: bench wiring faults recover without rework.")
TWO("D1", "Device:D_TVS", "SMBJ24CA", "Diode_SMD:D_SMB", "VIN_F", "GND", S, "pwr_in",
    mpn="SMBJ24CA", mfr="Littelfuse", desc="TVS 600 W, bidirectional, Vrwm 24 V, SMB",
    why="Bidirectional so a reverse-connected 24 V supply does not forward-bias it (the FET handles reverse polarity); clamps hot-plug ringing.")
IC("Q1", "Transistor_FET:AO3401A", "AO3401A", S, "pwr_in", {"G": "Q1_G", "S": "VIN_PROT", "D": "VIN_F"},
   mpn="AO3401A", mfr="Alpha & Omega", desc="P-MOSFET -30 V, SOT-23",
   why="Reverse-polarity protection with ~mV drop instead of ~0.4 V for a Schottky; body diode conducts first, channel then enhances.")
TWO("D2", "Device:D_Zener", "BZT52C10", "Diode_SMD:D_SOD-123", "VIN_PROT", "Q1_G", S, "pwr_in",
    mpn="BZT52C10-7-F", mfr="Diodes Inc", desc="Zener 10 V 500 mW SOD-123",
    why="Clamps Q1 gate-source to -10 V so inputs above the 12 V Vgs rating cannot rupture the gate.")
R("R1", "47k", "Q1_G", "GND", S, "pwr_in", why="Gate pull-down for Q1; with D2 sets 0.3 mA Zener bias at 24 V.")
R("R2", "0.05", "VIN_PROT", "VIN_BUS", S, "pwr_mon", size="1206", mpn="WSL1206R0500FEA", mfr="Vishay Dale",
  desc="Current shunt 50 mOhm 1% 1206 (0.25 W)",
  why="Full-scale 1.64 A on INA226 (81.92 mV), 50 uA/LSB; 8 mW dissipation at 0.4 A. Kelvin-routed on PCB.")
IC("U4", "Sensor_Energy:INA226", "INA226", S, "pwr_mon",
   {"A1": "GND", "A0": "GND", "~{Alert}": "INA_ALERT_N", "SDA": "I2C_SDA", "SCL": "I2C_SCL",
    "VS": "+3V3", "GND": "GND", "Vbus": "VIN_BUS", "Vin-": "VIN_BUS", "Vin+": "VIN_PROT"},
   mpn="INA226AIDGSR", mfr="Texas Instruments", desc="36 V, 16-bit I2C power monitor, VSSOP-10",
   why="Measures input bus voltage, current and power with one part; 36 V common mode covers the whole input range.")
C("C40", "100nF", "+3V3", "GND", S, "pwr_mon")
PARTS.append(Part("C1", "Device:C_Polarized_Small", "47uF/50V", "Capacitor_SMD:CP_Elec_6.3x7.7",
                  {"1": "VIN_BUS", "2": "GND"}, S, "buck", mpn="EEE-FK1H470XP", mfr="Panasonic",
                  desc="Aluminium electrolytic 47 uF 50 V 6.3x7.7 mm",
                  why="Bulk + damping of the input LC formed by supply leads and ceramics (prevents hot-plug overshoot)."))
C("C2", "10uF/50V", "VIN_BUS", "GND", S, "buck")
C("C3", "100nF", "VIN_BUS", "GND", S, "buck", why="HF decoupling at U1 VIN pin.")
R("R3", "100k", "VIN_BUS", "BUCK_EN", S, "buck", why="EN divider: input undervoltage lockout (see analysis).")
R("R4", "22k", "BUCK_EN", "GND", S, "buck")
IC("U1", "Regulator_Switching:AP63200WU", "AP63200WU-7", S, "buck",
   {"FB": "BUCK_FB", "EN": "BUCK_EN", "IN": "VIN_BUS", "GND": "GND", "SW": "BUCK_SW", "BST": "BUCK_BST"},
   mpn="AP63200WU-7", mfr="Diodes Inc", desc="3.8-32 V, 2 A synchronous buck, adjustable, TSOT-23-6",
   why="Small, integrated FETs, adjustable output lets V5 be set above 5 V to cancel the OR-ing diode drop.")
C("C4", "100nF", "BUCK_BST", "BUCK_SW", S, "buck", why="Bootstrap capacitor.")
TWO("L1", "Device:L", "6.8uH", "Inductor_SMD:L_Coilcraft_XAL4030-XXX", "BUCK_SW", "V5_BUCK", S, "buck",
    mpn="XAL4030-682MEC", mfr="Coilcraft", desc="Shielded power inductor 6.8 uH, 4x4x3.1 mm",
    why="Verified Isat 3.6 A / DCR 67 mOhm. At 500 kHz ripple is 1.2 A p-p at 24 V in, peak 0.9 A at 0.3 A load (calc. in report); shielded to keep flux away from the AFE.")
R("R5", "169k", "V5_BUCK", "BUCK_FB", S, "buck", why="Vout = 0.8 V x (1 + 169k/30k) = 5.31 V; divider impedance matches the vendor EVM.")
R("R6", "30k", "BUCK_FB", "GND", S, "buck")
C("C34", "100pF C0G", "V5_BUCK", "BUCK_FB", S, "buck", why="Feed-forward capacitor as in the AP63200 EVM (improves transient response).")
C("C5", "22uF", "V5_BUCK", "GND", S, "buck")
C("C6", "22uF", "V5_BUCK", "GND", S, "buck")
TWO("D3", "Device:D_Schottky", "PMEG4030ER", "Diode_SMD:Nexperia_CFP3_SOD-123W", "V5_SYS", "V5_BUCK", S, "oring",
    mpn="PMEG4030ER", mfr="Nexperia", desc="Schottky 40 V 3 A, SOD-123W",
    why="OR-ing: blocks USB back-feeding the buck output (sync buck high-side body diode would back-power VIN).")
TWO("F2", "Device:Polyfuse", "0.5A PTC", "Fuse:Fuse_1206_3216Metric", "VBUS", "VBUS_F", S, "oring",
    mpn="MF-NSMF050-2", mfr="Bourns", desc="PTC resettable fuse 1206, Ihold 0.5 A, Itrip 1.0 A, Vmax 13.2 V",
    why="Keeps a board fault from pulling more than the USB 2.0 port budget.")
TWO("D4", "Device:D_Schottky", "PMEG4030ER", "Diode_SMD:Nexperia_CFP3_SOD-123W", "V5_SYS", "VBUS_F", S, "oring",
    mpn="PMEG4030ER", mfr="Nexperia", desc="Schottky 40 V 3 A, SOD-123W",
    why="USB OR-ing diode; the buck path (5.28 V - Vf) wins whenever VIN is present.")
C("C7", "22uF", "V5_SYS", "GND", S, "oring")
C("C8", "100nF", "V5_SYS", "GND", S, "oring")
IC("U2", "Regulator_Linear:AP7361C-33E", "AP7361C-33E", S, "ldo", {"VI": "V5_SYS", "GND": "GND", "VO": "+3V3"},
   mpn="AP7361C-33E-13", mfr="Diodes Inc", desc="1 A LDO 3.3 V, SOT-223",
   why="Low dropout keeps 3.3 V in regulation from USB-only supply (~4.4 V); SOT-223 tab spreads 0.2 W.")
C("C9", "10uF", "V5_SYS", "GND", S, "ldo")
C("C10", "10uF", "+3V3", "GND", S, "ldo")
C("C11", "100nF", "+3V3", "GND", S, "ldo")
TWO("FB1", "Device:FerriteBead_Small", "220R@100MHz", "Inductor_SMD:L_0603_1608Metric", "V5_SYS", "5V_A", S, "analog_pwr",
    mpn="BLM18PG221SN1D", mfr="Murata", desc="Ferrite bead 220 Ohm @100 MHz, 0603",
    why="Isolates ADC analog supply from switching/digital noise on V5_SYS.")
C("C12", "10uF", "5V_A", "GND", S, "analog_pwr")
C("C13", "100nF", "5V_A", "GND", S, "analog_pwr")
TWO("FB2", "Device:FerriteBead_Small", "220R@100MHz", "Inductor_SMD:L_0603_1608Metric", "+3V3", "3V3_A", S, "analog_pwr",
    mpn="BLM18PG221SN1D", mfr="Murata", desc="Ferrite bead 220 Ohm @100 MHz, 0603",
    why="Filtered 3.3 V for MCU VDDA/VREF+ and MAX31856 AVDD.")
C("C14", "1uF", "3V3_A", "GND", S, "analog_pwr")
C("C15", "100nF", "3V3_A", "GND", S, "analog_pwr")
IC("U3", "Power_Management:TPS2051CDBV", "TPS2051C", S, "exc",
   {"OUT": "5V_EXC", "GND": "GND", "~{FLT}": "EXC_FLT_N", "EN": "EXC_EN", "IN": "V5_SYS"},
   mpn="TPS2051CDBVR", mfr="Texas Instruments", desc="Current-limited power switch 0.5 A, fault flag, SOT-23-5",
   why="Sensor excitation is the most exposed rail (field wiring). A short on any transducer cable is current-limited "
       "and reported to the MCU instead of collapsing V5_SYS.")
C("C16", "100nF", "V5_SYS", "GND", S, "exc")
C("C17", "10uF", "5V_EXC", "GND", S, "exc")
R("R7", "10k", "+3V3", "EXC_FLT_N", S, "exc", why="Open-drain fault pull-up.")
R("R8", "100k", "EXC_EN", "GND", S, "exc", why="Excitation defaults OFF until firmware has validated rails.")
R("R9", "10k", "V5_SYS", "V5_SENSE", S, "hk")
R("R10", "10k", "V5_SENSE", "GND", S, "hk")
C("C18", "100nF", "V5_SENSE", "GND", S, "hk")
R("R11", "10k", "5V_EXC", "VEXC_SENSE", S, "hk")
R("R12", "10k", "VEXC_SENSE", "GND", S, "hk")
C("C19", "100nF", "VEXC_SENSE", "GND", S, "hk")
R("R13", "100", "+3V3", "LED_PWR_A", S, "hk",
  why="InGaN green Vf is about 2.7 to 3.0 V at a few mA: 100 Ohm from 3.3 V gives roughly 3 to 6 mA. A 1.5k part would leave well under 1 mA.")
TWO("D5", "Device:LED", "PWR green", "LED_SMD:LED_0603_1608Metric", "GND", "LED_PWR_A", S, "hk",
    mpn="150060GS75000", mfr="Wurth Elektronik", desc="LED green 0603", why="Hard-wired power-good indicator.")
for i, net in enumerate(["VIN_BUS", "V5_SYS", "+3V3", "5V_EXC", "5V_A", "GND"], start=1):
    TP(f"TP{i}", net, S, "tp")

# ==========================================================================
# SHEET: mcu
# ==========================================================================
S = "mcu"
MCU_MAP = {
    "VBAT": "+3V3", "PC13": "USER_BTN_N", "PC14": "SPARE_PC14", "PC15": "SPARE_PC15",
    "PF0": "OSC_IN", "PF1": "OSC_OUT", "PG10": "NRST",
    "PC0": "V5_SENSE", "PC1": "VEXC_SENSE", "PC2": "HW_REV", "PC3": "EXC_FLT_N",
    "PA0": "TC1_FAULT_N", "PA1": "TC2_FAULT_N", "PA2": "DBG_TX", "PA3": "DBG_RX",
    "PA4": "ADS_CS_N", "PA5": "SPI1_SCK", "PA6": "SPI1_MISO", "PA7": "SPI1_MOSI",
    "PC4": "ADS_DRDY_N", "PC5": "TC1_CS_N", "PB0": "TC2_CS_N", "PB1": "TC1_DRDY_N", "PB2": "TC2_DRDY_N",
    "VSSA": "GND", "VREF+": "3V3_A", "VDDA": "3V3_A",
    "PB10": "EXC_EN", "PB11": "INA_ALERT_N", "PB12": "CAN_STBY", "PB13": "LCD_SCK_MCU",
    "PB14": "LCD_DC", "PB15": "LCD_MOSI_MCU", "PC6": "LCD_CS_N", "PC7": "LCD_BL_N", "PC8": "LCD_RST_N",
    "PC9": "BUZZER", "PA8": "I2C_SDA", "PA9": "I2C_SCL", "PA10": "LED_LOG",
    "PA11": "USB_DM", "PA12": "USB_DP", "PA13": "SWDIO", "PA14": "SWCLK", "PA15": "VBUS_DET",
    "PC10": "SPI3_SCK", "PC11": "SPI3_MISO", "PC12": "SPI3_MOSI", "PD2": "FLASH_CS_N",
    "PB3": "SWO", "PB4": "LED_RUN", "PB5": "CAN_RX", "PB6": "CAN_TX", "PB7": "LED_CAUTION",
    "PB8": "BOOT0", "PB9": "LED_WARNING", "VSS": "GND", "VDD": "+3V3",
}
IC("U5", "MCU_ST_STM32G4:STM32G474RETx", "STM32G474RET6", S, "mcu", MCU_MAP,
   mpn="STM32G474RET6", mfr="STMicroelectronics", desc="Cortex-M4F 170 MHz, 512 KB flash, 128 KB RAM, LQFP-64",
   why="FPU for filtering/calibration, 3 independent SPI buses, FDCAN, crystal-less USB FS, USB DFU bootloader; "
       "LQFP-64 leaves spare I/O (LQFP-48 budget was 30/30 used).")
for i, n in enumerate(range(20, 24)):
    C(f"C{n}", "100nF", "+3V3", "GND", S, "mcu_dec", why="One per VDD pin, placed at the pin.")
C("C24", "4.7uF", "+3V3", "GND", S, "mcu_dec")
C("C25", "100nF", "+3V3", "GND", S, "mcu_dec", why="VBAT decoupling (VBAT tied to 3V3, no RTC battery).")
C("C26", "1uF", "3V3_A", "GND", S, "mcu_dec")
C("C27", "100nF", "3V3_A", "GND", S, "mcu_dec")
C("C28", "100nF", "3V3_A", "GND", S, "mcu_dec", why="VREF+ decoupling.")
C("C29", "100nF", "NRST", "GND", S, "reset")
PARTS.append(Part("SW1", "Switch:SW_Push", "RESET", "Button_Switch_SMD:SW_SPST_TL3342", {"1": "NRST", "2": "GND"},
                  S, "reset", mpn="TL3342F160QG", mfr="E-Switch", desc="Tactile switch 5.2x5.2 mm SMD, low profile",
                  why="Hardware reset (internal, reachable through a pinhole)."))
R("R14", "10k", "BOOT0", "GND", S, "reset", why="BOOT0 low = boot from flash.")
PARTS.append(Part("SW2", "Switch:SW_Push", "BOOT/DFU", "Button_Switch_SMD:SW_SPST_TL3342", {"1": "+3V3", "2": "BOOT0"},
                  S, "reset", mpn="TL3342F160QG", mfr="E-Switch", desc="Tactile switch 5.2x5.2 mm SMD, low profile",
                  why="Hold while pressing RESET to enter the ROM USB DFU bootloader (no debugger required)."))
PARTS.append(Part("Y1", "Device:Crystal_GND24", "16MHz", "Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm",
                  {"1": "OSC_IN", "2": "GND", "3": "OSC_OUT", "4": "GND"}, S, "clock",
                  mpn="X322516MLB4SI", mfr="YXC", desc="Crystal 16 MHz, CL 9 pF, ESR 50 Ohm max, 3.2x2.5 mm",
                  why="Accurate clock for FDCAN bit timing (HSI is +-1 %); PLL to 160 MHz SYSCLK / 80 MHz FDCAN. "
                      "Low CL and ESR keep the HSE start up margin about 5x below the STM32G474 Gmcritmax (AN-17); "
                      "the earlier ABM8-16.000MHZ-B2-T failed that check at its datasheet maximum C0."))
C("C30", "8.2pF C0G", "OSC_IN", "GND", S, "clock", why="Load cap: C = 2 x (CL - Cstray) = 2 x (9 - 5) pF, nearest E12 8.2 pF (AN-17).")
C("C31", "8.2pF C0G", "OSC_OUT", "GND", S, "clock")
IC("J2", "Connector:Conn_ARM_JTAG_SWD_10", "SWD", S, "debug",
   {"VTref": "+3V3", "SWDIO/TMS": "SWDIO", "GND": "GND", "SWCLK/TCK": "SWCLK", "SWO/TDO": "SWO",
    "GNDDetect": "GND", "~{RESET}": "NRST"}, nc=("KEY", "NC/TDI"),
   fp="Connector_PinHeader_1.27mm:PinHeader_2x05_P1.27mm_Vertical_SMD", mpn="FTSH-105-01-F-DV-K", mfr="Samtec",
   desc="ARM Cortex 10-pin 1.27 mm debug header", why="Industry-standard SWD+SWO pinout: any ST-LINK/J-Link/CMSIS-DAP.")
PARTS.append(Part("J3", "Connector_Generic:Conn_01x03", "UART", "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical",
                  {"1": "DBG_TX", "2": "DBG_RX", "3": "GND"}, S, "debug", mpn="TSW-103-07-G-S", mfr="Samtec",
                  desc="Header 1x3 2.54 mm", why="3.3 V debug console for a USB-UART cable."))
IC("J4", "Connector:USB_C_Receptacle_USB2.0_16P", "USB-C", S, "usb",
   {"GND": "GND", "VBUS": "VBUS", "CC1": "USB_CC1", "D+": "USB_DP", "D-": "USB_DM", "CC2": "USB_CC2",
    "SHIELD": "USB_SHLD"}, nc=("SBU1", "SBU2"), fp="Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12",
   mpn="TYPE-C-31-M-12", mfr="Korean Hroparts", desc="USB-C receptacle, USB 2.0, 16 pin, SMD+THT shell",
   why="Telemetry (CDC), firmware update (DFU) and bus power from one connector.")
R("R15", "5.1k", "USB_CC1", "GND", S, "usb", why="Rd: identifies the board as a USB-C sink (default USB power).")
R("R16", "5.1k", "USB_CC2", "GND", S, "usb")
R("R17", "1M", "USB_SHLD", "GND", S, "usb", why="Shield bleed; with C32 gives an RF path without a DC ground loop.")
C("C32", "4.7nF/2kV", "USB_SHLD", "GND", S, "usb")
IC("U6", "Power_Protection:USBLC6-2SC6", "USBLC6-2SC6", S, "usb",
   {"I/O1": "USB_DM", "GND": "GND", "I/O2": "USB_DP", "VBUS": "VBUS"},
   mpn="USBLC6-2SC6", mfr="STMicroelectronics", desc="USB ESD protection, 2 lines + VBUS, SOT-23-6",
   why="Low capacitance ESD clamp for full-speed USB data lines.")
R("R18", "22k", "VBUS", "VBUS_DET", S, "usb", why="VBUS sense: 5.25 V -> 3.15 V (USB self-powered device requirement).")
R("R19", "33k", "VBUS_DET", "GND", S, "usb")
R("R20", "10k", "+3V3", "USER_BTN_N", S, "hmi")
C("C33", "100nF", "USER_BTN_N", "GND", S, "hmi", why="RC debounce (1 ms) and ESD shunt on the panel button line.")
PARTS.append(Part("SW3", "Switch:SW_Push", "ACK", "Button_Switch_SMD:SW_SPST_TL3342", {"1": "USER_BTN_N", "2": "GND"},
                  S, "hmi", mpn="TL3342F160QG", mfr="E-Switch", desc="Tactile switch 5.2x5.2 mm SMD, low profile",
                  why="Front-panel alarm acknowledge (master caution/warning reset)."))
R("R21", "10k", "+3V3", "HW_REV", S, "hmi", why="Hardware revision ID divider: rev A = 1.65 V.")
R("R22", "10k", "HW_REV", "GND", S, "hmi")
for ref, rref, net, color, r, mpn in (
        ("D6", "R23", "LED_RUN", "RUN green", "100", "150060GS75000"),
        ("D7", "R24", "LED_CAUTION", "CAUTION yellow", "1k", "150060YS75000"),
        ("D8", "R25", "LED_WARNING", "WARNING red", "1k", "150060RS75000"),
        ("D9", "R26", "LED_LOG", "LOG blue", "100", "150060BS75000")):
    R(rref, r, net, net + "_A", S, "hmi")
    TWO(ref, "Device:LED", color, "LED_SMD:LED_0603_1608Metric", "GND", net + "_A", S, "hmi",
        mpn=mpn, mfr="Wurth Elektronik", desc=f"LED {color} 0603",
        why="Annunciator colours follow cockpit convention: red warning, amber caution, green normal.")
IC("Q2", "Transistor_FET:BSS138", "BSS138", S, "hmi", {"G": "BUZZER", "S": "GND", "D": "BUZ_DRV"},
   mpn="BSS138", mfr="onsemi", desc="N-MOSFET 50 V 0.2 A, SOT-23", why="Low-side driver for piezo.")
R("R27", "100k", "BUZZER", "GND", S, "hmi")
R("R28", "1k", "V5_SYS", "BUZ_DRV", S, "hmi", why="Pull-up/discharge path for capacitive piezo element.")
TWO("BZ1", "Device:Buzzer", "CPT-9019S", "Buzzer_Beeper:Buzzer_CUI_CPT-9019S-SMT", "V5_SYS", "BUZ_DRV", S, "hmi",
    mpn="CPT-9019S-SMT-TR", mfr="CUI Devices (Same Sky)", desc="SMD piezo transducer (drive frequency per datasheet, firmware-configurable)",
    why="Audible master warning. Murata PKLCS1212E4001-R1 was rejected: last-time-buy 31 Mar 2027 announced.")
TP("TP7", "SPARE_PC14", S, "tp")
TP("TP8", "SPARE_PC15", S, "tp")

# ==========================================================================
# SHEET: afe
# ==========================================================================
S = "afe"
IC("U7", "Analog_ADC:ADS1220xPW", "ADS1220", S, "adc",
   {"SCLK": "SPI1_SCK", "~{CS}": "ADS_CS_N", "CLK": "GND", "DGND": "GND", "AVSS": "GND",
    "AIN3/REFN1": "AIN4_ADC", "AIN2": "AIN3_ADC", "REFN0": "GND", "REFP0": "VREF_EXC", "AIN1": "AIN2_ADC",
    "AIN0/REFP1": "AIN1_ADC", "AVDD": "5V_A", "DVDD": "+3V3", "~{DRDY}": "ADS_DRDY_N",
    "DOUT/~{DRDY}": "SPI1_MISO", "DIN": "SPI1_MOSI"},
   mpn="ADS1220IPWR", mfr="Texas Instruments", desc="24-bit delta-sigma ADC, 4 SE inputs, PGA, 2 kSPS, TSSOP-16",
   why="Ratiometric reference input (REFP0) lets the sensor excitation itself be the reference, cancelling excitation "
       "drift; digital filter with 50/60 Hz rejection; internal supply/reference monitors used for BIT.")
C("C41", "100nF", "5V_A", "GND", S, "adc")
C("C42", "100nF", "+3V3", "GND", S, "adc")
R("R30", "100", "5V_EXC", "VREF_EXC", S, "adc", why="Reference RC filter, fc = 1.6 kHz.")
C("C43", "1uF", "VREF_EXC", "GND", S, "adc")
C("C44", "100nF", "5V_EXC", "GND", S, "ain_exc", why="Excitation decoupling at the connector bank.")
for n in range(1, 5):
    j = f"J{9 + n}"
    sig, clamp, adc = f"AIN{n}_SIG", f"AIN{n}_CLP", f"AIN{n}_ADC"
    g = f"ain{n}"
    PARTS.append(Part(j, "Connector_Generic:Conn_01x03", f"AIN{n}",
                      "Connector_Phoenix_MC:PhoenixContact_MC_1,5_3-G-3.5_1x03_P3.50mm_Horizontal",
                      {"1": "5V_EXC", "2": sig, "3": "GND"}, S, g, mpn="1844223", mfr="Phoenix Contact",
                      desc="MC 1,5/3-G-3,5 pluggable header 3 pos 3.5 mm (plug MC 1,5/3-ST-3,5, 1840379)",
                      why="EXC / SIG / GND per channel: 3-wire ratiometric transducer or potentiometer simulator."))
    R(f"R{30 + 4 * n - 3}", "1M", sig, "GND", S, g, why="Open-input pull-down: open circuit reads ~0 -> OPEN fault (live-zero 0.5-4.5 V sensors).")
    TWO(f"D{10 + n}", "Device:D_TVS", "24V bidir", "Diode_SMD:D_SOD-323", sig, "GND", S, g,
        mpn="CDSOD323-T24C", mfr="Bourns", desc="ESD/TVS bidirectional 24 V standoff, SOD-323",
        why="ESD clamp at the connector that stays off for a +-24 V miswire (a 5 V TVS would be destroyed).")
    R(f"R{30 + 4 * n - 2}", "4.7k", sig, clamp, S, g, size="1206",
      why="Limits miswire current to ~4 mA at 24 V into the clamp. 1206 (0.25 W): a -24 V miswire puts about 0.12 W in it, above a 0603 rating (analysis F-01).")
    IC(f"D{20 + n}", "Diode:BAT54S", "BAT54S", S, g, {"A": "GND", "K": "5V_A", "COM": clamp},
       mpn="BAT54S,215", mfr="Nexperia", desc="Dual Schottky series, SOT-23",
       why="Schottky clamps (~0.3 V) hold the node inside the ADC's AVSS-0.3 / AVDD+0.3 V absolute limits.")
    R(f"R{30 + 4 * n - 1}", "1k", clamp, adc, S, g, why="Second stage limits current into ADC internal ESD diodes.")
    C(f"C{44 + n}", "10nF C0G", adc, "GND", S, g, why="Anti-alias (fc ~2.8 kHz with 5.7k) and charge reservoir for the sampling cap.")
for n, (u, cs, drdy, flt) in enumerate((("U8", "TC1_CS_N", "TC1_DRDY_N", "TC1_FAULT_N"),
                                        ("U9", "TC2_CS_N", "TC2_DRDY_N", "TC2_FAULT_N")), start=1):
    g = f"tc{n}"
    tp, tn = f"TC{n}_P", f"TC{n}_N"
    PARTS.append(Part(f"J{n + 7}", "Connector_Generic:Conn_01x02", f"TC{n} (K)",
                      "Connector_Phoenix_MC:PhoenixContact_MC_1,5_2-G-3.5_1x02_P3.50mm_Horizontal",
                      {"1": tp, "2": tn}, S, g, mpn="1844210", mfr="Phoenix Contact",
                      desc="MC 1,5/2-G-3,5 pluggable header 2 pos 3.5 mm (plug MC 1,5/2-ST-3,5, 1840366)",
                      why="Copper terminals adjacent to the MAX31856 so the cold junction is at chip temperature."))
    IC(u, "Sensor_Temperature:MAX31856", "MAX31856", S, g,
       {"AGND": "GND", "BIAS": tn, "T-": tn, "T+": tp, "AVDD": "3V3_A", "~{DRDY}": drdy, "DVDD": "+3V3",
        "~{CS}": cs, "SCK": "SPI1_SCK", "SDO": "SPI1_MISO", "SDI": "SPI1_MOSI", "~{FAULT}": flt, "DGND": "GND"},
       mpn="MAX31856MUD+", mfr="Analog Devices (Maxim)", desc="Precision thermocouple-to-digital, any type, TSSOP-14",
       why="Integrated cold-junction compensation, linearisation for K/J/N/R/S/T/E/B, open-thermocouple and "
           "over/under-voltage fault detection, input protection on T+/T-.")
    C(f"C{50 + 2 * n - 1}", "100nF", "3V3_A", "GND", S, g)
    C(f"C{50 + 2 * n}", "100nF", "+3V3", "GND", S, g)
    C(f"C{54 + n}", "100nF", tp, tn, S, g, why="Differential filter, 100 nF across T+/T- per MAX31856 datasheet application guidance.")
    C(f"C{56 + 2 * n - 1}", "10nF C0G", tp, "GND", S, g, why="Common-mode filter, 10 nF from each input to GND per datasheet.")
    C(f"C{56 + 2 * n}", "10nF C0G", tn, "GND", S, g, why="Common-mode filter.")
    TWO(f"D{30 + 2 * n - 1}", "Device:D_TVS", "24V bidir", "Diode_SMD:D_SOD-323", tp, "GND", S, g,
        mpn="CDSOD323-T24C", mfr="Bourns", desc="ESD/TVS bidirectional 24 V standoff, SOD-323",
        why="IEC ESD clamp; leakage at thermocouple-level voltage (mV) is negligible.")
    TWO(f"D{30 + 2 * n}", "Device:D_TVS", "24V bidir", "Diode_SMD:D_SOD-323", tn, "GND", S, g,
        mpn="CDSOD323-T24C", mfr="Bourns", desc="ESD/TVS bidirectional 24 V standoff, SOD-323", why="As above.")

# ==========================================================================
# SHEET: comms
# ==========================================================================
S = "comms"
IC("U10", "Interface_CAN_LIN:MCP2562-E-SN", "MCP2562FD", S, "can",
   {"TXD": "CAN_TX", "VSS": "GND", "VDD": "V5_SYS", "RXD": "CAN_RX", "Vio": "+3V3", "CANL": "CANL", "CANH": "CANH",
    "STBY": "CAN_STBY"}, mpn="MCP2562FD-E/SN", mfr="Microchip", desc="CAN FD transceiver, VIO pin, SOIC-8",
   why="5 V bus drive with 3.3 V logic via VIO; CAN FD capable; STBY pulled high so the node is silent until firmware runs.")
C("C64", "100nF", "V5_SYS", "GND", S, "can")
C("C61", "100nF", "+3V3", "GND", S, "can")
R("R50", "10k", "+3V3", "CAN_STBY", S, "can")
IC("D40", "Power_Protection:NUP2105L", "NUP2105L", S, "can", {"#1": "CANH", "#2": "CANL", "#3": "GND"},
   mpn="NUP2105LT1G", mfr="onsemi", desc="Dual-line CAN bus ESD/TVS, SOT-23", why="Purpose-built CAN bus protector.")
PARTS.append(Part("SW4", "Switch:SW_DIP_x02", "CAN TERM", "Button_Switch_SMD:SW_DIP_SPSTx02_Slide_6.7x6.64mm_W8.61mm_P2.54mm_LowProfile",
                  {"1": "CANH", "2": "CAN_TH", "3": "CANL", "4": "CAN_TL"}, S, "can", mpn="219-2MST", mfr="CTS",
                  desc="DIP switch 2 pos SMD, low profile, 6.7x6.64 mm body",
                  why="Both poles switch the split terminator, so the bus stays symmetric when off. "
                      "Footprint is the KiCad CTS 219 series land pattern (gull wing, 8.61 mm row span); "
                      "the earlier 9.78x7.26 mm footprint is the CTS 204 series with the same pads (BOM I-05)."))
R("R51", "60.4", "CAN_TH", "CAN_MID", S, "can", why="Split termination 2 x 60.4 Ohm = 120.8 Ohm.")
R("R52", "60.4", "CAN_MID", "CAN_TL", S, "can")
C("C62", "4.7nF C0G", "CAN_MID", "GND", S, "can", why="Common-mode filter of split termination.")
PARTS.append(Part("J5", "Connector_Generic:Conn_01x03", "CAN",
                  "Connector_Phoenix_MC:PhoenixContact_MC_1,5_3-G-3.5_1x03_P3.50mm_Horizontal",
                  {"1": "CANH", "2": "CANL", "3": "GND"}, S, "can", mpn="1844223", mfr="Phoenix Contact",
                  desc="MC 1,5/3-G-3,5 pluggable header 3 pos 3.5 mm", why="CAN_H / CAN_L / CAN_GND."))
IC("U11", "Memory_Flash:W25Q128JVS", "W25Q128JV", S, "flash",
   {"~{CS}": "FLASH_CS_N", "DO(IO1)": "SPI3_MISO", "IO2": "FLASH_WP_N", "GND": "GND", "DI(IO0)": "SPI3_MOSI",
    "CLK": "SPI3_SCK", "IO3": "FLASH_HOLD_N", "VCC": "+3V3"},
   mpn="W25Q128JVSIQ", mfr="Winbond", desc="128 Mbit SPI NOR flash, SOIC-8 208 mil",
   why="Soldered NOR (no connector to fret under vibration), deterministic page-program timing, 16 MB = "
       "~90 min of 100 Hz records.")
C("C63", "100nF", "+3V3", "GND", S, "flash")
R("R53", "10k", "+3V3", "FLASH_CS_N", S, "flash", why="Deselect during reset.")
R("R54", "10k", "+3V3", "FLASH_WP_N", S, "flash")
R("R55", "10k", "+3V3", "FLASH_HOLD_N", S, "flash")
PARTS.append(Part("J6", "Connector_Generic:Conn_01x08", "DISPLAY", "Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical",
                  {"1": "GND", "2": "+3V3", "3": "LCD_SCK", "4": "LCD_MOSI", "5": "LCD_CS_N", "6": "LCD_DC",
                   "7": "LCD_RST_N", "8": "LCD_BL"}, S, "display", mpn="TSW-108-07-G-S", mfr="Samtec",
                  desc="Header 1x8 2.54 mm", why="Cable to lid-mounted 2.0 in 240x320 ST7789 SPI module."))
R("R56", "33", "LCD_SCK_MCU", "LCD_SCK", S, "display", why="Source termination for the off-board cable (edge-rate control).")
R("R57", "33", "LCD_MOSI_MCU", "LCD_MOSI", S, "display")
IC("Q3", "Transistor_FET:AO3401A", "AO3401A", S, "display", {"G": "LCD_BL_N", "S": "+3V3", "D": "LCD_BL"},
   mpn="AO3401A", mfr="Alpha & Omega", desc="P-MOSFET -30 V, SOT-23", why="High-side PWM backlight switch.")
R("R58", "10k", "+3V3", "LCD_BL_N", S, "display", why="Backlight off by default.")
PARTS.append(Part("J7", "Connector_Generic:Conn_01x04", "QWIIC", "Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal",
                  {"1": "GND", "2": "+3V3", "3": "I2C_SDA", "4": "I2C_SCL"}, S, "i2c", mpn="SM04B-SRSS-TB(LF)(SN)",
                  mfr="JST", desc="JST SH 4-pin (Qwiic/STEMMA QT pinout)",
                  why="Expansion: e.g. IMU for vibration, barometer, extra INA226."))
R("R59", "2.2k", "+3V3", "I2C_SDA", S, "i2c", why="I2C pull-ups sized for 400 kHz with ~100 pF bus.")
R("R60", "2.2k", "+3V3", "I2C_SCL", S, "i2c")

# Mechanical
for i in range(1, 5):
    PARTS.append(Part(f"H{i}", "Mechanical:MountingHole_Pad", "M3", "MountingHole:MountingHole_3.2mm_M3_Pad_Via",
                      {"1": "GND"}, "comms", "mech", mpn="", mfr="", desc="M3 mounting hole, plated, GND",
                      why="Mounts to enclosure bosses; plated to GND for ESD discharge path."))
for i in range(1, 4):
    PARTS.append(Part(f"FID{i}", "Mechanical:Fiducial", "Fiducial", "Fiducial:Fiducial_1mm_Mask2mm", {}, "comms", "mech",
                      desc="Global fiducial", why="Pick-and-place vision alignment."))


# --------------------------------------------------------------------------
def nets() -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {}
    for p in PARTS:
        for num, net in p.pins.items():
            if net is not None:
                out.setdefault(net, []).append((p.ref, num))
    return out


def by_ref() -> dict[str, Part]:
    return {p.ref: p for p in PARTS}


if __name__ == "__main__":
    ns = nets()
    print(f"{len(PARTS)} parts, {len(ns)} nets")
    for k in sorted(ns):
        print(f"{k:16s} {len(ns[k]):3d}  {' '.join(r + '.' + n for r, n in ns[k][:8])}")
