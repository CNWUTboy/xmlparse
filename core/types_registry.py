"""Type registry for byte-stream field decoding and encoding.

Built-in types are registered below. Developers can add new types by
importing this module and using the register_type() decorator, e.g. see
core/custom_types.py for an example extension point.
"""

_REGISTRY = {}
_TYPE_BITS = {}
_BIT_DECODERS = {}
_ENCODERS = {}
_BIT_ENCODERS = {}


class TypeDecodeError(ValueError):
    pass


def register_type(name, bits=None, bit_decoder=None, encoder=None, bit_encoder=None):
    """Register a byte-oriented decoder for `name`.

    bits: optional fixed bit width this type implies when a field omits
    `length` (see stream_parser.resolve_field_type). Purely a default;
    a field can still override it with its own length/unit.

    bit_decoder: optional decoder used when the type is parsed as a
    bit-level field, called as bit_decoder(value_int, bit_length, field).
    If omitted, decode_bits() falls back to converting the extracted bits
    to bytes and calling the byte-oriented decoder, when bit_length is a
    multiple of 8.

    encoder: optional byte-oriented serializer — the inverse of the
    decorated decode function — called as
    encoder(value_str, byte_length, field) -> bytes. Required for a type
    to support serialize_stream() at a byte-aligned field.

    bit_encoder: optional bit-oriented serializer, called as
    bit_encoder(value_str, bit_length, field) -> int (unsigned, no endian
    applied). If omitted, encode_bits() falls back to calling the
    byte-oriented encoder when bit_length is a multiple of 8, mirroring
    decode_bits()'s fallback.
    """
    def decorator(func):
        _REGISTRY[name] = func
        if bits is not None:
            _TYPE_BITS[name] = bits
        if bit_decoder is not None:
            _BIT_DECODERS[name] = bit_decoder
        if encoder is not None:
            _ENCODERS[name] = encoder
        if bit_encoder is not None:
            _BIT_ENCODERS[name] = bit_encoder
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


def encode(type_name, value_str, byte_length, field):
    """Encode `value_str` (user-entered text) into exactly `byte_length`
    bytes for a byte-aligned field. Inverse of decode()."""
    encoder = _ENCODERS.get(type_name)
    if encoder is None:
        raise TypeDecodeError("类型 %r 未注册序列化(encoder)" % type_name)
    return encoder(value_str, byte_length, field)


