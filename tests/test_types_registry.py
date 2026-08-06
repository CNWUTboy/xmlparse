import pytest

from core.model import FieldNode
from core import types_registry
from core.types_registry import TypeDecodeError, register_type


def _field(**kwargs):
    kwargs.setdefault("name", "a")
    kwargs.setdefault("type", "hex")
    endian = kwargs.pop("endian", None)
    field = FieldNode(**kwargs)
    if endian is not None:
        field.endian = endian
    return field


def test_decode_int_big_endian():
    field = _field(name="a", type="int", endian="big")
    assert types_registry.decode("int", b"\x00\x01", field) == 1


def test_decode_int_little_endian():
    field = _field(name="a", type="int", endian="little")
    assert types_registry.decode("int", b"\x01\x00", field) == 1


def test_decode_int_invalid_endian_raises():
    field = _field(name="a", type="int", endian="middle")
    with pytest.raises(TypeDecodeError):
        types_registry.decode("int", b"\x01", field)


def test_decode_string_strips_nulls():
    field = _field(name="a", type="string")
    assert types_registry.decode("string", b"ab\x00\x00", field) == "ab"


def test_decode_string_custom_encoding():
    field = _field(name="a", type="string", extra={"encoding": "gbk"})
    raw = "中".encode("gbk")
    assert types_registry.decode("string", raw, field) == "中"


def test_decode_bcd_valid():
    field = _field(name="a", type="bcd")
    assert types_registry.decode("bcd", b"\x12\x34", field) == "1234"


def test_decode_bcd_invalid_nibble_raises():
    field = _field(name="a", type="bcd")
    with pytest.raises(TypeDecodeError):
        types_registry.decode("bcd", b"\xAB", field)


def test_decode_hex():
    field = _field(name="a", type="hex")
    assert types_registry.decode("hex", b"\x0a\xbc", field) == "0ABC"


def test_unregistered_type_raises():
    field = _field(name="a", type="does_not_exist")
    with pytest.raises(TypeDecodeError):
        types_registry.decode("does_not_exist", b"\x00", field)


def test_register_type_extension_point():
    @register_type("test_double_first_byte")
    def _decode(raw, field):
        return raw[0] * 2

    field = _field(name="a", type="test_double_first_byte")
    assert types_registry.decode("test_double_first_byte", b"\x05", field) == 10
    assert "test_double_first_byte" in types_registry.list_types()


def test_register_type_with_bits_sets_default():
    @register_type("test_u3", bits=3)
    def _decode(raw, field):
        return raw[0]

    assert types_registry.get_type_bits("test_u3") == 3


def test_get_type_bits_none_for_unregistered_default():
    assert types_registry.get_type_bits("no_such_type_xyz") is None


def test_decode_bits_int_returns_value_unchanged():
    field = _field(name="a", type="int")
    assert types_registry.decode_bits("int", 5, 4, field) == 5


def test_decode_bits_hex_formats_by_bit_width():
    field = _field(name="a", type="hex")
    assert types_registry.decode_bits("hex", 0xA, 4, field) == "A"
    assert types_registry.decode_bits("hex", 0xAB, 8, field) == "AB"


def test_decode_bits_bcd_valid():
    field = _field(name="a", type="bcd")
    assert types_registry.decode_bits("bcd", 0x12, 8, field) == "12"


def test_decode_bits_bcd_requires_nibble_multiple():
    field = _field(name="a", type="bcd")
    with pytest.raises(TypeDecodeError):
        types_registry.decode_bits("bcd", 0x1, 3, field)


def test_decode_bits_bcd_invalid_nibble_raises():
    field = _field(name="a", type="bcd")
    with pytest.raises(TypeDecodeError):
        types_registry.decode_bits("bcd", 0xA, 4, field)


def test_decode_bits_byte_multiple_falls_back_to_byte_decoder():
    field = _field(name="a", type="string")
    value = types_registry.decode_bits("string", int.from_bytes(b"ab", "big"), 16, field)
    assert value == "ab"


def test_decode_bits_non_byte_aligned_unsupported_type_raises():
    field = _field(name="a", type="string")
    with pytest.raises(TypeDecodeError):
        types_registry.decode_bits("string", 0x5, 3, field)


def test_decode_bits_uses_registered_bit_decoder():
    def _bit_decoder(value, bit_length, field):
        return "custom:%d:%d" % (value, bit_length)

    @register_type("test_custom_bits", bits=5, bit_decoder=_bit_decoder)
    def _decode(raw, field):
        return raw[0]

    field = _field(name="a", type="test_custom_bits")
    assert types_registry.decode_bits("test_custom_bits", 3, 5, field) == "custom:3:5"


