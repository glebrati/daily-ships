#!/usr/bin/env python3
"""JLCPCB assembly sourcing for REMS-DAQ-01.

SOURCING maps every purchased design MPN to the LCSC code that goes into the
JLCPCB assembly BOM. The codes were read from the JLCPCB parts library search
API on 2026-12-09 (stock figures below are that snapshot). Each entry says
whether the code is:

  exact       the design MPN itself
  packaging   the same part in another packaging (tape and reel suffix)
  substitute  a different MPN, chosen because the design MPN had no stock;
              the note says why it is equivalent for this board

Before ordering, re-read the live stock for the number of boards you will
have assembled (stock changes every day):

    python3 jlcpcb.py --check 2

It exits with status 1 if a line is short. Only the JLCPCB parts search API is
called (jlcpcb.com); nothing is ordered.
"""

import argparse
import json
import sys
import time
import urllib.request

SNAPSHOT = "2026-12-09"
API = "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList"


def _e(lcsc, kind, stock, lib="extended", mpn="", mfr="", note=""):
    return dict(lcsc=lcsc, kind=kind, stock=stock, lib=lib, mpn=mpn, mfr=mfr, note=note)


# design MPN -> sourcing entry (stock = JLCPCB stock seen on SNAPSHOT)
SOURCING = {
    # ICs
    "STM32G474RET6": _e("C529413", "substitute", 870, mpn="STM32G474RBT6", mfr="STMicroelectronics",
                        note="STM32G474RET6 (C521608) and RET3, RCT6 had zero stock at JLCPCB and LCSC. STM32G474RBT6 is "
                             "the same device with 128 KB flash: same datasheet (DS12288), same LQFP-64 pinout, same "
                             "128 KB SRAM. The firmware uses 39 KB of flash and the linker script is set to 128 KB."),
    "MAX31856MUD+": _e("C2653162", "packaging", 9606, mpn="MAX31856MUD+T", mfr="Analog Devices (Maxim)",
                       note="+T is tape and reel; the tube code C116632 had 165."),
    "ADS1220IPWR": _e("C48263", "exact", 13566),
    "INA226AIDGSR": _e("C49851", "exact", 33589),
    "MCP2562FD-E/SN": _e("C124016", "exact", 1265),
    "W25Q128JVSIQ": _e("C97521", "exact", 72418, lib="basic"),
    "AP63200WU-7": _e("C2071868", "exact", 2324),
    "AP7361C-33E-13": _e("C500795", "exact", 5,
                         note="LOW STOCK (5 seen). No pin compatible replacement was found at JLCPCB: the AP7361C-33E "
                              "pinout is IN, GND (tab), OUT, while the common 1117 type parts are GND, OUT (tab), IN. If "
                              "stock is short when ordering, leave U2 unplaced and hand solder it (SOT-223, easy), "
                              "bought from DigiKey or Mouser."),
    "TPS2051CDBVR": _e("C129581", "exact", 24329),
    "USBLC6-2SC6": _e("C7519", "exact", 3597),
    "NUP2105LT1G": _e("C14486", "exact", 76182),
    "X322516MLB4SI": _e("C13738", "exact", 418902, lib="basic"),
    # discretes
    "AO3401A": _e("C15127", "exact", 783151, lib="basic"),
    "BSS138": _e("C52895", "exact", 58416),
    "SMBJ24CA": _e("C133667", "substitute", 7521, mpn="SMBJ24CA-TR", mfr="STMicroelectronics",
                   note="The Littelfuse code (C83268) had 4. SMBJ24CA is a JEDEC type: 24 V standoff, bidirectional, "
                        "600 W, SMB; the ST part has the same ratings."),
    "BZT52C10-7-F": _e("C155227", "exact", 120284),
    "PMEG4030ER": _e("C389355", "exact", 15055, mpn="PMEG4030ER,115", note="Nexperia orderable code of the type."),
    "CDSOD323-T24C": _e("C913279", "exact", 4331),
    "BAT54S,215": _e("C47546", "exact", 499882),
    "150060GS75000": _e("C5252984", "exact", 8242),
    "150060YS75000": _e("C6784997", "exact", 4223),
    "150060RS75000": _e("C3030991", "exact", 3553),
    "150060BS75000": _e("C5197644", "exact", 6007),
    "MF-MSMF050/60X-2": _e("C87383", "substitute", 2487, mpn="1812L050/60MR", mfr="Littelfuse",
                           note="No JLCPCB listing for the Bourns code. Littelfuse 1812L050/60: 0.50 A hold, 1.00 A "
                                "trip, 60 V, 10 A max, R 0.15 Ohm min and 1.0 Ohm max after trip (Littelfuse 1812L "
                                "datasheet), the same ratings as the Bourns part and the same 1812 land."),
    "MF-NSMF050-2": _e("C75464", "exact", 26687),
    "BLM18PG221SN1D": _e("C80165", "exact", 67423),
    "XAL4030-682MEC": _e("C3040663", "exact", 1940),
    "CPT-9019S-SMT-TR": _e("C95163", "exact", 335),
    # capacitors
    "EEE-FK1H470XP": _e("C168842", "exact", 11091),
    "GRM32ER71H106KA12L": _e("C77102", "exact", 117930),
    "CL10B104KB8NNNC": _e("C1591", "exact", 1485357),
    "CL21A226MAQNNNE": _e("C45783", "exact", 4487146, lib="basic",
                          note="Listed obsolete at DigiKey and Mouser but stocked by JLCPCB as a basic part."),
    "CL21A106KAYNNNE": _e("C15850", "exact", 9133887, lib="basic"),
    "CL10B105KA8NNNC": _e("C29936", "exact", 5271876),
    "CL21A475KAQNNNE": _e("C1779", "exact", 2081975, lib="basic"),
    "GRM1885C1H8R2CA01D": _e("C71660", "exact", 6593),
    "1206B472K202NT": _e("C41017", "exact", 51303),
    "GRM1885C1H101JA01D": _e("C71664", "exact", 146426),
    "GRM1885C1H103JA01D": _e("C85973", "exact", 287434),
    "GRM1885C1H472JA01D": _e("C85980", "exact", 129400),
    # resistors
    "WSL1206R0500FEA": _e("C844686", "exact", 7416),
    "RC1206FR-074K7L": _e("C137262", "exact", 388726),
    "RC0603FR-0747KL": _e("C105579", "exact", 10247574),
    "RC0603FR-07100KL": _e("C14675", "exact", 8107535),
    "RC0603FR-0722KL": _e("C114065", "exact", 825997),
    "RC0603FR-07169KL": _e("C137791", "exact", 26839),
    "RC0603FR-0730KL": _e("C100001", "exact", 329322),
    "RC0603FR-0710KL": _e("C98220", "exact", 8813451),
    "RC0603FR-07100RL": _e("C105588", "exact", 6803690),
    "RC0603FR-075K1L": _e("C105580", "exact", 4712482),
    "RC0603FR-071ML": _e("C105578", "exact", 3397740),
    "RC0603FR-0733KL": _e("C126359", "exact", 1289629),
    "RC0603FR-071KL": _e("C22548", "exact", 11104640),
    "RC0603FR-0760R4L": _e("C245987", "exact", 13914),
    "RC0603FR-0733RL": _e("C108661", "exact", 2448821),
    "RC0603FR-072K2L": _e("C114662", "exact", 3357577),
    # switches
    "TL3342F160QG": _e("C2886894", "substitute", 3996, mpn="TL3342F260QG", mfr="E-Switch",
                       note="TL3342F160QG had zero stock. F260 is the same E-Switch TL3342 switch with 260 gf "
                            "instead of 160 gf actuation force (E-Switch TL3342 datasheet), same footprint."),
    "219-2MST": _e("C2961978", "packaging", 1887, mpn="219-2MSTR", mfr="CTS",
                   note="R is tape and reel (CTS ordering code); the tube code C314502 had 25."),
    # connectors and test points
    "1757242": _e("C90074", "exact", 2730),
    "1844223": _e("C3580576", "exact", 958),
    "1844210": _e("C3584780", "exact", 583),
    "FTSH-105-01-F-DV-K": _e("C5182377", "packaging", 411, mpn="FTSH-105-01-F-DV-K-TR", mfr="Samtec",
                             note="TR is tape and reel; the tube code C5382952 had zero."),
    "TSW-103-07-G-S": _e("C3335811", "exact", 3441),
    "TSW-108-07-G-S": _e("C3335496", "exact", 92),
    "TYPE-C-31-M-12": _e("C165948", "exact", 211864),
    "SM04B-SRSS-TB(LF)(SN)": _e("C160404", "exact", 35150),
    "5015": _e("C2906768", "exact", 27356),
}


