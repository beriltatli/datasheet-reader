"""Test için uydurma bir datasheet üretir (gerçek bir bileşen değildir)."""
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

GRID = TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 8)])


def build(path):
    st = getSampleStyleSheet()
    pins = Table([["Pin", "", "Type", "Description"], ["No.", "Name", "", ""],
                  ["1", "VIN", "Power", "Supply input"], ["2", "GND", "Power", "Ground"],
                  ["3", "EN", "Input", "Enable, active high"], ["4", "OUT", "Output", "Regulated output"]])
    pins.setStyle(TableStyle([*GRID.getCommands(), ("SPAN", (0, 0), (1, 0)), ("SPAN", (2, 0), (2, 1)), ("SPAN", (3, 0), (3, 1))]))
    elec = Table([["Symbol", "Parameter", "Conditions", "Min", "Typ", "Max", "Unit"],
                  ["VOUT", "Output voltage", "IOUT = 10 mA", "3.234", "3.3", "3.366", "V"],
                  ["IQ", "Quiescent current", "EN = high", "", "55", "80", "µA"],
                  ["", "", "EN = low", "", "0.1", "1", "µA"],
                  ["SR", "Slew rate", "", "", "2", "", "V/µs"],
                  ["TSD", "Thermal shutdown", "", "", "150", "", "°C"]])
    elec.setStyle(TableStyle([*GRID.getCommands(), ("SPAN", (0, 2), (0, 3)), ("SPAN", (1, 2), (1, 3))]))
    head = lambda s: Paragraph(s, st["Heading2"])
    SimpleDocTemplate(str(path), pagesize=A4, title="DEMO3300").build([
        Paragraph("DEMO3300 (fictional part)", st["Title"]), head("1 Pin Description"), pins, Spacer(1, 20),
        head("2 Absolute Maximum Ratings"),
        Table([["Parameter", "Rating"], ["Input voltage VIN", "-0.3 V to +6 V"], ["Output current", "500 mA"],
               ["Storage temperature", "-65 °C to +150 °C"]], style=GRID),
        PageBreak(), head("3 Electrical Characteristics"), elec])


def build_borderless(path):
    """Çizgisi olmayan, yalnızca hizalamayla kurulmuş tablo."""
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 9)

    def line(y, *cells):
        for x, s in cells:
            c.drawString(x, y, s)

    line(780, (50, "6.1 Absolute Maximum Ratings"))
    line(760, (330, "MIN"), (400, "MAX"), (460, "UNIT"))
    line(745, (50, "Supply voltage, VCC"), (330, "-0.3"), (400, "7"), (460, "V"))
    line(730, (50, "Output current"), (400, "40"), (460, "mA"))
    line(640, (50, "6.5 Electrical Characteristics"))
    line(620, (50, "PARAMETER"), (190, "TEST CONDITIONS"), (330, "MIN"), (370, "TYP"), (410, "MAX"), (460, "UNIT"))
    line(605, (50, "VOH Output high voltage"), (190, "IOH = -4 mA"), (330, "2.4"), (370, "3.1"), (460, "V"))
    line(590, (190, "IOH = -8 mA"), (330, "2.0"), (460, "V"))
    line(575, (50, "ICC Supply current"), (190, "No load"), (370, "1.5"), (410, "3"), (460, "mA"))
    c.save()


if __name__ == "__main__":
    here = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
    build(here / "DEMO3300.pdf")
    build_borderless(here / "DEMO7000_cizgisiz.pdf")
