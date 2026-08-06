"""Import Body field rows from an Excel spreadsheet.

Each row represents one field; each column represents a field attribute.
The header row's column names are matched (English key or Chinese label,
case-insensitive) against the known Field attributes; any unrecognized
column becomes a per-field custom attribute (same "extra" mechanism used
by the XML <Field> extra attributes / editor's custom columns). The
structured `desc` enum list is not supported via Excel import -- a
"desc"/"描述" column, if present, becomes a custom attribute like any
other unrecognized column.
"""
import io

import openpyxl

from core.model import FieldNode, ModelError

_HEADER_ALIASES = {
    "label": "label", "字段名": "label", "字段中文名": "label",
    "name": "name", "字段英文名": "name", "英文名": "name",
    "type": "type", "类型": "type", "字段类型": "type",
    "scale": "scale", "缩放比例": "scale", "缩放": "scale",
    "unit": "unit", "单位": "unit",
    "exp": "exp",
    "default": "default", "默认值": "default",
    "skip_parse": "skip_parse", "不解析": "skip_parse", "不解析本字段": "skip_parse",
    "hidden": "hidden", "不显示": "hidden", "不显示本字段": "hidden",
    "endian": "endian", "大小端": "endian", "字节序": "endian",
}

_TRUE_STRINGS = ("true", "1", "是", "yes", "y")
_FALSE_STRINGS = ("false", "0", "否", "no", "n")

_ENDIAN_BIG_STRINGS = ("1", "big", "大", "大端")
_ENDIAN_LITTLE_STRINGS = ("0", "little", "小", "小端")


class ExcelImportError(ValueError):
    pass


def _cell_text(value):
    if value is None:
        return ""
    return str(value).strip()


def _coerce_bool(value, default=False):
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE_STRINGS:
        return True
    if text in _FALSE_STRINGS:
        return False
    return default


def _coerce_endian(value, row_num):
    if value is None or value == "":
        return 1
    text = str(value).strip().lower()
    if text in _ENDIAN_BIG_STRINGS:
        return 1
    if text in _ENDIAN_LITTLE_STRINGS:
        return 0
    raise ExcelImportError("第 %d 行的 endian/大小端 不是合法取值: %r" % (row_num, value))


def _coerce_scale(value, row_num):
    text = _cell_text(value)
    if not text:
        return None  # omit from dict to use default
    try:
        return float(text)
    except (TypeError, ValueError):
        raise ExcelImportError("第 %d 行的 scale/缩放比例 不是合法数字: %r" % (row_num, value))


def parse_excel_fields(file_bytes):
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    except Exception as e:
        raise ExcelImportError("无法读取 Excel 文件: %s" % e)

    sheet = workbook.active
    rows = list(sheet.iter_rows(values_only=True))
    if not rows:
        return []

    header_cells = rows[0]
    column_keys = []
    extra_headers = []
    for cell in header_cells:
        text = _cell_text(cell)
        key = _HEADER_ALIASES.get(text.lower(), _HEADER_ALIASES.get(text))
        if key:
            column_keys.append(key)
            extra_headers.append(None)
        else:
            column_keys.append(None)
            extra_headers.append(text or None)

    if "name" not in column_keys:
        raise ExcelImportError("Excel 缺少 name/字段英文名 列，无法识别字段名")

    fields = []
    for row_idx, row in enumerate(rows[1:], start=2):
        row_dict = {"extra": {}}
        for col_idx, value in enumerate(row):
            key = column_keys[col_idx] if col_idx < len(column_keys) else None
            if key == "skip_parse":
                row_dict["skip_parse"] = _coerce_bool(value, default=False)
            elif key == "hidden":
                row_dict["hidden"] = _coerce_bool(value, default=False)
            elif key == "endian":
                row_dict["endian"] = _coerce_endian(value, row_idx)
            elif key == "scale":
                coerced = _coerce_scale(value, row_idx)
                if coerced is not None:
                    row_dict["scale"] = coerced
            elif key:
                text = _cell_text(value)
                if text:  # only add non-empty strings
                    row_dict[key] = text
            else:
                header_name = extra_headers[col_idx] if col_idx < len(extra_headers) else None
                if header_name:
                    row_dict["extra"][header_name] = _cell_text(value)

        if not row_dict.get("name"):
            continue

        try:
            fields.append(FieldNode.from_dict(row_dict))
        except ModelError as e:
            raise ExcelImportError("第 %d 行: %s" % (row_idx, e))

    return fields
