"""Serialize field values into a raw byte stream according to a Protocol
field-dictionary tree. This is the inverse of stream_parser.parse_stream —
see stream_parser.py's module docstring for the bit-numbering/endian rules
this mirrors exactly (MSB-first stream order; `endian` only reverses the
bit field's byte window, it does not change bit numbering).

Only flat <Field> nodes are supported; a <Group> anywhere in the tree
raises StreamSerializeError. See
docs/superpowers/specs/2026-08-05-serialize-demo-config-design.md for the
YAGNI rationale.
"""
import copy

from core import types_registry
from core.stream_parser import resolve_field_type
from core.types_registry import TypeDecodeError


class StreamSerializeError(ValueError):
    pass


def serialize_stream(protocol, values):
    """values: dict of {field_name: string_value} covering every Field in
    protocol.header + protocol.body. Returns {"hex": "<upper hex>", "length": N}."""
    type_defs = {t.name: t for t in getattr(protocol, "types", None) or []}
    ctx = {"bitpos": 0}
    buffer = bytearray()
    for node in list(protocol.header) + list(protocol.body):
        if node.kind != "field":
            raise StreamSerializeError("暂不支持分组(Group)序列化: %s" % node.name)
        _serialize_field(node, values, buffer, ctx, type_defs)
    return {"hex": bytes(buffer).hex().upper(), "length": len(buffer)}


def _serialize_field(field, values, buffer, ctx, type_defs):
    if field.name not in values:
        raise StreamSerializeError("缺少字段 %s 的取值" % field.name)
    value_str = values[field.name]

    base_type, bit_length, unit, endian = resolve_field_type(field, type_defs)
    effective_field = copy.copy(field)
    effective_field.type = base_type
    effective_field.endian = endian

    start_bit = ctx["bitpos"]

    if unit == "byte":
        if start_bit % 8 != 0:
            raise StreamSerializeError(
                "字段 %s 是字节字段，但前面的位字段未对齐到字节边界（当前位偏移 %d）"
                % (field.name, start_bit)
            )
        byte_length = bit_length // 8
        try:
            raw = types_registry.encode(base_type, value_str, byte_length, effective_field)
        except TypeDecodeError as e:
            raise StreamSerializeError("字段 %s 序列化失败: %s" % (field.name, e))
        start = start_bit // 8
        end = start + byte_length
        while len(buffer) < end:
            buffer.append(0)
        buffer[start:end] = raw
    else:
        try:
            value_int = types_registry.encode_bits(base_type, value_str, bit_length, effective_field)
        except TypeDecodeError as e:
            raise StreamSerializeError("字段 %s 序列化失败: %s" % (field.name, e))
        _write_bits(buffer, start_bit, bit_length, value_int, endian, field.name)

    ctx["bitpos"] = start_bit + bit_length


def _write_bits(buffer, bit_offset, bit_length, value_int, endian, field_name):
    """Inverse of stream_parser._read_bits: OR `value_int` into the byte
    window at `bit_offset`, growing `buffer` (a bytearray) with zero bytes
    as needed. `field_name` is accepted for signature symmetry with the
    read side even though it's currently unused (no error path here)."""
    byte_start = bit_offset // 8
    lead = bit_offset - byte_start * 8
    num_bytes = (lead + bit_length + 7) // 8
    byte_end = byte_start + num_bytes
    while len(buffer) < byte_end:
        buffer.append(0)

    window = bytes(buffer[byte_start:byte_end])
    if endian == "little":
        window = window[::-1]
    num = int.from_bytes(window, "big")

    shift = num_bytes * 8 - lead - bit_length
    mask = (1 << bit_length) - 1
    num |= (value_int & mask) << shift

    window = num.to_bytes(num_bytes, "big")
    if endian == "little":
        window = window[::-1]
    buffer[byte_start:byte_end] = window
