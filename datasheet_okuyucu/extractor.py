"""PDF datasheet'lerden voltaj, akım ve pin satırlarını çıkaran motor.

Akış:
  1. pypdfium2 ile sayfaların metni hızla taranır, tablo içermesi olası sayfalar seçilir.
  2. pdfplumber çizgili tabloları bulur; sütunlar başlıklarına göre anlamlandırılır.
  3. Çizgisiz tablolar için kelimelerin sayfadaki konumu kullanılır.
Değerler datasheet'te yazdığı gibi (metin olarak) saklanır, tahmin yürütülmez.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

import pdfplumber
import pypdfium2

# ---------------------------------------------------------------- veri tipleri


@dataclass
class Electrical:
    section: str  # abs_max | recommended | electrical
    parameter: str
    symbol: str
    condition: str
    min: str
    typ: str
    max: str
    unit: str
    page: int


@dataclass
class Pin:
    pin: str
    name: str
    type: str
    description: str
    note: str
    page: int


@dataclass
class Result:
    file: str
    pages: int = 0
    voltage: list[Electrical] = field(default_factory=list)
    current: list[Electrical] = field(default_factory=list)
    pins: list[Pin] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unread_pages: list[int] = field(default_factory=list)  # değer var gibi ama satır çıkmadı

    def to_dict(self) -> dict:
        return asdict(self)


# ------------------------------------------------------------- metin yardımcıları

# Symbol fontundan gelen özel karakterler ve eş anlamlı işaretler
_CHARS = str.maketrans({
    "\uf0b0": "°", "\uf06d": "µ", "\uf0b1": "±", "\uf02d": "-", "\uf02b": "+",
    "\uf0b3": "≥", "\uf0a3": "≤", "\uf057": "Ω", "μ": "µ", "−": "-", "–": "-",
    "‐": "-", "‑": "-", "—": "-", "\u00a0": " ", "\u00ad": "-",
})


def clean(text: str | None) -> str:
    text = (text or "").translate(_CHARS)
    # Fontu çözülemeyen glif: "10 (cid:3)Adc". Birimin önünde ayrı duran tek özel karakter µ'dür
    text = re.sub(r"(?:^|(?<=\s))\(cid:\d+\)(?=[AVFWHs](?:dc|rms|pp)?\b)", "µ", text)
    text = re.sub(r"\(cid:\d+\)", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\bI 2 C\b", "I2C", text)
    # Alt simge yüzünden ayrılan semboller: "V DDIO" -> "VDDIO", "I OL" -> "IOL"
    return re.sub(r"(?<![A-Za-z])([VIR]) (?=(?:[A-Z]{2,}|hys|out|in|dd|cc)[\w.]*(?![\w]))", r"\1", text)


def _glue(words: list[dict]) -> str:
    """Soldan sağa sıralı kelimeleri birleştirir; bitişik alt simgeyi boşluksuz ekler (V + S -> VS)."""
    out, prev, base = "", None, None
    for w in words:
        size = w["bottom"] - w["top"]
        sub = (prev and w["x0"] - prev["x1"] < 1 and size < 0.85 * (base["bottom"] - base["top"])
               and re.fullmatch(r"\W*[A-Zaeh]", base["text"]) and w["text"][0].isalpha())
        base = base if sub else w  # "V C M": iki parça da V'nin alt simgesidir
        out += w["text"] if sub or not out else " " + w["text"]
        prev = w
    return out


def _lines(words: list[dict]) -> list[tuple[float, str]]:
    """Kelimeleri satırlara toplar. Alt simgeler (V_DD) ait oldukları satırda kalır."""
    groups: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (w["top"] + w["bottom"]) / 2):
        mid = (w["top"] + w["bottom"]) / 2
        if groups:
            ref = max(groups[-1], key=lambda g: g["bottom"] - g["top"])
            height = max(ref["bottom"] - ref["top"], w["bottom"] - w["top"])
            if mid - (ref["top"] + ref["bottom"]) / 2 < 0.55 * height:
                groups[-1].append(w)
                continue
        groups.append([w])
    out = []
    for g in groups:
        ref = max(g, key=lambda x: x["bottom"] - x["top"])
        g.sort(key=lambda x: x["x0"])
        text = clean(_glue(g))
        if text:
            out.append(((ref["top"] + ref["bottom"]) / 2, text))
    return out


def _join(lines: list[tuple[float, str]]) -> str:
    out = ""
    for _, t in lines:
        if re.search(r"[a-z]-$", out) and t[:1].islower():
            out = out[:-1] + t  # satır sonunda bölünmüş kelime
        else:
            out = f"{out} {t}".strip()
    return out


def _join_value(lines: list[tuple[float, str]]) -> str:
    """Değer hücresini birleştirir: "0.7*VD" + "DIO" -> "0.7*VDDIO", "2.4" + "3.0" -> "2.4 / 3.0"."""
    out = ""
    for _, t in lines:
        if re.search(r"[A-Z]$", out) and re.match(r"[A-Z]", t):
            out += t
        elif re.search(r"\d$", out) and re.match(r"[-+±]?\d", t):
            out += " / " + t
        else:
            out = f"{out} {t}".strip()
    return out


# ---------------------------------------------------------------- birim ve değer

_VOLT = re.compile(r"^([kKmµun]?)(?:V|[Vv]olts?)(?:rms|RMS|pp|p-p|PP|DC|dc)?$")
_AMP = re.compile(r"^([kmµunpf]?)(?:A|[Aa]mps?|[Aa]mperes?)(?:rms|RMS|pp|p-p|DC|dc)?$")
_INLINE = re.compile(r"\d\s*([kmµunp]?[VA])(?![A-Za-z/_])")
_RANGE = re.compile(r"^(.+?)\s*(?:\bto\b|~|…|\.{2,3})\s*(.+)$", re.I)


def parse_unit(text: str) -> tuple[str, str] | None:
    """'mA' -> ('current', 'mA'). Voltaj/akım değilse None (V/µs, mV/°C gibi)."""
    text = re.sub(r"\s*\(\d+\)$", "", clean(text)).strip(" []()")
    if m := _VOLT.match(text):
        return "voltage", m[1].replace("u", "µ").replace("K", "k") + "V"
    if m := _AMP.match(text):
        return "current", m[1].replace("u", "µ") + "A"
    return None


def _strip_unit(value: str) -> str:
    return re.sub(r"(?<=[\d.])\s*[kmµunp]?[VA](?![A-Za-z/_])", "", value).strip()


def _has_value(text: str) -> bool:
    return bool(re.search(r"\d|V[A-Z(]|GND", text, re.I))


# ---------------------------------------------------------------- sütun başlıkları


def _norm(text: str) -> str:
    text = re.sub(r"\(\s*\d+\s*\)|[*:.\[\]†]", " ", clean(text).lower())
    return re.sub(r"\s+", " ", text).strip()


_ELEC = [
    ("min", r"min(imum)?( value)?"),
    ("typ", r"typ(ical)?( value)?|nom(inal)?"),
    ("max", r"max(imum)?|max(imum)? (value|rating)s?"),
    ("unit", r"units?"),
    ("value", r"values?|limits?"),
    ("rating", r"(absolute maximum )?ratings?"),
    ("symbol", r"symbols?|sym"),
    ("cond", r"(test )?conditions?( ?/ ?comments?)?|remarks?|comments?"),
    ("param", r"parameters?( name)?|characteristics?|specifications?|items?|description"),
]
_PIN = [
    ("no", r"(.* )?(pin|ball|terminal|lead|pad) ?(no|number|num|#)|no|number|#"),
    ("name", r"((pin|signal|ball|terminal|pad) ?)?name|signal|symbol|mnemonic"),
    ("type", r"(pin )?(i ?/ ?o)( type)?|(pin |signal )?type|direction|dir"),
    ("desc", r".*\b(functions?|descriptions?)\b.*"),
    ("pin", r"pins?|terminals?|balls?"),
]
_NOT_PIN = re.compile(r"\b(bits?|registers?|addr(ess)?|hex|default|min|max|typ|units?|reset)\b")
_VALUES = ("min", "typ", "max", "value")


def _role(text: str, table: list) -> str | None:
    text = _norm(text)
    return next((r for r, rx in table if text and re.fullmatch(rx, text)), None)


def _elec_roles(texts: list[str]) -> list[str | None] | None:
    roles = [_role(t, _ELEC) for t in texts]
    if "rating" in roles:
        # "Parameter | Rating" -> değer; "Symbol | Ratings | Value" -> parametre adı
        is_value = "param" in roles and not set(roles) & set(_VALUES)
        roles = [("value" if is_value else "param") if r == "rating" else r for r in roles]
    vals = {r for r in roles if r in _VALUES}
    if not vals:
        return None
    if "unit" in roles or len(vals) >= 2 or ("value" in vals and "param" in roles):
        return roles
    return None


def _pin_roles(texts: list[str]) -> list[str | None] | None:
    joined = " ".join(_norm(t) for t in texts)
    roles = [_role(t, _PIN) for t in texts]
    if any(_NOT_PIN.search(_norm(t)) for t, r in zip(texts, roles) if r is None or r == "desc" and "bit" in t.lower()):
        return None
    if "pin" in roles:
        sub = "no" if "name" in roles or "no" not in roles else "name"
        roles = [sub if r == "pin" else r for r in roles]
    if "name" not in roles or not {"no", "desc"} & set(roles):
        return None
    if not re.search(r"\b(pin|ball|terminal|pad|lead)s?\b|#", joined) and "no" not in roles:
        return None
    return roles


# ---------------------------------------------------------------- bölüm başlığı

_SECTIONS = [
    ("abs_max", re.compile(r"(absolute\s+)?maximum\s+ratings?|absolute\s+max", re.I)),
    ("recommended", re.compile(r"(recommended|normal)?\s*operating\s+(conditions?|ratings?)", re.I)),
    ("electrical", re.compile(r"(electrical|dc|ac|static|dynamic)\s+(\w+\s+)?(characteristics?|specifications?)"
                              r"|power\s+consumption|current\s+consumption|(specifications?|characteristics)$", re.I)),
]


def _section_of(line: str) -> str | None:
    if len(line) > 90:  # paragraf, başlık değil
        return None
    return next((name for name, rx in _SECTIONS if rx.search(line)), None)


# ---------------------------------------------------------------- satır üretimi

Cells = dict[str, list[tuple[float, str]]]


def _split(cells: Cells, anchors: list[float], numeric: tuple[str, ...]) -> list[Cells]:
    """Bir hücreye yığılmış satırları, referans y konumlarına göre ayırır."""
    if len(anchors) < 2:
        return [cells]
    pitch = min(b - a for a, b in zip(anchors, anchors[1:]))
    rows: list[Cells] = [{} for _ in anchors]
    for role, lines in cells.items():
        for y, text in lines:
            near = min(range(len(anchors)), key=lambda i: abs(anchors[i] - y))
            if role not in numeric and abs(anchors[near] - y) > 0.45 * pitch:
                near = max((i for i, a in enumerate(anchors) if a <= y), default=0)
            rows[near].setdefault(role, []).append((y, text))
    return rows


def _parameter(lines: list[tuple[float, str]]) -> str:
    if len(lines) > 1:
        first, rest = lines[0][1], _join(lines[1:])
        if len(first) > 3 and first.isupper() and re.search(r"[a-z]{3}", rest):
            return f"{first}: {rest}"
    return _join(lines)


def _make_electrical(cells: Cells, section: str, page: int) -> tuple[str, Electrical] | None:
    text = {k: (_join_value if k in _VALUES else _join)(v) for k, v in cells.items()}
    raw = {k: text.get(k, "") for k in _VALUES}
    raw = {k: "" if re.fullmatch(r"[-.\s]*", v) else v for k, v in raw.items()}
    if not any(_has_value(v) for v in raw.values()):
        return None
    unit = parse_unit(text.get("unit", ""))
    if unit is None:
        ratio = any(re.search(r"\d\s*[*x×]?\s*V[A-Z]{2}", v) for v in raw.values())
        if text.get("unit", "-") == "-" and ratio:
            unit = ("voltage", "V")  # "0.3VDDIO" gibi beslemeye oranlı sınır
        elif text.get("unit"):
            return None  # başka bir birim: °C, Hz, Ω ...
    if unit is None:
        found = next((m for v in raw.values() if (m := _INLINE.search(v))), None)
        if not found or not (unit := parse_unit(found[1])):
            return None
    raw = {k: _strip_unit(v) for k, v in raw.items()}
    if raw["value"]:
        if m := _RANGE.match(raw["value"]):
            raw["min"], raw["max"] = _strip_unit(m[1]), _strip_unit(m[2])
        else:
            raw["max" if section == "abs_max" else "typ"] = raw["value"]
    for col, other in (("max", "typ"), ("typ", "max")):  # tek sütuna yazılmış aralık: "-0.3 to 4.8"
        if raw[col] and not raw["min"] and not raw[other] and (m := _RANGE.match(raw[col])):
            raw[col] = ""
            raw["min"], raw["max"] = _strip_unit(m[1]), _strip_unit(m[2])
    symbol = text.get("symbol", "")
    if len(symbol) <= 14:
        symbol = symbol.replace(" ", "")
    param = _parameter(cells.get("param", []))
    if not param and not symbol:
        param = "?"  # değer okundu ama adı okunamadı: satırı sessizce atma
    return unit[0], Electrical(section, param or symbol, symbol, text.get("cond", ""),
                               raw["min"], raw["typ"], raw["max"], unit[1], page)


_PIN_NO = re.compile(r"(?:[A-Z]{0,2}\d{1,3}|EP|E?PAD|TAB|-)(?:\s*(?:,|-|/|to|and|\s)\s*(?:[A-Z]{0,2}\d{1,3}|EP|TAB|-))*", re.I)


def _make_pin(cells: Cells, page: int) -> Pin | None:
    text = {k: _join(v) for k, v in cells.items()}
    name = text.get("name", "")
    if not name or len(name) > 60:
        return None
    return Pin(text.get("no", ""), name, text.get("type", ""),
               text.get("desc", ""), text.get("note", ""), page)


# ---------------------------------------------------------------- çizgili tablolar


@dataclass
class _Header:
    kind: str  # elec | pin
    columns: list[tuple[float, float, str, str]]  # x0, x1, rol, başlık metni
    body_start: int
    ncols: int
    text: dict[float, tuple[float, float]] = field(default_factory=dict)  # sütun x0 -> başlık yazısının x0, x1'i


class _Grid:
    """pdfplumber tablosu + her hücrenin satır satır metni."""

    def __init__(self, table, words):
        self.bbox = table.bbox
        self.rows = []
        self._raw = []  # hücre kutusu + kelimeleri
        inside = [w for w in words if self._in(w, table.bbox)]
        for row in table.rows:
            cells = [c for c in row.cells if c]
            packed = [[w for w in inside if self._in(w, c)] for c in cells]
            self.rows.append([(c[0], c[2], _lines(ws)) for c, ws in zip(cells, packed)])
            self._raw.append([(c, ws) for c, ws in zip(cells, packed)])
        self.ncols = max((len(r.cells) for r in table.rows), default=0)

    @staticmethod
    def _in(w, box):
        x, y = (w["x0"] + w["x1"]) / 2, (w["top"] + w["bottom"]) / 2
        return box[0] <= x <= box[2] and box[1] <= y <= box[3]

    def refine(self, header: _Header, start: int) -> None:
        """Aralarına çizgi çekilmediği için birleşik görünen değer hücrelerini ayırır.

        TI tablolarında MIN/TYP/MAX gövdede tek hücredir: "1.2 1.25 1.3". Sayının hangi sütuna
        ait olduğu, sütun başlığına göre konumundan anlaşılır.
        """
        cols = [(c[0], c[1]) for c in header.columns if c[2] in _VALUES]
        tops = [min((c[1] for c, _ in raw), default=0) for raw in self._raw] + [self.bbox[3]]
        rows: list[list[tuple]] = [[] for _ in self.rows]
        for i in range(start, len(self.rows)):
            for (x0, _, x1, bottom), words in self._raw[i]:
                over = [c for c in cols if min(x1, c[1]) - max(x0, c[0]) > 0.5 * (c[1] - c[0])]
                parts = {i: words}
                span = [k for k in range(i, len(self.rows)) if tops[k] < bottom - 1]
                if over and len(span) > 1:  # birkaç satıra yayılan hücrede her satıra bir değer düşüyorsa
                    lines = _group_lines(words)
                    owner = [max(k for k in span if tops[k] <= max(y, tops[i])) for y, _ in lines]
                    if owner == span:
                        parts = {k: ws for k, (_, ws) in zip(owner, lines)}
                for k, ws in parts.items():
                    split = self._by_column(ws, x0, x1, [header.text.get(c[0], c) for c in over]) if len(over) > 1 else None
                    if split:
                        edges = [x0] + [(a[1] + b[0]) / 2 for a, b in zip(over, over[1:])] + [x1]
                        rows[k] += [(a, b, _lines(w)) for a, b, w in zip(edges, edges[1:], split)]
                    else:
                        rows[k].append((x0, x1, _lines(ws)))
        for i in range(start, len(self.rows)):
            self.rows[i] = sorted(rows[i], key=lambda c: c[0])

    @staticmethod
    def _by_column(words, x0, x1, cols) -> list[list[dict]] | None:
        """Kelimeleri sütunlara dağıtır; hücre gerçekten birleşikse (ortalanmış ya da aralık) None."""
        if not words or _RANGE.match(_join(_lines(words))):
            return None
        out: list[list[dict]] = [[] for _ in cols]
        centred = True
        for _, line in _group_lines(words):
            for a, b, _ in _phrases(line):
                mid = (a + b) / 2
                if b - a > 0.8 * (x1 - x0):
                    return None
                # Sütun sola, ortaya ya da sağa hizalı olabilir: başlık yazısına en iyi uyan kenar
                far = [min(abs(c[0] - a), abs(c[1] - b), abs((c[0] + c[1]) / 2 - mid)) for c in cols]
                n = far.index(min(far))
                centred = centred and abs(mid - (x0 + x1) / 2) < 4 and far[n] > 1.5
                out[n] += [w for w in line if a <= (w["x0"] + w["x1"]) / 2 <= b]
        return None if centred else out

    def header(self) -> _Header | None:
        # Başlık tek satır olabilir ya da 2-3 satıra yayılabilir ("PIN" altında "NAME | NO.")
        for start in range(min(3, len(self.rows))):
            for end in range(start + 1, min(start + 4, len(self.rows)) + 1):
                cols: list[list] = []
                parents: list[list] = []
                for row in self.rows[start:end]:
                    for x0, x1, lines in row:
                        if not (label := _join(lines)):
                            continue
                        under = [c for c in cols if c[0] - 1 <= (x0 + x1) / 2 <= c[1] + 1]
                        if under and under[0][1] - under[0][0] > 1.3 * (x1 - x0):
                            cols.remove(under[0]) if under[0][3] else None
                            parents.append(under[0])
                            under[0][3] = False
                            cols.append([x0, x1, label, False])
                        elif under:
                            under[0][2] += " " + label
                        else:
                            cols.append([x0, x1, label, True])
                cols.sort(key=lambda c: c[0])
                labels = [c[2] for c in cols]
                # "PIN" altında kılıf adları ("TO-220 | SOT-223"): her biri bir pin numarası sütunudur
                pins = [p for p in parents if _role(p[2], _PIN) in ("pin", "no")]
                numbered = ["pin no" if not _role(c[2], _PIN) and any(p[0] - 1 <= (c[0] + c[1]) / 2 <= p[1] + 1 for p in pins)
                            else c[2] for c in cols]
                for kind, roles in (("elec", _elec_roles(labels)), ("pin", _pin_roles(numbered))):
                    if roles:
                        split: set[tuple] = set()
                        # Başlık hücresinin altında kalan ek satırlar ("MPU-6000 | MPU-6050")
                        columns = [(c[0], c[1], r or "", c[2]) for c, r in zip(cols, roles)]
                        left = (cols[0][0] + cols[0][1]) / 2
                        while end < len(self.rows) and not any(a <= left <= b for a, b, _ in self.rows[end]):
                            for x0, x1, lines in self.rows[end]:
                                parent = next((c for c in columns if c[0] - 1 <= (x0 + x1) / 2 <= c[1] + 1), None)
                                if lines and parent and parent[2] not in _VALUES:
                                    columns.append((x0, x1, parent[2], _join(lines)))
                                    split.add(parent)
                            end += 1
                        columns = sorted(c for c in columns if c not in split)
                        text = {}
                        for x0, x1, role, _ in columns:
                            ws = [w for raw in self._raw[start:end] for _, cell in raw for w in cell
                                  if x0 <= (w["x0"] + w["x1"]) / 2 <= x1]
                            if role in _VALUES and ws:
                                text[x0] = min(w["x0"] for w in ws), max(w["x1"] for w in ws)
                        return _Header(kind, columns, end, self.ncols, text)
        return None


def _assign(row, header: _Header) -> Cells:
    cells: Cells = {}
    cols = header.columns
    first_value = min((c[0] for c in cols if c[2] in _VALUES), default=0)
    has_param = any(c[2] == "param" for c in cols)
    numbers: dict[str, str] = {}
    for x0, x1, lines in row:
        if not lines:
            continue
        over = [(min(x1, c[1]) - max(x0, c[0]), c) for c in cols]
        hits = [c for o, c in over if o > 0.5 * (c[1] - c[0])]
        if header.kind == "elec" and sum(c[2] in _VALUES for c in hits) >= 2:
            role, label = "value", ""  # min..max sütunlarına yayılan tek hücre
        else:
            best = max(over, key=lambda o: o[0])
            if best[0] <= 0:
                if header.kind == "elec" and x1 <= first_value + 2 and not has_param:
                    best = (1, (0, 0, "param", ""))
                else:
                    mid = (x0 + x1) / 2
                    best = (1, min(cols, key=lambda c: abs((c[0] + c[1]) / 2 - mid)))
            role, label = best[1][2], best[1][3]
        if not role:
            if header.kind == "elec":
                role = "cond" if has_param and x1 <= first_value + 2 else ""
            elif len(_join(lines)) <= 20:
                role, lines = "note", [(lines[0][0], f"{label}: {_join(lines)}")]
        if not role:
            continue
        if role == "no":
            numbers[re.sub(r"\s*\(\d\)|\s*\b(pin|ball) no\.?$", "", label, flags=re.I) or label] = _join(lines)
        if role in ("no", "type", "desc", "note") and role in cells:
            sep = {"no": "/", "type": "/", "desc": "|", "note": ";"}[role]
            if _join(lines) not in _join(cells[role]).split(f" {sep} "):
                cells[role] = cells[role] + [(lines[0][0], sep)] + lines
        else:
            cells.setdefault(role, []).extend(lines)
    if len(set(numbers.values())) > 1:  # kılıfa göre değişen pin numarası
        text = "; ".join(f"{k}: {v}" for k, v in numbers.items())
        cells["note"] = cells.get("note", []) + ([(0, ";")] if "note" in cells else []) + [(0, text)]
    return cells


def _shaded_blocks(rects: list[dict], bbox, x0: float, x1: float) -> list[tuple]:
    """Çizgi yerine gölgeli bloklarla ayrılmış sütunun hücrelerini bulur (Bosch tarzı).

    Bloklar arasında ince beyaz boşluk olmalı; tablo bu düzende değilse boş liste döner.
    """
    mid = (x0 + x1) / 2
    parts = sorted((q["top"], q["bottom"], q["x0"], q["x1"]) for q in rects
                   if q.get("fill") and q["x0"] <= mid <= q["x1"] and q["x1"] - q["x0"] < 0.6 * (bbox[2] - bbox[0])
                   and q["bottom"] > bbox[1] and q["top"] < bbox[3] and q["bottom"] - q["top"] > 3)
    blocks: list[list[float]] = []
    for top, bottom, a, b in parts:
        if blocks and top - blocks[-1][1] < 0.7:
            last = blocks[-1]
            last[1], last[2], last[3] = max(last[1], bottom), min(last[2], a), max(last[3], b)
        else:
            blocks.append([top, bottom, a, b])
    gaps = [b[0] - a[1] for a, b in zip(blocks, blocks[1:])]
    return [tuple(b) for b in blocks] if len(blocks) >= 3 and max(gaps) < 5 else []


def _shaded_rows(rows: list[Cells], header: _Header, bbox, rects, words) -> None:
    """Birden çok satıra yayılan gölgeli hücrelerin metnini ilgili her satıra yazar."""
    for x0, x1, role, _ in header.columns:
        if role not in ("param", "symbol", "cond"):
            continue
        blocks = _shaded_blocks(rects, bbox, x0, x1)
        for row in rows if blocks else []:
            ys = [y for v in _VALUES for y, _ in row.get(v, [])]
            for top, bottom, a, b in blocks:
                if ys and top <= ys[0] <= bottom:
                    row[role] = _lines([w for w in words if _Grid._in(w, (a, top, b, bottom))])


def _table_rows(grid: _Grid, header: _Header, start: int) -> list[Cells]:
    """Dikey birleşik hücreleri yukarıdan devralarak tablo gövdesini okur."""
    out: list[Cells] = []
    above: Cells = {}
    inherit = ("param", "symbol", "unit", "cond") if header.kind == "elec" else ("no", "type")
    first_value = min((c[0] for c in header.columns if c[2] in _VALUES), default=0)
    left: list[tuple] = []  # üst satırın değerlerden önceki hücreleri
    caption, tags = "", []
    grid.refine(header, start)
    for row in grid.rows[start:]:
        tags += [caption] * (len(out) - len(tags))
        filled = [c for c in row if c[2]]
        if header.kind == "elec" and len(filled) == 1 and filled[0][1] - filled[0][0] > 0.9 * (grid.bbox[2] - grid.bbox[0]):
            # Boydan boya ara başlık; parça adı içeriyorsa altındaki satırların koşuludur
            caption = _join(filled[0][2])
            caption = caption if re.search(r"\b[A-Z]{2,}\d{2,}", caption) else ""
            above, left = {}, []
            continue
        cells = _assign(row, header)
        if header.kind == "elec":
            missing = [c for c in left if not any(a <= (c[0] + c[1]) / 2 <= b for a, b, _ in row)]
            own = [c for c in filled if c[1] <= first_value + 2]
            if not any(a <= (c[0] + c[1]) / 2 <= b for c in header.columns if c[2] in _VALUES for a, b, _ in row):
                # Değersiz satır, üstündeki hücrenin devamıdır: "Enhanced regular" + "preset"
                own = [(a, b, next((c[2] for c in left if abs(c[0] - a) < 2 and abs(c[1] - b) < 2), []) + t) for a, b, t in own]
            left = sorted(own + missing, key=lambda c: c[0])
            # Ad ya da koşulun bir kısmı üstten sarkıyor: "Supply voltage | LM2904", "LM358A | TA = 70°C"
            hanging = [c for c in missing if (role := next(iter(_assign([c], header)), "")) == "cond"
                       or role == "param" and "param" in cells]
            if hanging and any(cells.get(v) for v in _VALUES):
                cells = _assign(sorted([*row, *hanging], key=lambda c: c[0]), header)
        if out and cells and header.kind == "elec" and not any(
                x0 <= (c[0] + c[1]) / 2 <= x1 for c in header.columns if c[2] in _VALUES for x0, x1, _ in row):
            # Değer hücreleri yukarıdan sarkıyor: bu satır yalnızca metnin devamı
            for role in ("param", "cond"):
                if role in cells:
                    out[-1][role] = out[-1].get(role, []) + cells[role]
            continue
        for c in header.columns:
            role, mid = c[2], (c[0] + c[1]) / 2
            covered = any(x0 <= mid <= x1 for x0, x1, _ in row)
            if role in inherit and not covered and role not in cells and role in above:
                cells[role] = above[role]
        above = cells
        if header.kind == "elec" and len(cells.get("unit", [])) > 1:
            parts = _split(cells, [y for y, _ in cells["unit"]], (*_VALUES, "unit", "symbol"))
            for prev, part in zip(parts, parts[1:]):
                if "param" not in part and "symbol" not in part and "param" in prev:
                    part["param"] = prev["param"]  # adı boş satır, üsttekinin devamıdır
            out += parts
        else:
            out.append(cells)
    tags += [caption] * (len(out) - len(tags))
    return [{**c, "cond": [(0, t)] + c.get("cond", [])} if t else c for c, t in zip(out, tags)]


def _conditions(cells: Cells) -> list[Cells]:
    """Parametre adının altına parantezle yazılmış koşulları ayırır (onsemi tarzı).

        Collector Cutoff Current                |      |     |
          (VCB = 60 Vdc, IE = 0)                | ICBO |  -  | 0.01 | µAdc
          (VCB = 60 Vdc, IE = 0, TA = 150°C)    |      |  -  | 10   |
    """
    values = {v: cells[v] for v in _VALUES if cells.get(v)}
    conds = cells.get("cond", [])
    if len(conds) > 1 and values and len(cells.get("unit", [])) < 2 and all(
            len(v) == len(conds) and all(abs(a[0] - b[0]) < 3 and re.match(r"[-+±<>≤≥ ]*\d|-$", a[1]) for a, b in zip(v, conds))
            for v in values.values()):
        # Her koşulun hizasında kendi değeri var: "Human Body Model | 2000", "Charged Device | 750"
        return [{**cells, "cond": [c], **{k: [v[n]] for k, v in values.items()}} for n, c in enumerate(conds)]
    lines = cells.get("param", [])
    first = next((i for i, (_, t) in enumerate(lines) if i and re.match(r"\(.*=", t)), None)
    if first is None or "cond" in cells:
        return [cells]
    groups: list[list] = []
    for line in lines[first:]:
        text = _join(groups[-1]) if groups else ""
        if line[1].startswith("(") and text.count("(") == text.count(")"):
            groups.append([line])
        else:
            groups[-1].append(line)
    base = {**cells, "param": lines[:first]}
    if len(groups) > 1 and values and all(len(v) == len(groups) for v in values.values()):
        return [{**base, "cond": g, **{k: [v[n]] for k, v in values.items()}} for n, g in enumerate(groups)]
    return [{**base, "cond": lines[first:]}]


_PLAIN = re.compile(r"[<>≤≥±+-]*\s*\d+(?:[.,]\d+)?")
_PAIR = re.compile(r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)")  # "20 / 250"
_SPAN = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*(?:to|~|\s-\s)\s*([+-]?\d+(?:\.\d+)?)")  # "4.25 to 40", "4.25 - 60"


def _mode_rows(grid: _Grid) -> list[Cells]:
    """Sütunları min/typ/max değil çalışma modu olan tabloları okur.

        Mode          | High-Resolution | Low-Power | Unit
        ODR           | 1000   | 500    | 21        | Hz
        Typical IDD   | 182    | 155    | 42        | µA     -> her sayı ayrı satır olur

    Sütunları parça adı olan karşılaştırma tabloları da böyledir. Onlarda ortadaki bir ara satır
    ("LM317L | | LM317L-N") altındaki satırlar için sütunların parçasını değiştirir.
    """
    head = next(((i, x0, x1) for i, row in enumerate(grid.rows[:3]) for x0, x1, lines in row
                 if _role(_join(lines), _ELEC) == "unit"), None)
    if not head:
        return []
    start, ux0, ux1 = head
    unit_mid = (ux0 + ux1) / 2
    heads = [(x0, x1, _join(lines)) for x0, x1, lines in grid.rows[start]]
    named = next(((a + b) / 2 for a, b, t in heads if _role(t, _ELEC) == "param"), None)  # parametre sütunu
    out: list[Cells] = []
    context: list[tuple[str, str, list]] = []  # etiket, birim, hücreler
    unit_lines: list = []
    labels: list = []
    for n, row in enumerate(grid.rows[start:]):
        unit_cell = next((c for c in row if c[0] <= unit_mid <= c[1]), None)
        if unit_cell:
            unit_lines = unit_cell[2]
        cells = [c for c in row if c is not unit_cell and c[2]]
        numbers = [c for c in cells if _PLAIN.fullmatch(_join(c[2])) or named and (
            _SPAN.fullmatch(_join(c[2])) or all(_PLAIN.fullmatch(t) or _PAIR.fullmatch(t) for _, t in c[2]))]
        blanks = [c for c in cells if re.fullmatch(r"-|N/?A", _join(c[2]))]
        first = min((c[0] for c in numbers + blanks), default=unit_mid)
        left = [c for c in cells if c[1] <= first + 2]
        if n and named and unit_cell and not unit_cell[2] and not any(c[0] <= named <= c[1] for c in cells):
            parts = [c for c in cells if c[0] > named]
            if parts and not numbers:  # ara başlık: sütunlar artık başka parçalara ait
                context = [("", "", parts)]
                labels = [c for c in cells if c[1] < named] or labels
                continue
        if n and parse_unit(_join(unit_lines)) and numbers and (named or len(numbers) + len(blanks) >= 2):
            # Dikey birleşik etiketler bu satırda görünmez, yukarıdan alınır
            labels = [c for c in labels if not any(d[0] < (c[0] + c[1]) / 2 < d[1] for d in row)] + left
            labels.sort(key=lambda c: c[0])
            for x0, x1, value in numbers:
                mid, param, notes = (x0 + x1) / 2, labels[0][2] if labels else [], []
                for c in labels:
                    if named and c[0] <= named <= c[1]:
                        param = c[2]
                    elif named:
                        head = next((t for a, b, t in heads if a <= (c[0] + c[1]) / 2 <= b), "")
                        notes.append(f"{head} = {_join(c[2])}" if head else _join(c[2]))
                    elif c is not labels[0]:
                        notes.append(_join(c[2]))
                lines: list = []
                if m := _SPAN.fullmatch(_join(value)):
                    value = [(value[0][0], f"{m[1]} to {m[2]}")]
                elif len(value) > 1:  # iki parçanın değeri alt alta: "± 3" + "± 2"
                    lines, value = value, [(value[0][0], " / ".join(t for _, t in value))]
                for name, unit, others in context:
                    hit = next((_join(c[2]) for c in others if c[0] <= mid <= c[1]), "")
                    if hit:
                        notes.append(f"{name} = {hit} {unit}".strip() if name else hit)
                word = _join(param).lower()
                role = "max" if "max" in word else "min" if "min" in word else "typ" if "typ" in word else "value"
                pairs = [_PAIR.fullmatch(t) for _, t in lines or value]
                if all(pairs):
                    if not re.search(r"typ\w*\s*/\s*max", word):
                        continue  # iki sayının neyi gösterdiği yazmıyor
                    # "Input bias current (typ / max) | 20 / 250"
                    out.append({"param": param, "cond": [(0, "; ".join(notes))], "unit": unit_lines,
                                "typ": [(0, " / ".join(m[1] for m in pairs))], "max": [(0, " / ".join(m[2] for m in pairs))]})
                    continue
                out.append({"param": param, "cond": [(0, "; ".join(notes))] if notes else [],
                            role: value, "unit": unit_lines})
        elif len(cells) >= 2 and not (named and n):  # parça karşılaştırmasında öbür satırlar koşul değildir
            name = _join(cells[0][2])
            context.append(("" if n == 0 else name, "" if n == 0 else _join(unit_lines), cells if n == 0 else cells[1:]))
    return out


# ---------------------------------------------------------------- çizgisiz tablolar


def _phrases(words: list[dict]) -> list[tuple[float, float, str]]:
    out: list[list] = []
    for w in sorted(words, key=lambda w: w["x0"]):
        gap = 0.6 * (w["bottom"] - w["top"])
        if out and w["x0"] - out[-1][1] < gap:
            out[-1][1] = w["x1"]
            out[-1][2] += " " + w["text"]
        else:
            out.append([w["x0"], w["x1"], w["text"]])
    return [tuple(p) for p in out]


def _group_lines(words: list[dict]) -> list[tuple[float, list[dict]]]:
    groups: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (w["top"] + w["bottom"]) / 2):
        mid = (w["top"] + w["bottom"]) / 2
        if groups and mid - (groups[-1][0]["top"] + groups[-1][0]["bottom"]) / 2 < 4:
            groups[-1].append(w)
        else:
            groups.append([w])
    return [((g[0]["top"] + g[0]["bottom"]) / 2, g) for g in groups]


_STOP = re.compile(r"^(\d+(\.\d+)+\s+[A-Z]|table\s+\d|figure\s+\d|notes?\b|\(\d\)\s)", re.I)


def _gutter(words: list[dict], left: tuple, right: tuple) -> float:
    """İki sütun başlığı arasındaki, kelimelerin en az kestiği dikey boşluğu bulur."""
    lo, hi = int((left[0] + left[1]) / 2), int((right[0] + right[1]) / 2)
    hits = [sum(w["x0"] - 1 < x < w["x1"] + 1 for w in words) for x in range(lo, hi + 1)]
    best, best_len, start = hi, 0, None
    for n, h in enumerate(hits + [None]):
        if h == min(hits):
            start = n if start is None else start
        elif start is not None:
            if n - start > best_len:
                best, best_len = lo + (start + n) / 2, n - start
            start = None
    return best


def _borderless(words: list[dict]):
    """(tür, başlık_y, satırlar) üretir."""
    lines = _group_lines(words)
    i = 0
    while i < len(lines):
        head = _phrases(lines[i][1])
        labels = [p[2] for p in head]
        kind, roles = "elec", _elec_roles(labels)
        if not roles or "unit" not in roles:
            kind, roles = "pin", _pin_roles(labels)
            if not roles or "no" not in roles:
                i += 1
                continue
        cols = [(p[0], p[1], r) for p, r in zip(head, roles) if r]
        body, prev = [], lines[i][0]
        for y, ws in lines[i + 1:]:
            text = clean(" ".join(w["text"] for w in sorted(ws, key=lambda w: w["x0"])))
            if y - prev > 42 or _STOP.match(text) or _elec_roles([p[2] for p in _phrases(ws)]):
                break
            body.append((y, ws))
            prev = y
        starts = [cols[0][0] - 12 if cols[0][2] in _VALUES else 0]
        starts += [_gutter([w for _, ws in body for w in ws], a, b) for a, b in zip(cols, cols[1:])]

        cells: Cells = {}
        anchors: list[float] = []
        for y, ws in body:
            parts: dict[str, list[dict]] = {}
            for w in ws:
                n = max((n for n, s in enumerate(starts) if w["x0"] >= s), default=None)
                parts.setdefault("param" if n is None else cols[n][2], []).append(w)
            row = {r: clean(" ".join(w["text"] for w in sorted(p, key=lambda w: w["x0"]))) for r, p in parts.items()}
            if kind == "elec":
                is_anchor = any(re.search(r"\d|V[A-Z]", row.get(r, "")) for r in _VALUES)
            else:
                is_anchor = bool(_PIN_NO.fullmatch(row.get("no", "")))
            if is_anchor:
                anchors.append(y)
            for r, t in row.items():
                cells.setdefault(r, []).append((y, t))
        if anchors:
            rows = _split(cells, anchors, (*_VALUES, "no") if kind == "pin" else _VALUES)
            units = cells.get("unit", [])
            above: list = []
            for a, row in zip(anchors, rows):
                if kind == "elec":
                    # Parametre adı yazılmamışsa üstteki satırın devamıdır
                    above = row.setdefault("param", above) if "symbol" not in row else row.get("param", above)
                if kind == "elec" and "unit" not in row and units:
                    row["unit"] = [min(units, key=lambda u: abs(u[0] - a))]
            yield kind, lines[i][0], rows
        i += len(body) + 1


# ---------------------------------------------------------------- çizimdeki pinler

_TERMINALS = ({"collector", "base", "emitter"}, {"gate", "drain", "source"}, {"anode", "cathode"})
_TERMINAL_WORD = re.compile(r"\b(?:collector|emitter|gate|drain|anode|cathode)\b", re.I)


def _drawn_pins(words: list[dict], page: int) -> list[Pin]:
    """Transistör ve diyot sembolündeki uçları okur: "COLLECTOR" yazısı ve hemen yanındaki "1".

    Yalnızca kesin durumda sonuç verir: bir uç takımının tamamı bulunmalı, her adın yanında tek bir
    numara olmalı ve numaralar 1'den başlayıp atlamadan gitmeli.
    """
    phrases = [(a, b, y, t) for y, ws in _group_lines(words) for a, b, t in _phrases(ws)]
    numbers = [p for p in phrases if re.fullmatch(r"[1-9]", p[3])]
    height = max((w["bottom"] - w["top"] for w in words), default=0)
    for names in _TERMINALS:
        found: dict[str, set[str]] = {}
        for x0, x1, y, text in phrases:
            if text.lower() not in names:
                continue
            size = min((w["bottom"] - w["top"] for w in words if w["text"] == text), default=height)
            near = {n[3] for n in numbers if
                    abs(n[2] - y) < 1.6 * size and x0 - size < (n[0] + n[1]) / 2 < x1 + size}
            found.setdefault(text.lower(), set()).update(near)
        if set(found) == names and all(len(n) == 1 for n in found.values()):
            pins = sorted((*n, name) for name, n in found.items())
            if [n for n, _ in pins] == [str(i + 1) for i in range(len(pins))]:
                return [Pin(n, name.capitalize(), "", "", "", page) for n, name in pins]
    return []


# ---------------------------------------------------------------- ana fonksiyon

_PAGE_HINT = re.compile(
    r"maximum\s+rating|\bmin\b[\s\S]{0,60}\b(max|typ|nom)\b|\b(typ|max)\b\.?[\s\S]{0,40}\bunits?\b"
    r"|\b(pin|ball|terminal)s?\b[\s\S]{0,40}\b(name|description|function|no\.?|number)\b", re.I)


# "Supply current ... 1.5 3 mA" gibi, voltaj/akım birimiyle biten değer satırları
_VALUE_LINE = re.compile(r"^[^\n]*\d[^\n]*[ \t][kmµμunp]?[VA][ \t]*$", re.M)
_UNIT_WORD = re.compile(r"(?<![\w/])[kmµμunp]?[VA](?![\w/])")
_ELEC_TITLE = re.compile(r"maximum ratings|electrical (characteristics|specifications)|current consumption|supply (current|voltage)|comparison table", re.I)


def _named_values(text: str) -> int:
    """Adıyla birlikte yazılmış değer satırlarını sayar; şema ve grafik etiketlerini ("VCE = 10 V", "+30 V") saymaz."""
    rest = (re.sub(r"\S+\s*[=<>≤≥]\s*\S+(\s*[kmµμunp]?[VA]\b)?|[-+±]?\s*\d[\d.,]*\s*[kmµμunp]?[VA]?\b", " ", clean(line))
            for line in _VALUE_LINE.findall(text))
    return sum(bool(re.search(r"[A-Za-z]{2}", r)) for r in rest)


def _candidate_pages(path: str) -> tuple[int, list[int], list[int], list[int], bool]:
    doc = pypdfium2.PdfDocument(path)
    try:
        hits, suspects, drawings, has_text = [], [], [], False
        for i in range(len(doc)):
            page = doc[i]
            textpage = page.get_textpage()
            text = textpage.get_text_bounded()
            textpage.close()
            page.close()
            has_text = has_text or len(text.strip()) > 20
            # Birim içeren sayfa: "Unit" sütunu varsa ya da önceki sayfadaki tablo sürüyorsa bakılır
            units = _UNIT_WORD.search(text)
            if _PAGE_HINT.search(text) or units and (hits[-1:] == [i - 1] or re.search(r"\bunits?\b", text, re.I)):
                hits.append(i)
            if _named_values(text.replace("\r", "")) >= 2 and _ELEC_TITLE.search(text):
                suspects.append(i + 1)
            if len({t.lower() for t in _TERMINAL_WORD.findall(text)}) >= 2:
                drawings.append(i)
        return len(doc), hits, suspects, drawings, has_text
    finally:
        doc.close()


def extract(path: str, name: str | None = None, progress=None) -> Result:
    result = Result(file=name or str(path).rsplit("/", 1)[-1])
    result.pages, pages, suspects, drawings, has_text = _candidate_pages(str(path))
    if not has_text:
        result.warnings.append("no_text")  # taranmış PDF, OCR gerekir
        return result

    pin_tables: list[list[Pin]] = []
    pages = sorted({*pages, *(p - 1 for p in suspects)})
    last: tuple[int, _Header, str, tuple, list] | None = None  # sonraki sayfaya taşan tablo

    with pdfplumber.open(path) as pdf:
        for count, index in enumerate(pages, 1):
            if progress:
                progress(count, len(pages))
            page = pdf.pages[index].dedupe_chars()
            words = page.extract_words(x_tolerance=1.5, y_tolerance=2)
            titles = [(y, s) for y, t in _lines(words) if (s := _section_of(t))]

            def section_at(y: float, default: str) -> str:
                return next((s for ty, s in reversed(titles) if ty < y + 2), default)

            def add(kind: str, rows: list[Cells], section: str) -> int:
                if kind == "pin":
                    pins = [p for r in rows if (p := _make_pin(r, index + 1))]
                    numbered = [p for p in pins if p.pin]
                    good = [p for p in numbered if _PIN_NO.fullmatch(p.pin)]
                    if len(pins) >= 2 and len(good) >= 0.6 * len(numbered):
                        pin_tables.append(pins)
                        return len(pins)
                    return 0
                done = 0
                for r in (part for row in rows for part in _conditions(row)):
                    if made := _make_electrical(r, section, index + 1):
                        getattr(result, made[0]).append(made[1])
                        done += 1
                return done

            used, carried = [], last if last and last[0] == index - 1 else None
            last = None
            grids = [_Grid(t, words) for t in page.find_tables()]
            for grid in sorted(grids, key=lambda g: g.bbox[1]):
                header = grid.header()
                if header:
                    section = section_at(grid.bbox[1], "electrical")
                    start = header.body_start
                elif modes := _mode_rows(grid):
                    add("elec", modes, section_at(grid.bbox[1], "electrical"))
                    used.append(grid.bbox)
                    continue
                elif not used and carried and carried[1].ncols == grid.ncols and all(
                        abs(grid.bbox[i] - carried[3][i]) < 5 for i in (0, 2)):
                    header, section, start = carried[1], carried[2], 0
                elif last and last[1].ncols == grid.ncols and all(abs(grid.bbox[i] - last[3][i]) < 5 for i in (0, 2)):
                    # Başlık ayrı bir kutuda, gövde altındaki kutularda (onsemi tarzı)
                    header, start = last[1], 0
                    section = section_at(grid.bbox[1], last[2])
                    used.append(last[3])
                else:
                    continue
                if len(grid.rows) > start:
                    rows = _table_rows(grid, header, start)
                    if header.kind == "elec":
                        _shaded_rows(rows, header, grid.bbox, page.rects, words)
                        valued = [c for c in rows if any(c.get(v) for v in _VALUES)]
                        if start == 0 and carried and header is carried[1] and valued and not valued[0].get("param"):
                            valued[0]["param"] = carried[4]  # parametre adı önceki sayfada kaldı
                    add(header.kind, rows, section)
                    used.append(grid.bbox)
                    name = next((c["param"] for c in reversed(rows) if c.get("param")), [])
                    last = (index, header, section, grid.bbox, name)
                else:
                    last = (index, header, section, grid.bbox, [])

            free = [w for w in words if not any(_Grid._in(w, b) for b in used)]
            for kind, y, rows in _borderless(free):
                add(kind, rows, section_at(y, "electrical"))

        for index in drawings if not pin_tables else []:  # tablo yoksa semboldeki uçlara bakılır
            if pins := _drawn_pins(pdf.pages[index].dedupe_chars().extract_words(x_tolerance=1.5, y_tolerance=2), index + 1):
                pin_tables.append(pins)
                result.warnings.append("pins_from_drawing")
                break

    # Numaralı pin tablosu varsa, yalnızca isim içeren özet tablolar tekrar olur
    if any(p.pin for t in pin_tables for p in t):
        pin_tables = [t for t in pin_tables if any(p.pin for p in t)]
    result.pins = _unique((p for t in pin_tables for p in t), lambda p: (p.pin, p.name.replace(" ", "").lower()))
    key = lambda e: (e.section, e.parameter, e.symbol, e.condition, e.min, e.typ, e.max, e.unit, e.page)
    result.voltage = _unique(result.voltage, key)
    result.current = _unique(result.current, key)
    read = {e.page for e in result.voltage + result.current}
    result.unread_pages = [p for p in suspects if p not in read]
    if not (result.voltage or result.current or result.pins):
        result.warnings.append("nothing_found")
    else:
        result.warnings += [f"no_{k}" for k in ("voltage", "current", "pins") if not getattr(result, k)]
    return result


def _unique(items, key):
    seen = {}
    for item in items:
        seen.setdefault(key(item), item)
    return list(seen.values())
