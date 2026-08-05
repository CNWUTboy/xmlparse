# 示例配置 + 字节流序列化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a new demo protocol config (Header 4 fields/2 bytes, Body 9 fields/12 bytes) and a byte-stream serializer that turns per-field values into a hex stream — the inverse of the existing `parse_stream`.

**Architecture:** `core/types_registry.py` gains `encode()`/`encode_bits()` (inverse of `decode()`/`decode_bits()`) with per-type encoders for the built-in `int`/`string`/`bcd`/`hex` types. A new `core/stream_serializer.py` walks a `Protocol`'s flat `Field` nodes (no `Group` support) and packs each field's encoded value into a growing `bytearray`, using `_write_bits()` — the exact inverse of `stream_parser._read_bits()`. `stream_parser._resolve_field_type()` is renamed to the public `resolve_field_type()` so both modules share one implementation of length/endian resolution. A new Flask route and `/serialize` page expose this to the browser.

**Tech Stack:** Python 3.6.13-compatible stdlib only (no new dependencies), Flask 2.0.3, vanilla JS (no framework), pytest.

## Global Constraints

- Python 3.6.13 compatibility: no f-string-only-3.8+ features, no walrus operator, no `dataclasses`. Plain classes/functions only, matching existing `core/*.py` style.
- No new pip dependencies.
- All user-facing error messages are Chinese and name the specific field, matching the existing style in `core/stream_parser.py` / `core/excel_import.py`.
- `<Group>` nodes are explicitly unsupported by the serializer (raise `StreamSerializeError`), not silently skipped.
- Design reference: `docs/superpowers/specs/2026-08-05-serialize-demo-config-design.md`.

---

### Task 1: Rename `_resolve_field_type` to public `resolve_field_type`

**Files:**
- Modify: `core/stream_parser.py:49`, `core/stream_parser.py:113`
- Modify (docstring references only): `core/model.py:176`, `core/custom_types.py:30`, `core/types_registry.py:21`
- Test: `tests/test_stream_parser.py` (existing suite, no new test — this is a pure rename, verified by the existing suite staying green)

**Interfaces:**
- Produces: `core.stream_parser.resolve_field_type(field, type_defs) -> (base_type: str, bit_length: int, unit: str, endian: str)` — used by Task 3's `core/stream_serializer.py`.

- [ ] **Step 1: Read the current file to confirm line numbers still match**

Run: `sed -n '45,95p' core/stream_parser.py`
Expected: line 49 is `def _resolve_field_type(field, type_defs):` and line 113 (inside `_parse_field`) is `base_type, bit_length, unit, endian = _resolve_field_type(field, type_defs)`. If line numbers drifted, locate the two occurrences by content instead.

- [ ] **Step 2: Rename the function definition and its call site**

In `core/stream_parser.py`, change:
```python
def _resolve_field_type(field, type_defs):
```
to:
```python
def resolve_field_type(field, type_defs):
```

And change:
```python
    base_type, bit_length, unit, endian = _resolve_field_type(field, type_defs)
```
to:
```python
    base_type, bit_length, unit, endian = resolve_field_type(field, type_defs)
```

- [ ] **Step 3: Update the three stale docstring references**

In `core/model.py:176`, change:
```python
    stream_parser._resolve_field_type for how it's applied."""
```
to:
```python
    stream_parser.resolve_field_type for how it's applied."""
```

In `core/custom_types.py:30`, change:
```python
    stream_parser._resolve_field_type). `bit_decoder` handles the normal
```
to:
```python
    stream_parser.resolve_field_type). `bit_decoder` handles the normal
```

In `core/types_registry.py:21`, change:
```python
    `length` (see stream_parser._resolve_field_type). Purely a default;
```
to:
```python
    `length` (see stream_parser.resolve_field_type). Purely a default;
```

- [ ] **Step 4: Run the full test suite to confirm nothing broke**

Run: `python3 -m pytest -q`
Expected: `68 passed` (same count as before the rename; no new tests were added in this task).

- [ ] **Step 5: Commit**

```bash
git add core/stream_parser.py core/model.py core/custom_types.py core/types_registry.py
git commit -m "refactor: make stream_parser field-type resolution public for reuse by serializer"
```

---

### Task 2: Add encode/encode_bits to the type registry

