import pytest

from core.model import FieldNode, GroupNode, Protocol, TypeDef
from core.stream_parser import StreamParseError, parse_stream
from core.types_registry import register_type


def test_flat_fields_sequential_offsets():
    proto = Protocol(
        name="p",
        types=[TypeDef("acct4", "string", bits=32)],
        header=[FieldNode("msgType", "uint16", endian=1)],
        body=[FieldNode("account", "acct4")],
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
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[GroupNode("items", "2", children=[FieldNode("code", "hex1")])],
    )
    result = parse_stream(proto, b"\xaa\xbb")
    group = result["body"][0]
    assert group["repeat_count"] == 2
    assert len(group["instances"]) == 2
    assert group["instances"][0][0]["value"] == "AA"
    assert group["instances"][1][0]["value"] == "BB"


def test_group_ref_repeat_from_header():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        header=[FieldNode("itemCount", "uint8")],
        body=[GroupNode("items", "ref:itemCount", children=[FieldNode("code", "hex1")])],
    )
    data = b"\x03" + b"\x01\x02\x03"
    result = parse_stream(proto, data)
    group = result["body"][0]
    assert group["repeat_count"] == 3
    assert result["consumed"] == 4


def test_insufficient_data_raises():
    proto = Protocol(name="p", body=[FieldNode("a", "uint32")])
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01\x02")


def test_ref_to_unparsed_field_raises():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[GroupNode("items", "ref:missing", children=[FieldNode("a", "hex1")])],
    )
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01")


def test_negative_repeat_raises():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[GroupNode("items", "-1", children=[FieldNode("a", "hex1")])],
    )
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01")


def test_bit_fields_split_single_byte():
    proto = Protocol(name="p", body=[FieldNode("hi", "uint4"), FieldNode("lo", "uint4")])
    result = parse_stream(proto, b"\xAB")
    hi, lo = result["body"][0], result["body"][1]
    assert hi["value"] == 0xA
    assert hi["bit_offset"] == 0
    assert hi["bit_length"] == 4
    assert lo["value"] == 0xB
    assert lo["bit_offset"] == 4
    assert result["consumed"] == 1
    assert result["consumed_bits"] == 8


def test_bit_field_spanning_bytes_big_endian():
    proto = Protocol(name="p", types=[TypeDef("v12", "uint32", bits=12)], body=[FieldNode("v", "v12", endian=1)])
    result = parse_stream(proto, b"\x12\x34")
    assert result["body"][0]["value"] == 0x123


def test_bit_field_spanning_bytes_little_endian():
    proto = Protocol(name="p", types=[TypeDef("v12", "uint32", bits=12)], body=[FieldNode("v", "v12", endian=0)])
    result = parse_stream(proto, b"\x12\x34")
    assert result["body"][0]["value"] == int.from_bytes(b"\x34\x12", "big") >> 4


def test_field_equivalent_to_int_from_bytes_both_endians():
    data = b"\x01\x02"
    proto_big = Protocol(name="p", body=[FieldNode("v", "uint16", endian=1)])
    proto_little = Protocol(name="p", body=[FieldNode("v", "uint16", endian=0)])
    assert parse_stream(proto_big, data)["body"][0]["value"] == int.from_bytes(data, "big")
    assert parse_stream(proto_little, data)["body"][0]["value"] == int.from_bytes(data, "little")


def test_mixed_bit_and_byte_fields():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[FieldNode("a", "uint4"), FieldNode("b", "uint4"), FieldNode("c", "hex1")],
    )
    result = parse_stream(proto, b"\xAB\xCD")
    assert result["body"][0]["value"] == 0xA
    assert result["body"][1]["value"] == 0xB
    assert result["body"][2]["value"] == "CD"
    assert result["body"][2]["offset"] == 1
    assert result["consumed"] == 2


def test_fields_not_byte_aligned_no_longer_raises():
    proto = Protocol(
        name="p",
        body=[FieldNode("a", "uint4"), FieldNode("b", "uint8")],
    )
    result = parse_stream(proto, b"\xAB\xCD")
    assert result["body"][0]["value"] == 0xA
    assert result["body"][1]["value"] == 0xBC


def test_bit_field_insufficient_data_raises():
    proto = Protocol(name="p", types=[TypeDef("v12", "int", bits=12)], body=[FieldNode("v", "v12")])
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x12")


def test_field_length_from_code_registered_type_bits():
    @register_type("test_u5", bits=5, bit_decoder=lambda value, bit_length, field: value)
    def _decode(raw, field):
        return raw[0]

    proto = Protocol(name="p", body=[FieldNode("x", "test_u5")])
    result = parse_stream(proto, b"\xF8")
    field_result = result["body"][0]
    assert field_result["bit_length"] == 5
    assert field_result["value"] == 0x1F


def test_unregistered_type_and_no_typedef_raises():
    proto = Protocol(name="p", body=[FieldNode("x", "does_not_exist_type_xyz")])
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01")


def test_field_length_from_config_typedef():
    proto = Protocol(name="p", types=[TypeDef("u4", "int", bits=4)], body=[FieldNode("x", "u4")])
    result = parse_stream(proto, b"\xF0")
    assert result["body"][0]["value"] == 0xF
    assert result["body"][0]["bit_length"] == 4


def test_hidden_field_present_with_flag():
    proto = Protocol(
        name="p",
        types=[TypeDef("u4", "int", bits=4)],
        body=[FieldNode("reserved", "u4", hidden=True), FieldNode("value", "u4")],
    )
    result = parse_stream(proto, b"\xAB")
    reserved, value = result["body"][0], result["body"][1]
    assert reserved["hidden"] is True
    assert reserved["value"] == 0xA
    assert value["hidden"] is False
    assert value["value"] == 0xB
    assert result["consumed_bits"] == 8


def test_skip_parse_field_absent_from_results_but_advances_cursor():
    proto = Protocol(
        name="p",
        types=[TypeDef("u4", "int", bits=4)],
        body=[FieldNode("reserved", "u4", skip_parse=True), FieldNode("value", "u4")],
    )
    result = parse_stream(proto, b"\xAB")
    assert len(result["body"]) == 1
    assert result["body"][0]["name"] == "value"
    assert result["body"][0]["value"] == 0xB
    assert result["consumed_bits"] == 8


def test_scale_multiplies_decoded_value():
    proto = Protocol(name="p", body=[FieldNode("temp", "uint8", scale=0.5)])
    result = parse_stream(proto, b"\x14")
    assert result["body"][0]["value"] == 10.0


def test_scale_one_preserves_int_type():
    proto = Protocol(name="p", body=[FieldNode("v", "uint8")])
    result = parse_stream(proto, b"\x0A")
    assert result["body"][0]["value"] == 10
    assert isinstance(result["body"][0]["value"], int)


def test_desc_text_attached_on_match():
    proto = Protocol(
        name="p",
        body=[FieldNode("msgType", "uint8", desc=[{"key": "1", "value": "login"}, {"key": "2", "value": "heartbeat"}])],
    )
    result = parse_stream(proto, b"\x02")
    assert result["body"][0]["desc_text"] == "heartbeat"


def test_desc_text_absent_when_no_match():
    proto = Protocol(name="p", body=[FieldNode("msgType", "uint8", desc=[{"key": "1", "value": "login"}])])
    result = parse_stream(proto, b"\x09")
    assert "desc_text" not in result["body"][0]
