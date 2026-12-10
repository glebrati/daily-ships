"""REMS-DAQ-01 component data table for the BOM generator.

One entry per manufacturer part number (MPN) used in hardware/gen/design.py,
plus the off-board bench kit, the PCB fabrication estimate and the curated
issue list. gen_bom.py joins this table with design.py; nothing here changes
the design.

Honesty policy (see README.md):
  * A spec is only stated as confirmed when it was seen in this session:
    the lead's verified fact list (datasheet extracts), or a web search
    result snippet from a distributor or manufacturer page (2026-12-09).
    Everything else is written as "unverified" or "decoded from MPN".
  * Prices are indicative snapshots with a named source. Cached distributor
    snippets have unknown capture dates; they are labelled "seen 2026-12-09".
    Where no price was seen, the value is an "estimate" for the part class.
    Qty 100 prices are "model" values (qty 10 price times a stated factor)
    unless a tier price was seen.
  * LCSC part numbers are filled only when the LCSC (or JLCPCB mirror)
    listing for that exact MPN was seen in a search result.

Verified column meaning, per line:
  Y        key specs confirmed AND the MPN as written in design.py was seen
           as a real, listed part.
  partial  some specs confirmed, or the specs are confirmed but an open
           point remains (orderable suffix, package vs footprint, lifecycle,
           conflicting listings).
  N        nothing confirmed in this session (values come from design.py and
           MPN decoding only).
"""
from __future__ import annotations

import re

import jlcpcb

SNAPSHOT_DATE = "2026-12-09"

# --------------------------------------------------------------------------
# Source labels (kept short; the README explains them)
# --------------------------------------------------------------------------
LEAD = "verified (lead research, datasheet extracts)"
LEADP = "DigiKey qty 10, lead snapshot 2026-12, indicative"
SEEN = "search snippet seen 2026-12-09"
DS = "datasheet read 2026-12-09 (manufacturer PDF from the LCSC datasheet server)"
EST = "estimate for the part class (no price seen for this MPN)"

# Model factors for qty 100 when no tier price was seen.
MODEL_FACTOR_PASSIVE = 0.40   # chip resistors, MLCCs, ferrite beads
MODEL_FACTOR_OTHER = 0.75     # semiconductors, connectors, electromechanical
PASSIVE_CATEGORIES = {"Resistor", "Capacitor", "Ferrite bead"}

# Buy rule for the 5-board prototype build: chip passives are bought at
# least 10 per line (the qty 10 price tier assumes 10 pieces).
MIN_BUY_PASSIVE = 10


def search_links(mpn: str) -> dict:
    """Distributor SEARCH urls. A search url does not claim a product page."""
    from urllib.parse import quote
    q = quote(mpn, safe="")
    return {
        "digikey": f"https://www.digikey.com/en/products/result?keywords={q}",
        "mouser": f"https://www.mouser.com/c/?q={q}",
        "lcsc": f"https://www.lcsc.com/search?q={q}",
    }


# --------------------------------------------------------------------------
# Per-MPN table
# --------------------------------------------------------------------------
# Fields:
#   category, package, key_specs, verified, spec_src, lifecycle,
#   p10, p10_src, p100 (None = model), p100_src, lcsc, lcsc_src,
#   alternates, why (MPN level selection reason, used with design.py why)
DB: dict[str, dict] = {}


def add(mpn, **kw):
    kw.setdefault("p100", None)
    kw.setdefault("p100_src", "")
    kw.setdefault("lcsc", "")
    kw.setdefault("lcsc_src", "")
    kw.setdefault("alternates", "")
    kw.setdefault("why", "")
    kw.setdefault("lifecycle", "not checked in this session")
    DB[mpn] = kw


# ---------------- ICs ----------------
add("STM32G474RET6", category="IC, MCU",
    package="LQFP-64 10x10 mm",
    key_specs="Arm Cortex-M4 with FPU, 170 MHz, 512 KB flash, 128 KB SRAM, LQFP-64 10x10 mm",
    verified="Y",
    spec_src="Core, clock, SRAM and package seen on LCSC C521608 listing; 512 KB flash on RS and DigiKey listings; ST product page marked Active (search 2026-12-09).",
    lifecycle="Active (ST product page, seen 2026-12-09)",
    p10=8.31, p10_src=LEADP + " (range 7.03..8.31, upper value used); LCSC 1+ USD 5.57..6.08 seen 2026-12-09",
    lcsc="C521608", lcsc_src=SEEN + " (LCSC product page C521608)",
    alternates="STM32G474RBT6 (128 KB flash, same DS12288 datasheet, pinout and 128 KB SRAM; JLCPCB C529413, 870 in stock 2026-12-09) is used for JLCPCB assembly because RET6, RET3 and RCT6 had no stock; the firmware needs 39 KB of flash and links for 128 KB.")

add("MAX31856MUD+", category="IC, thermocouple converter",
    package="TSSOP-14",
    key_specs="Any type thermocouple to digital, CJ accuracy +/-0.7 degC (-20..85 degC), 0.0078125 degC resolution, +/-45 V input protection, BIAS to T- typical, supply 3.0..3.6 V, TSSOP-14",
    verified="Y",
    spec_src=LEAD + "; TSSOP-14 and 3..3.6 V also on LCSC C116632 listing.",
    lifecycle="Listed by ADI product page and distributors (seen); no EOL notice seen",
    p10=11.49, p10_src=LEADP + "; aggregator qty 1 USD 5.56 seen 2026-12-09 (not authorised, ignored)",
    lcsc="C116632", lcsc_src=SEEN + " (LCSC product page C116632)",
    alternates="MAX31856MUD+T (tape and reel of the same part, LCSC C2653162 seen). Functional fallback MAX31855 family is K-only/fixed type (unverified, needs firmware and pinout change).")

add("ADS1220IPWR", category="IC, ADC",
    package="TSSOP-16",
    key_specs="24 bit delta-sigma, 4 single ended inputs, PGA, external reference 0.75 V..AVDD, 20..1000 SPS normal mode (2 kSPS turbo per TI title), TSSOP-16",
    verified="Y",
    spec_src=LEAD + "; TSSOP-16 on LCSC C48263; '24-bit, 2-kSPS, four-channel' on TI product page title.",
    lifecycle="Active per TI product page title and distributor stock (seen)",
    p10=7.20, p10_src=LEADP + "; LCSC 1 pc USD 1.90..2.03 seen 2026-12-09 (large spread, recheck)",
    lcsc="C48263", lcsc_src=SEEN + " (LCSC product page C48263)",
    alternates="ADS1220IPW (tube packaging; LCSC C1542855 per third-party page, unverified). ADS122C04 (I2C variant, unverified, needs bus change).")

add("INA226AIDGSR", category="IC, power monitor",
    package="VSSOP-10 (DGS)",
    key_specs="36 V bus, 16 bit, I2C current/voltage/power monitor with alert, VSSOP-10",
    verified="Y",
    spec_src=LEAD + "; TI part page lists INA226AIDGSR ACTIVE, 10-pin DGS package.",
    lifecycle="Active (TI part details page, seen)",
    p10=2.39, p10_src=LEADP + "; LCSC 1 pc USD 0.60..0.96 seen 2026-12-09",
    lcsc="C49851", lcsc_src=SEEN + " (LCSC product page C49851)",
    alternates="INA226AQDGSRQ1 (automotive grade, LCSC C2653835 seen, drop-in assumed from family, unverified).")

add("MCP2562FD-E/SN", category="IC, CAN FD transceiver",
    package="SOIC-8",
    key_specs="CAN FD transceiver, VDD 4.5..5.5 V, VIO 1.8..5.5 V, +/-58 V bus fault, SOIC-8",
    verified="Y",
    spec_src=LEAD + "; SOIC-8 and 4.5..5.5 V on LCSC C124016 listing; Microchip page: In Production.",
    lifecycle="In Production (Microchip product page, seen)",
    p10=1.29, p10_src=LEADP + "; LCSC 1 pc USD 1.12..1.71 seen 2026-12-09",
    lcsc="C124016", lcsc_src=SEEN + " (LCSC product page C124016)",
    alternates="MCP2562FDT-E/SN (tape and reel, LCSC C511335 seen). Do not substitute MCP2562-E/SN (classic CAN, 1 Mbps, LCSC C53609).")

add("W25Q128JVSIQ", category="IC, NOR flash",
    package="SOIC-8 208 mil",
    key_specs="128 Mbit SPI NOR, 2.7..3.6 V, 100k program/erase cycles, SOIC-8 208 mil, up to 133 MHz (LCSC)",
    verified="Y",
    spec_src=LEAD + "; SOIC-8 208 mil and 133 MHz on LCSC C97521 listing.",
    lifecycle="Listed in stock at LCSC (seen); no EOL notice seen",
    p10=5.58, p10_src=LEADP + "; LCSC 1 pc USD 1.66 seen 2026-12-09",
    lcsc="C97521", lcsc_src=SEEN + " (LCSC product page C97521, reel; tube listing C113767)",
    alternates="Same MPN tube listing LCSC C113767. Second source 128 Mbit SOIC-8 208 mil parts exist (for example ISSI IS25LP128); unverified, check command set.")

add("AP63200WU-7", category="IC, buck regulator",
    package="TSOT-23-6",
    key_specs="Synchronous buck, VIN 3.8..32 V (abs max 35 V), VFB 0.8 V, 500 kHz, 2 A, TSOT-23-6",
    verified="Y",
    spec_src=LEAD + "; TSOT-23-6 adjustable 2 A on DigiKey and LCSC C2071868 listings.",
    lifecycle="Listed in stock at LCSC (seen)",
    p10=0.76, p10_src=LEADP + " (range 0.61..0.76, upper used); LCSC from USD 0.318 seen 2026-12-09",
    lcsc="C2071868", lcsc_src=SEEN + " (LCSC product page C2071868)",
    alternates="AP63300WU-7 (3 A sibling, LCSC C2158012 seen; pin and compensation equivalence unverified). AP63200QWU-7 (automotive, DigiKey listing seen, specs unverified).")