**Files:**
- Modify: `core/types_registry.py` (full-file rewrite)
- Test: `tests/test_types_registry.py` (append new tests)

**Interfaces:**
- Consumes: nothing new (pure addition to existing module).
- Produces:
  - `core.types_registry.register_type(name, bits=None, bit_decoder=None, encoder=None, bit_encoder=None)` — decorator, `encoder`/`bit_encoder` are new optional kwargs.
  - `core.types_registry.encode(type_name, value_str, byte_length, field) -> bytes`
  - `core.types_registry.encode_bits(type_name, value_str, bit_length, field) -> int`
  - Both raise `core.types_registry.TypeDecodeError` on any failure (unregistered type, malformed input, out-of-range value). Used by Task 3's `core/stream_serializer.py`.

- [ ] **Step 1: Read the current file**

Run: `cat -n core/types_registry.py` (or use the Read tool) to confirm the current content matches what Task 1 left behind (only the one docstring line changed).

- [ ] **Step 2: Replace the whole file with the version below (decode side unchanged, encode side added)**

Write `core/types_registry.py`:
```python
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


def _encode_int(value_str, byte_length, field):
    endian = field.endian or "big"
    if endian not in ("big", "little"):
        raise TypeDecodeError("字段 %s 的 endian 必须是 big 或 little，实际为 %r" % (field.name, endian))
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
    endian = field.endian or "big"
    if endian not in ("big", "little"):
        raise TypeDecodeError("字段 %s 的 endian 必须是 big 或 little，实际为 %r" % (field.name, endian))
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
    if len(s) != byte_length * 2 or not s.isdigit():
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
    if len(s) != digit_count or not s.isdigit():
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
```

- [ ] **Step 3: Run the existing decode tests to confirm the rewrite didn't regress decoding**

Run: `python3 -m pytest tests/test_types_registry.py tests/test_stream_parser.py -q`
Expected: all existing tests still pass (decode-side behavior is byte-for-byte unchanged).

- [ ] **Step 4: Append encode-side tests to `tests/test_types_registry.py`**

Add at the end of `tests/test_types_registry.py`:
```python


def test_encode_int_big_endian_roundtrips_with_decode():
    field = _field(name="a", type="int", length=2, endian="big")
    raw = types_registry.encode("int", "1", 2, field)
    assert raw == b"\x00\x01"
    assert types_registry.decode("int", raw, field) == 1


def test_encode_int_little_endian():
    field = _field(name="a", type="int", length=2, endian="little")
    assert types_registry.encode("int", "1", 2, field) == b"\x01\x00"


def test_encode_int_accepts_hex_prefix():
    field = _field(name="a", type="int", length=1, endian="big")
    assert types_registry.encode("int", "0x1A", 1, field) == b"\x1A"


def test_encode_int_out_of_range_raises():
    field = _field(name="a", type="int", length=1, endian="big")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("int", "256", 1, field)


def test_encode_int_invalid_text_raises():
    field = _field(name="a", type="int", length=1, endian="big")
    with pytest.raises(TypeDecodeError):
        types_registry.encode("int", "abc", 1, field)


def test_encode_bits_int_range_check():
    field = _field(name="a", type="int")
    assert types_registry.encode_bits("int", "5", 4, field) == 5
    with pytest.raises(TypeDecodeError):
        types_registry.encode_bits("int", "16", 4, field)


def test_encode_string_pads_with_nulls():
    field = _field(name="a", type="string", length=4)
    assert types_registry.encode("string", "ab", 4, field) == b"ab\x00\x00"


def test_encode_string_too_long_raises():
    field = _field(name="a", type="string", length=2)
    with pytest.raises(TypeDecodeError):
        types_registry.encode("string", "abc", 2, field)


def test_encode_string_custom_encoding():
    field = _field(name="a", type="string", length=2, extra={"encoding": "gbk"})
    assert types_registry.encode("string", "中", 2, field) == "中".encode("gbk")


def test_encode_bcd_valid():
    field = _field(name="a", type="bcd", length=2)
    assert types_registry.encode("bcd", "1234", 2, field) == b"\x12\x34"


def test_encode_bcd_wrong_digit_count_raises():
    field = _field(name="a", type="bcd", length=2)
    with pytest.raises(TypeDecodeError):
        types_registry.encode("bcd", "12", 2, field)


def test_encode_bcd_non_digit_raises():
    field = _field(name="a", type="bcd", length=1)
    with pytest.raises(TypeDecodeError):
        types_registry.encode("bcd", "ab", 1, field)


def test_encode_bits_bcd():
    field = _field(name="a", type="bcd")
    assert types_registry.encode_bits("bcd", "12", 8, field) == 0x12


def test_encode_hex_valid():
    field = _field(name="a", type="hex", length=2)
    assert types_registry.encode("hex", "0ABC", 2, field) == b"\x0a\xbc"


def test_encode_hex_wrong_length_raises():
    field = _field(name="a", type="hex", length=2)
    with pytest.raises(TypeDecodeError):
        types_registry.encode("hex", "ABC", 2, field)


def test_encode_hex_invalid_chars_raises():
    field = _field(name="a", type="hex", length=1)
    with pytest.raises(TypeDecodeError):
        types_registry.encode("hex", "ZZ", 1, field)


def test_encode_bits_hex():
    field = _field(name="a", type="hex")
    assert types_registry.encode_bits("hex", "A", 4, field) == 0xA
    with pytest.raises(TypeDecodeError):
        types_registry.encode_bits("hex", "FF", 4, field)


def test_encode_unregistered_type_raises():
    field = _field(name="a", type="does_not_exist", length=1)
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

    field = _field(name="a", type="test_halved", length=1)
    assert types_registry.encode("test_halved", "10", 1, field) == b"\x05"
```

