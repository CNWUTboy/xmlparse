"""Decode a raw byte stream according to a Protocol field-dictionary tree.

Every field is decoded through the bit-level path: field lengths come from
the field's registered/`<TypeDef>` bit width (see resolve_field_type), and
`_read_bits`/`types_registry.decode_bits` handle both byte-aligned and
sub-byte fields uniformly. Bit position 0 is the most-significant bit of
byte 0, bit 7 is the least-significant bit of byte 0, bit 8 is the MSB of
byte 1, and so on -- this "MSB-first, stream order" numbering is fixed and
independent of a field's `endian`. `endian` only controls how a field's
enclosing byte window is combined into a value: for `big` the window bytes
are read in stream order; for `little` they're reversed before the
MSB-aligned bits are extracted. For a byte-aligned field this is exactly
equivalent to `int.from_bytes(raw, endian)`.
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
            result = _parse_field(node, data, ctx, type_defs)
            if result is not None:
                results.append(result)
        else:
            results.append(_parse_group(node, data, ctx, type_defs))
    return results


def resolve_field_type(field, type_defs):
    """Work out (base_type, bit_length, endian) for a field.

    bit_length comes from a protocol-level <TypeDef> (config-defined custom
    type) if field.type names one, otherwise from a code-registered type
    (types_registry.register_type(..., bits=N)). endian is always taken
    from the field itself ("big" if field.endian else "little") -- FieldNode
    always carries a concrete 0/1 endian value, so there's no fallback
    needed.
    """
    base_type = field.type
    bits = None

    typedef = type_defs.get(field.type)
    if typedef is not None:
        base_type = typedef.base
        bits = typedef.bits
    else:
        bits = types_registry.get_type_bits(field.type)

    if bits is None:
        raise StreamParseError(
            "字段 %s 的类型 %r 未提供默认位数（既不是已注册类型，也未在 <Types> 中定义）"
            % (field.name, field.type)
        )

    endian = "big" if field.endian else "little"
    return base_type, bits, endian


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
    base_type, bit_length, endian = resolve_field_type(field, type_defs)
    effective_field = copy.copy(field)
    effective_field.type = base_type
    effective_field.endian = endian

    start_bit = ctx["bitpos"]
    value_int, _start_byte, _end_byte = _read_bits(data, start_bit, bit_length, endian, field.name)
    ctx["bitpos"] = start_bit + bit_length

    if field.skip_parse:
        return None

    try:
        raw_value = types_registry.decode_bits(base_type, value_int, bit_length, effective_field)
    except TypeDecodeError as e:
        raise StreamParseError("字段 %s 解码失败: %s" % (field.name, e))

    ctx["values"][field.name] = raw_value
    value = raw_value * field.scale if field.scale != 1 else raw_value

    hex_digits = (bit_length + 3) // 4
    result = {
        "kind": "field",
        "name": field.name,
        "type": field.type,
        "label": field.label,
        "unit": field.unit,
        "bit_offset": start_bit,
        "bit_length": bit_length,
        "offset": start_bit // 8,
        "raw_hex": ("%0" + str(hex_digits) + "X") % value_int,
        "value": value,
        "hidden": field.hidden,
    }
    for item in field.desc:
        if str(item.get("key")) == str(raw_value):
            result["desc_text"] = item.get("value")
            break
    return result


def _resolve_repeat(group, ctx):
    if group.repeat.startswith("ref:"):
        ref_name = group.repeat[4:]
        if ref_name not in ctx["values"]:
            raise StreamParseError(
                "分组 %s 引用了尚未解析的字段 %r" % (group.name, ref_name)
            )
        count = int(ctx["values"][ref_name])
    else:
        count = int(group.repeat)
    if count < 0:
        raise StreamParseError("分组 %s 的重复次数不能为负数: %d" % (group.name, count))
    return count


def _parse_group(group, data, ctx, type_defs):
    count = _resolve_repeat(group, ctx)
    instances = []
    for _ in range(count):
        instances.append(_parse_nodes(group.children, data, ctx, type_defs))
    return {"kind": "group", "name": group.name, "desc": group.desc, "repeat_count": count, "instances": instances}
