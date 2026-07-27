"""Type registry for byte-stream field decoding.

Built-in types are registered below. Developers can add new types by
importing this module and using the register_type() decorator, e.g. see
core/custom_types.py for an example extension point.
"""

_REGISTRY = {}
_TYPE_BITS = {}
_BIT_DECODERS = {}


class TypeDecodeError(ValueError):
    pass


def register_type(name, bits=None, bit_decoder=None):
    """Register a byte-oriented decoder for `name`.

    bits: optional fixed bit width this type implies when a field omits
    `length` (see stream_parser._resolve_field_type). Purely a default;
    a field can still override it with its own length/unit.

    bit_decoder: optional decoder used when the type is parsed as a
    bit-level field, called as bit_decoder(value_int, bit_length, field).
    If omitted, decode_bits() falls back to converting the extracted bits
    to bytes and calling the byte-oriented decoder, when bit_length is a
    multiple of 8.
    """
    def decorator(func):
        _REGISTRY[name] = func
        if bits is not None:
            _TYPE_BITS[name] = bits
        if bit_decoder is not None:
            _BIT_DECODERS[name] = bit_decoder
        return func
    return decorator


def get_decoder(name):
    try:
        return _REGISTRY[name]
    except KeyError:
        raise TypeDecodeError("未注册的类型: %r" % name)


def get_type_bits(name):
    """Default bit width registered for `name` in code, or None."""
    return _TYPE_BITS.get(name)


def list_types():
    return sorted(_REGISTRY.keys())


def decode(type_name, raw, field):
    decoder = get_decoder(type_name)
    return decoder(raw, field)


def decode_bits(type_name, value_int, bit_length, field):
    """Decode a bit-level field. `value_int` is the already big/little-endian
    resolved unsigned integer extracted from the stream (see
    stream_parser._read_bits) — endian must NOT be re-applied here."""
    bit_decoder = _BIT_DECODERS.get(type_name)
    if bit_decoder is not None:
        return bit_decoder(value_int, bit_length, field)

    if type_name == "int":
        return value_int
    if type_name == "hex":
        digits = (bit_length + 3) // 4
        return ("%0" + str(digits) + "X") % value_int
    if type_name == "bcd":
        if bit_length % 4 != 0:
            raise TypeDecodeError(
                "字段 %s 的 bcd 位字段长度必须是 4 的倍数，实际为 %d 位" % (field.name, bit_length)
            )
        digit_count = bit_length // 4
        digits = []
        for i in range(digit_count):
            shift = 4 * (digit_count - 1 - i)
            nibble = (value_int >> shift) & 0x0F
            if nibble > 9:
                raise TypeDecodeError(
                    "字段 %s 的半字节 0x%X 不是合法 BCD" % (field.name, nibble)
                )
            digits.append(str(nibble))
        return "".join(digits)

    if bit_length % 8 != 0:
        raise TypeDecodeError(
            "字段 %s 的类型 %r 不支持非字节对齐的位长度（%d 位）"
            % (field.name, type_name, bit_length)
        )
    decoder = get_decoder(type_name)
    raw = value_int.to_bytes(bit_length // 8, "big")
    return decoder(raw, field)


@register_type("int")
def _decode_int(raw, field):
    endian = field.endian or "big"
    if endian not in ("big", "little"):
        raise TypeDecodeError("字段 %s 的 endian 必须是 big 或 little，实际为 %r" % (field.name, endian))
    return int.from_bytes(raw, byteorder=endian, signed=False)


@register_type("string")
def _decode_string(raw, field):
    encoding = field.extra.get("encoding", "utf-8") if field.extra else "utf-8"
    text = raw.decode(encoding, errors="replace")
    return text.rstrip("\x00")


@register_type("bcd")
def _decode_bcd(raw, field):
    digits = []
    for byte in raw:
        hi, lo = (byte >> 4) & 0x0F, byte & 0x0F
        if hi > 9 or lo > 9:
            raise TypeDecodeError(
                "字段 %s 的字节 0x%02X 不是合法 BCD" % (field.name, byte)
            )
        digits.append(str(hi))
        digits.append(str(lo))
    return "".join(digits)


@register_type("hex")
def _decode_hex(raw, field):
    return raw.hex().upper()
