"""Kullanım:
  python -m datasheet_okuyucu                      web arayüzünü açar
  python -m datasheet_okuyucu dosya.pdf --lang en  tabloyu cikti/ klasörüne Excel olarak yazar
"""
import argparse
import socket
import sys
import threading
import webbrowser
from pathlib import Path

from .export import COLUMNS, to_csv, to_xlsx
from .i18n import DEFAULT, LANGS, strings


def free_port(first: int) -> int:
    """İstenen port doluysa (ör. program zaten açıksa) sıradaki boş portu bulur."""
    for port in range(first, first + 20):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return first


def main() -> int:
    ap = argparse.ArgumentParser(prog="datasheet_okuyucu", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf", nargs="*", type=Path, help="PDF dosyaları ya da klasörler")
    ap.add_argument("--lang", choices=LANGS, help=f"varsayılan: {DEFAULT}")
    ap.add_argument("--format", choices=("xlsx", "csv"), default="xlsx")
    ap.add_argument("-o", "--out", type=Path, default=Path("cikti"))
    ap.add_argument("--port", type=int, default=5050)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    t = strings(args.lang)

    if not args.pdf:
        from .web import app
        args.port = free_port(args.port)
        url = f"http://127.0.0.1:{args.port}/" + (f"?lang={args.lang}" if args.lang else "")
        print(f"{t['web_ready']}: {url}")
        if not args.no_browser:
            threading.Timer(1, webbrowser.open, [url]).start()
        app.run(host="127.0.0.1", port=args.port, threaded=True)
        return 0

    from .extractor import extract
    args.lang = args.lang or DEFAULT
    files = [f for p in args.pdf for f in (sorted(p.glob("*.pdf")) if p.is_dir() else [p])]
    failed = not files
    for path in files:
        if not path.is_file():
            print(f"{path}: {t['err_not_found']}", file=sys.stderr)
            failed = True
            continue
        try:
            result = extract(str(path), name=path.name)
        except Exception as exc:
            print(f"{path.name}: {t['err_unreadable']} ({type(exc).__name__})", file=sys.stderr)
            failed = True
            continue
        print(f"{path.name}: " + ", ".join(f"{t[k]} {len(getattr(result, k))}" for k in COLUMNS))
        for w in result.warnings:
            print(f"  ! {t['warn_' + w]}")
        if result.unread_pages:
            print(f"  ! {t['warn_unread']} {', '.join(map(str, result.unread_pages))}")
        if {"no_text", "nothing_found"} & set(result.warnings):
            continue
        args.out.mkdir(parents=True, exist_ok=True)
        data = [result.to_dict()]
        if args.format == "xlsx":
            outputs = {args.out / f"{path.stem}.{args.lang}.xlsx": to_xlsx(data, args.lang)}
        else:
            outputs = {args.out / f"{path.stem}.{k}.{args.lang}.csv": to_csv(data, k, args.lang) for k in COLUMNS}
        for target, content in outputs.items():
            target.write_bytes(content)
            print(f"  {t['saved']}: {target}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
