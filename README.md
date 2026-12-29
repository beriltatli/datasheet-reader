# Datasheet Reader

[English](README.md) · [Türkçe](README.tr.md) · [हिन्दी](README.hi.md)

![Python](https://img.shields.io/badge/python-3.14-1f5c4a) ![Interface](https://img.shields.io/badge/interface-TR%20%7C%20EN%20%7C%20HI-1f5c4a) ![Runs](https://img.shields.io/badge/runs-offline-1f5c4a)

The LM358 datasheet is 68 pages long, and the supply current you want is in one row of one table. This program reads a component PDF and pulls out three things: voltages, currents and pins. You get them on screen as tables you can search, and you can save them as Excel or CSV.

Everything runs on your own computer. Your PDFs are not uploaded anywhere.

![LM317, LM358 and 2N2222 datasheets open in the reader, showing the LM317 voltage table](docs/img/ui-en.png)

## From page to table

This is a page from [`ornek/DEMO3300.pdf`](ornek/DEMO3300.pdf), a made-up part that ships with the project:

<img src="docs/img/demo-page.png" alt="Electrical characteristics table on the demo datasheet page" width="620">

And this is what comes out:

| Parameter | Symbol | Min | Typ | Max | Unit | Condition | Page |
|---|---|---:|---:|---:|---|---|---:|
| Output voltage | VOUT | 3.234 | 3.3 | 3.366 | V | IOUT = 10 mA | 2 |
| Quiescent current | IQ | | 55 | 80 | µA | EN = high | 2 |
| Quiescent current | IQ | | 0.1 | 1 | µA | EN = low | 2 |

"Quiescent current" is printed once and covers two rows, so the reader repeats it for both. Slew rate (V/µs) and thermal shutdown (°C) are left out because they aren't voltages or currents.

## Quick start

```bash
git clone https://github.com/beriltatli/datasheet-okuyucu.git
cd datasheet-okuyucu
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m datasheet_okuyucu --lang en
```

The last command opens the interface in your browser. Drop a PDF on it, or try the two demo files in `ornek/`. On Windows, use `.venv\Scripts\python` in place of `.venv/bin/python`.

If you use VS Code, open the folder and press `F5`.

### Command line

| Command | Result |
|---|---|
| `python -m datasheet_okuyucu` | Opens the web interface |
| `python -m datasheet_okuyucu part.pdf --lang en` | Writes `cikti/part.en.xlsx` |
| `python -m datasheet_okuyucu pdfler --format csv` | Converts every PDF in a folder to CSV |
| `python -m datasheet_okuyucu part.pdf -o tables` | Writes to a folder you choose |

```text
$ python -m datasheet_okuyucu 2N2222.pdf --lang en
2N2222.pdf: Voltage 10, Current 7, Pins 3
  ! The pins were read from the circuit symbol, not from a table. Check them in the PDF before use.
  Saved: cikti/2N2222.en.xlsx
```

## Three languages

The interface, column headings, warnings and exported files come in Turkish, English and Hindi. Parameter names stay as the manufacturer wrote them, so you can still find them in the PDF.

| Hindi | Turkish |
|---|---|
| ![2N2222 current table with the Hindi interface](docs/img/ui-hi.png) | ![LM317 voltage table filtered in the Turkish interface](docs/img/ui-tr.png) |

All the text is in [`i18n.json`](datasheet_okuyucu/static/i18n.json). A native speaker hasn't reviewed the Hindi yet, so corrections are welcome.

## How it reads a page

```mermaid
flowchart LR
    A[PDF] --> B[Scan the text<br>for likely pages]
    B --> C{Table lines?}
    C -->|yes| D[Read cells and<br>merged headers]
    C -->|no| E[Group words<br>by position]
    D --> F[Work out what<br>each column means]
    E --> F
    F --> G[Keep V, A<br>and pin rows]
    G --> H[Screen, Excel, CSV]
    B -.->|no pin table| I[Look for a<br>transistor symbol]
    I -.-> G
```

Finding the table is the easy half. The trouble is that every manufacturer draws it differently, and a number in the wrong column is worse than a missing one. These are the layouts it handles today:

| Layout | Seen in | What the reader does |
|---|---|---|
| No lines between Min, Typ and Max | TI LM317, LM358 | Matches each number to the heading above it |
| One column per part number | TI LM317, LM358 | Writes one row per part, with the part in the condition |
| Part numbers that change halfway down | TI LM317 | Switches parts at the row where they change |
| Pin numbers that depend on the package | TI LM317 | Notes each one, such as `TO-220: 2, TAB; SOT-223: 4` |
| Test conditions under the parameter name | onsemi P2N2222A | Splits them, each with its own value |
| Pins shown only on a transistor symbol | onsemi P2N2222A | Pairs each name with the number beside it, then warns you |
| Shaded blocks instead of lines | Bosch sensors | Rebuilds the cells from the shading |
| Tables that run onto the next page | Several | Carries the headings over |

Values are kept as printed. If a symbol's pin numbers are missing or contradict each other, it reports no pins at all.

![Pins of the 2N2222 read from its circuit symbol, with a warning above the table](docs/img/ui-pins.png)

## Tested on real datasheets

| Datasheet | Pages | Voltage rows | Current rows | Pins |
|---|---:|---:|---:|---:|
| TI LM317 (regulator) | 45 | 18 | 6 | 3 |
| TI LM358 (op amp) | 68 | 105 | 104 | 9 |
| onsemi P2N2222A (transistor) | 8 | 10 | 7 | 3 |

The P2N2222A values, the main LM317 tables and three pages of the LM358 were compared with the PDFs. The other LM358 pages haven't had that check. Another 23 PDFs, all for motion and magnetic sensors, are reread after changes to catch anything that used to work and no longer does. Manufacturers' PDFs aren't included here, so download them from the manufacturers' sites.

To run the automated tests:

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

## Before you trust a number

Click the page number in any row and the PDF opens at that page. Do this before a value goes into a circuit, because the reader can be wrong.

- Scanned PDFs have no text to read. Run them through OCR first.
- Pins are read from tables, and from transistor and diode symbols. Package drawings of ICs are not read.
- An unusual table can be skipped. The reader lists pages that seem to have values it couldn't read, but it won't catch every one.
- Some PDFs lose the µ sign. When one unreadable character stands right before a unit, the reader takes it as µ.
- A row whose name couldn't be read shows `?`.

## Project layout

| Path | Contents |
|---|---|
| [`datasheet_okuyucu/extractor.py`](datasheet_okuyucu/extractor.py) | The part that reads PDFs |
| [`datasheet_okuyucu/web.py`](datasheet_okuyucu/web.py), [`static/`](datasheet_okuyucu/static) | Web interface |
| [`datasheet_okuyucu/export.py`](datasheet_okuyucu/export.py) | Excel and CSV output |
| [`ornek/`](ornek) | Two made-up datasheets and the script that draws them |
| [`tests/`](tests) | Tests, each with a small PDF drawn on the fly |

Folder names and code comments are in Turkish: `ornek` is example, `cikti` is output and `pdfler` is PDFs.

Built with [pdfplumber](https://github.com/jsvine/pdfplumber), [pypdfium2](https://github.com/pypdfium2-team/pypdfium2), [openpyxl](https://openpyxl.readthedocs.io) and [Flask](https://flask.palletsprojects.com).
