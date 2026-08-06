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
        ["字段名", "字段英文名", "字段类型", "缩放比例", "单位", "默认值", "大小端"],
        ["消息类型", "msgType", "uint16", 1, "", "0", "big"],
        ["账号", "account", "uint32", "", "", "", ""],
    ])
    fields = parse_excel_fields(data)
    assert len(fields) == 2
    assert fields[0].name == "msgType"
    assert fields[0].label == "消息类型"
    assert fields[0].type == "uint16"
    assert fields[0].scale == 1
    assert fields[0].endian == 1
    assert fields[1].name == "account"
    assert fields[1].type == "uint32"


def test_parse_skip_parse_and_hidden_variants():
    data = _make_xlsx([
        ["name", "type", "不解析", "不显示"],
        ["a", "uint8", "是", "否"],
        ["b", "uint8", "0", "1"],
        ["c", "uint8", "", ""],
    ])
    fields = parse_excel_fields(data)
    assert fields[0].skip_parse is True
    assert fields[0].hidden is False
    assert fields[1].skip_parse is False
    assert fields[1].hidden is True
    assert fields[2].skip_parse is False
    assert fields[2].hidden is False


def test_parse_endian_variants():
    data = _make_xlsx([
        ["name", "type", "大小端"],
        ["a", "uint8", "0"],
        ["b", "uint8", "小"],
        ["c", "uint8", ""],
    ])
    fields = parse_excel_fields(data)
    assert fields[0].endian == 0
    assert fields[1].endian == 0
    assert fields[2].endian == 1


def test_invalid_endian_raises_with_row_number():
    data = _make_xlsx([
        ["name", "type", "大小端"],
        ["a", "uint8", "sideways"],
    ])
    with pytest.raises(ExcelImportError, match="第 2 行"):
        parse_excel_fields(data)


def test_unrecognized_column_becomes_extra():
    data = _make_xlsx([
        ["name", "type", "owner"],
        ["a", "uint8", "teamA"],
    ])
    fields = parse_excel_fields(data)
    assert fields[0].extra == {"owner": "teamA"}


def test_desc_column_becomes_extra_not_structured():
    data = _make_xlsx([
        ["name", "type", "描述"],
        ["a", "uint8", "some text"],
    ])
    fields = parse_excel_fields(data)
    assert fields[0].desc == []
    assert fields[0].extra == {"描述": "some text"}


def test_blank_row_skipped():
    data = _make_xlsx([
        ["name", "type"],
        ["a", "uint8"],
        [None, None],
        ["b", "uint8"],
    ])
    fields = parse_excel_fields(data)
    assert [f.name for f in fields] == ["a", "b"]


def test_missing_name_column_raises():
    data = _make_xlsx([
        ["type", "scale"],
        ["uint8", 1],
    ])
    with pytest.raises(ExcelImportError):
        parse_excel_fields(data)


def test_missing_type_raises_with_row_number():
    data = _make_xlsx([
        ["name", "type"],
        ["a", ""],
    ])
    with pytest.raises(ExcelImportError, match="第 2 行"):
        parse_excel_fields(data)


def test_invalid_scale_raises():
    data = _make_xlsx([
        ["name", "type", "scale"],
        ["a", "uint8", "not-a-number"],
    ])
    with pytest.raises(ExcelImportError):
        parse_excel_fields(data)


def test_empty_sheet_returns_empty_list():
    data = _make_xlsx([])
    assert parse_excel_fields(data) == []