add("AP7361C-33E-13", category="IC, LDO",
    package="SOT-223",
    key_specs="1 A LDO, 3.3 V fixed, dropout 360 mV at 1 A, Cout >= 2.2 uF, theta JA 110 degC/W (package specific), VIN 2.2..6 V (distributor), SOT-223",
    verified="Y",
    spec_src=LEAD + "; SOT-223 3.3 V 1 A on LCSC C500795 and DigiKey listings; 2.2..6 V input from a distributor listing.",
    lifecycle="Listed; Future Electronics showed 0 stock and 44 week lead time (seen), LCSC had stock",
    p10=0.37, p10_src=LEADP + " (range 0.33..0.37, upper used); LCSC 5+ USD 0.3758 seen 2026-12-09",
    lcsc="C500795", lcsc_src=SEEN + " (LCSC product image/datasheet page C500795)",
    alternates="AP7361-33E-13 (older non-C version, RS listing seen, specs unverified). AP7361C-33ER-13 exists on DigiKey (seen); pinout of the R variant unverified, do not assume drop-in.")

add("TPS2051CDBVR", category="IC, power switch",
    package="SOT-23-5",
    key_specs="Current limited power switch, VIN 4.5..5.5 V, 0.5 A continuous, current limit 0.65..1.05 A, about 97 mOhm, fault flag, SOT-23-5",
    verified="Y",
    spec_src=LEAD + "; SOT-23-5 and 500 mA on DigiKey and LCSC C129581 listings.",
    lifecycle="Listed in stock at LCSC (seen)",
    p10=0.45, p10_src=LEADP + "; LCSC from USD 0.2206 seen 2026-12-09",
    lcsc="C129581", lcsc_src=SEEN + " (LCSC product page C129581, TI brand; a TECH PUBLIC part with the same MPN is C23380928, not used)",
    alternates="TPS2051CDBVT (small reel of the same part, LCSC C544398 seen). TPS2051BDBVR (older B version, LCSC C24593 seen; limit and timing differences unverified).")

add("USBLC6-2SC6", category="IC, ESD protection",
    package="SOT-23-6",
    key_specs="2 line USB ESD array plus VBUS, 5.25 V standoff, 17 V clamp, IEC 61000-4-2 level 4 (15 kV air, 8 kV contact), SOT-23-6",
    verified="Y",
    spec_src="ST product page (Active, SOT23-6L, IEC 61000-4-2 level 4) and LCSC C7519 listing (5.25 V standoff, 17 V clamp), search 2026-12-09.",
    lifecycle="Active (ST product page, seen)",
    p10=0.33, p10_src=LEADP + " (range 0.24..0.33, upper used); LCSC 5+ USD 0.10..0.11 seen 2026-12-09",
    lcsc="C7519", lcsc_src=SEEN + " (LCSC product page C7519)",
    alternates="USBLC6-2SC6Y (automotive grade, ST page seen).")

add("NUP2105LT1G", category="Diode, CAN bus TVS",
    package="SOT-23",
    key_specs="Dual line bidirectional CAN bus protector, SOT-23, clamp 44 V (LCSC), 30 pF (Future Electronics)",
    verified="Y",
    spec_src="LCSC C14486 listing (SOT-23, 44 V clamp) and Future Electronics listing (dual line CAN bus protector, 30 pF), search 2026-12-09.",
    lifecycle="Listed in stock at LCSC (seen)",
    p10=0.27, p10_src=LEADP + "; LCSC 5+ USD 0.10..0.14 seen 2026-12-09",
    lcsc="C14486", lcsc_src=SEEN + " (LCSC product page C14486)",
    alternates="SZNUP2105LT1G (automotive grade, LCSC C233494 seen).")

# ---------------- Discretes ----------------
add("AO3401A", category="Transistor, P-MOSFET",
    package="SOT-23",
    key_specs="P-MOSFET -30 V, Vgs +/-12 V, RDS(on) < 60 mOhm at Vgs -4.5 V, about 4 A, SOT-23",
    verified="Y",
    spec_src=LEAD + "; 30 V, 4 A, 60 mOhm at 4.5 V on LCSC C15127 listing.",
    lifecycle="One cached LCSC page says 'not recommended for new designs' (seen 2026-12-09); confirm with AOS",
    p10=0.06, p10_src="LCSC, about USD 0.03..0.06, MOQ 10, " + SEEN,
    lcsc="C15127", lcsc_src=SEEN + " (LCSC product page C15127, AOS original; other brands sell the same MPN)",
    alternates="Same MPN from second-source makers on LCSC (for example UMW C347476); specs differ slightly, check Vgs(th) and RDS(on) before use.")

add("BSS138", category="Transistor, N-MOSFET",
    package="SOT-23",
    key_specs="N-MOSFET 50 V, 220 mA, logic level, SOT-23",
    verified="Y",
    spec_src="onsemi BSS138 product page (50 V, 220 mA, SOT-23, active family) and LCSC C52895 listing, search 2026-12-09.",
    lifecycle="Active family per onsemi page; BSS138-T suffix shown obsolete there",
    p10=0.12, p10_src=EST,
    lcsc="C52895", lcsc_src=SEEN + " (LCSC page 'MOSFETs_onsemi-BSS138_C52895')",
    alternates="BSS138-G (onsemi, LCSC C890264 seen). Do not substitute BSS138K without checking (different RDS(on) and Vgs(th)).")

add("SMBJ24CA", category="Diode, TVS",
    package="SMB (DO-214AA)",
    key_specs="600 W bidirectional TVS, Vrwm 24 V, Vbr 26.7..29.5 V, Vc 38.9 V at Ipp 15.5 A, SMB",
    verified="Y",
    spec_src=LEAD + "; Vc 38.9 V, Ipp 15.5 A, SMB on LCSC C83268 listing.",
    lifecycle="Listed in stock at LCSC (seen)",
    p10=0.38, p10_src=LEADP + " (range 0.35..0.38, upper used); LCSC 5+ USD 0.087..0.098 seen 2026-12-09",
    lcsc="C83268", lcsc_src=SEEN + " (LCSC product page C83268, Littelfuse brand)",
    alternates="SMBJ24CA from other makers exists (for example LRC, JLCPCB C2932919 seen); confirm ratings per maker.")

add("BZT52C10-7-F", category="Diode, Zener",
    package="SOD-123",
    key_specs="Zener 10 V, SOD-123, 500 mW (DigiKey) or 370 mW (LCSC): listings conflict",
    verified="partial",
    spec_src="10 V and SOD-123 seen on DigiKey, element14 and LCSC C155227 listings; power rating conflicts between listings (500 mW vs 370 mW). Not critical here (about 0.3 mA bias).",
    lifecycle="Listed in stock at LCSC (seen)",
    p10=0.0431, p10_src="LCSC 10+ tier USD 0.0431, " + SEEN,
    p100=0.0431, p100_src="LCSC 10+ tier used as upper bound, " + SEEN,
    lcsc="C155227", lcsc_src=SEEN + " (LCSC product page C155227)",
    alternates="Any 10 V SOD-123 Zener of at least 300 mW (unverified examples not listed).")

add("PMEG4030ER", category="Diode, Schottky",
    package="SOD123W (Nexperia); design footprint Diode_SMD:Nexperia_CFP3_SOD-123W (KiCad stock, references the Nexperia SOD123W outline)",
    key_specs="Schottky 40 V, 3 A, Vf 380 mV at 1 A, SOD123W",
    verified="partial",
    spec_src=LEAD + " for 40 V / 3 A / 380 mV; Nexperia orderable parts page: package SOD123W, orderable code PMEG4030ER,115, /8X variant discontinued. Footprint changed to Nexperia_CFP3_SOD-123W after this check (I-03 closed); order as PMEG4030ER,115.",
    lifecycle="Active as PMEG4030ER,115 (Nexperia page, seen); PMEG4030ER/8X discontinued",
    p10=0.35, p10_src=EST,
    lcsc="C389355", lcsc_src=SEEN + " (LCSC product page C389355 is PMEG4030ER,115, the active orderable code of this type)",
    alternates="PMEG4030ER-QX (LCSC C5709679 seen, AEC-Q variant assumed from suffix, unverified). PMEG40T30ER (Nexperia page seen, specs unverified).")

add("CDSOD323-T24C", category="Diode, ESD/TVS",
    package="SOD-323",
    key_specs="Bidirectional TVS, 24 V standoff, 3 pF (lead) / 1 pF (Ciiva listing), clamp 56 V (LCSC), 350 W, SOD-323",
    verified="Y",
    spec_src=LEAD + " (bidirectional 24 V, 3 pF); LCSC C913279 listing: 24 VWM, 56 VC, SOD-323. Capacitance differs between sources; irrelevant at these signal speeds.",
    lifecycle="Listed at LCSC and JLCPCB (seen)",
    p10=0.15, p10_src=EST,
    lcsc="C913279", lcsc_src=SEEN + " (LCSC product page C913279)",
    alternates="CDSOD323-T24C-DSL (LCSC C911385 seen); CDSOD323-T24C-DSLQ (AEC-Q101, about 3 pF, Mouser datasheet seen).")

add("BAT54S,215", category="Diode, Schottky pair",
    package="SOT-23",
    key_specs="Dual Schottky, series pair, 30 V, 200 mA, Vf 800 mV at 100 mA, SOT-23",
    verified="Y",
    spec_src="LCSC C47546 listing and RS listing (30 V, 200 mA, dual series, SOT-23), search 2026-12-09.",
    lifecycle="Listed at LCSC and RS (seen)",
    p10=0.10, p10_src=EST,
    lcsc="C47546", lcsc_src=SEEN + " (LCSC product page C47546)",
    alternates="BAT54S from other makers (unverified). Do not confuse with BAT54,215 (single diode, LCSC C85084).")

