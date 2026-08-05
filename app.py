"""Flask entrypoint: protocol field-dictionary XML editor + byte-stream parser."""
import json

from flask import Flask, jsonify, render_template, request, Response

from core import storage, types_registry
from core.excel_import import ExcelImportError, parse_excel_fields
from core.model import ModelError, Protocol
from core.stream_parser import StreamParseError, parse_stream
from core.stream_serializer import StreamSerializeError, serialize_stream
import core.custom_types  # noqa: F401  (registers extra field types on import)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024  # 32MB upload cap


def _error(message, status=400):
    return jsonify({"error": message}), status


def _xml_attachment(xml_bytes, filename):
    resp = Response(xml_bytes, mimetype="application/xml")
    resp.headers["Content-Disposition"] = "attachment; filename=%s" % filename
    return resp


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/editor")
def editor_page():
    return render_template("editor.html", slug=request.args.get("slug", ""))


@app.route("/parse")
def parse_page():
    return render_template("parse.html")


@app.route("/serialize")
def serialize_page():
    return render_template("serialize.html")


@app.route("/api/types")
def api_types():
    return jsonify({"types": types_registry.list_types()})


@app.route("/api/configs", methods=["GET"])
def api_list_configs():
    return jsonify({"configs": storage.list_configs()})


@app.route("/api/configs", methods=["POST"])
def api_save_config():
    payload = request.get_json(silent=True) or {}
    protocol_dict = payload.get("protocol")
    if not protocol_dict:
        return _error("缺少 protocol 数据")
    try:
        protocol = Protocol.from_dict(protocol_dict)
    except ModelError as e:
        return _error(str(e))
    slug = payload.get("slug") or None
    desc = payload.get("desc")
    saved_slug = storage.save_config(protocol, slug=slug, desc=desc)
    return jsonify({"slug": saved_slug})


@app.route("/api/configs/<slug>", methods=["GET"])
def api_get_config(slug):
    try:
        protocol = storage.load_config(slug)
    except storage.StorageError as e:
        return _error(str(e), 404)
    return jsonify({"protocol": protocol.to_dict()})


@app.route("/api/configs/<slug>", methods=["DELETE"])
def api_delete_config(slug):
    try:
        storage.delete_config(slug)
    except storage.StorageError as e:
        return _error(str(e), 404)
    return jsonify({"ok": True})


@app.route("/api/configs/<slug>/export", methods=["GET"])
def api_export_config(slug):
    try:
        protocol = storage.load_config(slug)
    except storage.StorageError as e:
        return _error(str(e), 404)
    xml_bytes = protocol.to_xml_bytes()
    return _xml_attachment(xml_bytes, "%s.xml" % slug)


@app.route("/api/parse-xml", methods=["POST"])
def api_parse_xml():
    file = request.files.get("file")
    if not file:
        return _error("请上传 XML 文件")
    try:
        protocol = Protocol.from_xml_bytes(file.read())
    except ModelError as e:
        return _error(str(e))
    return jsonify({"protocol": protocol.to_dict()})


@app.route("/api/parse-excel", methods=["POST"])
def api_parse_excel():
    file = request.files.get("file")
    if not file:
        return _error("请上传 Excel 文件")
    try:
        fields = parse_excel_fields(file.read())
    except ExcelImportError as e:
        return _error(str(e))
    return jsonify({"body": [f.to_dict() for f in fields]})


@app.route("/api/export", methods=["POST"])
def api_export_tree():
    payload = request.get_json(silent=True) or {}
    protocol_dict = payload.get("protocol")
    if not protocol_dict:
        return _error("缺少 protocol 数据")
    try:
        protocol = Protocol.from_dict(protocol_dict)
    except ModelError as e:
        return _error(str(e))
    xml_bytes = protocol.to_xml_bytes()
    filename = "%s.xml" % (protocol.name or "protocol")
    return _xml_attachment(xml_bytes, filename)


def _clean_hex(hex_text):
    cleaned = "".join(hex_text.split())
    cleaned = cleaned.replace("0x", "").replace("0X", "")
    return cleaned


@app.route("/api/parse-stream", methods=["POST"])
def api_parse_stream():
    slug = request.form.get("slug")
    protocol_json = request.form.get("protocol")
    hex_text = request.form.get("hex")
    file = request.files.get("file")

    if slug:
        try:
            protocol = storage.load_config(slug)
        except storage.StorageError as e:
            return _error(str(e), 404)
    elif protocol_json:
        try:
            protocol = Protocol.from_dict(json.loads(protocol_json))
        except (ValueError, ModelError) as e:
            return _error("协议定义解析失败: %s" % e)
    else:
        return _error("缺少协议定义（slug 或 protocol）")

    if file and file.filename:
        data = file.read()
    elif hex_text and hex_text.strip():
        cleaned = _clean_hex(hex_text)
        try:
            data = bytes.fromhex(cleaned)
        except ValueError:
            return _error("hex 字符串格式不合法")
    else:
        return _error("缺少字节流数据（file 或 hex）")

    try:
        result = parse_stream(protocol, data)
    except StreamParseError as e:
        return _error(str(e))
    return jsonify(result)


@app.route("/api/serialize-stream", methods=["POST"])
def api_serialize_stream():
    payload = request.get_json(silent=True) or {}
    slug = payload.get("slug")
    protocol_dict = payload.get("protocol")
    values = payload.get("values") or {}

    if slug:
        try:
            protocol = storage.load_config(slug)
        except storage.StorageError as e:
            return _error(str(e), 404)
    elif protocol_dict:
        try:
            protocol = Protocol.from_dict(protocol_dict)
        except ModelError as e:
            return _error(str(e))
    else:
        return _error("缺少协议定义（slug 或 protocol）")

    try:
        result = serialize_stream(protocol, values)
    except StreamSerializeError as e:
        return _error(str(e))
    return jsonify(result)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
