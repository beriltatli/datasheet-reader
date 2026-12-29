import io
import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook
from reportlab.pdfgen import canvas

ROOT = Path(__file__).parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "ornek")]

from datasheet_okuyucu.export import to_csv, to_xlsx  # noqa: E402
from datasheet_okuyucu.extractor import clean, extract, parse_unit  # noqa: E402
from datasheet_okuyucu.i18n import LANGS, STRINGS  # noqa: E402
from datasheet_okuyucu.web import app  # noqa: E402
from ornek_olustur import build, build_borderless  # noqa: E402


@pytest.fixture(scope="session")
def pdf(tmp_path_factory):
    path = tmp_path_factory.mktemp("pdf") / "demo.pdf"
    build(path)
    return path


@pytest.fixture(scope="session")
def result(pdf):
    return extract(str(pdf))


def brief(rows):
    return [(r.section, r.parameter, r.condition, r.min, r.typ, r.max, r.unit, r.page) for r in rows]


def test_voltage(result):
    assert brief(result.voltage) == [
        ("abs_max", "Input voltage VIN", "", "-0.3", "", "+6", "V", 1),
        ("electrical", "Output voltage", "IOUT = 10 mA", "3.234", "3.3", "3.366", "V", 2),
    ]


def test_current_inherits_merged_cells(result):
    assert brief(result.current) == [
        ("abs_max", "Output current", "", "", "", "500", "mA", 1),
        ("electrical", "Quiescent current", "EN = high", "", "55", "80", "µA", 2),
        ("electrical", "Quiescent current", "EN = low", "", "0.1", "1", "µA", 2),
    ]


def test_pins(result):
    assert [(p.pin, p.name, p.type, p.description) for p in result.pins] == [
        ("1", "VIN", "Power", "Supply input"), ("2", "GND", "Power", "Ground"),
        ("3", "EN", "Input", "Enable, active high"), ("4", "OUT", "Output", "Regulated output"),
    ]


def test_borderless(tmp_path):
    build_borderless(tmp_path / "b.pdf")
    r = extract(str(tmp_path / "b.pdf"))
    assert brief(r.voltage) == [
        ("abs_max", "Supply voltage, VCC", "", "-0.3", "", "7", "V", 1),
        ("electrical", "VOH Output high voltage", "IOH = -4 mA", "2.4", "3.1", "", "V", 1),
        ("electrical", "VOH Output high voltage", "IOH = -8 mA", "2.0", "", "", "V", 1),
    ]
    assert brief(r.current) == [
        ("abs_max", "Output current", "", "", "", "40", "mA", 1),
        ("electrical", "ICC Supply current", "No load", "", "1.5", "3", "mA", 1),
    ]
    assert r.warnings == ["no_pins"]


def test_shaded_blocks_keep_every_row(tmp_path):
    """Çizgisiz, gölgeli hücreler: ortalanmış "ESD" adı üç satıra da yazılmalı."""
    c = canvas.Canvas(str(tmp_path / "s.pdf"))
    c.setFont("Helvetica", 9)
    xs = [(50, 130), (182, 100), (284, 60), (346, 60)]

    def cell(col, top, height, text):
        x, w = xs[col]
        c.setFillGray(0.85)
        c.rect(x, top - height, w, height, stroke=0, fill=1)
        c.setFillGray(0)
        c.drawString(x + 5, top - height / 2 - 3, text)

    c.drawString(50, 740, "2 Absolute maximum ratings")
    for col, text in enumerate(("Parameter", "Condition", "Max", "Units")):
        cell(col, 720, 18, text)
    cell(0, 700, 18, "Supply voltage"), cell(1, 700, 18, "VDD pin"), cell(2, 700, 18, "4.25"), cell(3, 700, 18, "V")
    cell(0, 680, 58, "ESD")
    for n, row in enumerate((("HBM", "2", "kV"), ("CDM", "500", "V"), ("MM", "200", "V"))):
        for col, text in enumerate(row, 1):
            cell(col, 680 - 20 * n, 18, text)
    c.save()
    rows = extract(str(tmp_path / "s.pdf")).voltage
    assert [(r.parameter, r.condition, r.max, r.unit) for r in rows] == [
        ("Supply voltage", "VDD pin", "4.25", "V"), ("ESD", "HBM", "2", "kV"), ("ESD", "CDM", "500", "V"), ("ESD", "MM", "200", "V")]