# ---------------- LEDs ----------------
add("150060GS75000", category="LED",
    package="0603",
    key_specs="Green 0603 LED, 520 nm dominant, Vf 3.5 V typ, 30 mA max, 430 mcd, 140 deg (RS listing)",
    verified="Y",
    spec_src="RS listings for Wurth WL-SMCW 150060GS75000 (520 nm, 3.5 V, 30 mA, 0603), search 2026-12-09. NOTE: Vf 3.5 V is above the 3.3 V drive rail (see ISSUES.md).",
    lifecycle="Listed by RS (seen)",
    p10=0.15, p10_src=EST,
    alternates="150060VS75000 (Wurth green 0603 listed at 2.4 V on RS; other specs unverified) if a lower Vf green is wanted.")

add("150060YS75000", category="LED",
    package="0603",
    key_specs="Yellow 0603 LED, 590 nm dominant (595 nm peak), Vf 2 V, 30 mA max, 120 mcd, 140 deg",
    verified="partial",
    spec_src="RS, element14 and DigiKey listings (yellow, 590 nm, 2 V, 120 mcd), search 2026-12-09. OPEN: design.py value calls it 'amber'; the listed colour is yellow.",
    lifecycle="Listed by RS and DigiKey (seen)",
    p10=0.15, p10_src=EST,
    alternates="An amber or orange 0603 from the same series if amber is required (not verified here).")

add("150060RS75000", category="LED",
    package="0603",
    key_specs="Red 0603 LED, 625 nm dominant, Vf 2.0 V typ / 2.4 V max at 20 mA, 120 to 250 mcd at 20 mA, 30 mA continuous",
    verified="Y",
    spec_src="Wurth 150060RS75000 datasheet values seen through search 2026-12-09.",
    p10=0.15, p10_src=EST)

add("150060BS75000", category="LED",
    package="0603",
    key_specs="Blue 0603 LED, 470 nm dominant, Vf 3.2 V typ / 3.5 V max at 20 mA, 90 to 145 mcd at 20 mA, 30 mA continuous",
    verified="Y",
    spec_src="Wurth 150060BS75000 datasheet values seen through search 2026-12-09.",
    p10=0.15, p10_src=EST)

# ---------------- Magnetics / protection ----------------
add("XAL4030-682MEC", category="Inductor",
    package="4.0x4.0x3.1 mm molded",
    key_specs="6.8 uH, Isat 3.6 A, DCR 67.4 mOhm, shielded molded",
    verified="partial",
    spec_src=LEAD + " for 6.8 uH / 3.6 A / 67.4 mOhm. OPEN: Octopart lists XAL4030-682MEB as Obsolete with no authorised stock; the -MEC suffix is listed (LCSC C3040663, DigiKey out of stock); DigiKey forum points to the XGL4030 series (all seen 2026-12-09).",
    lifecycle="MEB suffix listed Obsolete on Octopart (seen); MEC suffix listed",
    p10=1.237, p10_src="LCSC 1+ USD 1.237 for the -MEC suffix, " + SEEN,
    p100=0.8294, p100_src="LCSC 100+ USD 0.8294 for the -MEC suffix, " + SEEN,
    lcsc="C3040663", lcsc_src=SEEN + " (LCSC product page C3040663, -MEC suffix; design.py moved from -MEB to -MEC, I-07)",
    alternates="XGL4030 series 6.8 uH (DigiKey forum suggestion; value availability and Isat unverified). Suffix meaning (packaging or revision) still to confirm with Coilcraft.")

add("BLM18PG221SN1D", category="Ferrite bead",
    package="0603",
    key_specs="220 Ohm at 100 MHz, 1.4 A, DCR 100 mOhm max, 0603",
    verified="Y",
    spec_src=LEAD + " (220 Ohm, 1.4 A); LCSC C80165 listing adds 100 mOhm max DCR.",
    lifecycle="Listed in stock at LCSC (seen)",
    p10=0.05, p10_src=EST,
    p100=0.0127, p100_src="LCSC 100+ USD 0.0127, " + SEEN,
    lcsc="C80165", lcsc_src=SEEN + " (LCSC product page C80165)")

add("MF-MSMF050/60X-2", category="Fuse, PTC",
    package="1812",
    key_specs="PTC resettable, Ihold 0.5 A, Itrip 1.0 A, 60 V, 10 A max interrupt, 1812",
    verified="partial",
    spec_src=LEAD + " (0.5 A hold, 60 V); Bourns MF-MSMF datasheet row (60 V, 0.50 A, 1.00 A) and DigiKey listing for MF-MSMF050/60X-2 ('1812 resettable SMD PPTC 0.5/60V', 19 week lead time), search 2026-12-09. design.py now carries the orderable code (I-08).",
    lifecycle="Listed by DigiKey with 19 week standard lead time (seen)",
    p10=0.45, p10_src=EST,
    alternates="Littelfuse 1812L050/60MR (JLCPCB C87383): 0.50 A hold, 1.00 A trip, 60 V, 10 A, 0.15 to 1.0 Ohm per the Littelfuse 1812L datasheet; used for JLCPCB assembly. Do not substitute MF-MSMF050-2 (15 V) or MF-SM050/60-2 (2920 package).")

add("MF-NSMF050-2", category="Fuse, PTC",
    package="1206",
    key_specs="PTC resettable, Ihold 0.5 A, Itrip 1.0 A, 13.2 V, 1206",
    verified="partial",
    spec_src="Bourns datasheet table via Arrow and DigiKey listing for MF-NSMF050-2 (13.2 V, 0.5 A hold, 1.0 A trip, 1206), search 2026-12-09. design.py now carries the orderable code (I-08).",
    lifecycle="Listed at DigiKey, Arrow, LCSC (seen)",
    p10=0.25, p10_src=EST,
    lcsc="C75464", lcsc_src=SEEN + " (LCSC product page C75464)")

# ---------------- Crystal ----------------
add("X322516MLB4SI", category="Crystal",
    package="3.2x2.5 mm 4 pad",
    key_specs="16 MHz fundamental, CL 9 pF, ESR 50 Ohm max, C0 3 pF max, +/-10 ppm tolerance, +/-20 ppm stability, -40..85 degC, 3225 4 pad (pins 1, 3 crystal; 2, 4 GND)",
    verified="Y",
    spec_src="YXC YSX321SL series " + DS + ": ESR 50 Ohm max for 16 to 31 MHz, C0 3 pF max, drive level up to 200 uW, 3.2x2.5x0.7 mm, pins 1 and 3 crystal. CL 9 pF, tolerance and stability from the LCSC and JLCPCB C13738 listings (the datasheet does not decode the part number).",
    lifecycle="JLCPCB basic part, 418902 in stock (2026-12-09)",
    p10=0.10, p10_src=EST,
    alternates="X322516MOB4SI (CL 12 pF, LCSC C12668; use 15 pF load capacitors). Not ABM8-16.000MHZ-B2-T: its C0 7 pF max and ESR 70 Ohm fail the STM32G474 start up check (analysis F-10).",
    why="Replaces ABM8-16.000MHZ-B2-T after the AN-17 check: low CL and ESR give about 5x start up margin against Gmcritmax.")

# ---------------- Capacitors ----------------
add("CL10B104KB8NNNC", category="Capacitor",
    package="0603",
    key_specs="100 nF, 50 V, X7R, +/-10 %, 0603",
    verified="Y",
    spec_src="LCSC C1591 listing: 'CAP CER 100nF 50V X7R 0603', +/-10 %, search 2026-12-09.",
    lifecycle="Listed in stock at LCSC (seen)",
    p10=0.03, p10_src=EST,
    p100=0.0066, p100_src="LCSC 100+ USD 0.0066, " + SEEN,
    lcsc="C1591", lcsc_src=SEEN + " (LCSC product page C1591)",
    alternates="Any 100 nF 50 V X7R 0603 (cross references in listings not verified).",
    why="General purpose 0603 X7R decoupling: 50 V rating gives margin on every rail including VIN_BUS (24 V nominal).")

add("CL10B105KA8NNNC", category="Capacitor",
    package="0603",
    key_specs="1 uF, 25 V, X7R, +/-10 %, 0603",
    verified="Y",
    spec_src="LCSC C29936 listing (1 uF, X7R, +/-10 %, 25 V, 0603), search 2026-12-09.",
    lifecycle="Listed in stock at LCSC (seen)",
    p10=0.04, p10_src=EST,
    lcsc="C29936", lcsc_src=SEEN + " (LCSC product page C29936)",
    why="X7R bulk next to analog supplies and the ADC reference RC; 25 V on rails of 5 V or less.")

add("CL21A475KAQNNNE", category="Capacitor",
    package="0805",
    key_specs="4.7 uF, 25 V, X5R, +/-10 %, 0805",
    verified="Y",
    spec_src="LCSC C1779 / JLCPCB listing (4.7 uF, 25 V, +/-10 %, X5R, 0805), search 2026-12-09.",
    lifecycle="Listed in stock at LCSC (seen)",
    p10=0.05, p10_src=EST,
    lcsc="C1779", lcsc_src=SEEN + " (LCSC product image page C1779, JLCPCB mirror)",
    why="MCU bulk decoupling on +3V3.")

add("CL21A106KAYNNNE", category="Capacitor",
    package="0805",
    key_specs="10 uF, 25 V, X5R, +/-10 %, 0805",
    verified="Y",
    spec_src="LCSC C15850 / JLCPCB listing (10 uF, 25 V, +/-10 %, X5R, 0805), search 2026-12-09.",
    lifecycle="Listed (JLCPCB basic part, seen)",
    p10=0.06, p10_src=EST,
    p100=0.031, p100_src="LCSC 20+ tier USD 0.031 (upper bound for 100), " + SEEN,
    lcsc="C15850", lcsc_src=SEEN + " (LCSC product image page C15850, JLCPCB mirror)",
    why="LDO input/output and rail bulk capacitance; 25 V rating gives DC bias margin on 5 V rails (effective capacitance at 5 V unverified).")

