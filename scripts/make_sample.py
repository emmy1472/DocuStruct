"""Generate static/sample.pdf: a fictional 6-page hybrid inverter manual used as the demo document."""

from pathlib import Path

import pymupdf as fitz

OUT = Path(__file__).resolve().parent.parent / "static" / "sample.pdf"
INK = (0.1, 0.12, 0.18)
ACCENT = (0.85, 0.27, 0.16)
W, H = 595, 842
M = 56


def page(doc, heading, subtitle=None):
    p = doc.new_page(width=W, height=H)
    p.insert_text((M, 40), "KORA SX-5 HYBRID INVERTER  ·  USER & INSTALLATION MANUAL", fontsize=7.5, color=(0.45, 0.45, 0.5))
    p.insert_text((W - M - 30, 40), f"p. {len(doc)}", fontsize=7.5, color=(0.45, 0.45, 0.5))
    p.draw_line((M, 48), (W - M, 48), color=(0.8, 0.8, 0.82), width=0.6)
    p.insert_text((M, 92), heading, fontsize=17, fontname="hebo", color=INK)
    y = 104
    if subtitle:
        p.insert_text((M, 114), subtitle, fontsize=9.5, color=(0.4, 0.4, 0.45))
        y = 124
    return p, y + 12


def para(p, y, text, size=10.2):
    rect = fitz.Rect(M, y, W - M, y + 400)
    left = p.insert_textbox(rect, text, fontsize=size, lineheight=1.45, color=INK)
    used = 400 - left
    return y + used + 12


def sub(p, y, text):
    p.insert_text((M, y + 10), text, fontsize=11.5, fontname="hebo", color=INK)
    return y + 24


def table(p, y, headers, rows, widths):
    x0 = M
    rh = 19
    p.draw_rect(fitz.Rect(M, y, W - M, y + rh), color=None, fill=(0.93, 0.93, 0.95))
    for r, cells in enumerate([headers] + rows):
        x = x0
        for cell, w in zip(cells, widths):
            p.insert_text((x + 6, y + 13), cell, fontsize=8.8, fontname="hebo" if r == 0 else "helv", color=INK)
            x += w
        y += rh
        p.draw_line((M, y), (W - M, y), color=(0.82, 0.82, 0.85), width=0.5)
    return y + 16


