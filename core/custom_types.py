"""Example custom type extension point.

Import this module at app startup (see app.py) to register additional
field types beyond the built-ins in types_registry.py. Add new
@register_type(...) functions here (or in additional modules imported
alongside this one) without touching core parsing/model code.
"""
from core.types_registry import register_type


@register_type("xor_checksum")
def _decode_xor_checksum(raw, field):
    """Example: decode a checksum byte as the XOR of its raw bytes (hex string)."""
    result = 0
    for byte in raw:
        result ^= byte
    return "%02X" % result


def _nibble_flags_bit_decoder(value_int, bit_length, field):
    return [bool(value_int & (1 << i)) for i in range(bit_length)]


@register_type("nibble_flags", bits=4, bit_decoder=_nibble_flags_bit_decoder)
def _decode_nibble_flags(raw, field):
    """Example custom bit-width type: a 4-bit set of flags.

    `bits=4` means a field can just write type="nibble_flags" with no
    length/unit — length=4, unit=bit are filled in automatically (see
    stream_parser._resolve_field_type). `bit_decoder` handles the normal
    bit-level case (non-byte-aligned 4-bit reads); this byte-oriented
    fallback only runs if the type is ever used at a byte-aligned length
    (e.g. two of these packed into one whole byte via unit=byte length=1).
    """
    return [bool(raw[0] & (1 << i)) for i in range(4)]
