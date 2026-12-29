"""Sonuçları seçilen dilde Excel veya CSV olarak yazar."""
import csv
import io
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .i18n import strings

ELECTRICAL = ("parameter", "symbol", "min", "typ", "max", "unit", "condition", "section", "page")
COLUMNS = {
    "voltage": ELECTRICAL,
    "current": ELECTRICAL,
    "pins": ("pin", "name", "type", "description", "note", "page"),
}
_NUMBER = re.compile(r"[+-]?\d+(\.\d+)?")
_WIDTHS = {"parameter": 44, "condition": 40, "description": 60, "note": 32, "section": 24, "file": 30, "name": 18}


def _rows(results: list[dict], kind: str, t: dict):
    for r in results:
        for row in r[kind]:
            yield [r["file"]] + [t[row[c]] if c == "section" else row[c] for c in COLUMNS[kind]]


def to_xlsx(results: list[dict], lang: str) -> bytes:
    t = strings(lang)
    book = Workbook()
    book.remove(book.active)
    for kind, columns in COLUMNS.items():
        sheet = book.create_sheet(t[kind])
        keys = ("file", *columns)
        sheet.append([t[k] for k in keys])
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F5C4A")
        for n, row in enumerate(_rows(results, kind, t), 2):
            for c, (key, value) in enumerate(zip(keys, row), 1):
                cell = sheet.cell(n, c)
                if key in ("min", "typ", "max") and _NUMBER.fullmatch(value):
                    cell.value = float(value)
                elif isinstance(value, str):
                    cell.value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)
                    cell.data_type = "s"  # "=" ile başlayan metin formül sayılmasın
                else:
                    cell.value = value
                cell.alignment = Alignment(vertical="top", wrap_text=key in ("parameter", "condition", "description", "note"))
        for c, key in enumerate(keys, 1):
            sheet.column_dimensions[get_column_letter(c)].width = _WIDTHS.get(key, 12)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def to_csv(results: list[dict], kind: str, lang: str) -> bytes:
    t = strings(lang)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([t[k] for k in ("file", *COLUMNS[kind])])
    for row in _rows(results, kind, t):
        writer.writerow(["'" + v if isinstance(v, str) and v[:1] in ("=", "@") else v for v in row])
    return out.getvalue().encode("utf-8-sig")  # Excel Türkçe/Hintçe harfleri doğru açsın