# ---------------------------------------------------------------------------
# Economy assembly variant: REMS-DAQ-01_JLCPCB_BOM_eco.csv and _CPL_eco.csv.
# JLCPCB charges a loading fee for every distinct "extended" part (about 3 USD
# each when this was written; the quote shows it as the extended components
# fee). With 60 distinct extended parts that fee is the largest single line
# of a small order. The variant changes no design value: it only
#   * uses a JLCPCB basic part where one exists with the same value, package
#     and ratings (read from the JLCPCB parts API on ECO_SNAPSHOT), and
#   * leaves a few parts off the machine assembly, to be soldered by hand.
# ---------------------------------------------------------------------------
ECO_SNAPSHOT = "2026-12-10"

# design MPN -> JLCPCB basic part with identical value, package and ratings
BASIC_EQUIV = {
    "CL10B104KB8NNNC": _e("C14663", "substitute", 36267836, lib="basic", mpn="CC0603KRX7R9BB104", mfr="YAGEO",
                          note="100 nF, 50 V, X7R, 10 %, 0603: same ratings as the design part."),
    "GRM1885C1H101JA01D": _e("C14858", "substitute", 3867255, lib="basic", mpn="CL10C101JB8NNNC", mfr="Samsung",
                             note="100 pF, 50 V, C0G, 5 %, 0603: same ratings as the design part."),
    "150060RS75000": _e("C2286", "substitute", 9823675, lib="basic", mpn="KT-0603R", mfr="Hubei KENTO",
                        note="Red 0603 LED, 615 to 630 nm, Vf 1.8 to 2.4 V: same colour, package and drive."),
}
for _mpn, _lcsc, _stock, _sub, _val, _pw in (
        ("RC0603FR-0747KL", "C25819", 4069843, "0603WAF4702T5E", "47 kOhm", "0.1 W"),
        ("RC0603FR-07100KL", "C25803", 18518654, "0603WAF1003T5E", "100 kOhm", "0.1 W"),
        ("RC0603FR-0722KL", "C31850", 1624088, "0603WAF2202T5E", "22 kOhm", "0.1 W"),
        ("RC0603FR-0730KL", "C22984", 1672101, "0603WAF3002T5E", "30 kOhm", "0.1 W"),
        ("RC0603FR-0710KL", "C25804", 47393572, "0603WAF1002T5E", "10 kOhm", "0.1 W"),
        ("RC0603FR-07100RL", "C22775", 12187688, "0603WAF1000T5E", "100 Ohm", "0.1 W"),
        ("RC0603FR-075K1L", "C23186", 14291632, "0603WAF5101T5E", "5.1 kOhm", "0.1 W"),
        ("RC0603FR-071ML", "C22935", 4910787, "0603WAF1004T5E", "1 MOhm", "0.1 W"),
        ("RC0603FR-0733KL", "C4216", 2174246, "0603WAF3302T5E", "33 kOhm", "0.1 W"),
        ("RC0603FR-071KL", "C21190", 36343841, "0603WAF1001T5E", "1 kOhm", "0.1 W"),
        ("RC0603FR-0733RL", "C23140", 3875689, "0603WAF330JT5E", "33 Ohm", "0.1 W"),
        ("RC0603FR-072K2L", "C4190", 4608150, "0603WAF2201T5E", "2.2 kOhm", "0.1 W"),
        ("RC1206FR-074K7L", "C17936", 1881418, "1206W4F4701T5E", "4.7 kOhm", "0.25 W, 200 V")):
    BASIC_EQUIV[_mpn] = _e(_lcsc, "substitute", _stock, lib="basic", mpn=_sub, mfr="UNI-ROYAL",
                           note=f"{_val}, 1 %, {_pw}, 100 ppm/K thick film, same package: same ratings as the "
                                f"design part.")