def test_encode_int_big_endian_roundtrips_with_decode():
    field = _field(name="a", type="int", endian="big")
    raw = types_registry.encode("int", "1", 2, field)
    assert raw == b"\x00\x01"
    assert types_registry.decode("int", raw, field) == 1


def test_encode_int_little_endian():
    field = _field(name="a", type="int", endian="little")
    assert types_registry.encode("int", "1", 2, field) == b"\x01\x00"


def test_encode_int_accepts_hex_prefix():
    field = _field(name="a", type="int", endian="big")
    assert types_registry.encode("int", "0x1A", 1, field) == b"\x1A"


def test_encode_int_out_of_range_raises():
    field = _field(name="a", type="int", endian="big")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("int", "256", 1, field)


def test_encode_int_invalid_text_raises():
    field = _field(name="a", type="int", endian="big")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("int", "abc", 1, field)


def test_encode_bits_int_range_check():
    field = _field(name="a", type="int")
    assert types_registry.encode_bits("int", "5", 4, field) == 5
    with pytest.raises(TypeDecodeError):
        types_registry.encode_bits("int", "16", 4, field)


def test_encode_string_pads_with_nulls():
    field = _field(name="a", type="string")
    assert types_registry.encode("string", "ab", 4, field) == b"ab\x00\x00"


def test_encode_string_too_long_raises():
    field = _field(name="a", type="string")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("string", "abc", 2, field)


def test_encode_string_custom_encoding():
    field = _field(name="a", type="string", extra={"encoding": "gbk"})
    assert types_registry.encode("string", "中", 2, field) == "中".encode("gbk")


def test_encode_bcd_valid():
    field = _field(name="a", type="bcd")
    assert types_registry.encode("bcd", "1234", 2, field) == b"\x12\x34"


def test_encode_bcd_wrong_digit_count_raises():
    field = _field(name="a", type="bcd")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("bcd", "12", 2, field)


def test_encode_bcd_non_digit_raises():
    field = _field(name="a", type="bcd")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("bcd", "ab", 1, field)


def test_encode_bits_bcd():
    field = _field(name="a", type="bcd")
    assert types_registry.encode_bits("bcd", "12", 8, field) == 0x12


def test_encode_bcd_unicode_digit_superscript_raises():
    field = _field(name="a", type="bcd")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("bcd", "²2", 1, field)


def test_encode_bits_bcd_unicode_digit_superscript_raises():
    field = _field(name="a", type="bcd")
    with pytest.raises(TypeDecodeError):
        types_registry.encode_bits("bcd", "²", 4, field)


def test_encode_hex_valid():
    field = _field(name="a", type="hex")
    assert types_registry.encode("hex", "0ABC", 2, field) == b"\x0a\xbc"


def test_encode_hex_wrong_length_raises():
    field = _field(name="a", type="hex")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("hex", "ABC", 2, field)


def test_encode_hex_invalid_chars_raises():
    field = _field(name="a", type="hex")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("hex", "ZZ", 1, field)


def test_encode_bits_hex():
    field = _field(name="a", type="hex")
    assert types_registry.encode_bits("hex", "A", 4, field) == 0xA
    with pytest.raises(TypeDecodeError):
        types_registry.encode_bits("hex", "FF", 4, field)


def test_encode_unregistered_type_raises():
    field = _field(name="a", type="does_not_exist")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("does_not_exist", "1", 1, field)


def test_encode_bits_falls_back_to_byte_encoder_when_aligned():
    field = _field(name="a", type="string")
    assert types_registry.encode_bits("string", "ab", 16, field) == int.from_bytes(b"ab", "big")


def test_encode_bits_non_aligned_unsupported_type_raises():
    field = _field(name="a", type="string")
    with pytest.raises(TypeDecodeError):
        types_registry.encode_bits("string", "a", 3, field)


