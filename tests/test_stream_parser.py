import pytest

from core.model import FieldNode, GroupNode, Protocol, TypeDef
from core.stream_parser import StreamParseError, parse_stream
from core.types_registry import register_type


def test_flat_fields_sequential_offsets():
    proto = Protocol(
        name="p",
        header=[FieldNode("msgType", "int", 2, endian="big")],
        body=[FieldNode("account", "string", 4)],
    )
    data = b"\x00\x01" + b"acct"
    result = parse_stream(proto, data)
    assert result["header"][0]["value"] == 1
    assert result["header"][0]["offset"] == 0
    assert result["body"][0]["value"] == "acct"
    assert result["body"][0]["offset"] == 2
    assert result["consumed"] == 6


def test_group_fixed_repeat():
    proto = Protocol(
        name="p",
        body=[GroupNode("items", "2", children=[FieldNode("code", "hex", 1)])],
    )
    data = b"\xaa\xbb"
    result = parse_stream(proto, data)
    group = result["body"][0]
    assert group["repeat_count"] == 2
    assert len(group["instances"]) == 2
    assert group["instances"][0][0]["value"] == "AA"
    assert group["instances"][1][0]["value"] == "BB"


def test_group_ref_repeat_from_header():
    proto = Protocol(
        name="p",
        header=[FieldNode("itemCount", "int", 1)],
        body=[GroupNode("items", "ref:itemCount", children=[FieldNode("code", "hex", 1)])],
    )
    data = b"\x03" + b"\x01\x02\x03"
    result = parse_stream(proto, data)
    group = result["body"][0]
    assert group["repeat_count"] == 3
    assert result["consumed"] == 4


def test_insufficient_data_raises():
    proto = Protocol(name="p", body=[FieldNode("a", "hex", 4)])
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01\x02")


def test_ref_to_unparsed_field_raises():
    proto = Protocol(
        name="p",
        body=[GroupNode("items", "ref:missing", children=[FieldNode("a", "hex", 1)])],
    )
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01")


def test_negative_repeat_raises():
    proto = Protocol(name="p", body=[GroupNode("items", "-1", children=[FieldNode("a", "hex", 1)])])
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01")


def test_bit_fields_split_single_byte():
    proto = Protocol(
        name="p",
        body=[
            FieldNode("hi", "int", 4, unit="bit"),
            FieldNode("lo", "int", 4, unit="bit"),
        ],
    )
    result = parse_stream(proto, b"\xAB")
    hi, lo = result["body"][0], result["body"][1]
    assert hi["value"] == 0xA
    assert hi["bit_offset"] == 0
    assert hi["bit_length"] == 4
    assert hi["unit"] == "bit"
    assert lo["value"] == 0xB
    assert lo["bit_offset"] == 4
    assert result["consumed"] == 1
    assert result["consumed_bits"] == 8


def test_bit_field_spanning_bytes_big_endian():
    proto = Protocol(name="p", body=[FieldNode("v", "int", 12, unit="bit", endian="big")])
    result = parse_stream(proto, b"\x12\x34")
    assert result["body"][0]["value"] == 0x123


def test_bit_field_spanning_bytes_little_endian():
    proto = Protocol(name="p", body=[FieldNode("v", "int", 12, unit="bit", endian="little")])
    result = parse_stream(proto, b"\x12\x34")
    assert result["body"][0]["value"] == 0x341


def test_byte_field_equivalent_to_int_from_bytes_both_endians():
    proto_big = Protocol(name="p", body=[FieldNode("v", "int", 16, unit="bit", endian="big")])
    proto_little = Protocol(name="p", body=[FieldNode("v", "int", 16, unit="bit", endian="little")])
    data = b"\x01\x02"
    assert parse_stream(proto_big, data)["body"][0]["value"] == int.from_bytes(data, "big")
    assert parse_stream(proto_little, data)["body"][0]["value"] == int.from_bytes(data, "little")


def test_mixed_bit_and_byte_fields():
    proto = Protocol(
        name="p",
        body=[
            FieldNode("a", "int", 4, unit="bit"),
            FieldNode("b", "int", 4, unit="bit"),
            FieldNode("c", "hex", 1),
        ],
    )
    result = parse_stream(proto, b"\xAB\xCD")
    assert result["body"][0]["value"] == 0xA
    assert result["body"][1]["value"] == 0xB
    assert result["body"][2]["value"] == "CD"
    assert result["body"][2]["offset"] == 1
    assert result["consumed"] == 2


def test_byte_field_misaligned_after_bit_field_raises():
    proto = Protocol(
        name="p",
        body=[FieldNode("a", "int", 4, unit="bit"), FieldNode("b", "hex", 1)],
    )
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\xAB\xCD")


def test_bit_field_insufficient_data_raises():
    proto = Protocol(name="p", body=[FieldNode("v", "int", 12, unit="bit")])
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x12")


def test_field_length_from_code_registered_type_bits():
    # A custom type with no dedicated bit_decoder only supplies a default
    # bit width for length inference (see _resolve_field_type); decoding a
    # non-byte-aligned value for it still requires an explicit
    # bit_decoder= (built-ins int/hex/bcd are handled for free).
    @register_type("test_u5", bits=5, bit_decoder=lambda value, bit_length, field: value)
    def _decode(raw, field):
        return raw[0]

    proto = Protocol(name="p", body=[FieldNode("x", "test_u5", 0)])
    result = parse_stream(proto, b"\xF8")
    field_result = result["body"][0]
    assert field_result["unit"] == "bit"
    assert field_result["bit_length"] == 5
    assert field_result["value"] == 0x1F


def test_field_length_missing_and_no_type_default_raises():
    proto = Protocol(name="p", body=[FieldNode("x", "int", 0)])
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01")


def test_field_length_from_config_typedef():
    proto = Protocol(
        name="p",
        types=[TypeDef("u4", "int", bits=4)],
        body=[FieldNode("x", "u4", 0)],
    )
    result = parse_stream(proto, b"\xF0")
    assert result["body"][0]["value"] == 0xF
    assert result["body"][0]["bit_length"] == 4


def test_typedef_default_endian_applies_when_field_endian_unset():
    proto = Protocol(
        name="p",
        types=[TypeDef("u16le", "int", bits=16, endian="little")],
        body=[FieldNode("y", "u16le", 0)],
    )
    result = parse_stream(proto, b"\x01\x02")
    assert result["body"][0]["value"] == int.from_bytes(b"\x01\x02", "little")


def test_field_negative_length_raises():
    proto = Protocol(name="p", body=[FieldNode("x", "int", -1)])
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01")


def test_hidden_field_still_consumed_but_flagged_not_visible():
    proto = Protocol(
        name="p",
        body=[
            FieldNode("reserved", "int", 4, unit="bit", visible=False),
            FieldNode("value", "int", 4, unit="bit"),
        ],
    )
    result = parse_stream(proto, b"\xAB")
    reserved, value = result["body"][0], result["body"][1]
    assert reserved["visible"] is False
    assert reserved["value"] == 0xA
    assert value["visible"] is True
    assert value["value"] == 0xB
    assert result["consumed_bits"] == 8