add("CL21A226MAQNNNE", category="Capacitor",
    package="0805",
    key_specs="22 uF, 25 V, X5R, +/-20 %, 0805",
    verified="partial",
    spec_src="JLCPCB mirror of LCSC C45783 (0805, 25 V, +/-20 %, 22 uF, X5R), search 2026-12-09. OPEN: a DigiKey forum post (date unknown) calls this MPN obsolete and suggests CC0805MKX5R8BB226.",
    lifecycle="Possibly obsolete per DigiKey forum post; still listed at LCSC/JLCPCB (seen)",
    p10=0.10, p10_src=EST,
    p100=0.0318, p100_src="LCSC 20+ tier USD 0.0318 (upper bound for 100), " + SEEN,
    lcsc="C45783", lcsc_src=SEEN + " (LCSC product image page C45783, JLCPCB mirror)",
    alternates="Yageo CC0805MKX5R8BB226 (DigiKey forum suggestion; voltage rating unverified).",
    why="Buck output and V5_SYS bulk: low ESR X5R in 0805.")

add("GRM32ER71H106KA12L", category="Capacitor",
    package="1210",
    key_specs="10 uF, 50 V, X7R, 1210 (ratings from design.py and Murata code; not seen in a listing)",
    verified="partial",
    spec_src="MPN, lifecycle 'in production' (Octopart) and LCSC C77102 seen 2026-12-09; 10 uF / 50 V / X7R not stated in the snippets (decoded from MPN).",
    lifecycle="In production (Octopart, seen)",
    p10=0.19, p10_src="LCSC 5+ about USD 0.17..0.19, " + SEEN,
    p100=0.19, p100_src="LCSC 5+ tier used as upper bound, " + SEEN,
    lcsc="C77102", lcsc_src=SEEN + " (LCSC product image page C77102)",
    alternates="Do not substitute GRM32ER71J106KA12L (63 V variant listed NRND).",
    why="Buck input ceramic at VIN_BUS: 50 V X7R keeps useful capacitance at 24 V.")

add("GRM1885C1H103JA01D", category="Capacitor",
    package="0603",
    key_specs="10 nF, 50 V, C0G, +/-5 %, 0603",
    verified="Y",
    spec_src="Arrow listing ('0.01uF 50V C0G 5% 0603', Active) and RS listing, search 2026-12-09.",
    lifecycle="Active (Arrow, seen)",
    p10=0.10, p10_src=EST,
    alternates="GRM1885C1H103JA01J (other reel size, LCSC C2215227 seen).",
    why="C0G for filters: no DC bias or piezo effects on thermocouple and AIN anti-alias filters.")

add("GRM1885C1H472JA01D", category="Capacitor",
    package="0603",
    key_specs="4.7 nF, 50 V, C0G, +/-5 %, 0603, 0.8 mm thick",
    verified="Y",
    spec_src="Murata product page (4700 pF +/-5 %, 50 Vdc, C0G, 1.6x0.8x0.8 mm) seen through search 2026-12-09; DigiKey Active.",
    lifecycle="Active (DigiKey, seen)",
    p10=0.05, p10_src=EST,
    why="C0G common mode filter for the split CAN termination.")

add("GRM1885C1H8R2CA01D", category="Capacitor",
    package="0603",
    key_specs="8.2 pF, 50 V, C0G, +/-0.25 pF, 0603",
    verified="partial",
    spec_src="JLCPCB parts library listing C71660 ('50V 8.2pF C0G 0603'), read 2026-12-09; tolerance from the Murata code C = +/-0.25 pF (not opened on a datasheet).",
    lifecycle="Stocked at JLCPCB (6593, 2026-12-09)",
    p10=0.05, p10_src=EST,
    alternates="FH 0603CG8R2C500NT (LCSC C1685) or Yageo CC0603CRNPO9BN8R2 (C277519), both 8.2 pF 50 V C0G 0603.",
    why="C0G crystal load capacitors: 2 x (CL 9 pF - 5 pF stray) = 8 pF, nearest E12 8.2 pF (AN-17).")

add("GRM1885C1H101JA01D", category="Capacitor",
    package="0603",
    key_specs="100 pF, 50 V, C0G, +/-5 %, 0603",
    verified="Y",
    spec_src="DigiKey listing (100 pF +/-5 % 50 V C0G 0603, Not For New Designs) and Murata datasheet thickness 0.8 mm, seen through search 2026-12-09; JLCPCB C71664 listed.",
    lifecycle="Not For New Designs (DigiKey, Arrow NRND); stocked at JLCPCB (146426, 2026-12-09)",
    p10=0.05, p10_src=EST,
    why="C0G feed forward capacitor for the buck feedback divider.")

add("1206B472K202NT", category="Capacitor",
    package="1206",
    key_specs="4.7 nF, 2 kV, X7R, +/-10 %, 1206 (LCSC listing)",
    verified="partial",
    spec_src="LCSC C41017 listing (Fenghua 1206B472K202NT: 2 kV, 4.7 nF, X7R, +/-10 %, 1206), seen 2026-12-09. Replaces Walsin 1206B472K202CT, which has no listing (I-06). Manufacturer datasheet not opened.",
    lifecycle="Listed at LCSC (seen)",
    p10=0.25, p10_src=EST,
    lcsc="C41017", lcsc_src=SEEN + " (LCSC product page C41017)",
    alternates="Walsin 1210B472K202CT (1210, footprint change).",
    why="High voltage RC shield termination for the USB-C shell (ESD path without a DC ground loop).")

add("RC1206FR-074K7L", category="Resistor",
    package="1206",
    key_specs="4.7 kOhm, 1 %, 1206, thick film, 0.25 W at 70 degC, 200 V working, 400 V overload",
    verified="Y",
    spec_src="Yageo RC_L " + DS + ": RC1206 rated 1/4 W (1/2 W only for the 7W power taping code; this part is 07), 200 V max working, 400 V max overload. DigiKey agrees (0.25 W).",
    p10=0.03, p10_src=EST,
    alternates="Any 1 % 1206 thick film resistor rated 0.25 W or more.",
    why="AIN miswire current limiter. A -24 V miswire dissipates about 0.12 W here (analysis F-01), so 1206 at 0.25 W replaces the 0603.")

add("EEE-FK1H470XP", category="Capacitor, electrolytic",
    package="6.3x7.7 mm SMD can",
    key_specs="47 uF, 50 V, aluminium electrolytic, 195 mA ripple, 2000 h at 105 degC, 6.3x7.7 mm",
    verified="Y",
    spec_src=LEAD + " (47 uF 50 V 195 mA); 6.3x7.7 mm on Future Electronics and RS; 2000 h at 105 degC on DigiKey title. LCSC lists 146 mA at 120 Hz (different test condition).",
    lifecycle="Active (Future Electronics, seen)",
    p10=0.45, p10_src=EST,
    lcsc="C168842", lcsc_src=SEEN + " (LCSC product page C168842)")

# ---------------- Resistors (non Yageo) ----------------
add("WSL1206R0500FEA", category="Resistor",
    package="1206",
    key_specs="50 mOhm, 1 %, 0.25 W, metal strip, +/-75 ppm/degC, 1206",
    verified="Y",
    spec_src="DigiKey and RS listings (50 mOhm, 1 %, 0.25 W, 1206, 75 ppm), search 2026-12-09.",
    lifecycle="Listed by six authorised distributors (Octopart, seen)",
    p10=0.51, p10_src=LEADP + "; Octopart 1000 pcs about USD 0.371 seen 2026-12-09",
    alternates="WSL1206R0500FEA18 is the 0.5 W version (different suffix, do not mix up).")

# ---------------- Connectors ----------------
add("1757242", category="Connector",
    package="THT, 2 pos, 5.08 mm, horizontal",
    key_specs="MSTBA 2,5/2-G-5,08 pluggable header, 2 pos, 5.08 mm, 12 A, 320 V (RS), mates with MSTB 2,5/2-ST-5,08 (1757019)",
    verified="Y",
    spec_src="Phoenix Contact product PDF and RS listing (2 pos, 5.08 mm, right angle header, 12 A, 320 V), search 2026-12-09.",
    lifecycle="Listed (RS, Distrelec; seen)",
    p10=0.46, p10_src=LEADP)

add("1844223", category="Connector",
    package="THT, 3 pos, 3.5 mm, horizontal",
    key_specs="MC 1,5/3-G-3,5 pluggable header, 3 pos, 3.5 mm, horizontal; 8 A, 160 V taken from the 2 pos sibling 1844210 datasheet (same series); mates with MC 1,5/3-ST-3,5 (1840379)",
    verified="Y",
    spec_src="RS and Buerklin listings for 1844223 (3 pos, 3.5 mm header; Buerklin 'angled'), Phoenix datasheet extracts; ratings from the 1844210 sibling datasheet, search 2026-12-09.",
    lifecycle="Listed (RS, Buerklin; seen)",
    p10=1.01, p10_src=LEADP,
    alternates="MCV 1,5/3-G-3,5 (1843619, vertical entry, RS listing seen) if a vertical header suits the enclosure better (footprint change).")

add("1844210", category="Connector",
    package="THT, 2 pos, 3.5 mm, horizontal",
    key_specs="MC 1,5/2-G-3,5 pluggable header, 2 pos, 3.5 mm, 8 A, 160 V, plug-in direction parallel to PCB, mates with MC 1,5/2-ST-3,5 (1840366)",
    verified="Y",
    spec_src="Phoenix datasheet (8 A, 160 V) and Farnell listing (parallel plug-in direction), search 2026-12-09.",
    lifecycle="Listed (RS, Farnell; seen)",
    p10=1.01, p10_src="estimate: same price as the 3 pos 1844223 lead snapshot (no price seen for 1844210)")

add("TYPE-C-31-M-12", category="Connector",
    package="SMD + THT shell, 16 pin",
    key_specs="USB Type-C receptacle, 16 positions (USB 2.0 pin set), 5 A, -30..80 degC",
    verified="Y",
    spec_src="LCSC C165948 / JLCPCB listings (16 position Type-C, 5 A, -30..80 degC), search 2026-12-09; LCSC number also in lead price list.",
    lifecycle="Listed in stock at LCSC (seen)",
    p10=0.18, p10_src="LCSC, lead snapshot 2026-12 (range 0.10..0.18, upper used), indicative",
    lcsc="C165948", lcsc_src=SEEN + " (LCSC product page C165948); also lead price list",
    alternates="Not TYPE-C-31-M-12A (separate 6 A part, LCSC C5337088). No drop-in alternate verified.")