def encode_bits(type_name, value_str, bit_length, field):
    """Encode `value_str` into an unsigned integer packed into `bit_length`
    bits. Inverse of decode_bits() — the returned int has no endian
    applied; the caller (stream_serializer) handles endian when writing
    the bits into the byte stream."""
    bit_encoder = _BIT_ENCODERS.get(type_name)
    if bit_encoder is not None:
        return bit_encoder(value_str, bit_length, field)

    if bit_length % 8 != 0:
        raise TypeDecodeError(
            "字段 %s 的类型 %r 不支持非字节对齐的位长度（%d 位）"
            % (field.name, type_name, bit_length)
        )
    raw = encode(type_name, value_str, bit_length // 8, field)
    return int.from_bytes(raw, "big")


def _parse_int_text(value_str, field):
    s = (value_str or "").strip()
    try:
        if s.lower().startswith("0x"):
            return int(s, 16)
        return int(s, 10)
    except ValueError:
        raise TypeDecodeError("字段 %s 取值不是合法整数: %r" % (field.name, value_str))


def _resolve_endian(field):
    """Resolve field.endian to the "big"/"little" string expected by
    int.from_bytes/to_bytes.

    Real FieldNode instances always carry an int endian (1=big, 0=little
    -- see core/model.py). For those, this applies the exact convention
    used in core.stream_parser.resolve_field_type
    (`"big" if field.endian else "little"`), so byte-level and bit-level
    codecs agree on the same field's endianness. This replaces the old
    `field.endian or "big"` fallback, which passed the int straight
    through for endian=1 and silently collapsed endian=0 to "big" instead
    of "little".

    If field.endian is already a string (e.g. a lightweight field-like
    object that isn't a real FieldNode), it is passed through unchanged
    and validated by the caller -- this preserves the pre-existing,
    string-based calling convention for anything that isn't the 11-attr
    model.
    """
    endian = field.endian
    if isinstance(endian, str):
        return endian
    return "big" if endian else "little"


def _encode_int(value_str, byte_length, field):
    endian = _validate_endian(_resolve_endian(field), field)
    v = _parse_int_text(value_str, field)
    limit = 1 << (byte_length * 8)
    if v < 0 or v >= limit:
        raise TypeDecodeError(
            "字段 %s 取值 %d 超出 %d 字节可表示范围 [0, %d)" % (field.name, v, byte_length, limit)
        )
    return v.to_bytes(byte_length, endian, signed=False)


def _encode_int_bits(value_str, bit_length, field):
    v = _parse_int_text(value_str, field)
    limit = 1 << bit_length
    if v < 0 or v >= limit:
        raise TypeDecodeError(
            "字段 %s 取值 %d 超出 %d 位可表示范围 [0, %d)" % (field.name, v, bit_length, limit)
        )
    return v


@register_type("int", encoder=_encode_int, bit_encoder=_encode_int_bits)
def _decode_int(raw, field):
    endian = _validate_endian(_resolve_endian(field), field)
    return int.from_bytes(raw, byteorder=endian, signed=False)


def _encode_string(value_str, byte_length, field):
    encoding = field.extra.get("encoding", "utf-8") if field.extra else "utf-8"
    raw = (value_str or "").encode(encoding)
    if len(raw) > byte_length:
        raise TypeDecodeError(
            "字段 %s 编码后长度 %d 字节超过字段长度 %d 字节" % (field.name, len(raw), byte_length)
        )
    return raw + b"\x00" * (byte_length - len(raw))


@register_type("string", encoder=_encode_string)
def _decode_string(raw, field):
    encoding = field.extra.get("encoding", "utf-8") if field.extra else "utf-8"
    text = raw.decode(encoding, errors="replace")
    return text.rstrip("\x00")


def _encode_bcd(value_str, byte_length, field):
    s = (value_str or "").strip()
    if len(s) != byte_length * 2 or not s.isdecimal():
        raise TypeDecodeError(
            "字段 %s 需要 %d 位 BCD 数字，实际为 %r" % (field.name, byte_length * 2, value_str)
        )
    raw = bytearray(byte_length)
    for i in range(byte_length):
        hi = int(s[2 * i])
        lo = int(s[2 * i + 1])
        raw[i] = (hi << 4) | lo
    return bytes(raw)


def _encode_bcd_bits(value_str, bit_length, field):
    if bit_length % 4 != 0:
        raise TypeDecodeError(
            "字段 %s 的 bcd 位字段长度必须是 4 的倍数，实际为 %d 位" % (field.name, bit_length)
        )
    digit_count = bit_length // 4
    s = (value_str or "").strip()
    if len(s) != digit_count or not s.isdecimal():
        raise TypeDecodeError(
            "字段 %s 需要 %d 位 BCD 数字，实际为 %r" % (field.name, digit_count, value_str)
        )
    v = 0
    for ch in s:
        v = (v << 4) | int(ch)
    return v


@register_type("bcd", encoder=_encode_bcd, bit_encoder=_encode_bcd_bits)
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


def _encode_hex(value_str, byte_length, field):
    s = "".join((value_str or "").split())
    if len(s) != byte_length * 2:
        raise TypeDecodeError(
            "字段 %s 需要 %d 位十六进制字符（%d 字节），实际为 %d 位"
            % (field.name, byte_length * 2, byte_length, len(s))
        )
    try:
        return bytes.fromhex(s)
    except ValueError:
        raise TypeDecodeError("字段 %s 十六进制格式不合法: %r" % (field.name, value_str))


def _encode_hex_bits(value_str, bit_length, field):
    s = "".join((value_str or "").split())
    digits = (bit_length + 3) // 4
    if len(s) != digits:
        raise TypeDecodeError(
            "字段 %s 需要 %d 位十六进制字符，实际为 %d 位" % (field.name, digits, len(s))
        )
    try:
        v = int(s, 16)
    except ValueError:
        raise TypeDecodeError("字段 %s 十六进制格式不合法: %r" % (field.name, value_str))
    if v >= (1 << bit_length):
        raise TypeDecodeError("字段 %s 取值超出 %d 位范围" % (field.name, bit_length))
    return v


@register_type("hex", encoder=_encode_hex, bit_encoder=_encode_hex_bits)
def _decode_hex(raw, field):
    return raw.hex().upper()


def _validate_endian(endian, field):
    if endian not in ("big", "little"):
        raise TypeDecodeError(
            "字段 %s 的 endian 必须是 big 或 little，实际为 %r" % (field.name, endian)
        )
    return endian


def _decode_unsigned_bits(value_int, bit_length, field):
    return value_int


def _decode_signed_bits(value_int, bit_length, field):
    if value_int >= (1 << (bit_length - 1)):
        value_int -= 1 << bit_length
    return value_int


def _encode_signed_bits(value_str, bit_length, field):
    v = _parse_int_text(value_str, field)
    limit = 1 << (bit_length - 1)
    if v < -limit or v >= limit:
        raise TypeDecodeError(
            "字段 %s 取值 %d 超出 %d 位有符号整数范围 [%d, %d)"
            % (field.name, v, bit_length, -limit, limit)
        )
    return v + (1 << bit_length) if v < 0 else v


def _decode_unsigned_int(raw, field):
    endian = _validate_endian(_resolve_endian(field), field)
    return int.from_bytes(raw, endian, signed=False)


def _decode_signed_int(raw, field):
    endian = _validate_endian(_resolve_endian(field), field)
    return int.from_bytes(raw, endian, signed=True)


def _encode_int_signed(value_str, byte_length, field):
    endian = _validate_endian(_resolve_endian(field), field)
    v = _parse_int_text(value_str, field)
    limit = 1 << (byte_length * 8 - 1)
    if v < -limit or v >= limit:
        raise TypeDecodeError(
            "字段 %s 取值 %d 超出 %d 字节有符号整数可表示范围 [%d, %d)"
            % (field.name, v, byte_length, -limit, limit)
        )
    return v.to_bytes(byte_length, endian, signed=True)


@register_type("uint4", bits=4, bit_decoder=_decode_unsigned_bits, encoder=_encode_int, bit_encoder=_encode_int_bits)
def _decode_uint4(raw, field):
    return _decode_unsigned_int(raw, field)


@register_type("uint8", bits=8, bit_decoder=_decode_unsigned_bits, encoder=_encode_int, bit_encoder=_encode_int_bits)
def _decode_uint8(raw, field):
    return _decode_unsigned_int(raw, field)


@register_type("uint16", bits=16, bit_decoder=_decode_unsigned_bits, encoder=_encode_int, bit_encoder=_encode_int_bits)
def _decode_uint16(raw, field):
    return _decode_unsigned_int(raw, field)


@register_type("uint32", bits=32, bit_decoder=_decode_unsigned_bits, encoder=_encode_int, bit_encoder=_encode_int_bits)
def _decode_uint32(raw, field):
    return _decode_unsigned_int(raw, field)


@register_type("int8", bits=8, bit_decoder=_decode_signed_bits, encoder=_encode_int_signed, bit_encoder=_encode_signed_bits)
def _decode_int8(raw, field):
    return _decode_signed_int(raw, field)


@register_type("int16", bits=16, bit_decoder=_decode_signed_bits, encoder=_encode_int_signed, bit_encoder=_encode_signed_bits)
def _decode_int16(raw, field):
    return _decode_signed_int(raw, field)


@register_type("int32", bits=32, bit_decoder=_decode_signed_bits, encoder=_encode_int_signed, bit_encoder=_encode_signed_bits)
def _decode_int32(raw, field):
    return _decode_signed_int(raw, field)