# references left off the economy assembly, to solder by hand
_THT = "through hole connector, the easiest joints on the board; leaving it off avoids the through hole assembly charges"
ECO_HAND = {
    "U2": "0 in stock at JLCPCB on 2026-12-10 (BOM issue I-22); SOT-223, easy to hand solder",
    "J7": "Qwiic expansion connector, optional (no firmware function needs it); JLCPCB minimum order is 43 pieces",
    **{r: _THT for r in ("J1", "J3", "J5", "J6", "J8", "J9", "J10", "J11", "J12", "J13")},
}


def eco_source(mpn: str):
    """Sourcing entry used by the economy variant for a design MPN."""
    return BASIC_EQUIV.get(mpn) or SOURCING.get(mpn)


def lcsc_for(mpn: str) -> str:
    e = SOURCING.get(mpn)
    return e["lcsc"] if e else ""


def exact_code(mpn: str) -> str:
    """LCSC code whose listing is this exact MPN (or the same part in other packaging)."""
    e = SOURCING.get(mpn)
    return e["lcsc"] if e and e["kind"] in ("exact", "packaging") else ""


def _search(keyword):
    body = json.dumps({"keyword": keyword, "currentPage": 1, "pageSize": 20}).encode()
    req = urllib.request.Request(API, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    return ((d.get("data") or {}).get("componentPageInfo") or {}).get("list") or []


def check(boards: int, qty_by_mpn: dict) -> int:
    short = 0
    print(f"Live JLCPCB stock for {boards} assembled board(s); snapshot in this file is {SNAPSHOT}")
    print(f"{'LCSC':10} {'need':>6} {'stock':>9}  {'type':8} MPN")
    for mpn, qty in sorted(qty_by_mpn.items()):
        e = SOURCING.get(mpn)
        if not e:
            print(f"{'?':10} {'':>6} {'':>9}  {'':8} {mpn}  NO SOURCING ENTRY")
            short += 1
            continue
        want = qty * boards
        found = None
        for attempt in range(3):
            try:
                for it in _search(e["lcsc"]):
                    if it.get("componentCode") == e["lcsc"]:
                        found = it
                break
            except Exception:
                time.sleep(2 * (attempt + 1))
        if found is None:
            print(f"{e['lcsc']:10} {want:>6} {'?':>9}  {'':8} {mpn}  NOT FOUND (check by hand)")
            short += 1
            continue
        stock = int(found.get("stockCount") or 0)
        need = want + int(found.get("lossNumber") or 0)
        flag = "" if stock >= need else "  SHORT"
        short += 1 if flag else 0
        lib = "basic" if found.get("componentLibraryType") == "base" else "extended"
        print(f"{e['lcsc']:10} {need:>6} {stock:>9}  {lib:8} {e['mpn'] or mpn}{flag}")
        time.sleep(0.3)
    print("RESULT:", "all lines in stock" if not short else f"{short} line(s) short or unknown")
    return 1 if short else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", type=int, metavar="BOARDS", help="read live stock for this many boards")
    a = ap.parse_args()
    if a.check is None:
        ap.print_help()
        return 0
    sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__file__), "..", "gen"))
    import design  # noqa: E402
    qty = {}
    for p in design.PARTS:
        if p.mpn and not p.dnp:
            qty[p.mpn] = qty.get(p.mpn, 0) + 1
    return check(a.check, qty)


if __name__ == "__main__":
    sys.exit(main())
