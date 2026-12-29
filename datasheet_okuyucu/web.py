"""Yerel web arayüzü (yalnızca bu bilgisayardan erişilir)."""
import os
import tempfile

from flask import Flask, Response, jsonify, request

from .export import COLUMNS, to_csv, to_xlsx
from .extractor import extract

app = Flask(__name__, static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024


@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.post("/api/extract")
def api_extract():
    upload = request.files.get("pdf")
    if not upload or b"%PDF" not in upload.stream.read(1024):
        return jsonify(error="err_not_pdf"), 400
    upload.stream.seek(0)
    fd, path = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    try:
        upload.save(path)
        return jsonify(extract(path, name=upload.filename).to_dict())
    except Exception:
        app.logger.exception("PDF okunamadı")
        return jsonify(error="err_unreadable"), 422
    finally:
        os.unlink(path)


@app.errorhandler(413)
def too_large(_):
    return jsonify(error="err_too_large"), 413


@app.post("/api/export/<fmt>")
def api_export(fmt: str):
    data = request.get_json()
    results, lang = data["results"], data.get("lang")
    if fmt == "xlsx":
        return Response(to_xlsx(results, lang),
                        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if fmt == "csv" and data.get("kind") in COLUMNS:
        return Response(to_csv(results, data["kind"], lang), mimetype="text/csv")
    return jsonify(error="bad_request"), 400