add("FTSH-105-01-F-DV-K", category="Connector",
    package="SMD, 2x5, 1.27 mm",
    key_specs="2x5 pin header, 1.27 mm, SMD, 10 positions, 3.4 A (LCSC); '-K' option = keying shroud per DigiKey listing of a related -K part",
    verified="partial",
    spec_src="LCSC C5382952 listing (10 pos, 1.27 mm, 2x5 SMD) and RS family listing, search 2026-12-09. Keying shroud meaning of '-K' inferred from a related DigiKey listing.",
    lifecycle="Listed (LCSC, RS; seen)",
    p10=3.00, p10_src=EST,
    lcsc="C5382952", lcsc_src=SEEN + " (LCSC product page C5382952)",
    alternates="FTSH-105-01-F-DV (no shroud, DigiKey listing seen). JLCPCB assembly uses FTSH-105-01-F-DV-K-TR (C5182377), the same part on tape and reel. A 2x5 1.27 mm IDC cable (for example the MIPI10 cable supplied with the STLINK-V3SET) mates with the shroud; the STLINK-V3MINIE 14 pin cable does not (I-15).")

add("TSW-103-07-G-S", category="Connector",
    package="THT, 1x3, 2.54 mm",
    key_specs="1x3 pin header, 2.54 mm, THT, 10 uin gold, 5.84 mm post, 2.54 mm tail, 10.92 mm overall",
    verified="Y",
    spec_src="Samtec product page title and DigiKey listing, seen through search 2026-12-09.",
    p10=0.40, p10_src=EST)

add("TSW-108-07-G-S", category="Connector",
    package="THT, 1x8, 2.54 mm",
    key_specs="1x8 pin header, 2.54 mm, THT, unshrouded",
    verified="Y",
    spec_src="RS listing (Samtec TSW straight through hole, 8 contacts, 2.54 mm, 1 row) and LCSC datasheet C3335496, search 2026-12-09.",
    lifecycle="Listed, 6 week lead time (element14, seen)",
    p10=0.86, p10_src="ChipsFind 1 pc USD 0.86, " + SEEN + " (spread 0.44 Octopart to 3.98 DigiKey)",
    lcsc="C3335496", lcsc_src=SEEN + " (LCSC datasheet file name for TSW-108-07-G-S)")

add("SM04B-SRSS-TB(LF)(SN)", category="Connector",
    package="SMD, 4 pos, 1.0 mm, right angle",
    key_specs="JST SH 4 pos header, 1.0 mm pitch, SMD right angle, shrouded",
    verified="Y",
    spec_src="LCSC C160404 listing and RS listing (SH series, 4 contacts, 1 mm, right angle, shrouded), search 2026-12-09.",
    lifecycle="Listed in stock at LCSC (seen)",
    p10=0.45, p10_src=EST,
    lcsc="C160404", lcsc_src=SEEN + " (LCSC product page C160404)")

add("5015", category="Test point",
    package="SMD micro miniature",
    key_specs="SMD test point, miniature, phosphor bronze, silver plated",
    verified="Y",
    spec_src="DigiKey listing for Keystone 5015 (miniature, phosphor bronze, silver plating, SMT), search 2026-12-09.",
    lifecycle="DigiKey about 1.2 M in stock; one Farnell JP page says no longer manufactured (conflict, seen)",
    p10=0.48, p10_src="DigiKey USD 0.48 (quantity tier not stated), " + SEEN,
    p100=0.20, p100_src="Octopart USD 0.202, " + SEEN)

# ---------------- Electromechanical ----------------
add("TL3342F160QG", category="Switch",
    package="SMD tactile, 5.2x5.2 mm body",
    key_specs="Tactile SPST-NO, 160 gf, 50 mA at 12 VDC, 100k cycles, gull wing SMD; body 5.2x5.2 mm (LCSC) or 4.9x4.9 mm (DigiKey); the KiCad SW_SPST_TL3342 footprint, drawn from the E-Switch TL3342 drawing, has a 5.2 mm body outline",
    verified="partial",
    spec_src="LCSC C2886898, DigiKey, E-Switch product page listings, search 2026-12-09. Size conflict resolved: the 4.2x3.2 mm text in design.py was wrong, the footprint was right. OPEN: lifecycle conflicts (Octopart obsolete, Future and E-Switch active).",
    lifecycle="Conflicting: Octopart 'Obsolete', Future Electronics and E-Switch 'Active' (seen)",
    p10=0.35, p10_src=EST,
    lcsc="C2886898", lcsc_src=SEEN + " (LCSC product page C2886898)",
    alternates="TL3342F160QG-TR (tape and reel, LCSC C2918453 / DigiKey seen). JLCPCB assembly uses TL3342F260QG (C2886894), the same switch with 260 gf force (E-Switch TL3342 datasheet), because F160 had no stock.")

add("219-2MST", category="Switch",
    package="SMD DIP, 2 pos, 2.54 mm, low profile 6.7x6.64 mm body",
    key_specs="DIP switch SPST x2, medium height slide, 2.54 mm, gull wing SMD, pad rows 8.60 mm apart, lead span 9.91 mm, 100 mA non switching, 2000 cycles at 100 mA 20 VDC; body 6.55x6.7 mm",
    verified="Y",
    spec_src="CTS Series 219 " + DS + " (Rev. C 2021): no J suffix means gull wing terminals; the gull wing pad layout gives 8.60 mm between pad row centres (KiCad footprint W8.61 mm), 2.44 mm pads, 2.54 mm pitch, lead span 9.91 mm. M = medium actuator, S = bottom seal, T = top tape seal, R = tape and reel.",
    lifecycle="Listed (Future, element14, Newark; seen)",
    p10=1.00, p10_src=EST,
    alternates="219-2MSTR (tape and reel, LCSC C2961978 seen).")

add("CPT-9019S-SMT-TR", category="Audio transducer",
    package="9x9x1.9 mm SMD",
    key_specs="Externally driven piezo transducer, 4 kHz, 65 dB at 3 V / 10 cm, 3 V rated, 25 V max (DigiKey), 5 mA, -30..70 degC",
    verified="partial",
    spec_src="DigiKey and Future Electronics listings (4 kHz, 65 dB at 3 V 10 cm, 25 V max), search 2026-12-09; vendor pages differ (3 Vp-p vs 25 Vp-p). Lead list marked specs unverified.",
    lifecycle="Listed (DigiKey, Future; seen)",
    p10=1.50, p10_src=EST)


# ---------------- Yageo RC0603FR-07 family (generated) ----------------
_RC_RE = re.compile(r"^RC0603FR-07(.+)L$")


def _rc_entry(mpn: str) -> dict:
    code = _RC_RE.match(mpn).group(1)
    e = dict(
        category="Resistor", package="0603",
        key_specs=f"{code} Ohm code, 1 %, 0.1 W, thick film, 0603 (series ratings)",
        verified="partial",
        spec_src=("Series ratings (1 %, 100 mW, 0603, thick film, 100 ppm) seen on the LCSC C98220 listing and Octopart "
                  "for RC0603FR-0710KL, search 2026-12-09; this value's own listing not checked."),
        lifecycle="RC0603FR-0710KL listed as Production (Octopart, seen); other values not checked",
        p10=0.03, p10_src=EST, p100=None, p100_src="", lcsc="", lcsc_src="", alternates="Any 1 % 0603 thick film resistor of the same value.",
        why="Yageo RC 1 % 0603 is the generic resistor of the design: 1 % for dividers and ID straps, 0603 for hand rework.")
    if code == "10K":
        e["verified"] = "Y"
        e["key_specs"] = "10 kOhm, 1 %, 0.1 W, thick film, +/-100 ppm/degC, 0603"
        e["spec_src"] = "LCSC C98220 listing ('RES 10k Ohm +/-1% 100mW 0603') and Octopart (thick film, 100 ppm, Production), search 2026-12-09."
        e["lifecycle"] = "Production (Octopart, seen)"
        e["lcsc"] = "C98220"
        e["lcsc_src"] = SEEN + " (LCSC product page C98220)"
    return e


# ---------------- PCB features (no purchased part) ----------------
PCB_FEATURE = dict(
    category="PCB feature", package="copper and mask only",
    key_specs="No component: plated hole or fiducial made by the PCB fab",
    verified="N",
    spec_src="FLAGGED: empty MPN by design (PCB feature, not purchased, nothing to verify). Excluded from the assembly BOM and from costs.",
    lifecycle="n/a", p10=0.0, p10_src="not purchased (PCB feature)", p100=0.0, p100_src="not purchased (PCB feature)",
    lcsc="", lcsc_src="", alternates="", why="")


def lookup(mpn: str) -> dict | None:
    """Return the data entry for an MPN, or None if unknown."""
    if not mpn:
        return dict(PCB_FEATURE)
    if mpn in DB:
        e = dict(DB[mpn])
    elif _RC_RE.match(mpn):
        e = _rc_entry(mpn)
    else:
        return None
    if not e.get("lcsc") and jlcpcb.exact_code(mpn):
        e["lcsc"] = jlcpcb.exact_code(mpn)
        e["lcsc_src"] = f"JLCPCB parts library listing of this MPN, read {jlcpcb.SNAPSHOT} (jlcpcb.py)"
    return e


# --------------------------------------------------------------------------
# Bench kit (off board). Each item: same honesty columns as the board BOM.
# --------------------------------------------------------------------------
GBP_USD_ASSUMED = 1.27  # assumption for converting a GBP listing; not looked up