- [ ] **Step 5: Run the new tests**

Run: `python3 -m pytest tests/test_types_registry.py -v`
Expected: all tests pass, including the ~24 new `test_encode_*`/`test_register_type_encoder_extension_point` cases.

- [ ] **Step 6: Commit**

```bash
git add core/types_registry.py tests/test_types_registry.py
git commit -m "feat: add encode/encode_bits to type registry (inverse of decode/decode_bits)"
```

---

### Task 3: `core/stream_serializer.py` — the serialization engine

**Files:**
- Create: `core/stream_serializer.py`
- Test: `tests/test_stream_serializer.py` (new file)

**Interfaces:**
- Consumes: `core.stream_parser.resolve_field_type` (Task 1), `core.types_registry.encode`/`encode_bits` (Task 2), `core.model.Protocol`/`FieldNode`/`GroupNode`.
- Produces: `core.stream_serializer.StreamSerializeError(ValueError)`, `core.stream_serializer.serialize_stream(protocol, values) -> {"hex": str, "length": int}`. Used by Task 5 (round-trip tests) and Task 6 (`app.py` route).

- [ ] **Step 1: Write the failing tests first**

Create `tests/test_stream_serializer.py`:
```python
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
    assert data == b"\x12\x34"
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
```

- [ ] **Step 2: Run the tests to confirm they fail on import**

