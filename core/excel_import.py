"""Import Body field rows from an Excel spreadsheet.

Each row represents one field; each column represents a field attribute.
The header row's column names are matched (English key or Chinese label,
case-insensitive) against the known Field attributes; any unrecognized
column becomes a per-field custom attribute (same "extra" mechanism used
by the XML <Field> extra attributes / editor's custom columns).
"""
import io

import openpyxl

from core.model import FieldNode, ModelError

_HEADER_ALIASES = {
    "name": "name", "名称": "name", "字段名": "name", "字段名称": "name",
    "type": "type", "类型": "type",
    "length": "length", "长度": "length",
    "unit": "unit", "单位": "unit",
    "endian": "endian", "字节序": "endian",
    "desc": "desc", "说明": "desc", "描述": "desc",
    "visible": "visible", "展示": "visible", "是否展示": "visible",
}

_UNIT_ALIASES = {"字节": "byte", "位": "bit"}

_TRUE_STRINGS = ("true", "1", "是", "yes", "y")
_FALSE_STRINGS = ("false", "0", "否", "no", "n")


class ExcelImportError(ValueError):
    pass


def _cell_text(value):
    if value is None:
        return ""
    return str(value).strip()


def _coerce_visible(value):
    if value is None or value == "":
        return True
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE_STRINGS:
        return True
    if text in _FALSE_STRINGS:
        return False
    return True


def _coerce_unit(value):
    text = _cell_text(value)
    return _UNIT_ALIASES.get(text, text)


def _coerce_length(value, row_num):
    if value is None or value == "":
        return 0
    try:
        return int(float(value))
    except (TypeError, ValueError):
        raise ExcelImportError("第 %d 行的 length/长度 不是合法数字: %r" % (row_num, value))


def parse_excel_fields(file_bytes):
    """Parse an uploaded .xlsx file into a list of FieldNode (Body only).

    Row 1 is treated as the header row. Returns [] if the sheet has no
    data rows. Raises ExcelImportError for structural problems (missing
    name column) and ModelError for a row that fails Field validation
    (invalid unit, non-integer length, etc).
    """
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
        raise ExcelImportError("Excel 缺少 name/名称 列，无法识别字段名")

    fields = []
    for row_idx, row in enumerate(rows[1:], start=2):
        row_dict = {"extra": {}}
        for col_idx, value in enumerate(row):
            key = column_keys[col_idx] if col_idx < len(column_keys) else None
            if key == "unit":
                row_dict["unit"] = _coerce_unit(value)
            elif key == "length":
                row_dict["length"] = _coerce_length(value, row_idx)
            elif key == "visible":
                row_dict["visible"] = _coerce_visible(value)
            elif key:
                row_dict[key] = _cell_text(value)
            else:
                header_name = extra_headers[col_idx] if col_idx < len(extra_headers) else None
                if header_name:
                    row_dict["extra"][header_name] = _cell_text(value)

        if not row_dict.get("name"):
            continue  # blank/spacer row

        try:
            fields.append(FieldNode.from_dict(row_dict))
        except ModelError as e:
            raise ExcelImportError("第 %d 行: %s" % (row_idx, e))

    return fields