@pytest.mark.parametrize("text,expected", [
    ("V", ("voltage", "V")), ("mV", ("voltage", "mV")), ("KV", ("voltage", "kV")), ("Volts", ("voltage", "V")), ("μA", ("current", "µA")),
    ("uA", ("current", "µA")), ("V/µs", None), ("mV/°C", None), ("Hz", None), ("mAh", None), ("", None),
])
def test_units(text, expected):
    assert parse_unit(text) == expected


GRID = [("GRID", (0, 0), (-1, -1), 0.5, "black")]


def make(path, *tables):
    from reportlab.platypus import PageBreak, SimpleDocTemplate, Table
    story = []
    for data, *style in tables:
        story += [Table(data, colWidths=[450 / len(data[0])] * len(data[0]), style=GRID + style), PageBreak()]
    SimpleDocTemplate(str(path)).build(story)
    return extract(str(path))


def test_mode_columns(tmp_path):
    """Sütunları min/typ/max değil çalışma modu olan akım tablosu."""
    r = make(tmp_path / "m.pdf", ([
        ["Mode", "", "High", "", "Low", "Unit"],
        ["ODR", "", "1000", "500", "21", "Hz"],
        ["Typical IDD", "Filter off", "182", "155", "42", "µA"],
        ["", "Filter on", "183", "156", "43", ""]],
        ("SPAN", (2, 0), (3, 0)), ("SPAN", (0, 0), (1, 0)), ("SPAN", (0, 1), (1, 1)), ("SPAN", (0, 2), (0, 3)), ("SPAN", (5, 2), (5, 3))))
    assert [(e.parameter, e.condition, e.typ, e.unit) for e in r.current] == [
        ("Typical IDD", f"Filter {f}; {m}; ODR = {o} Hz", v, "µA") for f, m, o, v in (
            ("off", "High", 1000, "182"), ("off", "High", 500, "155"), ("off", "Low", 21, "42"),
            ("on", "High", 1000, "183"), ("on", "High", 500, "156"), ("on", "Low", 21, "43"))]


def test_table_continues_on_next_page(tmp_path):
    r = make(tmp_path / "c.pdf",
             ([["Parameter", "Min", "Typ", "Max", "Unit"], ["Supply current", "", "1", "2", "mA"]],),
             ([["Leakage current", "", "3", "5", "nA"], ["Input voltage", "", "-0.5 to 3", "", "V"]],))
    assert [(e.parameter, e.typ, e.max, e.page) for e in r.current] == [
        ("Supply current", "1", "2", 1), ("Leakage current", "3", "5", 2)]
    assert [(e.min, e.typ, e.max) for e in r.voltage] == [("-0.5", "", "3")]


def test_unread_pages_are_reported(tmp_path):
    c = canvas.Canvas(str(tmp_path / "u.pdf"))
    for y, text in ((700, "Current consumption"), (680, "Active mode draws about 5 mA"), (660, "Sleep mode draws about 2 µA")):
        c.drawString(50, y, text)
    c.save()
    assert extract(str(tmp_path / "u.pdf")).unread_pages == [1]


def test_subscripts():
    assert clean("V DDIO +0.3") == "VDDIO +0.3"
    assert clean("V IL , Low") == "VIL , Low"


def test_translations_complete():
    keys = set(STRINGS["tr"])
    assert set(LANGS) == {"tr", "en", "hi"}
    for lang in LANGS:
        assert set(STRINGS[lang]) == keys
        assert all(STRINGS[lang].values())