BENCH_KIT: list[dict] = [
    dict(item="Thermocouple, type K", qty=2, optional=False,
         example_mpn="5SRTC-GG-K-24-36", mfr="Omega (example; any equivalent)",
         description="Type K thermocouple, glass fibre insulated, exposed welded bead, bare leads, about 1 m",
         key_specs="Type K, glass braid insulation, about 1 m (36 in), rated 480 degC (Farnell/element14 titles); 24 AWG from model code (unverified)",
         unit_price=round(48.85 / 5 * GBP_USD_ASSUMED, 2),
         price_src=f"Farnell UK GBP 48.85 per pack of 5 ex VAT, {SEEN}; converted at assumed {GBP_USD_ASSUMED} USD/GBP; sold in packs of 5 (minimum outlay one pack)",
         mates="J8, J9 via MC 1,5/2-ST-3,5 plug (1840366)",
         verified="partial",
         note="Use safe heat sources only (hand, ice water, warm water, hair dryer). Observe polarity: ANSI colour code has red = negative for type K (convention, check the supplier marking). Board terminals are copper; cold junction is sensed by the MAX31856 (design.py)."),
    dict(item="Pressure sensor, 0..100 kPa gauge, 5 V ratiometric analog", qty=1, optional=False,
         example_mpn="MPX5100GP", mfr="NXP",
         description="Integrated silicon pressure sensor, gauge, 0..100 kPa, 6 pin SIP, single port",
         key_specs="0..100 kPa gauge, 4.75..5.25 V supply, 45 mV/kPa (Octopart); Vout = Vs (0.009 P + 0.04) per lead brief, consistent with 45 mV/kPa at 5 V; port 4.93 mm (DigiKey title). Pinout not verified here.",
         unit_price=22.34,
         price_src=f"Farnell US 1+ USD 22.338 (100+ USD 17.701), {SEEN}; LCSC C3243092 1+ USD 26.11 seen",
         mates="Any AIN connector J10..J13 via MC 1,5/3-ST-3,5 plug: EXC = Vs, SIG = Vout, GND",
         verified="partial",
         note="Lifecycle: Octopart shows Production (seen). NXP PCN 202009013DN withdrew many MPX parts (2021); the excerpt seen did not list MPX5100GP, so not proven either way. One DigiKey storefront showed a 99 week manufacturer lead time. Proposed alternates: (1) CFSensor XGZP6847A100KPG, 0..100 kPa gauge, 5 V, 0.5..4.5 V out, +/-2 %, 6-DIP, 3 mm port, about USD 6.60 at 5 pcs on DigiKey marketplace plus USD 39 flat shipping (seen; ratiometric behaviour unconfirmed); (2) NXP MPXV5100GP, SOP-8 SMD version, 45 mV/kPa, 4.75..5.25 V, Octopart about USD 11.76, 52 week lead time on DigiKey (seen; needs an SOP-8 adapter for bench wiring); (3) Honeywell ABPDANV015PGAA5, 0..15 psi gauge, 5 V analog DIP (listing seen; ratiometric not confirmed)."),
    dict(item="Silicone tube", qty=1, optional=False,
         example_mpn="", mfr="generic",
         description="Silicone tube, about 4 mm ID x 6 mm OD, 1 m (stretch fit on the 4.93 mm sensor port; use about 2.5 mm ID for a 3 mm port)",
         key_specs="Food or lab grade silicone; sizes chosen from the port diameter seen on the DigiKey title (unverified fit)",
         unit_price=4.00, price_src=EST, mates="Sensor port to syringe adapter",
         verified="N", note="Generic item, no MPN asserted."),
    dict(item="Syringe, 20 ml, Luer", qty=1, optional=False,
         example_mpn="", mfr="generic",
         description="20 ml plastic syringe with Luer slip or Luer lock tip",
         key_specs="20 ml",
         unit_price=1.50, price_src=EST, mates="Silicone tube via Luer barb adapter",
         verified="N",
         note="Hand driven, closed air volume only; no gas bottle, compressor or vessel. Halving the trapped air volume raises pressure by about 101 kPa (Boyle law at sea level), which is the sensor full scale: push slowly and keep compression below half the trapped volume. Sensor proof and burst ratings not verified."),
    dict(item="Luer to barb adapter", qty=1, optional=False,
         example_mpn="", mfr="generic",
         description="Female Luer to hose barb adapter sized for the tube ID",
         key_specs="Luer female to about 4 mm barb (unverified fit)",
         unit_price=1.50, price_src=EST, mates="Syringe to silicone tube",
         verified="N", note="Generic item, no MPN asserted."),
    dict(item="Potentiometer, 10 kOhm linear", qty=2, optional=False,
         example_mpn="", mfr="generic",
         description="Panel potentiometer 10 kOhm linear (B10K), 6 mm shaft",
         key_specs="10 kOhm linear; ends to EXC and GND, wiper to SIG (about 0.5 mA from 5V_EXC each)",
         unit_price=1.50, price_src=EST, mates="AIN connectors J10..J13 via MC 1,5/3-ST-3,5 plug",
         verified="N", note="Generic item, no MPN asserted. Any value from about 5 k to 50 k works with the 0.5 A excitation switch."),
    dict(item="Knob for 6 mm shaft", qty=2, optional=False,
         example_mpn="", mfr="generic",
         description="Knob for 6 mm shaft (match shaft type: D or knurled)",
         key_specs="6 mm shaft",
         unit_price=0.80, price_src=EST, mates="Potentiometers",
         verified="N", note="Generic item."),
    dict(item="Display module, 2.0 in 240x320 ST7789V SPI", qty=1, optional=False,
         example_mpn="Waveshare 2inch LCD Module", mfr="Waveshare",
         description="2.0 inch IPS LCD, 240x320, ST7789VW controller, 4 wire SPI",
         key_specs="240x320, IPS, ST7789VW, 4 wire SPI (Waveshare product page title, seen). Supply and pin order not verified here.",
         unit_price=14.28, price_src=f"RobotShop USD 14.28 incl. US tariffs, {SEEN}; The Pi Hut GBP 11.60 ex VAT (their SKU WAV-17344) seen",
         mates="J6 (GND, 3V3, SCK, MOSI, CS, DC, RST, BL) via 8 way jumper cable",
         verified="partial",
         note="Build the cable to match J6 pin order; the module pin order was not verified. Do not buy the 2inch Capacitive Touch LCD by mistake (different controller ST7789T3 plus CST816D)."),
    dict(item="Jumper cable, 8 way female/female 2.54 mm", qty=1, optional=False,
         example_mpn="", mfr="generic",
         description="8 way 2.54 mm female/female jumper wires, about 20 cm",
         key_specs="2.54 mm, 8 ways",
         unit_price=2.00, price_src=EST, mates="J6 to display module",
         verified="N", note="Generic item."),
    dict(item="Mating plug for J1 (power)", qty=1, optional=False,
         example_mpn="1757019", mfr="Phoenix Contact",
         description="MSTB 2,5/2-ST-5,08 pluggable screw plug, 2 pos, 5.08 mm",
         key_specs="2 pos, 5.08 mm, 12 A, 320 V (Farnell datasheet), 0.2..2.5 mm2 wire (Phoenix FR listing); mates with MSTB/MSTBA 2,5/2-G-5,08 headers",
         unit_price=2.26, price_src=LEADP + " (range 1.49..2.26, upper used); element14 NZ 1 pc 3.27 in local currency seen",
         mates="J1 (1757242 MSTBA 2,5/2-G-5,08)",
         verified="Y", note="Phoenix product PDF identifies 1757019 as MSTB 2,5/ 2-ST-5,08 PCB connector (seen 2026-12-09)."),
    dict(item="Mating plug for J8, J9 (thermocouples)", qty=2, optional=False,
         example_mpn="1840366", mfr="Phoenix Contact",
         description="MC 1,5/2-ST-3,5 pluggable screw plug, 2 pos, 3.5 mm",
         key_specs="2 pos, 3.5 mm, 8 A (Octopart, TME), 0.08..1.5 mm2 rigid conductor (Phoenix datasheet); voltage 160 V or 320 V depending on listing",
         unit_price=2.56, price_src=f"Electro Sonic 10+ USD 2.56, {SEEN}; aggregator DigiKey line USD 4.16, LCSC reference USD 0.666 seen",
         mates="J8, J9 (1844210 MC 1,5/2-G-3,5)",
         verified="Y",
         note="Pitch is 3.5 mm (MC ...-3,5). A 3.81 mm plug (MC ...-3,81) would NOT mate with the 3.5 mm header."),
    dict(item="Mating plug for J5, J10..J13 (CAN and AIN)", qty=5, optional=False,
         example_mpn="1840379", mfr="Phoenix Contact",
         description="MC 1,5/3-ST-3,5 pluggable screw plug, 3 pos, 3.5 mm",
         key_specs="3 pos, 3.5 mm, 8 A, 1.5 mm2 (Rapid listing); voltage 160 V or 320 V depending on listing",
         unit_price=2.86, price_src=LEADP,
         mates="J5 (CAN) and J10..J13 (AIN1..AIN4), header 1844223 MC 1,5/3-G-3,5",
         verified="Y",
         note="1840379 is the cable PLUG (Rapid, RS listings), not the header; the board header is 1844223."),
    dict(item="3 core flexible cable", qty=2, optional=False,
         example_mpn="", mfr="generic",
         description="3 core flexible cable about 0.25 mm2, length in metres, for sensor and potentiometer leads",
         key_specs="3 cores, about 0.25 mm2",
         unit_price=1.50, price_src=EST, mates="AIN plugs to sensor and pots",
         verified="N", note="Generic item; quantity is metres."),
    dict(item="Supply, 12 V 1 A", qty=1, optional=False,
         example_mpn="", mfr="generic",
         description="12 V DC 1 A wall adapter with barrel to screw terminal pigtail, or a current limited bench supply set to 12 V / 0.3 A",
         key_specs="12 V, 1 A; J1 input range 9..24 V per design.py label",
         unit_price=11.00, price_src=EST + " (adapter about 9 plus pigtail about 2)",
         mates="J1 via 1757019 plug",
         verified="N", note="Use the bench supply current limit for first power up. Generic item, no MPN asserted."),
    dict(item="USB-C cable, data capable", qty=1, optional=False,
         example_mpn="", mfr="generic",
         description="USB-A to USB-C or USB-C to USB-C cable with data lines, 1 m",
         key_specs="USB 2.0 data",
         unit_price=5.00, price_src=EST, mates="J4",
         verified="N", note="Charge only cables will not enumerate."),
    dict(item="SWD probe", qty=1, optional=False,
         example_mpn="STLINK-V3MINIE", mfr="STMicroelectronics",
         description="STLINK-V3MINIE debugger/programmer for STM32, STDC14 connector",
         key_specs="STDC14 2x7 1.27 mm connector; ships with an STDC14 to STDC14 flat cable only (ST UM2910 extract seen)",
         unit_price=11.55, price_src=f"Future Electronics 1 pc USD 11.55, {SEEN}; LCSC 1+ USD 19.83, TME USD 26.88 seen",
         mates="J2 via STDC14 to 10 pin adapter (next item)",
         verified="partial", note="Pricing spread is wide between distributors."),
    dict(item="STDC14 to ARM 10 pin 1.27 mm cable", qty=1, optional=False,
         example_mpn="", mfr="generic (Tag-Connect and others sell such cables)",
         description="Cable or adapter from STDC14 (14 pin 1.27 mm) to ARM Cortex 10 pin 1.27 mm",
         key_specs="STDC14 pins 3..12 map to 10 pin header pins 1..10 (Tag-Connect page and a third-party guide, seen; confirm in ST UM2910)",
         unit_price=10.00, price_src=EST, mates="STLINK-V3MINIE to J2",
         verified="N",
         note="J2 is FTSH-105-01-F-DV-K; a keying shroud may stop the 14 pin IDC plug from seating (community report seen), hence the adapter."),
    dict(item="USB to CAN adapter", qty=1, optional=True,
         example_mpn="", mfr="generic (CANable 2.0 class or similar)",
         description="USB to CAN (FD capable preferred) adapter for bus monitoring",
         key_specs="Classic CAN 500 kbit/s needed per docs/ICD.md",
         unit_price=40.00, price_src=EST, mates="J5 via 1840379 plug",
         verified="N", note="Optional. Check whether the adapter has its own switchable 120 Ohm termination."),
    dict(item="CAN termination resistor 120 Ohm", qty=1, optional=True,
         example_mpn="", mfr="generic",
         description="120 Ohm 1 % 0.25 W axial resistor, fitted across CANH/CANL at the far end of the bus",
         key_specs="120 Ohm, 0.25 W",
         unit_price=0.10, price_src=EST, mates="Far end plug or adapter terminal (board end uses SW4 split termination)",
         verified="N", note="Only needed if the far node has no termination."),
    dict(item="USB to UART cable, 3.3 V", qty=1, optional=True,
         example_mpn="", mfr="generic",
         description="USB to 3.3 V TTL UART cable or adapter",
         key_specs="3.3 V logic; 921600 baud per docs/ICD.md",
         unit_price=8.00, price_src=EST, mates="J3 (1 DBG_TX, 2 DBG_RX, 3 GND)",
         verified="N", note="Optional fallback console. Cross TX/RX."),
    dict(item="Qwiic / STEMMA QT cable", qty=1, optional=True,
         example_mpn="", mfr="generic",
         description="JST SH 4 pin cable, 100 mm, Qwiic pinout",
         key_specs="JST SH 1.0 mm, 4 pin",
         unit_price=1.50, price_src=EST, mates="J7",
         verified="N", note="Optional, for I2C expansion boards."),
    dict(item="Light pipe", qty=5, optional=False,
         example_mpn="", mfr="generic",
         description="3 mm light pipe or 3 mm clear PMMA (acrylic) rod cut to 26.2 mm, one per LED D5..D9",
         key_specs="3 mm diameter, 26.2 mm long (mechanical/README.md)",
         unit_price=0.60, price_src=EST, mates="D5..D9 through the lid bores",
         verified="N", note="Length from the enclosure CAD; a rod cut with a fine saw and polished works."),
    dict(item="M3 heat set insert", qty=4, optional=False,
         example_mpn="", mfr="generic",
         description="M3 brass heat set insert, M3 x 5.7 mm, outer diameter about 4.6 mm, for the base bosses",
         key_specs="M3 x 5.7, OD about 4.6",
         unit_price=0.15, price_src=EST, mates="Enclosure base bosses under H1..H4",
         verified="N", note="Generic item. Sizes from mechanical/README.md (bill of materials)."),
    dict(item="M3 x 25 hex standoff, male to female", qty=4, optional=False,
         example_mpn="", mfr="generic",
         description="M3 x 25 mm hex standoff, male thread to female thread, 5.5 mm across flats",
         key_specs="M3 x 25, M/F, 5.5 AF",
         unit_price=0.30, price_src=EST, mates="H1..H4 into the base inserts; the lid screws into the top",
         verified="N", note="Generic item. Clamps the board (H1..H4 are plated to GND) and supports the lid."),
    dict(item="M3 x 8 button head screw", qty=4, optional=False,
         example_mpn="", mfr="generic",
         description="M3 x 8 mm button head screw, ISO 7380",
         key_specs="M3 x 8, ISO 7380",
         unit_price=0.10, price_src=EST, mates="Lid to standoffs",
         verified="N", note="Generic item."),
    dict(item="Rubber feet", qty=4, optional=False,
         example_mpn="", mfr="generic",
         description="Self adhesive rubber feet, diameter 10 mm, 3 mm thick",
         key_specs="10 x 3 mm",
         unit_price=0.25, price_src=EST, mates="Enclosure base",
         verified="N", note="Generic item."),
]