def build():
    doc = fitz.open()

    # 1 — cover / overview
    p, y = page(doc, "1. PRODUCT OVERVIEW", "Model SX-5 · 5 kVA / 48 V · Firmware 2.4 · Fictional sample document for DocuStruct")
    y = para(p, y, "The Kora SX-5 is a 5 kVA pure sine wave hybrid inverter designed for homes and small offices "
             "that experience frequent grid outages. It combines an MPPT solar charge controller, a battery charger "
             "and an inverter in one wall-mounted unit, so solar panels, a battery bank and the utility grid can "
             "all supply the load.")
    y = para(p, y, "During daylight the MPPT Controller harvests power from the PV array and charges the Battery Bank. "
             "When the grid fails, the Transfer Switch moves the load to inverter power in under 10 milliseconds, "
             "fast enough that desktop computers and routers keep running. The Battery Management System (BMS) "
             "protects lithium batteries from over-charge, deep discharge and over-temperature.")
    y = sub(p, y, "What's in the box")
    y = para(p, y, "SX-5 inverter unit, wall-mounting bracket, 4 x M6 anchor bolts, RS485 / CAN communication cable, "
             "battery temperature sensor (1.5 m), Wi-Fi monitoring dongle, and this manual.")
    y = sub(p, y, "Key components")
    para(p, y, "MPPT Controller: tracks the maximum power point of the PV array. Inverter Stage: converts 48 V DC to "
         "230 V AC. Transfer Switch: switches between grid and inverter output. BMS Port: communicates with "
         "lithium batteries over CAN or RS485. LCD Panel: shows status, alarms and energy statistics.")

    # 2 — specifications
    p, y = page(doc, "2. TECHNICAL SPECIFICATIONS")
    y = para(p, y, "All ratings are measured at 25 °C ambient temperature. Derating applies above 40 °C (see Chapter 5).")
    y = sub(p, y, "Table 2.1  Electrical ratings")
    y = table(p, y, ["Parameter", "Value", "Notes"], [
        ["Rated output power", "5000 VA / 5000 W", "Continuous"],
        ["Surge power", "10000 VA", "5 seconds"],
        ["Output voltage", "230 V AC ± 5%", "Pure sine wave"],
        ["Output frequency", "50 Hz ± 0.1 Hz", ""],
        ["Battery voltage", "48 V DC", "Range 40-60 V"],
        ["Max. PV input voltage", "500 V DC", "Open-circuit, coldest day"],
        ["MPPT voltage range", "120-450 V DC", ""],
        ["Max. PV array power", "6000 W", ""],
        ["Max. charge current", "100 A", "Solar + grid combined"],
        ["Transfer time", "< 10 ms", "UPS mode"],
        ["Peak efficiency", "93%", "Inverter stage"],
    ], [190, 140, 153])
    y = sub(p, y, "Table 2.2  Physical")
    table(p, y, ["Parameter", "Value", ""], [
        ["Dimensions (W x H x D)", "330 x 485 x 135 mm", ""],
        ["Weight", "11.5 kg", ""],
        ["Ingress protection", "IP21", "Indoor use only"],
        ["Operating temperature", "-10 °C to 50 °C", ""],
        ["Cooling", "Temperature-controlled fan", ""],
    ], [190, 140, 153])

    # 3 — installation
    p, y = page(doc, "3. INSTALLATION")
    y = para(p, y, "WARNING: Installation must be carried out by a qualified electrician. Disconnect the PV array, "
             "battery and grid before opening the wiring compartment. Lethal voltages remain on the DC bus for "
             "5 minutes after shutdown.")
    y = sub(p, y, "3.1 Choosing a location")
    y = para(p, y, "Mount the inverter vertically on a non-flammable wall, indoors, away from direct sunlight and rain. "
             "Leave at least 200 mm of clearance above and below, and 100 mm on each side, for airflow. Keep the "
             "battery bank within 3 metres of the inverter to limit voltage drop on the DC cables.")
    y = sub(p, y, "3.2 Mounting steps")
    y = para(p, y, "1. Fix the wall bracket with the four M6 anchor bolts.\n2. Hang the inverter on the bracket and "
             "secure the bottom screw.\n3. Connect the battery cables first: red to BAT+, black to BAT-. Torque to 12 N·m.\n"
             "4. Connect the battery temperature sensor and the BMS communication cable.\n5. Connect AC input "
             "(grid) and AC output (load) using 6 mm² cable.\n6. Connect the PV array last, with the PV isolator OFF.")
    y = sub(p, y, "Table 3.1  Recommended cable and breaker sizes")
    table(p, y, ["Connection", "Cable size", "Breaker / fuse"], [
        ["Battery (48 V)", "35 mm² copper", "150 A DC breaker"],
        ["PV input", "4 mm² PV cable", "600 V DC isolator"],
        ["AC input (grid)", "6 mm²", "40 A AC breaker"],
        ["AC output (load)", "6 mm²", "32 A AC breaker"],
    ], [170, 150, 163])

    # 4 — battery
    p, y = page(doc, "4. BATTERY CONFIGURATION")
    y = para(p, y, "The SX-5 supports lead-acid (AGM, gel, flooded) and lithium iron phosphate (LiFePO4) batteries. "
             "For lithium batteries, set program 05 to LIB and connect the BMS cable; the inverter then follows the "
             "charge limits requested by the BMS. Without BMS communication, use program 05 = USE and enter the "
             "voltages below manually.")
    y = sub(p, y, "Table 4.1  Default charge settings by battery type")
    y = table(p, y, ["Battery type", "Bulk / absorption", "Float", "Low cut-off"], [
        ["AGM", "56.4 V", "54.0 V", "42.0 V"],
        ["Gel", "56.4 V", "54.0 V", "42.0 V"],
        ["Flooded", "58.4 V", "54.0 V", "42.0 V"],
        ["LiFePO4 (16 cells)", "56.0 V", "54.4 V", "46.0 V"],
    ], [150, 130, 100, 103])
    y = sub(p, y, "4.2 Battery sizing")
    para(p, y, "For a typical home running a refrigerator, fans, lighting, a television and a router (average load "
         "800 W), a 48 V 200 Ah LiFePO4 bank provides about 10 hours of backup at 80% depth of discharge. Lead-acid "
         "banks should not be discharged below 50% to preserve cycle life. Never mix old and new batteries in the "
         "same bank.")

    # 5 — operation
    p, y = page(doc, "5. OPERATING MODES")
    y = para(p, y, "Select the operating mode with program 01 on the LCD Panel.")
    y = sub(p, y, "Table 5.1  Output source priority")
    y = table(p, y, ["Mode", "Program 01", "Behaviour"], [
        ["Solar first", "SUB", "Solar powers loads; grid fills any shortfall"],
        ["Solar-battery-grid", "SBU", "Grid used only when battery is low"],
        ["Utility first", "UTI", "Grid powers loads; solar charges battery"],
    ], [130, 90, 263])
    y = sub(p, y, "5.2 Temperature derating")
    para(p, y, "Above 40 °C ambient the inverter reduces its output power by 2% per degree to protect the Inverter "
         "Stage. At 50 °C the maximum continuous output is therefore 4000 W. If the heat-sink temperature exceeds "
         "90 °C the unit shuts down with fault code 02 and restarts automatically once it cools below 70 °C.")

    # 6 — troubleshooting
    p, y = page(doc, "6. TROUBLESHOOTING")
    y = para(p, y, "Fault codes appear on the LCD Panel. Note the code before resetting the inverter.")
    y = sub(p, y, "Table 6.1  Fault codes")
    y = table(p, y, ["Code", "Meaning", "What to do"], [
        ["01", "Fan locked", "Clean or replace the cooling fan"],
        ["02", "Over-temperature", "Improve ventilation; reduce load"],
        ["03", "Battery voltage too high", "Check charge settings in program 26"],
        ["04", "Battery voltage too low", "Charge battery; check low cut-off"],
        ["05", "Output short circuit", "Disconnect loads, find the fault"],
        ["07", "Overload", "Reduce load below 5000 W"],
        ["08", "BMS communication lost", "Check CAN / RS485 cable and program 05"],
    ], [50, 170, 263])
    y = sub(p, y, "Warranty and support")
    para(p, y, "The SX-5 carries a 2-year limited warranty from the date of purchase, extendable to 5 years when the "
         "unit is registered online within 30 days and installed by a certified installer. The warranty does not "
         "cover damage from lightning, flooding, incorrect wiring or batteries connected with reversed polarity.")

    OUT.parent.mkdir(exist_ok=True)
    doc.save(OUT, deflate=True, garbage=4)
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB, {len(doc)} pages)")


if __name__ == "__main__":
    build()