Run: `python3 -m pytest tests/test_stream_serializer.py -q`
Expected: `ERROR ... ModuleNotFoundError: No module named 'core.stream_serializer'` (collection error — the module doesn't exist yet).

- [ ] **Step 3: Implement `core/stream_serializer.py`**

Create `core/stream_serializer.py`:
```python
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
```

- [ ] **Step 4: Run the tests to confirm they pass**

Run: `python3 -m pytest tests/test_stream_serializer.py -v`
Expected: all 10 tests pass.

- [ ] **Step 5: Run the full suite to confirm no regressions**

Run: `python3 -m pytest -q`
Expected: `78 passed` (68 existing + ~24 new encode tests from Task 2 minus overlap... run it and confirm the count is `68 + number of new tests added so far`, all green, 0 failures).

- [ ] **Step 6: Commit**

```bash
git add core/stream_serializer.py tests/test_stream_serializer.py
git commit -m "feat: add stream_serializer — encode field values into a hex byte stream"
```

---

### Task 4: `trade_msg_demo` demo config (Header 4 fields/2 bytes, Body 9 fields/12 bytes)

**Files:**
- Create: `data/configs/trade_msg_demo.xml`, `data/configs/trade_msg_demo.meta.json` (generated by a script, not hand-written)
- Test: `tests/test_model.py` (append one test)

**Interfaces:**
- Produces: a committed config loadable via `core.storage.load_config("trade_msg_demo")`, consumed by Task 5's round-trip test and manually via the `/serialize` and `/parse` pages.

- [ ] **Step 1: Write the failing test first**

Append to `tests/test_model.py`:
```python


def test_trade_msg_demo_config_field_layout():
    from core import storage

    proto = storage.load_config("trade_msg_demo")

    def total_bits(fields):
        return sum(f.length if f.unit == "bit" else f.length * 8 for f in fields)

    assert len(proto.header) == 4
    assert total_bits(proto.header) == 16
    assert len(proto.body) == 9
    assert total_bits(proto.body) == 96
```

- [ ] **Step 2: Run it to confirm it fails**

Run: `python3 -m pytest tests/test_model.py::test_trade_msg_demo_config_field_layout -v`
Expected: FAIL with `StorageError: 配置不存在: 'trade_msg_demo'`.

- [ ] **Step 3: Generate the config file via a one-off script**

Run this from the repo root:
```bash
python3 - <<'PY'
from core.model import FieldNode, Protocol
from core import storage

header = [
    FieldNode("msgType", "int", 4, unit="bit", desc="消息类型"),
    FieldNode("version", "int", 4, unit="bit", desc="协议版本"),
    FieldNode("flags", "hex", 4, unit="bit", desc="标志位(HEX)"),
    FieldNode("seq", "int", 4, unit="bit", desc="序号"),
]
body = [
    FieldNode("accountNo", "string", 4, desc="账号"),
    FieldNode("txnType", "int", 1, desc="交易类型"),
    FieldNode("currency", "hex", 1, desc="币种代码"),
    FieldNode("amount", "bcd", 3, desc="交易金额（6位BCD）"),
    FieldNode("statusFlag", "int", 1, unit="bit", desc="状态标志位"),
    FieldNode("retryFlag", "int", 1, unit="bit", desc="重试标志位"),
    FieldNode("priority", "int", 2, unit="bit", desc="优先级"),
    FieldNode("reserved", "int", 4, unit="bit", desc="保留位", visible=False),
    FieldNode("checksum", "hex", 2, desc="校验和"),
]
proto = Protocol(
    name="trade_msg_demo",
    version="1.0",
    desc="头部4字段共2字节+体部9字段共12字节示例，含BCD/HEX/位域混合，用于验证序列化功能",
    header=header,
    body=body,
)
slug = storage.save_config(proto, slug="trade_msg_demo")
print("saved slug:", slug)
PY
```
Expected output: `saved slug: trade_msg_demo`. Confirm the files exist: `ls data/configs/trade_msg_demo.xml data/configs/trade_msg_demo.meta.json`.

- [ ] **Step 4: Run the test again to confirm it passes**

Run: `python3 -m pytest tests/test_model.py::test_trade_msg_demo_config_field_layout -v`
Expected: PASS.

- [ ] **Step 5: Run the full suite**

Run: `python3 -m pytest -q`
Expected: all tests pass, one more than Task 3's count.

- [ ] **Step 6: Commit**

```bash
git add data/configs/trade_msg_demo.xml data/configs/trade_msg_demo.meta.json tests/test_model.py
git commit -m "feat: add trade_msg_demo config (header 4 fields/2 bytes, body 9 fields/12 bytes)"
```

---

### Task 5: Round-trip tests (serialize → parse) for both demo configs

**Files:**
- Modify: `tests/test_stream_serializer.py` (append)

**Interfaces:**
- Consumes: `core.storage.load_config` (existing), `core.stream_serializer.serialize_stream` (Task 3), `core.stream_parser.parse_stream` (existing), the `config` and `trade_msg_demo` fixture configs (existing / Task 4).

- [ ] **Step 1: Write the tests**

Append to `tests/test_stream_serializer.py`:
```python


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
```

- [ ] **Step 2: Run the new tests**

Run: `python3 -m pytest tests/test_stream_serializer.py -v -k roundtrip`
Expected: both tests pass. (They depend on Task 4's `trade_msg_demo.xml` already being committed — if this test file is run before Task 4, `test_roundtrip_trade_msg_demo_config` will fail with `StorageError`.)

- [ ] **Step 3: Run the full suite**

Run: `python3 -m pytest -q`
Expected: all tests pass.

- [ ] **Step 4: Commit**

```bash
git add tests/test_stream_serializer.py
git commit -m "test: add serialize->parse round-trip coverage for both demo configs"
```

---

### Task 6: `POST /api/serialize-stream` Flask route

**Files:**
- Modify: `app.py`

**Interfaces:**
- Consumes: `core.stream_serializer.StreamSerializeError`, `serialize_stream` (Task 3).
- Produces: `GET /serialize` (HTML page route, consumed by Task 7's template) and `POST /api/serialize-stream` (JSON API, consumed by Task 7's `serialize.js`). Request JSON: `{"slug": "...", "protocol": {...}, "values": {"field_name": "text", ...}}` (slug or protocol required, values optional dict). Response JSON: `{"hex": "...", "length": N}` on success, `{"error": "..."}` with HTTP 400/404 on failure.

- [ ] **Step 1: Add the import**

In `app.py`, change:
```python
from core.stream_parser import StreamParseError, parse_stream
```
to:
```python
from core.stream_parser import StreamParseError, parse_stream
from core.stream_serializer import StreamSerializeError, serialize_stream
```

- [ ] **Step 2: Add the page route**

In `app.py`, right after the existing `parse_page` route:
```python
@app.route("/parse")
def parse_page():
    return render_template("parse.html")
```
add:
```python


@app.route("/serialize")
def serialize_page():
    return render_template("serialize.html")
```

- [ ] **Step 3: Add the API route**

In `app.py`, right after the existing `api_parse_stream` route (before the `if __name__ == "__main__":` block at the end), add:
```python


@app.route("/api/serialize-stream", methods=["POST"])
def api_serialize_stream():
    payload = request.get_json(silent=True) or {}
    slug = payload.get("slug")
    protocol_dict = payload.get("protocol")
    values = payload.get("values") or {}

    if slug:
        try:
            protocol = storage.load_config(slug)
        except storage.StorageError as e:
            return _error(str(e), 404)
    elif protocol_dict:
        try:
            protocol = Protocol.from_dict(protocol_dict)
        except ModelError as e:
            return _error(str(e))
    else:
        return _error("缺少协议定义（slug 或 protocol）")

    try:
        result = serialize_stream(protocol, values)
    except StreamSerializeError as e:
        return _error(str(e))
    return jsonify(result)
```

- [ ] **Step 4: Smoke-test the route manually**

Since this codebase has no Flask test client precedent (routes are verified by manual smoke test, matching existing `/api/parse-excel` etc.), start the dev server in the background and curl it:
```bash
python3 app.py > /tmp/app_smoke.log 2>&1 &
sleep 1
curl -s -X POST http://127.0.0.1:5000/api/serialize-stream \
  -H "Content-Type: application/json" \
  -d '{"slug":"trade_msg_demo","values":{"msgType":"1","version":"2","flags":"A","seq":"5","accountNo":"9527","txnType":"1","currency":"AB","amount":"123456","statusFlag":"1","retryFlag":"0","priority":"3","reserved":"0","checksum":"1A2B"}}'
echo
curl -s -X POST http://127.0.0.1:5000/api/serialize-stream -H "Content-Type: application/json" -d '{}'
echo
kill %1
```
Expected: first curl returns `{"hex":"...","length":14}` (14-byte hex string); second curl returns HTTP 400 with `{"error":"缺少协议定义（slug 或 protocol）"}`. If port 5000 is already in use from a leftover process, find and kill it first (`ps aux | grep 'python3 app.py'`, then `kill <pid>`) — do not blindly `pkill`.

- [ ] **Step 5: Run the full pytest suite once more (route addition shouldn't affect it, this just guards against import errors)**

Run: `python3 -m pytest -q`
Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add app.py
git commit -m "feat: add /serialize page route and POST /api/serialize-stream endpoint"
```

---

### Task 7: `/serialize` frontend page

**Files:**
- Create: `templates/serialize.html`, `static/js/serialize.js`
- Modify: `templates/base.html`

**Interfaces:**
- Consumes: `GET /api/configs`, `GET /api/configs/<slug>`, `POST /api/serialize-stream` (Task 6). Reuses global helpers `showAlert`, `apiFetch` from `static/js/common.js` (already loaded by `base.html`).

- [ ] **Step 1: Add the nav link**

In `templates/base.html`, change:
```html
        <a class="nav-link" href="/parse">字节流解析</a>
```
to:
```html
        <a class="nav-link" href="/parse">字节流解析</a>
        <a class="nav-link" href="/serialize">序列化</a>
```

- [ ] **Step 2: Create the page template**

Create `templates/serialize.html`:
```html
{% extends "base.html" %}
{% block title %}字节流序列化 - 协议字段字典工具{% endblock %}
{% block content %}
<div class="row g-2 mb-3">
  <div class="col-md-4">
    <label class="form-label">选择协议配置</label>
    <select id="config-select" class="form-select"></select>
  </div>
</div>

<div id="group-warning" class="alert alert-warning d-none">该协议包含分组(Group)，暂不支持序列化。</div>

<div id="fields-area"></div>

<button id="serialize-btn" class="btn btn-primary my-3">生成十六进制流</button>

<div id="result-area"></div>
{% endblock %}
{% block scripts %}
<script src="{{ url_for('static', filename='js/serialize.js') }}"></script>
{% endblock %}
```

- [ ] **Step 3: Create the page script**

Create `static/js/serialize.js`:
```javascript
var currentProtocol = null;

function loadConfigOptions() {
  return apiFetch("/api/configs").then(function (data) {
    var sel = document.getElementById("config-select");
    sel.innerHTML = "";
    if (!data.configs.length) {
      sel.innerHTML = '<option value="">(暂无已保存配置，请先在编辑器中保存)</option>';
      return;
    }
    data.configs.forEach(function (cfg) {
      var opt = document.createElement("option");
      opt.value = cfg.slug;
      opt.textContent = cfg.name + " (" + cfg.slug + ")";
      sel.appendChild(opt);
    });
  });
}

function hasGroup(nodes) {
  return nodes.some(function (n) { return n.kind === "group"; });
}

function formatLength(node) {
  if (node.unit === "bit") return node.length + " 位";
  return node.length + " 字节";
}

function buildFieldInputRow(node) {
  var tr = document.createElement("tr");
  [node.name, node.type, formatLength(node), node.desc || ""].forEach(function (text) {
    var td = document.createElement("td");
    td.textContent = text;
    tr.appendChild(td);
  });
  var valueTd = document.createElement("td");
  var input = document.createElement("input");
  input.className = "form-control form-control-sm";
  input.dataset.fieldName = node.name;
  valueTd.appendChild(input);
  tr.appendChild(valueTd);
  return tr;
}

function renderFieldsTable(title, nodes) {
  var wrap = document.createElement("div");
  wrap.className = "mb-4";
  var h = document.createElement("div");
  h.className = "section-title mb-2";
  h.textContent = title;
  wrap.appendChild(h);

  var table = document.createElement("table");
  table.className = "table table-bordered table-sm tree-table";
  var thead = document.createElement("thead");
  thead.innerHTML = "<tr><th>名称</th><th>类型</th><th>长度</th><th>说明</th><th>取值</th></tr>";
  table.appendChild(thead);
  var tbody = document.createElement("tbody");
  nodes.forEach(function (node) {
    if (node.kind === "field") tbody.appendChild(buildFieldInputRow(node));
  });
  table.appendChild(tbody);
  wrap.appendChild(table);
  return wrap;
}

function renderFields() {
  var area = document.getElementById("fields-area");
  area.innerHTML = "";
  var warning = document.getElementById("group-warning");
  var btn = document.getElementById("serialize-btn");
  if (!currentProtocol) {
    warning.classList.add("d-none");
    btn.disabled = false;
    return;
  }

  var containsGroup = hasGroup(currentProtocol.header) || hasGroup(currentProtocol.body);
  warning.classList.toggle("d-none", !containsGroup);
  btn.disabled = containsGroup;

  area.appendChild(renderFieldsTable("报文头 (Header)", currentProtocol.header));
  area.appendChild(renderFieldsTable("报文体 (Body)", currentProtocol.body));
}

function loadSelectedConfig() {
  var slug = document.getElementById("config-select").value;
  document.getElementById("result-area").innerHTML = "";
  if (!slug) {
    currentProtocol = null;
    renderFields();
    return;
  }
  apiFetch("/api/configs/" + encodeURIComponent(slug)).then(function (data) {
    currentProtocol = data.protocol;
    renderFields();
  }).catch(function (e) { showAlert("加载配置失败: " + e.message); });
}

function collectValues() {
  var values = {};
  document.querySelectorAll("#fields-area input[data-field-name]").forEach(function (input) {
    values[input.dataset.fieldName] = input.value;
  });
  return values;
}

function formatHexSpaced(hex) {
  var parts = hex.match(/.{1,2}/g);
  return parts ? parts.join(" ") : "";
}

document.getElementById("config-select").addEventListener("change", loadSelectedConfig);

document.getElementById("serialize-btn").addEventListener("click", function () {
  var slug = document.getElementById("config-select").value;
  if (!slug) { showAlert("请先选择一个协议配置"); return; }
  var values = collectValues();
  fetch("/api/serialize-stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ slug: slug, values: values }),
  })
    .then(function (resp) {
      return resp.json().then(function (body) {
        if (!resp.ok) throw new Error(body.error || "序列化失败");
        return body;
      });
    })
    .then(function (result) {
      var container = document.getElementById("result-area");
      container.innerHTML = "";
      var summary = document.createElement("div");
      summary.className = "mb-2";
      summary.textContent = "结果（" + result.length + " 字节）：" + formatHexSpaced(result.hex);
      container.appendChild(summary);
      var downloadBtn = document.createElement("button");
      downloadBtn.className = "btn btn-outline-primary btn-sm";
      downloadBtn.textContent = "下载为二进制文件";
      downloadBtn.addEventListener("click", function () {
        var bytes = result.hex.match(/.{1,2}/g).map(function (h) { return parseInt(h, 16); });
        var blob = new Blob([new Uint8Array(bytes)], { type: "application/octet-stream" });
        var url = URL.createObjectURL(blob);
        var a = document.createElement("a");
        a.href = url;
        a.download = (slug || "stream") + ".bin";
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      });
      container.appendChild(downloadBtn);
    })
    .catch(function (e) { showAlert("序列化失败: " + e.message); });
});

loadConfigOptions().then(function () {
  var params = new URLSearchParams(window.location.search);
  var pre = params.get("slug");
  if (pre) document.getElementById("config-select").value = pre;
  loadSelectedConfig();
});
```

- [ ] **Step 4: Syntax-check the new JS**

Run: `node --check static/js/serialize.js`
Expected: no output (exit code 0 means no syntax errors).

- [ ] **Step 5: Manual browser verification**

Start the dev server if not already running (`python3 app.py &`, checking port 5000 is free first as in Task 6 Step 4). Open `http://127.0.0.1:5000/serialize` in a browser:
1. Select `trade_msg_demo (trade_msg_demo)` from the dropdown — confirm the Header table shows 4 rows and the Body table shows 9 rows, each with a text input in the "取值" column.
2. Fill in: msgType=1, version=2, flags=A, seq=5, accountNo=9527, txnType=1, currency=AB, amount=123456, statusFlag=1, retryFlag=0, priority=3, reserved=0, checksum=1A2B.
3. Click "生成十六进制流" — confirm a 14-byte hex result appears with no error.
4. Go to `/parse?slug=trade_msg_demo`, paste the generated hex into the hex input, click "解析" — confirm the parsed field values match what was entered in step 2 (note: `reserved` won't be shown, since it's `visible=false`, matching existing behavior).
5. Select `multi_bit_demo (config)` on `/serialize`, confirm it also has no `Group` warning (it's flat) and generates a valid hex stream.
6. Stop the dev server (`kill %1` or the relevant PID).

Report back explicitly that this manual check was performed and what was observed — do not claim success without having actually done it, per this project's verification standards.

- [ ] **Step 6: Commit**

```bash
git add templates/serialize.html templates/base.html static/js/serialize.js
git commit -m "feat: add /serialize frontend page for byte-stream serialization"
```

---

## Post-plan verification

- [ ] Run `python3 -m pytest -q` one final time — expect all tests green, 0 failures.
- [ ] Run `git log --oneline -8` to confirm all 7 task commits (plus the earlier spec commit) are present and in order.