@pytest.mark.parametrize("lang", LANGS)
def test_exports(result, lang):
    data = [result.to_dict()]
    data[0]["voltage"][0]["parameter"] = "=1+1"
    book = load_workbook(io.BytesIO(to_xlsx(data, lang)))
    t = STRINGS[lang]
    assert book.sheetnames == [t["voltage"], t["current"], t["pins"]]
    sheet = book[t["voltage"]]
    assert sheet["I1"].value == t["section"] and sheet["I2"].value == t["abs_max"]
    assert sheet["B2"].data_type == "s" and sheet["D2"].value == -0.3
    text = to_csv(data, "voltage", lang).decode("utf-8-sig")
    assert t["parameter"] in text and "'=1+1" in text


def test_web(pdf):
    client = app.test_client()
    assert client.get("/").status_code == 200
    ok = client.post("/api/extract", data={"pdf": (io.BytesIO(pdf.read_bytes()), "demo.pdf")})
    assert ok.status_code == 200 and len(ok.json["pins"]) == 4
    assert client.post("/api/export/xlsx", json={"results": [ok.json], "lang": "hi"}).status_code == 200
    bad = client.post("/api/extract", data={"pdf": (io.BytesIO(b"hello"), "x.pdf")})
    assert (bad.status_code, bad.json["error"]) == (400, "err_not_pdf")
    broken = client.post("/api/extract", data={"pdf": (io.BytesIO(b"%PDF-1.4 broken"), "x.pdf")})
    assert (broken.status_code, broken.json["error"]) == (422, "err_unreadable")


# ------------------------------------------------ TI ve onsemi düzenleri (LM317, LM358, P2N2222A)


def draw(path, xs, rows, texts, title="Electrical Characteristics"):
    """Elle çizilmiş tablo: rows = [(üst, alt, dikey çizgi x'leri)], texts = [(x, y, metin, sağa_hizalı)]."""
    c = canvas.Canvas(str(path), pagesize=(600, 400))
    c.setFont("Helvetica", 9)
    c.drawString(xs[0], 370, title)
    for top, bottom, lines in rows:
        for y in (top, bottom):
            c.line(xs[0], 400 - y, xs[-1], 400 - y)
        for x in lines:
            c.line(x, 400 - top, x, 400 - bottom)
    for x, y, text, right in texts:
        (c.drawRightString if right else c.drawString)(x, 400 - y, text)
    c.save()


def test_values_without_column_lines(tmp_path):
    """TI: gövdede MIN/TYP/MAX arasında çizgi yok, sayılar başlığın sağ kenarına hizalı."""
    xs = [50, 250, 300, 350, 400, 460]
    ends = [50, 250, 400, 460]
    head = [(55, 62, "PARAMETER", 0), (296, 62, "MIN", 1), (346, 62, "TYP", 1), (396, 62, "MAX", 1), (410, 62, "UNIT", 0)]
    body = [(55, 82, "Reference voltage", 0), (296, 82, "1.2", 1), (346, 82, "1.25", 1), (396, 82, "1.3", 1), (410, 82, "V", 0),
            (55, 102, "Offset voltage", 0), (346, 102, "3", 1), (396, 102, "7", 1), (410, 102, "mV", 0),
            (55, 122, "Output current", 0), (296, 122, "10", 1), (346, 122, "20", 1), (410, 122, "mA", 0),
            (55, 142, "Bias current", 0), (396, 142, "-50", 1), (410, 142, "nA", 0)]
    draw(tmp_path / "ti.pdf", xs, [(50, 70, xs), (70, 90, ends), (90, 110, ends), (110, 130, ends), (130, 150, ends)], head + body)
    r = extract(str(tmp_path / "ti.pdf"))
    assert [(e.parameter, e.min, e.typ, e.max, e.unit) for e in r.voltage + r.current] == [
        ("Reference voltage", "1.2", "1.25", "1.3", "V"), ("Offset voltage", "", "3", "7", "mV"),
        ("Output current", "10", "20", "", "mA"), ("Bias current", "", "", "-50", "nA"),
    ]