def test_register_type_encoder_extension_point():
    def _enc(value_str, byte_length, field):
        return bytes([int(value_str) // 2])

    @register_type("test_halved", encoder=_enc)
    def _decode(raw, field):
        return raw[0] * 2

    field = _field(name="a", type="test_halved")
    assert types_registry.encode("test_halved", "10", 1, field) == b"\x05"


def test_uint4_uint8_uint16_uint32_registered_bit_widths():
    assert types_registry.get_type_bits("uint4") == 4
    assert types_registry.get_type_bits("uint8") == 8
    assert types_registry.get_type_bits("uint16") == 16
    assert types_registry.get_type_bits("uint32") == 32


def test_int8_int16_int32_registered_bit_widths():
    assert types_registry.get_type_bits("int8") == 8
    assert types_registry.get_type_bits("int16") == 16
    assert types_registry.get_type_bits("int32") == 32


def test_decode_uint4_bit_level():
    field = _field(name="a", type="uint4")
    assert types_registry.decode_bits("uint4", 0xA, 4, field) == 0xA


def test_decode_uint8_big_endian():
    field = _field(name="a", type="uint8", endian="big")
    assert types_registry.decode("uint8", b"\x01\x02", field) == 0x0102


def test_decode_uint8_little_endian():
    field = _field(name="a", type="uint8", endian="little")
    assert types_registry.decode("uint8", b"\x01\x02", field) == 0x0201


def test_decode_uint16_big_endian():
    field = _field(name="a", type="uint16", endian="big")
    assert types_registry.decode("uint16", b"\x01\x02", field) == 0x0102


def test_decode_uint32_big_endian():
    field = _field(name="a", type="uint32", endian="big")
    assert types_registry.decode("uint32", b"\x00\x00\x01\x00", field) == 0x100


def test_decode_int8_sign_extends_negative():
    field = _field(name="a", type="int8", endian="big")
    assert types_registry.decode("int8", b"\x80", field) == -128
    assert types_registry.decode("int8", b"\x7F", field) == 127


def test_decode_int16_sign_extends_negative():
    field = _field(name="a", type="int16", endian="big")
    assert types_registry.decode("int16", b"\x80\x00", field) == -32768


def test_decode_int32_sign_extends_negative():
    field = _field(name="a", type="int32", endian="big")
    assert types_registry.decode("int32", b"\x80\x00\x00\x00", field) == -2147483648


def test_decode_int_invalid_endian_raises_for_new_types():
    field = _field(name="a", type="uint8", endian="middle")
    with pytest.raises(TypeDecodeError):
        types_registry.decode("uint8", b"\x01", field)
    field2 = _field(name="a", type="int8", endian="middle")
    with pytest.raises(TypeDecodeError):
        types_registry.decode("int8", b"\x01", field2)


def test_decode_bits_int8_sign_extends():
    field = _field(name="a", type="int8")
    assert types_registry.decode_bits("int8", 0x80, 8, field) == -128
    assert types_registry.decode_bits("int8", 0x7F, 8, field) == 127


def test_decode_bits_int16_sign_extends_at_arbitrary_width():
    field = _field(name="a", type="int16")
    assert types_registry.decode_bits("int16", 0x800, 12, field) == -2048
    assert types_registry.decode_bits("int16", 0x7FF, 12, field) == 2047


def test_encode_uint8_roundtrips_with_decode():
    field = _field(name="a", type="uint8", endian="big")
    raw = types_registry.encode("uint8", "255", 1, field)
    assert raw == b"\xFF"
    assert types_registry.decode("uint8", raw, field) == 255


def test_encode_uint8_out_of_range_raises():
    field = _field(name="a", type="uint8", endian="big")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("uint8", "256", 1, field)


def test_encode_bits_uint4_range_check():
    field = _field(name="a", type="uint4")
    assert types_registry.encode_bits("uint4", "15", 4, field) == 15
    with pytest.raises(TypeDecodeError):
        types_registry.encode_bits("uint4", "16", 4, field)


def test_encode_int8_roundtrips_with_decode():
    field = _field(name="a", type="int8", endian="big")
    raw = types_registry.encode("int8", "-128", 1, field)
    assert raw == b"\x80"
    assert types_registry.decode("int8", raw, field) == -128
    raw2 = types_registry.encode("int8", "127", 1, field)
    assert raw2 == b"\x7F"


def test_encode_int8_out_of_range_raises():
    field = _field(name="a", type="int8", endian="big")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("int8", "128", 1, field)
    with pytest.raises(TypeDecodeError):
        types_registry.encode("int8", "-129", 1, field)


def test_encode_bits_int8_sign_roundtrips_with_decode_bits():
    field = _field(name="a", type="int8")
    packed = types_registry.encode_bits("int8", "-1", 8, field)
    assert types_registry.decode_bits("int8", packed, 8, field) == -1


def test_encode_bits_int16_out_of_range_at_arbitrary_width_raises():
    field = _field(name="a", type="int16")
    with pytest.raises(TypeDecodeError):
        types_registry.encode_bits("int16", "2048", 12, field)