# Connectors on the board that need an off-board mating part (used by tests).
MATING_REQUIRED = {
    "1757242": "1757019",
    "1844210": "1840366",
    "1844223": "1840379",
}

# --------------------------------------------------------------------------
# PCB fabrication estimate (bare board only; assembly excluded)
# --------------------------------------------------------------------------
PCB_FAB = dict(
    spec="4 layer FR4, 1.6 mm, 100 x 76 mm, standard finish and colour",
    proto_qty=5,
    proto_total=40.00,
    proto_basis=("JLCPCB page seen 2026-12-09: '4-layer PCBs (10x10cm) start at just $7' for 5 pcs (promotion). "
                 "Added about USD 20 shipping (estimate) and about 30 % contingency because a JLCPCB price adjustment "
                 "for 4 layer FR4 was announced in Aug 2026 (figures not seen). Rounded to USD 40 for 5 boards."),
    volume_qty=100,
    volume_total=140.00,
    volume_basis=("JLCPCB 2024 example seen 2026-12-09: 100 pcs, 100 x 100 mm, 4 layer, board price USD 70.60, "
                  "USD 106.30 including shipping. Not scaled down for the smaller 100 x 76 mm outline (conservative); "
                  "plus about 30 % contingency for the Aug 2026 price adjustment. Rounded to USD 140 for 100 boards."),
    excluded="SMT/THT assembly fees, stencil, setup and extended part fees, import duties, taxes.",
)

