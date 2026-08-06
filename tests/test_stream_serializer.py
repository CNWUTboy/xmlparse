import pytest

from core.model import FieldNode, GroupNode, Protocol, TypeDef
from core.stream_parser import parse_stream
from core.stream_serializer import StreamSerializeError, serialize_stream
from core.types_registry import register_type


def test_flat_fields():
    proto = Protocol(
        name="p",
        types=[TypeDef("acct4", "string", bits=32)],
        header=[FieldNode("msgType", "uint16", endian=1)],
        body=[FieldNode("account", "acct4")],
    )
    result = serialize_stream(proto, {"msgType": "1", "account": "acct"})
    assert result["hex"] == "0001" + b"acct".hex().upper()
    assert result["length"] == 6


def test_bit_fields_packed_into_single_byte():
    proto = Protocol(name="p", body=[FieldNode("hi", "uint4"), FieldNode("lo", "uint4")])
    result = serialize_stream(proto, {"hi": "0xA", "lo": "0xB"})
    assert result["hex"] == "AB"
    assert result["length"] == 1


def test_bit_field_spanning_bytes_big_endian_roundtrip():
    proto = Protocol(name="p", types=[TypeDef("v12", "int", bits=12)], body=[FieldNode("v", "v12", endian=1)])
    result = serialize_stream(proto, {"v": str(0x123)})
    data = bytes.fromhex(result["hex"])
    assert data == b"\x12\x30"
    parsed = parse_stream(proto, data)
    assert parsed["body"][0]["value"] == 0x123


def test_bit_field_spanning_bytes_little_endian_roundtrip():
    proto = Protocol(name="p", types=[TypeDef("v12", "int", bits=12)], body=[FieldNode("v", "v12", endian=0)])
    result = serialize_stream(proto, {"v": str(0x341)})
    data = bytes.fromhex(result["hex"])
    assert data == b"\x10\x34"
    parsed = parse_stream(proto, data)
    assert parsed["body"][0]["value"] == 0x341


def test_mixed_bit_and_byte_fields_roundtrip():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[FieldNode("a", "uint4"), FieldNode("b", "uint4"), FieldNode("c", "hex1")],
    )
    result = serialize_stream(proto, {"a": "10", "b": "11", "c": "CD"})
    data = bytes.fromhex(result["hex"])
    parsed = parse_stream(proto, data)
    assert parsed["body"][0]["value"] == 10
    assert parsed["body"][1]["value"] == 11
    assert parsed["body"][2]["value"] == "CD"


def test_group_raises():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[GroupNode("items", "2", children=[FieldNode("code", "hex1")])],
    )
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {})


def test_missing_value_raises():
    proto = Protocol(name="p", body=[FieldNode("a", "uint8")])
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {})


def test_unregistered_encoder_type_raises():
    @register_type("test_decode_only_xyz2")
    def _decode(raw, field):
        return raw[0]

    proto = Protocol(
        name="p",
        types=[TypeDef("dOnly", "test_decode_only_xyz2", bits=8)],
        body=[FieldNode("a", "dOnly")],
    )
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {"a": "1"})


def test_fields_not_byte_aligned_roundtrip():
    proto = Protocol(name="p", body=[FieldNode("a", "uint4"), FieldNode("b", "uint8")])
    result = serialize_stream(proto, {"a": "10", "b": "188"})
    data = bytes.fromhex(result["hex"])
    parsed = parse_stream(proto, data)
    assert parsed["body"][0]["value"] == 10
    assert parsed["body"][1]["value"] == 188


def test_field_type_error_wrapped_with_field_name():
    proto = Protocol(name="p", types=[TypeDef("bcd2", "bcd", bits=16)], body=[FieldNode("amount", "bcd2")])
    with pytest.raises(StreamSerializeError, match="amount"):
        serialize_stream(proto, {"amount": "not-digits"})


def test_skip_parse_field_uses_default_without_values_entry():
    proto = Protocol(
        name="p",
        body=[FieldNode("reserved", "uint8", skip_parse=True, default="255"), FieldNode("v", "uint8")],
    )
    result = serialize_stream(proto, {"v": "1"})
    data = bytes.fromhex(result["hex"])
    assert data == b"\xFF\x01"


def test_scale_divides_and_rounds_before_encoding():
    proto = Protocol(name="p", body=[FieldNode("temp", "uint8", scale=0.5)])
    result = serialize_stream(proto, {"temp": "10"})
    data = bytes.fromhex(result["hex"])
    assert data == b"\x14"


def test_scale_one_behaves_as_before():
    proto = Protocol(name="p", body=[FieldNode("v", "uint8")])
    result = serialize_stream(proto, {"v": "10"})
    assert bytes.fromhex(result["hex"]) == b"\x0A"


def test_scale_invalid_value_raises():
    proto = Protocol(name="p", body=[FieldNode("temp", "uint8", scale=0.5)])
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {"temp": "not-a-number"})
