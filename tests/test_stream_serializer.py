import pytest

from core.model import FieldNode, GroupNode, Protocol
from core.stream_parser import parse_stream
from core.stream_serializer import StreamSerializeError, serialize_stream
from core.types_registry import register_type


def test_flat_byte_fields():
    proto = Protocol(
        name="p",
        header=[FieldNode("msgType", "int", 2, endian="big")],
        body=[FieldNode("account", "string", 4)],
    )
    result = serialize_stream(proto, {"msgType": "1", "account": "acct"})
    assert result["hex"] == "0001" + b"acct".hex().upper()
    assert result["length"] == 6


def test_bit_fields_packed_into_single_byte():
    proto = Protocol(
        name="p",
        body=[
            FieldNode("hi", "int", 4, unit="bit"),
            FieldNode("lo", "int", 4, unit="bit"),
        ],
    )
    result = serialize_stream(proto, {"hi": "0xA", "lo": "0xB"})
    assert result["hex"] == "AB"
    assert result["length"] == 1


def test_bit_field_spanning_bytes_big_endian_roundtrip():
    proto = Protocol(name="p", body=[FieldNode("v", "int", 12, unit="bit", endian="big")])
    result = serialize_stream(proto, {"v": str(0x123)})
    data = bytes.fromhex(result["hex"])
    assert data == b"\x12\x30"
    parsed = parse_stream(proto, data)
    assert parsed["body"][0]["value"] == 0x123


def test_bit_field_spanning_bytes_little_endian_roundtrip():
    proto = Protocol(name="p", body=[FieldNode("v", "int", 12, unit="bit", endian="little")])
    result = serialize_stream(proto, {"v": str(0x341)})
    data = bytes.fromhex(result["hex"])
    assert data == b"\x10\x34"
    parsed = parse_stream(proto, data)
    assert parsed["body"][0]["value"] == 0x341


def test_mixed_bit_and_byte_fields_roundtrip():
    proto = Protocol(
        name="p",
        body=[
            FieldNode("a", "int", 4, unit="bit"),
            FieldNode("b", "int", 4, unit="bit"),
            FieldNode("c", "hex", 1),
        ],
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
        body=[GroupNode("items", "2", children=[FieldNode("code", "hex", 1)])],
    )
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {})


def test_missing_value_raises():
    proto = Protocol(name="p", body=[FieldNode("a", "hex", 1)])
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {})


def test_unregistered_encoder_type_raises():
    @register_type("test_decode_only_xyz")
    def _decode(raw, field):
        return raw[0]

    proto = Protocol(name="p", body=[FieldNode("a", "test_decode_only_xyz", 1)])
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {"a": "1"})


def test_byte_field_misaligned_after_bit_field_raises():
    proto = Protocol(
        name="p",
        body=[FieldNode("a", "int", 4, unit="bit"), FieldNode("b", "hex", 1)],
    )
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {"a": "1", "b": "AB"})


def test_field_type_error_wrapped_with_field_name():
    proto = Protocol(name="p", body=[FieldNode("amount", "bcd", 2)])
    with pytest.raises(StreamSerializeError, match="amount"):
        serialize_stream(proto, {"amount": "not-digits"})


def test_roundtrip_multi_bit_demo_config():
    from core import storage

    proto = storage.load_config("config")  # multi_bit_demo, committed fixture
    values = {
        "msgType": "1",
        "flagA": "1",
        "flagB": "2",
        "mode": "5",
        "reserved": "0",
        "payload": "4660",
    }
    result = serialize_stream(proto, values)
    data = bytes.fromhex(result["hex"])
    parsed = parse_stream(proto, data)
    body = {f["name"]: f["value"] for f in parsed["body"]}
    assert parsed["header"][0]["value"] == 1
    assert body["flagA"] == 1
    assert body["flagB"] == 2
    assert body["mode"] == 5
    assert body["reserved"] == 0
    assert body["payload"] == 4660


def test_roundtrip_trade_msg_demo_config():
    from core import storage

    proto = storage.load_config("trade_msg_demo")
    values = {
        "msgType": "1",
        "version": "2",
        "flags": "A",
        "seq": "5",
        "accountNo": "9527",
        "txnType": "1",
        "currency": "AB",
        "amount": "123456",
        "statusFlag": "1",
        "retryFlag": "0",
        "priority": "3",
        "reserved": "0",
        "checksum": "1A2B",
    }
    result = serialize_stream(proto, values)
    data = bytes.fromhex(result["hex"])
    assert len(data) == 14
    parsed = parse_stream(proto, data)
    header = {f["name"]: f["value"] for f in parsed["header"]}
    body = {f["name"]: f["value"] for f in parsed["body"]}
    assert header["msgType"] == 1
    assert header["version"] == 2
    assert header["flags"] == "A"
    assert header["seq"] == 5
    assert body["accountNo"] == "9527"
    assert body["txnType"] == 1
    assert body["currency"] == "AB"
    assert body["amount"] == "123456"
    assert body["statusFlag"] == 1
    assert body["retryFlag"] == 0
    assert body["priority"] == 3
    assert body["reserved"] == 0
    assert body["checksum"] == "1A2B"
