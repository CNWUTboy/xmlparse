"""Encode field values into a raw byte stream according to a Protocol tree.

Only flat <Field> nodes are supported (no Group nesting) -- a protocol
containing a Group anywhere raises StreamSerializeError, since there's no
general way to know how many repeats the caller intends without values for
every ref: target already being decided elsewhere. Every field is encoded
through the same bit-level path used by stream_parser (see
core.stream_parser.resolve_field_type / _read_bits docstring for the
endian/bit-numbering rules); for byte-aligned fields this is equivalent to
plain byte packing.
"""
import copy

from core import types_registry
from core.stream_parser import resolve_field_type
from core.types_registry import TypeDecodeError


class StreamSerializeError(ValueError):
    pass


def serialize_stream(protocol, values):
    type_defs = {t.name: t for t in getattr(protocol, "types", None) or []}
    ctx = {"bitpos": 0}
    buffer = bytearray()
    for field in list(protocol.header) + list(protocol.body):
        if field.kind != "field":
            raise StreamSerializeError("序列化不支持分组（Group）：%s" % field.name)
        _serialize_field(field, values, buffer, ctx, type_defs)
    return {"hex": bytes(buffer).hex().upper(), "length": len(buffer)}


def _serialize_field(field, values, buffer, ctx, type_defs):
    base_type, bit_length, endian = resolve_field_type(field, type_defs)
    effective_field = copy.copy(field)
    effective_field.type = base_type
    effective_field.endian = endian

    if field.skip_parse:
        value_str = field.default
    else:
        if field.name not in values:
            raise StreamSerializeError("缺少字段 %s 的取值" % field.name)
        value_str = values[field.name]
        if field.scale != 1:
            try:
                value_str = str(int(round(float(value_str) / field.scale)))
            except (TypeError, ValueError):
                raise StreamSerializeError("字段 %s 取值 %r 不是合法数字" % (field.name, value_str))

    start_bit = ctx["bitpos"]
    try:
        value_int = types_registry.encode_bits(base_type, value_str, bit_length, effective_field)
    except TypeDecodeError as e:
        raise StreamSerializeError("字段 %s 序列化失败: %s" % (field.name, e))
    _write_bits(buffer, start_bit, bit_length, value_int, endian, field.name)
    ctx["bitpos"] = start_bit + bit_length


def _write_bits(buffer, bit_offset, bit_length, value, endian, field_name):
    byte_start = bit_offset // 8
    lead = bit_offset - byte_start * 8
    num_bytes = (lead + bit_length + 7) // 8
    byte_end = byte_start + num_bytes
    while len(buffer) < byte_end:
        buffer.append(0)
    window = int.from_bytes(bytes(buffer[byte_start:byte_end]), "big")
    shift = num_bytes * 8 - lead - bit_length
    mask = ((1 << bit_length) - 1) << shift
    window = (window & ~mask) | ((value << shift) & mask)
    packed = window.to_bytes(num_bytes, "big")
    if endian == "little":
        packed = packed[::-1]
    buffer[byte_start:byte_end] = packed