# --------------------------------------------------------------------------
# Curated issues for the lead (auto checks are added by gen_bom.py)
# --------------------------------------------------------------------------
# status: "fixed by lead", "open", "note"
ISSUES: list[dict] = [
    dict(id="I-01", refs="C60, C64", status="found and fixed by lead",
         text="Reference C60 was used twice (TC2 common mode 10 nF C0G on sheet afe, and the CAN transceiver VDD decoupling 100 nF on sheet comms). The lead renamed the CAN cap to C64; C60 remains the TC2 cap. Re-checked on regeneration: 184 parts, 184 unique references."),
    dict(id="I-02", refs="H1, H2, H3, H4, FID1, FID2, FID3", status="note",
         text="Empty MPN for mounting holes and fiducials. These are PCB features, not purchased parts. They are kept in the BOM for completeness (qty, no cost) and excluded from the assembly BOM. Suggest a field such as fields={'exclude_from_bom': True} or dnp in design.py so every exporter treats them the same way."),
    dict(id="I-03", refs="D3, D4", status="fixed by lead",
         text="PMEG4030ER: Nexperia lists the package as SOD123W and the orderable code as PMEG4030ER,115 (the /8X variant is discontinued). design.py uses footprint Diode_SMD:D_SOD-123F, a different outline name. Check the land pattern against the SOD123W drawing, and consider writing the MPN as PMEG4030ER,115 (LCSC C389355). Resolution: footprint changed to Diode_SMD:Nexperia_CFP3_SOD-123W (KiCad stock footprint drawn from the Nexperia SOD123W outline). Order as PMEG4030ER,115."),
    dict(id="I-04", refs="SW1, SW2, SW3", status="closed for assembly",
         text="TL3342F160QG: design.py says 4.2x3.2 mm, but LCSC/JLCPCB list 5.2x5.2 mm and DigiKey 4.9x4.9 mm. Check footprint Button_Switch_SMD:SW_SPST_TL3342 against the E-Switch drawing. Lifecycle is reported inconsistently (Octopart obsolete, Future and E-Switch active). Resolution: the KiCad footprint SW_SPST_TL3342 is drawn from the E-Switch TL3342 drawing (body outline 5.2 mm, leads to 6.4 mm), so the footprint is right and the design.py description was wrong; it now reads 5.2x5.2 mm. Lifecycle stays open: buy from a distributor that lists it active. Assembly: F160 had zero stock at JLCPCB on 2026-12-09; the JLCPCB BOM uses TL3342F260QG (C2886894), the same E-Switch switch with 260 gf force (TL3342 datasheet lists F160 and F260 as force options), same footprint."),
    dict(id="I-05", refs="SW4", status="closed",
         text="219-2MST: footprint SW_DIP_SPSTx02_Slide_9.78x7.26mm_W8.61mm_P2.54mm implies a 9.78 mm body; Avnet lists 6.55 x 6.7 x 3.8 mm and DigiKey 6.55 mm length for 219-2MSTR. Check the CTS drawing before layout release. Ratings 0.1 A / 20 VDC (DigiKey) are adequate for CAN termination either way. Resolution: the 9.78x7.26 mm footprint is the KiCad CTS 204 series pattern; SW4 now uses SW_DIP_SPSTx02_Slide_6.7x6.64mm_W8.61mm_P2.54mm_LowProfile, the KiCad CTS 219 pattern. The copper pads are identical (checked), so the routing is unchanged. Still to confirm on the CTS 219 drawing: gull wing lead form and 8.61 mm row span (the J lead variant needs W6.73 mm). Closed with the CTS Series 219 datasheet (Rev. C 2021, read 2026-12-09): no J suffix means gull wing; the gull wing pad layout puts the pad row centres 8.60 mm apart, which matches the 8.61 mm footprint."),
    dict(id="I-06", refs="C32", status="fixed by lead",
         text="1206B472K202CT (Walsin): no listing found for this exact MPN. Walsin lists 4.7 nF 2 kV X7R as 1210B472K202CT and 1812B472K202CT; their 1206 4.7 nF part is 1 kV (1206B472K102CT). Options: Fenghua 1206B472K202NT (LCSC C41017, 2 kV 4.7 nF X7R 1206, seen) keeps the footprint, or move to 1210. Resolution: design.py now uses Fenghua 1206B472K202NT (LCSC C41017), same footprint."),
    dict(id="I-07", refs="L1", status="fixed by lead",
         text="XAL4030-682MEB: Octopart lists it as Obsolete with no authorised distributors; XAL4030-682MEC is listed (LCSC C3040663, DigiKey out of stock) and a DigiKey forum post points to the XGL4030 series. Confirm the suffix meaning with Coilcraft (it may be packaging only) and update the MPN. Electrical values used in the design (6.8 uH, Isat 3.6 A, DCR 67.4 mOhm) stay as verified. Resolution: design.py MPN changed to XAL4030-682MEC. Suffix meaning still to confirm with Coilcraft before ordering in volume."),
    dict(id="I-08", refs="F1, F2", status="fixed by lead",
         text="PTC MPNs in design.py are base codes. Orderable codes seen: MF-MSMF050/60X-2 (DigiKey, 19 week lead time) and MF-NSMF050-2 (LCSC C75464). Do not substitute MF-MSMF050-2 (15 V) for F1. Resolution: design.py MPNs changed to MF-MSMF050/60X-2 and MF-NSMF050-2."),
    dict(id="I-09", refs="D7", status="fixed by lead",
         text="Value 'CAUTION amber' but 150060YS75000 is listed as yellow, 590 nm (RS, element14, DigiKey). Either rename the value to yellow or select an amber part (not verified here). Resolution: value renamed to CAUTION yellow; yellow is acceptable for a caution annunciator."),
    dict(id="I-10", refs="D5, D6, D9, R13, R23, R26", status="fixed by lead, bench check",
         text="Green 150060GS75000 is listed with Vf 3.5 V typical (RS). Driven from 3.3 V through 1.5 k (D5) or a 3.3 V GPIO through 1 k (D6), the current will be well below 1 mA and brightness is uncertain. Blue D9 likely has a similar Vf (unverified). Options: a lower Vf green such as 150060VS75000 (listed at 2.4 V, other specs unverified), or drive from V5_SYS with a transistor. Resolution: R13, R23 and R26 changed to 100 Ohm. With an InGaN Vf of roughly 2.7 to 3.0 V at a few mA (estimate, no I-V curve checked) this gives about 3 to 6 mA from 3.3 V, below the 20 mA GPIO limit even at Vf 2.6 V (7 mA). Bench check: measure each LED current; 47 Ohm is the fallback (15 mA worst case)."),
    dict(id="I-11", refs="C5, C6, C7", status="open, low impact",
         text="CL21A226MAQNNNE: a DigiKey forum post (date unknown) calls it obsolete and suggests Yageo CC0805MKX5R8BB226; LCSC/JLCPCB still list it (C45783). Also check effective capacitance of 22 uF 0805 X5R at 5 V DC bias (not verified here). Update 2026-12-09: DigiKey and Mouser list it obsolete and name CL21A226MAYNNNE or Yageo CC0805MKX5R8BB226 (Active, 25 V) as substitutes; JLCPCB still stocks it as a basic part (C45783, 4.49 M), so the JLCPCB BOM keeps it. Effective capacitance at 5 V DC bias is still not verified for either part; C5 to C7 are bulk capacitors with margin (analysis AN-05)."),
    dict(id="I-12", refs="U10, U3, U2", status="open",
         text="Cross check with verified facts: U2's rationale in design.py says V5_SYS is about 4.4 V on USB only supply. That is below MCP2562FD VDD min 4.5 V and TPS2051C VIN min 4.5 V. On USB only power the CAN transceiver and excitation switch run outside their specified supply range unless firmware disables them or the OR-ing drop is reduced."),
    dict(id="I-13", refs="D1, U1, U4", status="note",
         text="SMBJ24CA clamps at up to 38.9 V at 15.5 A, which exceeds the AP63200 absolute maximum VIN of 35 V and the INA226 36 V bus rating. Protection is adequate for bench supplies and hot plug ringing at low surge current, not for a rated Ipp event. Acceptable for this demonstrator if documented."),
    dict(id="I-14", refs="U7", status="note",
         text="design.py description says '2 kSPS'. The verified normal mode range is 20..1000 SPS; 2 kSPS is the turbo mode figure on TI's product title. Suggest wording such as 'up to 2 kSPS (turbo)'."),
    dict(id="I-15", refs="J2", status="open, workaround",
         text="FTSH-105-01-F-DV-K has a keying shroud ('-K', per a related DigiKey listing). The STLINK-V3MINIE ships with an STDC14 to STDC14 cable only (UM2910); a community report says the 14 pin plug fits a 10 pin header only when no shroud blocks it. The bench kit therefore includes an STDC14 to 10 pin adapter; alternatively use FTSH-105-01-F-DV (no shroud). Update 2026-12-09: '-K' is confirmed as a keying shroud (DigiKey 'Keying Shroud'). The STLINK-V3MINIE ships only with an STDC14 to STDC14 cable (UM2910). A 2x5 1.27 mm IDC plug, such as the MIPI10 cable supplied with the STLINK-V3SET, mates with the shrouded header. The first flash can also use USB DFU (SW2 BOOT), which needs no probe if the factory option bytes honour the BOOT0 pin (not confirmed, see the BSP README)."),
    dict(id="I-16", refs="J8, J9, J10..J13, J5", status="note",
         text="Lead brief check: 1840366 is MC 1,5/2-ST-3,5 (3.5 mm pitch) and mates with the 1844210 header; a '3,81' plug would not mate. 1840379 is the 3 pos plug MC 1,5/3-ST-3,5, not a header; the board header is 1844223 (MC 1,5/3-G-3,5). design.py descriptions are correct. Bench kit uses 1757019, 1840366 x2 and 1840379 x5."),
    dict(id="I-17", refs="J5, J10..J13", status="note",
         text="J5 (CAN) uses the same 3 pos 3.5 mm header as the AIN inputs, so a CAN cable can be plugged into an AIN port and vice versa (5V_EXC would drive CANH). Likely not destructive (MCP2562FD bus fault +/-58 V, AIN clamps rated for +/-24 V miswire) but confusing. Consider coded plugs or a different colour/pin count for CAN."),
    dict(id="I-18", refs="D2", status="note",
         text="BZT52C10-7-F power rating differs between listings (500 mW DigiKey, 370 mW LCSC). Bias is about 0.3 mA, so either is fine."),
    dict(id="I-19", refs="Q2", status="note",
         text="BSS138: onsemi lists several orderable codes for this type (for example BSS138 and BSS138-G; BSS138-T obsolete). The plain BSS138 is listed by LCSC (C52895)."),
    dict(id="I-20", refs="C30, C31, C34, C62, D8, D9, J3", status="closed",
         text="Open verification items (Verified = N): GRM1885C1H270JA01D, GRM1885C1H101JA01D, GRM1885C1H472JA01D, 150060RS75000, 150060BS75000, TSW-103-07-G-S. Values come from design.py and MPN decoding only. Closed 2026-12-09: GRM1885C1H270JA01D is no longer used (crystal change, C30 and C31 are now 8.2 pF); GRM1885C1H101JA01D, GRM1885C1H472JA01D, 150060RS75000, 150060BS75000 and TSW-103-07-G-S checked against manufacturer or distributor data (see each line's source)."),
    dict(id="I-21", refs="U5, D1, F1, SW1, SW2, SW3, SW4, J2, U8, U9", status="note",
         text="JLCPCB stock on 2026-12-09 forced these assembly choices (jlcpcb.py): U5 STM32G474RBT6 instead of RET6 (same datasheet and pinout, 128 KB flash, firmware 39 KB); D1 ST SMBJ24CA-TR instead of the Littelfuse code (same JEDEC type); F1 Littelfuse 1812L050/60MR instead of Bourns MF-MSMF050/60X-2 (same ratings); SW1 to SW3 TL3342F260QG (260 gf); SW4, J2, U8 and U9 the same parts on tape and reel. Run python3 jlcpcb.py --check N before ordering."),
    dict(id="I-22", refs="U2", status="open, stock",
         text="AP7361C-33E-13 had only 5 in stock at JLCPCB on 2026-12-09 and 0 on 2026-12-10 (`jlcpcb.py --check 2` reports it SHORT), and no pin compatible replacement was found there (its SOT-223 pinout is IN, GND tab, OUT; 1117 type regulators are GND, OUT tab, IN). If short at order time, leave U2 unplaced and solder it by hand from a DigiKey or Mouser order. The economy assembly files (REMS-DAQ-01_JLCPCB_BOM_eco.csv) already leave it off."),
    dict(id="I-23", refs="Y1, C30, C31", status="closed",
         text="Crystal changed from ABM8-16.000MHZ-B2-T (CL 18 pF, ESR 70 Ohm, C0 7 pF max: critical gm 1.77 mA/V, above the STM32G474 Gmcritmax 1.5 mA/V) to YXC X322516MLB4SI (CL 9 pF, ESR 50 Ohm, C0 3 pF max: 0.30 mA/V) with 8.2 pF C0G load capacitors. Same 3225 footprint and pin use. Analysis F-10, AN-17.")
]
