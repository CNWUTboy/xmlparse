"""Decode a raw byte stream according to a Protocol field-dictionary tree.

Field lengths are tracked in bits internally, so byte-unit and bit-unit
fields can be mixed freely. Bit position 0 is the most-significant bit of
byte 0, bit 7 is the least-significant bit of byte 0, bit 8 is the MSB of
byte 1, and so on — this "MSB-first, stream order" numbering is fixed and
independent of a field's `endian`. `endian` only controls how a bit
field's enclosing byte window is combined into a value: for `big` the
window bytes are read in stream order; for `little` they're reversed
before the MSB-aligned bits are extracted. For a byte-aligned field whose
bit length is a multiple of 8, this is exactly equivalent to
`int.from_bytes(raw, endian)` — i.e. pure-byte fields behave exactly as
before.
"""
import copy

from core import types_registry
from core.types_registry import TypeDecodeError


class StreamParseError(ValueError):
    pass


def parse_stream(protocol, data):
    type_defs = {t.name: t for t in getattr(protocol, "types", None) or []}
    ctx = {"bitpos": 0, "values": {}}
    header_result = _parse_nodes(protocol.header, data, ctx, type_defs)
    body_result = _parse_nodes(protocol.body, data, ctx, type_defs)
    return {
        "header": header_result,
        "body": body_result,
        "consumed": (ctx["bitpos"] + 7) // 8,
        "consumed_bits": ctx["bitpos"],
        "total": len(data),
    }


def _parse_nodes(nodes, data, ctx, type_defs):
    results = []
    for node in nodes:
        if node.kind == "field":
            results.append(_parse_field(node, data, ctx, type_defs))
        else:
            results.append(_parse_group(node, data, ctx, type_defs))
    return results


def _resolve_field_type(field, type_defs):
    """Work out (base_type, bit_length, unit, endian) for a field.

    Priority for bit_length/unit: the field's own explicit `length` wins;
    otherwise fall back to a default bit width from a protocol-level
    <TypeDef> (config-defined custom type), then from a code-registered
    type (types_registry.register_type(..., bits=N)). Priority for
    endian: field's own `endian`, then the TypeDef's default endian, then
    "big".
    """
    base_type = field.type
    bits = None
    default_endian = None

    typedef = type_defs.get(field.type)
    if typedef is not None:
        base_type = typedef.base
        bits = typedef.bits
        default_endian = typedef.endian or None
    else:
        bits = types_registry.get_type_bits(field.type)

    unit = field.unit or "byte"
    if field.length:
        if field.length < 0:
            raise StreamParseError("字段 %s 的 length 不能为负数: %d" % (field.name, field.length))
        bit_length = field.length if unit == "bit" else field.length * 8
    elif bits is not None:
        bit_length = bits
        unit = "bit"
    else:
        raise StreamParseError(
            "字段 %s 未指定 length，且类型 %r 未提供默认位数" % (field.name, field.type)
        )

    endian = field.endian or default_endian or "big"
    if endian not in ("big", "little"):
        raise StreamParseError(
            "字段 %s 的 endian 必须是 big 或 little，实际为 %r" % (field.name, endian)
        )

    return base_type, bit_length, unit, endian


def _read_bits(data, bit_offset, bit_length, endian, field_name):
    byte_start = bit_offset // 8
    lead = bit_offset - byte_start * 8
    num_bytes = (lead + bit_length + 7) // 8
    byte_end = byte_start + num_bytes
    if byte_end > len(data):
        raise StreamParseError(
            "字段 %s 需要 %d 位（位偏移 %d），但字节流剩余不足（总长 %d 字节）"
            % (field_name, bit_length, bit_offset, len(data))
        )
    window = data[byte_start:byte_end]
    if endian == "little":
        window = window[::-1]
    num = int.from_bytes(window, "big")
    shift = num_bytes * 8 - lead - bit_length
    value = (num >> shift) & ((1 << bit_length) - 1)
    return value, byte_start, byte_end


def _parse_field(field, data, ctx, type_defs):
    base_type, bit_length, unit, endian = _resolve_field_type(field, type_defs)
    effective_field = copy.copy(field)
    effective_field.type = base_type
    effective_field.endian = endian

    start_bit = ctx["bitpos"]

    if unit == "byte":
        if start_bit % 8 != 0:
            raise StreamParseError(
                "字段 %s 是字节字段，但前面的位字段未对齐到字节边界（当前位偏移 %d）"
                % (field.name, start_bit)
            )
        start = start_bit // 8
        byte_length = bit_length // 8
        end = start + byte_length
        if end > len(data):
            raise StreamParseError(
                "字段 %s 需要 %d 字节（偏移 %d），但字节流剩余不足（总长 %d）"
                % (field.name, byte_length, start, len(data))
            )
        raw = data[start:end]
        try:
            value = types_registry.decode(base_type, raw, effective_field)
        except TypeDecodeError as e:
            raise StreamParseError("字段 %s 解码失败: %s" % (field.name, e))
        raw_hex = raw.hex().upper()
    else:
        value_int, _start_byte, _end_byte = _read_bits(data, start_bit, bit_length, endian, field.name)
        try:
            value = types_registry.decode_bits(base_type, value_int, bit_length, effective_field)
        except TypeDecodeError as e:
            raise StreamParseError("字段 %s 解码失败: %s" % (field.name, e))
        hex_digits = (bit_length + 3) // 4
        raw_hex = ("%0" + str(hex_digits) + "X") % value_int

    ctx["bitpos"] = start_bit + bit_length
    ctx["values"][field.name] = value
    return {
        "kind": "field",
        "name": field.name,
        "type": field.type,
        "unit": unit,
        "length": bit_length if unit == "bit" else bit_length // 8,
        "bit_offset": start_bit,
        "bit_length": bit_length,
        "offset": start_bit // 8,
        "raw_hex": raw_hex,
        "value": value,
        "desc": field.desc,
        "visible": getattr(field, "visible", True),
    }


def _resolve_repeat(group, ctx):
    repeat = group.repeat
    if repeat.startswith("ref:"):
        ref_name = repeat[4:]
        if ref_name not in ctx["values"]:
            raise StreamParseError(
                "分组 %s 的 repeat 引用了尚未解析的字段 %r" % (group.name, ref_name)
            )
        value = ctx["values"][ref_name]
        try:
            count = int(value)
        except (TypeError, ValueError):
            raise StreamParseError(
                "分组 %s 引用字段 %s 的值 %r 不是有效的重复次数" % (group.name, ref_name, value)
            )
    else:
        count = int(repeat)
    if count < 0:
        raise StreamParseError("分组 %s 的重复次数不能为负数: %d" % (group.name, count))
    return count


def _parse_group(group, data, ctx, type_defs):
    count = _resolve_repeat(group, ctx)
    instances = []
    for _ in range(count):
        instances.append(_parse_nodes(group.children, data, ctx, type_defs))
    return {
        "kind": "group",
        "name": group.name,
        "repeat": group.repeat,
        "repeat_count": count,
        "desc": group.desc,
        "instances": instances,
    }
