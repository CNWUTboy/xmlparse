import io

import openpyxl
import pytest

from core.excel_import import ExcelImportError, parse_excel_fields


def _make_xlsx(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_parse_basic_fields():
    data = _make_xlsx([
        ["名称", "类型", "长度", "单位", "字节序", "说明"],
        ["msgType", "int", 1, "字节", "big", "消息类型"],
        ["account", "string", 4, "byte", "", "账号"],
    ])
    fields = parse_excel_fields(data)
    assert len(fields) == 2
    assert fields[0].name == "msgType"
    assert fields[0].type == "int"
    assert fields[0].length == 1
    assert fields[0].unit == "byte"
    assert fields[0].endian == "big"
    assert fields[0].desc == "消息类型"
    assert fields[1].name == "account"


def test_parse_visible_column_variants():
    data = _make_xlsx([
        ["name", "type", "length", "visible"],
        ["a", "hex", 1, "否"],
        ["b", "hex", 1, "是"],
        ["c", "hex", 1, ""],
    ])
    fields = parse_excel_fields(data)
    assert fields[0].visible is False
    assert fields[1].visible is True
    assert fields[2].visible is True  # blank defaults to visible


def test_unrecognized_column_becomes_extra():
    data = _make_xlsx([
        ["name", "type", "length", "owner"],
        ["a", "hex", 1, "teamA"],
    ])
    fields = parse_excel_fields(data)
    assert fields[0].extra == {"owner": "teamA"}


def test_blank_row_skipped():
    data = _make_xlsx([
        ["name", "type", "length"],
        ["a", "hex", 1],
        [None, None, None],
        ["b", "hex", 1],
    ])
    fields = parse_excel_fields(data)
    assert [f.name for f in fields] == ["a", "b"]


def test_missing_name_column_raises():
    data = _make_xlsx([
        ["type", "length"],
        ["hex", 1],
    ])
    with pytest.raises(ExcelImportError):
        parse_excel_fields(data)


def test_invalid_unit_raises_with_row_number():
    data = _make_xlsx([
        ["name", "type", "length", "unit"],
        ["a", "hex", 1, "nibble"],
    ])
    with pytest.raises(ExcelImportError, match="第 2 行"):
        parse_excel_fields(data)


def test_invalid_length_raises():
    data = _make_xlsx([
        ["name", "type", "length"],
        ["a", "hex", "not-a-number"],
    ])
    with pytest.raises(ExcelImportError):
        parse_excel_fields(data)


def test_empty_sheet_returns_empty_list():
    data = _make_xlsx([])
    assert parse_excel_fields(data) == []