def test_spanning_conditions_reach_every_row(tmp_path):
    """Parça adı iki satıra yayılıyor: alt satır da hangi parçaya ait olduğunu söylemeli."""
    xs = [50, 150, 220, 300, 350, 400, 460]
    texts = [(55, 62, "Parameter", 0), (155, 62, "Test conditions", 0), (305, 62, "Min", 0), (355, 62, "Max", 0), (405, 62, "Unit", 0)]
    texts += [(55, 82, "Bias current", 0), (155, 82, "LM358A", 0), (355, 82, "100", 0), (405, 82, "nA", 0),
              (225, 102, "TA = 70 C", 0), (355, 102, "200", 0)]
    path = tmp_path / "span.pdf"
    # İki satırı yalnızca koşulun sağ yarısında ve değerlerde ayıran çizgi
    c = canvas.Canvas(str(path), pagesize=(600, 400))
    c.setFont("Helvetica", 9)
    c.drawString(50, 370, "Electrical Characteristics")
    for y in (50, 70, 110):
        c.line(50, 400 - y, 460, 400 - y)
    c.line(220, 310, 400, 310)
    for x in xs:
        c.line(x, 330 if x == 220 else 350, x, 290)
    for x, y, t, _ in texts:
        c.drawString(x, 400 - y, t)
    c.save()
    r = extract(str(path))
    assert [(e.parameter, e.condition, e.max, e.unit) for e in r.current] == [
        ("Bias current", "LM358A", "100", "nA"), ("Bias current", "LM358A TA = 70 C", "200", "nA")]


def test_header_in_its_own_box(tmp_path):
    """onsemi: başlık ayrı kutuda, koşullar parametre adının altında ve her birinin kendi değeri var."""
    xs = [50, 300, 350, 400, 450, 500]
    texts = [(x + 5, 62, t, 0) for x, t in zip(xs, ["Characteristic", "Symbol", "Min", "Max", "Unit"])]
    texts += [(55, 85, "OFF CHARACTERISTICS", 0),
              (55, 104, "Collector Cutoff Current", 0), (305, 104, "ICBO", 0), (455, 104, "nAdc", 0),
              (70, 114, "(VCB = 60 Vdc, IE = 0)", 0), (355, 114, "-", 0), (405, 114, "0.5", 0),
              (70, 124, "(VCB = 60 Vdc, TA = 150 C)", 0), (355, 124, "-", 0), (405, 124, "10", 0),
              (55, 142, "Breakdown Voltage", 0), (305, 142, "VCEO", 0), (455, 142, "Vdc", 0),
              (70, 152, "(IC = 10 mAdc, IB = 0)", 0), (355, 152, "40", 0), (405, 152, "-", 0)]
    draw(tmp_path / "on.pdf", xs, [(50, 70, xs), (94, 130, xs), (130, 160, xs)], texts)
    r = extract(str(tmp_path / "on.pdf"))
    assert [(e.parameter, e.symbol, e.condition, e.min, e.max, e.unit) for e in r.current + r.voltage] == [
        ("Collector Cutoff Current", "ICBO", "(VCB = 60 Vdc, IE = 0)", "", "0.5", "nA"),
        ("Collector Cutoff Current", "ICBO", "(VCB = 60 Vdc, TA = 150 C)", "", "10", "nA"),
        ("Breakdown Voltage", "VCEO", "(IC = 10 mAdc, IB = 0)", "40", "", "V"),
    ]


def test_pin_numbers_per_package(tmp_path):
    """PIN başlığı altında kılıf başına bir numara sütunu."""
    xs = [50, 120, 190, 260, 300, 500]
    texts = [(55, 62, "PIN", 0)]
    texts += [(x + 5, y, t, 0) for y, row in [
        (82, ["NAME", "TO-220", "SOT-223", "I/O", "DESCRIPTION"]), (102, ["ADJ", "1", "1", "I", "Adjust pin"]),
        (122, ["OUT", "2, TAB", "4", "O", "Output"]), (142, ["IN", "3", "3", "I", "Input"])] for x, t in zip(xs, row)]
    draw(tmp_path / "pin.pdf", xs, [(50, 70, [50, 260, 300, 500])] + [(y, y + 20, xs) for y in (70, 90, 110, 130)], texts)
    r = extract(str(tmp_path / "pin.pdf"))
    assert [(p.pin, p.name, p.note) for p in r.pins] == [
        ("1", "ADJ", ""), ("2, TAB / 4", "OUT", "TO-220: 2, TAB; SOT-223: 4"), ("3", "IN", "")]


def test_undecoded_micro():
    assert clean("(cid:3)Adc") == "µAdc"
    assert clean("IC = 10 (cid:3)Adc") == "IC = 10 µAdc"
    assert clean("30(cid:2)V") == "30V"  # sayıya bitişik glif boşluktur, µ değil


def test_comparison_table(tmp_path):
    """TI: sütunlar parça adı; ara satır, altındaki satırların hangi parçaya ait olduğunu değiştirir."""
    r = make(tmp_path / "cmp.pdf", ([
        ["IOUT", "PARAMETER", "LM317", "LM317HV", "UNIT"],
        ["1.5A", "Input voltage range", "4.25 to 40", "4.25 - 60", "V"],
        ["", "Load regulation", "1.5", "1", "%"],
        ["", "Offset (max)", "3\n2", "7", "mV"],
        ["", "Bias (typ / max)", "20 / 250\n15 / 100", "20 / 150", "mV"],
        ["0.1A", "", "LM317L", "", ""],
        ["", "Input voltage range", "3.75 to 40", "", "V"]],
        ("SPAN", (0, 1), (0, 4)), ("SPAN", (0, 5), (0, 6))))
    assert [(e.parameter, e.condition, e.min, e.typ, e.max) for e in r.voltage] == [
        ("Input voltage range", "IOUT = 1.5A; LM317", "4.25", "", "40"),
        ("Input voltage range", "IOUT = 1.5A; LM317HV", "4.25", "", "60"),
        ("Offset (max)", "IOUT = 1.5A; LM317", "", "", "3 / 2"),
        ("Offset (max)", "IOUT = 1.5A; LM317HV", "", "", "7"),
        ("Bias (typ / max)", "IOUT = 1.5A; LM317", "", "20 / 15", "250 / 100"),
        ("Bias (typ / max)", "IOUT = 1.5A; LM317HV", "", "20", "150"),
        ("Input voltage range", "IOUT = 0.1A; LM317L", "3.75", "", "40")]


def symbol(path, *texts):
    c = canvas.Canvas(str(path), pagesize=(600, 400))
    c.setFont("Helvetica", 9)
    for x, y, text in texts:
        c.drawCentredString(x, 400 - y, text)
    c.save()
    return extract(str(path))


def test_pins_from_transistor_symbol(tmp_path):
    drawn = [(400, 80, "COLLECTOR"), (400, 90, "1"), (350, 120, "2"), (350, 130, "BASE"), (402, 160, "3"), (402, 170, "EMITTER")]
    r = symbol(tmp_path / "npn.pdf", *drawn)
    assert [(p.pin, p.name) for p in r.pins] == [("1", "Collector"), ("2", "Base"), ("3", "Emitter")]
    assert "pins_from_drawing" in r.warnings and "no_pins" not in r.warnings
    # Bir numara eksikse ya da çelişkiliyse tahmin yürütülmez
    assert symbol(tmp_path / "eksik.pdf", *drawn[:-2], drawn[-1]).pins == []
    assert symbol(tmp_path / "celiski.pdf", *drawn, (400, 70, "2")).pins == []


def test_figure_labels_are_not_unread_values(tmp_path):
    """Şema ve grafik etiketleri uyarı üretmez, adı olan değerler üretir."""
    title = (200, 40, "ELECTRICAL CHARACTERISTICS")
    figure = [(100, 80, "+30 V +30 V"), (100, 110, "VCE = 10 V"), (100, 140, "-14 V")]
    assert symbol(tmp_path / "f.pdf", title, *figure).unread_pages == []
    named = [(200, 200, "Supply voltage up to 5 V"), (200, 230, "Leakage below 10 nA")]
    assert symbol(tmp_path / "g.pdf", title, *figure, *named).unread_pages == [1]
