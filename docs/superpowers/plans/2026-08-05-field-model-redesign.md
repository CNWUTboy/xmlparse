# 11 属性字段模型重设计 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace `core/model.py`'s `FieldNode` with an 11-attribute model (label/name/type/scale/unit/exp/default/skip_parse/hidden/endian/desc), extend `core/types_registry.py` with 7 new fixed-width int types, thread the new semantics through the parser/serializer/Excel-import/frontend, and ship a new `device_status_demo` example protocol replacing the two existing demo configs.

**Architecture:** `FieldNode` is a total rewrite (not additive); `GroupNode`/`Protocol`/`TypeDef` are untouched and continue to be reused as-is. `core/stream_parser.py` and `core/stream_serializer.py` collapse their old byte-vs-bit branching into a single bit-level code path (already proven equivalent for byte-aligned fields by existing tests), since every field now resolves its width purely from the type registry / `<TypeDef>` — there is no more per-field length override to create a "byte" fast path. Frontend (`tree_table.js`, `editor.js`, `parse.js`, `serialize.js`) is updated to render/collect the new attribute set.

**Tech Stack:** Python 3.6.13, Flask, stdlib `xml.etree.ElementTree`, `openpyxl` for Excel import, vanilla JS (no build step, Bootstrap 5 via CDN), pytest.

## Global Constraints

- Python 3.6.13 compatibility: no f-strings, no dataclasses, no walrus operator — use `%`-formatting to match existing code style.
- `FieldNode` is a **total replacement**: the old `length`/`unit(byte|bit)`/`visible` attributes are gone entirely, replaced by the 11 named attributes in the design spec.
- `GroupNode`, `Protocol`, `TypeDef` classes are **not modified** in any task.
- XML serialization omits an attribute when it equals its default: `label=""`, `scale=1`, `unit=""`, `exp=""`, `default="0"`, `skip_parse=False`, `hidden=False`, `endian=1` (big), empty `desc`.
- `desc` is a structured list of `{"key": ..., "value": ...}` dicts, serialized as nested `<Desc><Item key="..." value="..."/></Desc>`, never a flat string.
- Built-in fixed-width types (`uint4/8/16/32`, `int8/16/32`) are registered in `core/types_registry.py` alongside the existing `int`/`string`/`bcd`/`hex` types, which are **not removed or altered**.
- The two existing demo configs (`data/configs/config.xml`/`.meta.json`, `data/configs/trade_msg_demo.xml`/`.meta.json`) are deleted, not migrated. They are replaced by `data/configs/device_status_demo.xml`/`.meta.json`.
- Excel import does not support structured `desc` — a `desc`/`描述` column, if present, becomes a per-field custom (`extra`) attribute like any unrecognized column.
- Every field now resolves its bit-width from the type registry or a `<TypeDef>` only — there is no more field-level length override, so byte/bit alignment checks that used to raise `StreamParseError`/`StreamSerializeError` for "misaligned" fields no longer apply; fields can freely span byte boundaries.

---

### Task 1: `core/model.py` — rewrite `FieldNode`

**Files:**
- Modify: `core/model.py` (full file rewrite)
- Test: `tests/test_model.py` (full file rewrite)

**Interfaces:**
- Consumes: nothing (this is the foundation task).
- Produces: `FieldNode(name, type, label="", scale=1, unit="", exp="", default="0", skip_parse=False, hidden=False, endian=1, desc=None, extra=None)`, `FieldNode.to_dict()`, `FieldNode.from_dict(d)`, `FieldNode.to_xml_element()`, `FieldNode.from_xml_element(el)`. `GroupNode`/`Protocol`/`TypeDef`/`ModelError`/`_node_from_dict`/`_node_from_xml_element`/`_indent` are re-exported unchanged from the same module — every later task's `from core.model import FieldNode, GroupNode, Protocol, TypeDef, ModelError` continues to work.

- [ ] **Step 1: Write the failing test file**

Replace `tests/test_model.py` entirely with:

```python
import pytest

from core.model import FieldNode, GroupNode, ModelError, Protocol, TypeDef


SAMPLE_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<Protocol name="demo" version="1.0" desc="demo proto">
  <Types>
    <TypeDef name="acct4" base="string" bits="32" desc="4-byte string"/>
  </Types>
  <Header>
    <Field name="msgType" type="uint16" label="消息类型" endian="0" owner="teamA">
      <Desc>
        <Item key="1" value="login"/>
        <Item key="2" value="heartbeat"/>
      </Desc>
    </Field>
  </Header>
  <Body>
    <Field name="account" type="acct4"/>
    <Group name="items" repeat="ref:itemCount" desc="items">
      <Field name="code" type="acct4"/>
      <Field name="amt" type="uint8"/>
    </Group>
  </Body>
</Protocol>"""


def test_parse_xml_preserves_extra_attrs():
    proto = Protocol.from_xml_bytes(SAMPLE_XML)
    assert proto.name == "demo"
    header_field = proto.header[0]
    assert isinstance(header_field, FieldNode)
    assert header_field.extra == {"owner": "teamA"}
    assert header_field.label == "消息类型"
    assert header_field.endian == 0
    assert header_field.desc == [
        {"key": "1", "value": "login"},
        {"key": "2", "value": "heartbeat"},
    ]

    group = proto.body[1]
    assert isinstance(group, GroupNode)
    assert group.repeat == "ref:itemCount"
    assert len(group.children) == 2

    assert len(proto.types) == 1
    assert proto.types[0].name == "acct4"
    assert proto.types[0].base == "string"
    assert proto.types[0].bits == 32


def test_xml_roundtrip_via_dict():
    proto = Protocol.from_xml_bytes(SAMPLE_XML)
    d = proto.to_dict()
    proto2 = Protocol.from_dict(d)
    xml2 = proto2.to_xml_bytes()
    proto3 = Protocol.from_xml_bytes(xml2)
    assert proto3.to_dict() == d


def test_field_defaults():
    proto = Protocol.from_xml_bytes(
        b'<Protocol name="x"><Header><Field name="a" type="uint8"/></Header><Body/></Protocol>'
    )
    field = proto.header[0]
    assert field.label == ""
    assert field.scale == 1
    assert field.unit == ""
    assert field.exp == ""
    assert field.default == "0"
    assert field.skip_parse is False
    assert field.hidden is False
    assert field.endian == 1
    assert field.desc == []


def test_field_endian_little_roundtrip():
    proto = Protocol.from_xml_bytes(
        b'<Protocol name="x"><Header>'
        b'<Field name="a" type="uint8" endian="0"/>'
        b"</Header><Body/></Protocol>"
    )
    field = proto.header[0]
    assert field.endian == 0
    xml = proto.to_xml_bytes()
    assert b'endian="0"' in xml


def test_field_endian_big_omitted_from_xml():
    proto = Protocol(name="x", header=[FieldNode("a", "uint8", endian=1)])
    xml = proto.to_xml_bytes()
    assert b"endian" not in xml


def test_field_scale_roundtrip():
    proto = Protocol.from_xml_bytes(
        b'<Protocol name="x"><Header>'
        b'<Field name="a" type="uint8" scale="0.1"/>'
        b"</Header><Body/></Protocol>"
    )
    field = proto.header[0]
    assert field.scale == 0.1
    xml = proto.to_xml_bytes()
    assert b'scale="0.1"' in xml


def test_field_scale_one_omitted_from_xml():
    proto = Protocol(name="x", header=[FieldNode("a", "uint8", scale=1)])
    xml = proto.to_xml_bytes()
    assert b"scale" not in xml


def test_field_scale_integer_float_formatted_without_decimal():
    proto = Protocol(name="x", header=[FieldNode("a", "uint8", scale=2.0)])
    xml = proto.to_xml_bytes()
    assert b'scale="2"' in xml


def test_field_skip_parse_and_hidden_roundtrip():
    proto = Protocol.from_xml_bytes(
        b'<Protocol name="x"><Header>'
        b'<Field name="a" type="uint8" skip_parse="1" hidden="1" default="7"/>'
        b"</Header><Body/></Protocol>"
    )
    field = proto.header[0]
    assert field.skip_parse is True
    assert field.hidden is True
    assert field.default == "7"
    xml = proto.to_xml_bytes()
    assert b'skip_parse="1"' in xml
    assert b'hidden="1"' in xml
    assert b'default="7"' in xml


def test_field_skip_parse_hidden_default_omitted_from_xml():
    proto = Protocol(name="x", header=[FieldNode("a", "uint8")])
    xml = proto.to_xml_bytes()
    assert b"skip_parse" not in xml
    assert b"hidden" not in xml
    assert b"default" not in xml


def test_field_desc_empty_list_omits_desc_element():
    proto = Protocol(name="x", header=[FieldNode("a", "uint8")])
    xml = proto.to_xml_bytes()
    assert b"<Desc>" not in xml


def test_field_desc_requires_key_and_value():
    with pytest.raises(ModelError):
        FieldNode.from_dict({"name": "a", "type": "uint8", "desc": [{"key": "1"}]})


def test_field_type_required():
    with pytest.raises(ModelError):
        FieldNode.from_dict({"name": "a"})


def test_field_from_dict_requires_name():
    with pytest.raises(ModelError):
        FieldNode.from_dict({"type": "uint8"})


def test_typedef_requires_name_and_base():
    with pytest.raises(ModelError):
        TypeDef.from_dict({"base": "int", "bits": 4})
    with pytest.raises(ModelError):
        TypeDef.from_dict({"name": "u4", "bits": 4})


def test_typedef_missing_base_attr_raises():
    with pytest.raises(ModelError):
        Protocol.from_xml_bytes(
            b'<Protocol name="x"><Types><TypeDef name="u4" bits="4"/></Types>'
            b"<Header/><Body/></Protocol>"
        )


def test_group_invalid_repeat_raises():
    with pytest.raises(ModelError):
        Protocol.from_xml_bytes(
            b'<Protocol name="x"><Header/><Body>'
            b'<Group name="g" repeat="not-a-number"><Field name="a" type="uint8"/></Group>'
            b"</Body></Protocol>"
        )


def test_group_ref_repeat_with_empty_name_raises():
    with pytest.raises(ModelError):
        GroupNode.from_dict({"name": "g", "repeat": "ref:", "children": []})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_model.py -v`
Expected: FAILs / errors — `FieldNode.__init__()` still requires the old positional `length` argument, `field.label` doesn't exist, etc.

- [ ] **Step 3: Rewrite `core/model.py`**

Replace the entire file with:

```python
"""Protocol field dictionary model: XML <-> internal tree <-> JSON dict."""
import xml.etree.ElementTree as ET

FIELD_CORE_ATTRS = (
    "name", "label", "type", "scale", "unit", "exp", "default",
    "skip_parse", "hidden", "endian", "desc",
)
GROUP_CORE_ATTRS = ("name", "repeat", "desc")
TYPEDEF_CORE_ATTRS = ("name", "base", "bits", "endian", "desc")


class ModelError(ValueError):
    pass


def _format_number(n):
    if isinstance(n, float) and n.is_integer():
        return str(int(n))
    return str(n)


class FieldNode(object):
    kind = "field"

    def __init__(self, name, type, label="", scale=1, unit="", exp="",
                 default="0", skip_parse=False, hidden=False, endian=1,
                 desc=None, extra=None):
        self.name = name
        self.type = type
        self.label = label
        self.scale = scale
        self.unit = unit
        self.exp = exp
        self.default = "0" if default is None else str(default)
        self.skip_parse = bool(skip_parse)
        self.hidden = bool(hidden)
        self.endian = 1 if endian else 0
        self.desc = [dict(item) for item in desc] if desc else []
        self.extra = dict(extra) if extra else {}

    def to_dict(self):
        return {
            "kind": self.kind,
            "name": self.name,
            "type": self.type,
            "label": self.label,
            "scale": self.scale,
            "unit": self.unit,
            "exp": self.exp,
            "default": self.default,
            "skip_parse": self.skip_parse,
            "hidden": self.hidden,
            "endian": self.endian,
            "desc": [dict(item) for item in self.desc],
            "extra": dict(self.extra),
        }

    @classmethod
    def from_dict(cls, d):
        name = d.get("name") or ""
        if not name:
            raise ModelError("字段 name 不能为空")
        type_ = d.get("type") or ""
        if not type_:
            raise ModelError("字段 %s 的 type 不能为空" % name)
        scale = d.get("scale", 1)
        try:
            scale = float(scale)
        except (TypeError, ValueError):
            raise ModelError("字段 %s 的 scale 必须是数字" % name)
        desc = d.get("desc") or []
        for item in desc:
            if "key" not in item or "value" not in item:
                raise ModelError(
                    "字段 %s 的 desc 枚举项必须包含 key 和 value" % name
                )
        return cls(
            name=name, type=type_, label=d.get("label") or "", scale=scale,
            unit=d.get("unit") or "", exp=d.get("exp") or "",
            default=d.get("default", "0"),
            skip_parse=bool(d.get("skip_parse", False)),
            hidden=bool(d.get("hidden", False)),
            endian=d.get("endian", 1), desc=desc, extra=d.get("extra") or {},
        )

    def to_xml_element(self):
        el = ET.Element("Field")
        el.set("name", self.name)
        el.set("type", self.type)
        if self.label:
            el.set("label", self.label)
        if self.scale != 1:
            el.set("scale", _format_number(self.scale))
        if self.unit:
            el.set("unit", self.unit)
        if self.exp:
            el.set("exp", self.exp)
        if self.default != "0":
            el.set("default", self.default)
        if self.skip_parse:
            el.set("skip_parse", "1")
        if self.hidden:
            el.set("hidden", "1")
        if not self.endian:
            el.set("endian", "0")
        for k, v in self.extra.items():
            el.set(k, v)
        if self.desc:
            desc_el = ET.SubElement(el, "Desc")
            for item in self.desc:
                item_el = ET.SubElement(desc_el, "Item")
                item_el.set("key", str(item["key"]))
                item_el.set("value", str(item["value"]))
        return el

    @classmethod
    def from_xml_element(cls, el):
        attrib = dict(el.attrib)
        name = attrib.pop("name", "")
        if not name:
            raise ModelError("<Field> 缺少 name 属性")
        type_ = attrib.pop("type", "")
        if not type_:
            raise ModelError("字段 %s 缺少 type 属性" % name)
        label = attrib.pop("label", "")
        scale_raw = attrib.pop("scale", None)
        if scale_raw is None or scale_raw == "":
            scale = 1
        else:
            try:
                scale = float(scale_raw)
            except ValueError:
                raise ModelError(
                    "字段 %s 的 scale 不是合法数字: %r" % (name, scale_raw)
                )
        unit = attrib.pop("unit", "")
        exp = attrib.pop("exp", "")
        default = attrib.pop("default", "0")
        skip_parse = attrib.pop("skip_parse", "0").strip() == "1"
        hidden = attrib.pop("hidden", "0").strip() == "1"
        endian_raw = attrib.pop("endian", "1").strip()
        endian = 0 if endian_raw == "0" else 1
        desc_el = el.find("Desc")
        desc = []
        if desc_el is not None:
            for item_el in desc_el.findall("Item"):
                desc.append({"key": item_el.get("key", ""), "value": item_el.get("value", "")})
        return cls(
            name=name, type=type_, label=label, scale=scale, unit=unit,
            exp=exp, default=default, skip_parse=skip_parse, hidden=hidden,
            endian=endian, desc=desc, extra=attrib,
        )


def _validate_repeat(repeat, name):
    if repeat.startswith("ref:"):
        ref_name = repeat[4:]
        if not ref_name:
            raise ModelError("分组 %s 的 repeat=\"ref:\" 引用字段名不能为空" % name)
        return
    try:
        int(repeat)
    except ValueError:
        raise ModelError("分组 %s 的 repeat 必须是整数或 ref:字段名，实际为 %r" % (name, repeat))


class GroupNode(object):
    kind = "group"

    def __init__(self, name, repeat="1", children=None, desc="", extra=None):
        self.name = name
        self.repeat = str(repeat)
        _validate_repeat(self.repeat, name)
        self.children = list(children) if children else []
        self.desc = desc
        self.extra = dict(extra) if extra else {}

    def to_dict(self):
        return {
            "kind": self.kind,
            "name": self.name,
            "repeat": self.repeat,
            "desc": self.desc,
            "extra": dict(self.extra),
            "children": [c.to_dict() for c in self.children],
        }

    @classmethod
    def from_dict(cls, d):
        name = d.get("name") or ""
        if not name:
            raise ModelError("分组 name 不能为空")
        repeat = str(d.get("repeat", "1"))
        _validate_repeat(repeat, name)
        children = [_node_from_dict(c) for c in d.get("children") or []]
        return cls(name=name, repeat=repeat, children=children, desc=d.get("desc") or "", extra=d.get("extra") or {})

    def to_xml_element(self):
        el = ET.Element("Group")
        el.set("name", self.name)
        el.set("repeat", self.repeat)
        if self.desc:
            el.set("desc", self.desc)
        for k, v in self.extra.items():
            el.set(k, v)
        for child in self.children:
            el.append(child.to_xml_element())
        return el

    @classmethod
    def from_xml_element(cls, el):
        attrib = dict(el.attrib)
        name = attrib.pop("name", "")
        if not name:
            raise ModelError("<Group> 缺少 name 属性")
        repeat = attrib.pop("repeat", "1")
        _validate_repeat(repeat, name)
        desc = attrib.pop("desc", "")
        children = [_node_from_xml_element(child_el) for child_el in el]
        return cls(name=name, repeat=repeat, children=children, desc=desc, extra=attrib)


class TypeDef(object):
    def __init__(self, name, base, bits=None, endian="", desc=""):
        if not name:
            raise ModelError("TypeDef 缺少 name")
        if not base:
            raise ModelError("TypeDef %s 缺少 base" % name)
        self.name = name
        self.base = base
        self.bits = int(bits) if bits not in (None, "") else None
        self.endian = endian
        self.desc = desc

    def to_dict(self):
        return {"name": self.name, "base": self.base, "bits": self.bits, "endian": self.endian, "desc": self.desc}

    @classmethod
    def from_dict(cls, d):
        return cls(
            name=d.get("name") or "", base=d.get("base") or "",
            bits=d.get("bits"), endian=d.get("endian") or "", desc=d.get("desc") or "",
        )

    def to_xml_element(self):
        el = ET.Element("TypeDef")
        el.set("name", self.name)
        el.set("base", self.base)
        if self.bits is not None:
            el.set("bits", str(self.bits))
        if self.endian:
            el.set("endian", self.endian)
        if self.desc:
            el.set("desc", self.desc)
        return el

    @classmethod
    def from_xml_element(cls, el):
        return cls(
            name=el.get("name") or "", base=el.get("base") or "",
            bits=el.get("bits"), endian=el.get("endian") or "", desc=el.get("desc") or "",
        )


def _node_from_dict(d):
    kind = d.get("kind")
    if kind == "group":
        return GroupNode.from_dict(d)
    return FieldNode.from_dict(d)


def _node_from_xml_element(el):
    if el.tag == "Group":
        return GroupNode.from_xml_element(el)
    return FieldNode.from_xml_element(el)


class Protocol(object):
    def __init__(self, name, version="1.0", desc="", types=None, header=None, body=None):
        self.name = name
        self.version = version
        self.desc = desc
        self.types = list(types) if types else []
        self.header = list(header) if header else []
        self.body = list(body) if body else []

    def to_dict(self):
        return {
            "name": self.name,
            "version": self.version,
            "desc": self.desc,
            "types": [t.to_dict() for t in self.types],
            "header": [n.to_dict() for n in self.header],
            "body": [n.to_dict() for n in self.body],
        }

    @classmethod
    def from_dict(cls, d):
        return cls(
            name=d.get("name") or "", version=d.get("version") or "1.0", desc=d.get("desc") or "",
            types=[TypeDef.from_dict(t) for t in d.get("types") or []],
            header=[_node_from_dict(n) for n in d.get("header") or []],
            body=[_node_from_dict(n) for n in d.get("body") or []],
        )

    def to_xml_bytes(self):
        root = ET.Element("Protocol")
        root.set("name", self.name)
        if self.version:
            root.set("version", self.version)
        if self.desc:
            root.set("desc", self.desc)
        if self.types:
            types_el = ET.SubElement(root, "Types")
            for t in self.types:
                types_el.append(t.to_xml_element())
        header_el = ET.SubElement(root, "Header")
        for n in self.header:
            header_el.append(n.to_xml_element())
        body_el = ET.SubElement(root, "Body")
        for n in self.body:
            body_el.append(n.to_xml_element())
        _indent(root)
        return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")

    @classmethod
    def from_xml_bytes(cls, xml_bytes):
        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError as e:
            raise ModelError("XML 解析失败: %s" % e)
        name = root.get("name") or ""
        version = root.get("version") or "1.0"
        desc = root.get("desc") or ""
        types = []
        types_el = root.find("Types")
        if types_el is not None:
            for td_el in types_el.findall("TypeDef"):
                types.append(TypeDef.from_xml_element(td_el))
        header = []
        header_el = root.find("Header")
        if header_el is not None:
            for child_el in header_el:
                header.append(_node_from_xml_element(child_el))
        body = []
        body_el = root.find("Body")
        if body_el is not None:
            for child_el in body_el:
                body.append(_node_from_xml_element(child_el))
        return cls(name=name, version=version, desc=desc, types=types, header=header, body=body)


def _indent(elem, level=0):
    i = "\n" + level * "  "
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = i + "  "
        for child in elem:
            _indent(child, level + 1)
        if not child.tail or not child.tail.strip():
            child.tail = i
    if level and (not elem.tail or not elem.tail.strip()):
        elem.tail = i
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_model.py -v`
Expected: PASS (all tests green)

- [ ] **Step 5: Commit**

```bash
git add core/model.py tests/test_model.py
git commit -m "feat: replace FieldNode with 11-attribute model"
```

---

### Task 2: `core/types_registry.py` — register `uint4/8/16/32` and `int8/16/32`

**Files:**
- Modify: `core/types_registry.py` (append only — no existing code changed)
- Test: `tests/test_types_registry.py` (full file rewrite — helper + call-site fixes + new tests)

**Interfaces:**
- Consumes: `register_type`, `_parse_int_text`, `_encode_int`, `_encode_int_bits` (all pre-existing in this file, unchanged).
- Produces: 7 new registered type names usable by `resolve_field_type`/`decode`/`decode_bits`/`encode`/`encode_bits` in Task 3/4: `uint4` (4 bits), `uint8`/`int8` (8 bits), `uint16`/`int16` (16 bits), `uint32`/`int32` (32 bits). Existing `int`/`string`/`bcd`/`hex` types are untouched.

- [ ] **Step 1: Write the failing test file**

Replace `tests/test_types_registry.py` entirely with:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_types_registry.py -v`
Expected: FAIL — `uint4`/`uint8`/... are not registered types yet.

- [ ] **Step 3: Append new registrations to `core/types_registry.py`**

Append this block to the end of the file (do not modify anything above it):

```python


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
    endian = _validate_endian(field.endian or "big", field)
    return int.from_bytes(raw, endian, signed=False)


def _decode_signed_int(raw, field):
    endian = _validate_endian(field.endian or "big", field)
    return int.from_bytes(raw, endian, signed=True)


def _encode_int_signed(value_str, byte_length, field):
    endian = _validate_endian(field.endian or "big", field)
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_types_registry.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add core/types_registry.py tests/test_types_registry.py
git commit -m "feat: register uint4/8/16/32 and int8/16/32 types"
```

---

### Task 3: `core/stream_parser.py` — bit-level unification, `skip_parse`/`hidden`/`scale`/`desc_text`

**Files:**
- Modify: `core/stream_parser.py` (full file rewrite)
- Test: `tests/test_stream_parser.py` (full file rewrite)

**Interfaces:**
- Consumes: `FieldNode`/`GroupNode`/`Protocol`/`TypeDef` from Task 1, `types_registry.decode_bits`/`get_type_bits` from Task 2.
- Produces: `parse_stream(protocol, data) -> {"header": [...], "body": [...], "consumed": int, "consumed_bits": int, "total": int}`; `resolve_field_type(field, type_defs) -> (base_type, bit_length, endian)` (3-tuple, no more `unit`); `StreamParseError`. Field result dicts now have keys: `kind, name, type, label, unit, bit_offset, bit_length, offset, raw_hex, value, hidden`, plus `desc_text` when `field.desc` matches. `skip_parse` fields are entirely absent from the results list. Task 4 (`stream_serializer.py`) imports `resolve_field_type` from this module with the new 3-tuple signature.

- [ ] **Step 1: Write the failing test file**

Replace `tests/test_stream_parser.py` entirely with:

```python
import pytest

from core.model import FieldNode, GroupNode, Protocol, TypeDef
from core.stream_parser import StreamParseError, parse_stream
from core.types_registry import register_type


def test_flat_fields_sequential_offsets():
    proto = Protocol(
        name="p",
        types=[TypeDef("acct4", "string", bits=32)],
        header=[FieldNode("msgType", "uint16", endian=1)],
        body=[FieldNode("account", "acct4")],
    )
    data = b"\x00\x01" + b"acct"
    result = parse_stream(proto, data)
    assert result["header"][0]["value"] == 1
    assert result["header"][0]["offset"] == 0
    assert result["body"][0]["value"] == "acct"
    assert result["body"][0]["offset"] == 2
    assert result["consumed"] == 6


def test_group_fixed_repeat():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[GroupNode("items", "2", children=[FieldNode("code", "hex1")])],
    )
    result = parse_stream(proto, b"\xaa\xbb")
    group = result["body"][0]
    assert group["repeat_count"] == 2
    assert len(group["instances"]) == 2
    assert group["instances"][0][0]["value"] == "AA"
    assert group["instances"][1][0]["value"] == "BB"


def test_group_ref_repeat_from_header():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        header=[FieldNode("itemCount", "uint8")],
        body=[GroupNode("items", "ref:itemCount", children=[FieldNode("code", "hex1")])],
    )
    data = b"\x03" + b"\x01\x02\x03"
    result = parse_stream(proto, data)
    group = result["body"][0]
    assert group["repeat_count"] == 3
    assert result["consumed"] == 4


def test_insufficient_data_raises():
    proto = Protocol(name="p", body=[FieldNode("a", "uint32")])
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01\x02")


def test_ref_to_unparsed_field_raises():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[GroupNode("items", "ref:missing", children=[FieldNode("a", "hex1")])],
    )
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01")


def test_negative_repeat_raises():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[GroupNode("items", "-1", children=[FieldNode("a", "hex1")])],
    )
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01")


def test_bit_fields_split_single_byte():
    proto = Protocol(name="p", body=[FieldNode("hi", "uint4"), FieldNode("lo", "uint4")])
    result = parse_stream(proto, b"\xAB")
    hi, lo = result["body"][0], result["body"][1]
    assert hi["value"] == 0xA
    assert hi["bit_offset"] == 0
    assert hi["bit_length"] == 4
    assert lo["value"] == 0xB
    assert lo["bit_offset"] == 4
    assert result["consumed"] == 1
    assert result["consumed_bits"] == 8


def test_bit_field_spanning_bytes_big_endian():
    proto = Protocol(name="p", types=[TypeDef("v12", "uint32", bits=12)], body=[FieldNode("v", "v12", endian=1)])
    result = parse_stream(proto, b"\x12\x34")
    assert result["body"][0]["value"] == 0x123


def test_bit_field_spanning_bytes_little_endian():
    proto = Protocol(name="p", types=[TypeDef("v12", "uint32", bits=12)], body=[FieldNode("v", "v12", endian=0)])
    result = parse_stream(proto, b"\x12\x34")
    assert result["body"][0]["value"] == int.from_bytes(b"\x34\x12", "big") >> 4


def test_field_equivalent_to_int_from_bytes_both_endians():
    data = b"\x01\x02"
    proto_big = Protocol(name="p", body=[FieldNode("v", "uint16", endian=1)])
    proto_little = Protocol(name="p", body=[FieldNode("v", "uint16", endian=0)])
    assert parse_stream(proto_big, data)["body"][0]["value"] == int.from_bytes(data, "big")
    assert parse_stream(proto_little, data)["body"][0]["value"] == int.from_bytes(data, "little")


def test_mixed_bit_and_byte_fields():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[FieldNode("a", "uint4"), FieldNode("b", "uint4"), FieldNode("c", "hex1")],
    )
    result = parse_stream(proto, b"\xAB\xCD")
    assert result["body"][0]["value"] == 0xA
    assert result["body"][1]["value"] == 0xB
    assert result["body"][2]["value"] == "CD"
    assert result["body"][2]["offset"] == 1
    assert result["consumed"] == 2


def test_fields_not_byte_aligned_no_longer_raises():
    proto = Protocol(
        name="p",
        body=[FieldNode("a", "uint4"), FieldNode("b", "uint8")],
    )
    result = parse_stream(proto, b"\xAB\xCD")
    assert result["body"][0]["value"] == 0xA
    assert result["body"][1]["value"] == 0xBC


def test_bit_field_insufficient_data_raises():
    proto = Protocol(name="p", types=[TypeDef("v12", "int", bits=12)], body=[FieldNode("v", "v12")])
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x12")


def test_field_length_from_code_registered_type_bits():
    @register_type("test_u5", bits=5, bit_decoder=lambda value, bit_length, field: value)
    def _decode(raw, field):
        return raw[0]

    proto = Protocol(name="p", body=[FieldNode("x", "test_u5")])
    result = parse_stream(proto, b"\xF8")
    field_result = result["body"][0]
    assert field_result["bit_length"] == 5
    assert field_result["value"] == 0x1F


def test_unregistered_type_and_no_typedef_raises():
    proto = Protocol(name="p", body=[FieldNode("x", "does_not_exist_type_xyz")])
    with pytest.raises(StreamParseError):
        parse_stream(proto, b"\x01")


def test_field_length_from_config_typedef():
    proto = Protocol(name="p", types=[TypeDef("u4", "int", bits=4)], body=[FieldNode("x", "u4")])
    result = parse_stream(proto, b"\xF0")
    assert result["body"][0]["value"] == 0xF
    assert result["body"][0]["bit_length"] == 4


def test_hidden_field_present_with_flag():
    proto = Protocol(
        name="p",
        types=[TypeDef("u4", "int", bits=4)],
        body=[FieldNode("reserved", "u4", hidden=True), FieldNode("value", "u4")],
    )
    result = parse_stream(proto, b"\xAB")
    reserved, value = result["body"][0], result["body"][1]
    assert reserved["hidden"] is True
    assert reserved["value"] == 0xA
    assert value["hidden"] is False
    assert value["value"] == 0xB
    assert result["consumed_bits"] == 8


def test_skip_parse_field_absent_from_results_but_advances_cursor():
    proto = Protocol(
        name="p",
        types=[TypeDef("u4", "int", bits=4)],
        body=[FieldNode("reserved", "u4", skip_parse=True), FieldNode("value", "u4")],
    )
    result = parse_stream(proto, b"\xAB")
    assert len(result["body"]) == 1
    assert result["body"][0]["name"] == "value"
    assert result["body"][0]["value"] == 0xB
    assert result["consumed_bits"] == 8


def test_scale_multiplies_decoded_value():
    proto = Protocol(name="p", body=[FieldNode("temp", "uint8", scale=0.5)])
    result = parse_stream(proto, b"\x14")
    assert result["body"][0]["value"] == 10.0


def test_scale_one_preserves_int_type():
    proto = Protocol(name="p", body=[FieldNode("v", "uint8")])
    result = parse_stream(proto, b"\x0A")
    assert result["body"][0]["value"] == 10
    assert isinstance(result["body"][0]["value"], int)


def test_desc_text_attached_on_match():
    proto = Protocol(
        name="p",
        body=[FieldNode("msgType", "uint8", desc=[{"key": "1", "value": "login"}, {"key": "2", "value": "heartbeat"}])],
    )
    result = parse_stream(proto, b"\x02")
    assert result["body"][0]["desc_text"] == "heartbeat"


def test_desc_text_absent_when_no_match():
    proto = Protocol(name="p", body=[FieldNode("msgType", "uint8", desc=[{"key": "1", "value": "login"}])])
    result = parse_stream(proto, b"\x09")
    assert "desc_text" not in result["body"][0]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_stream_parser.py -v`
Expected: FAIL — old `resolve_field_type` references `field.length`, which no longer exists (`AttributeError`), and constructor signatures have changed.

- [ ] **Step 3: Rewrite `core/stream_parser.py`**

Replace the entire file with:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_stream_parser.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add core/stream_parser.py tests/test_stream_parser.py
git commit -m "feat: unify stream_parser on bit-level path, add skip_parse/hidden/scale/desc_text"
```

---

### Task 4: `core/stream_serializer.py` — `skip_parse` auto-fill, `scale` reversal

**Files:**
- Modify: `core/stream_serializer.py` (full file rewrite)
- Test: `tests/test_stream_serializer.py` (full file rewrite — demo-config roundtrip tests removed, new ones added in Task 5)

**Interfaces:**
- Consumes: `resolve_field_type(field, type_defs) -> (base_type, bit_length, endian)` from Task 3 (3-tuple, not 4-tuple).
- Produces: `serialize_stream(protocol, values) -> {"hex": str, "length": int}`; `StreamSerializeError`. `skip_parse` fields no longer require an entry in `values`.

- [ ] **Step 1: Write the failing test file**

Replace `tests/test_stream_serializer.py` entirely with:

```python
import pytest

from core.model import FieldNode, GroupNode, Protocol, TypeDef
from core.stream_parser import parse_stream
from core.stream_serializer import StreamSerializeError, serialize_stream
from core.types_registry import register_type


def test_flat_fields():
    proto = Protocol(
        name="p",
        types=[TypeDef("acct4", "string", bits=32)],
        header=[FieldNode("msgType", "uint16", endian=1)],
        body=[FieldNode("account", "acct4")],
    )
    result = serialize_stream(proto, {"msgType": "1", "account": "acct"})
    assert result["hex"] == "0001" + b"acct".hex().upper()
    assert result["length"] == 6


def test_bit_fields_packed_into_single_byte():
    proto = Protocol(name="p", body=[FieldNode("hi", "uint4"), FieldNode("lo", "uint4")])
    result = serialize_stream(proto, {"hi": "0xA", "lo": "0xB"})
    assert result["hex"] == "AB"
    assert result["length"] == 1


def test_bit_field_spanning_bytes_big_endian_roundtrip():
    proto = Protocol(name="p", types=[TypeDef("v12", "int", bits=12)], body=[FieldNode("v", "v12", endian=1)])
    result = serialize_stream(proto, {"v": str(0x123)})
    data = bytes.fromhex(result["hex"])
    assert data == b"\x12\x30"
    parsed = parse_stream(proto, data)
    assert parsed["body"][0]["value"] == 0x123


def test_bit_field_spanning_bytes_little_endian_roundtrip():
    proto = Protocol(name="p", types=[TypeDef("v12", "int", bits=12)], body=[FieldNode("v", "v12", endian=0)])
    result = serialize_stream(proto, {"v": str(0x341)})
    data = bytes.fromhex(result["hex"])
    assert data == b"\x10\x34"
    parsed = parse_stream(proto, data)
    assert parsed["body"][0]["value"] == 0x341


def test_mixed_bit_and_byte_fields_roundtrip():
    proto = Protocol(
        name="p",
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[FieldNode("a", "uint4"), FieldNode("b", "uint4"), FieldNode("c", "hex1")],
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
        types=[TypeDef("hex1", "hex", bits=8)],
        body=[GroupNode("items", "2", children=[FieldNode("code", "hex1")])],
    )
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {})


def test_missing_value_raises():
    proto = Protocol(name="p", body=[FieldNode("a", "uint8")])
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {})


def test_unregistered_encoder_type_raises():
    @register_type("test_decode_only_xyz2")
    def _decode(raw, field):
        return raw[0]

    proto = Protocol(
        name="p",
        types=[TypeDef("dOnly", "test_decode_only_xyz2", bits=8)],
        body=[FieldNode("a", "dOnly")],
    )
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {"a": "1"})


def test_fields_not_byte_aligned_roundtrip():
    proto = Protocol(name="p", body=[FieldNode("a", "uint4"), FieldNode("b", "uint8")])
    result = serialize_stream(proto, {"a": "10", "b": "188"})
    data = bytes.fromhex(result["hex"])
    parsed = parse_stream(proto, data)
    assert parsed["body"][0]["value"] == 10
    assert parsed["body"][1]["value"] == 188


def test_field_type_error_wrapped_with_field_name():
    proto = Protocol(name="p", types=[TypeDef("bcd2", "bcd", bits=16)], body=[FieldNode("amount", "bcd2")])
    with pytest.raises(StreamSerializeError, match="amount"):
        serialize_stream(proto, {"amount": "not-digits"})


def test_skip_parse_field_uses_default_without_values_entry():
    proto = Protocol(
        name="p",
        body=[FieldNode("reserved", "uint8", skip_parse=True, default="255"), FieldNode("v", "uint8")],
    )
    result = serialize_stream(proto, {"v": "1"})
    data = bytes.fromhex(result["hex"])
    assert data == b"\xFF\x01"


def test_scale_divides_and_rounds_before_encoding():
    proto = Protocol(name="p", body=[FieldNode("temp", "uint8", scale=0.5)])
    result = serialize_stream(proto, {"temp": "10"})
    data = bytes.fromhex(result["hex"])
    assert data == b"\x14"


def test_scale_one_behaves_as_before():
    proto = Protocol(name="p", body=[FieldNode("v", "uint8")])
    result = serialize_stream(proto, {"v": "10"})
    assert bytes.fromhex(result["hex"]) == b"\x0A"


def test_scale_invalid_value_raises():
    proto = Protocol(name="p", body=[FieldNode("temp", "uint8", scale=0.5)])
    with pytest.raises(StreamSerializeError):
        serialize_stream(proto, {"temp": "not-a-number"})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_stream_serializer.py -v`
Expected: FAIL — old `_serialize_field` unpacks a 4-tuple from `resolve_field_type` and old byte/bit branching logic references `field.length`/removed `unit` semantics.

- [ ] **Step 3: Rewrite `core/stream_serializer.py`**

Replace the entire file with:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_stream_serializer.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add core/stream_serializer.py tests/test_stream_serializer.py
git commit -m "feat: unify stream_serializer on bit-level path, add skip_parse/scale handling"
```

---

### Task 5: New `device_status_demo` config, delete old demo configs

**Files:**
- Create: `data/configs/device_status_demo.xml`
- Create: `data/configs/device_status_demo.meta.json`
- Delete: `data/configs/config.xml`, `data/configs/config.meta.json`, `data/configs/trade_msg_demo.xml`, `data/configs/trade_msg_demo.meta.json`
- Modify: `tests/test_storage.py` (fix `_proto()` helper)
- Modify: `tests/test_model.py` (append layout test)
- Modify: `tests/test_stream_serializer.py` (append end-to-end roundtrip test)

**Interfaces:**
- Consumes: `storage.load_config(slug)` (unchanged, from `core/storage.py`), `FieldNode`/`Protocol` from Task 1, `parse_stream`/`serialize_stream` from Tasks 3/4.
- Produces: a loadable `device_status_demo` config on disk for manual verification in Task 11 and for the frontend's config picker.

- [ ] **Step 1: Delete the old demo configs**

```bash
git rm data/configs/config.xml data/configs/config.meta.json data/configs/trade_msg_demo.xml data/configs/trade_msg_demo.meta.json
```

- [ ] **Step 2: Create the new demo config XML**

Write `data/configs/device_status_demo.xml`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<Protocol name="设备状态上报" version="1.0" desc="示例：报文头 + 时间戳协议体">
  <Header>
    <Field name="flags" type="uint32" label="标志位"/>
    <Field name="typeId" type="uint32" label="类型标识"/>
    <Field name="connId" type="uint8" label="连接id"/>
  </Header>
  <Body>
    <Field name="protoId" type="uint32" label="协议 id"/>
    <Field name="year" type="uint16" label="年"/>
    <Field name="month" type="uint8" label="月"/>
    <Field name="day" type="uint8" label="日"/>
    <Field name="hour" type="uint8" label="时"/>
    <Field name="minute" type="uint8" label="分"/>
    <Field name="second" type="uint8" label="秒"/>
    <Field name="ms" type="uint16" label="毫秒"/>
  </Body>
</Protocol>
```

(Note: `endian` is omitted on every field since all default to `1`/big, matching the omit-default rule in `FieldNode.to_xml_element`.)

- [ ] **Step 3: Create the matching meta file**

Write `data/configs/device_status_demo.meta.json`:

```json
{
  "name": "设备状态上报",
  "desc": "示例：报文头 + 时间戳协议体",
  "created_at": "2026-08-05T00:00:00",
  "updated_at": "2026-08-05T00:00:00"
}
```

- [ ] **Step 4: Fix `tests/test_storage.py`'s `_proto()` helper**

Read the current helper first, then modify:

```python
def _proto(name="demo"):
    return Protocol(name=name, body=[FieldNode("a", "hex")])
```

(Only the `FieldNode("a", "hex", 1)` -> `FieldNode("a", "hex")` change — drop the stray positional `1`, which was the old `length` argument that no longer exists.)

- [ ] **Step 5: Append the layout test to `tests/test_model.py`**

Add at the end of `tests/test_model.py`:

```python
def test_device_status_demo_config_field_layout():
    from core import storage

    proto = storage.load_config("device_status_demo")
    assert [f.name for f in proto.header] == ["flags", "typeId", "connId"]
    assert [f.type for f in proto.header] == ["uint32", "uint32", "uint8"]
    assert [f.name for f in proto.body] == [
        "protoId", "year", "month", "day", "hour", "minute", "second", "ms",
    ]
    assert [f.type for f in proto.body] == [
        "uint32", "uint16", "uint8", "uint8", "uint8", "uint8", "uint8", "uint16",
    ]
```

(This is placed in `test_model.py`, not `test_storage.py`, because `test_storage.py` has an autouse fixture that redirects `storage.CONFIG_DIR` to an isolated temp directory — it would never see the real `data/configs/device_status_demo.xml`.)

- [ ] **Step 6: Append the end-to-end roundtrip test to `tests/test_stream_serializer.py`**

Add at the end of `tests/test_stream_serializer.py`:

```python
def test_roundtrip_device_status_demo_config():
    from core import storage

    proto = storage.load_config("device_status_demo")
    values = {
        "flags": "1", "typeId": "2", "connId": "3",
        "protoId": "100", "year": "2026", "month": "8", "day": "5",
        "hour": "12", "minute": "30", "second": "45", "ms": "500",
    }
    result = serialize_stream(proto, values)
    data = bytes.fromhex(result["hex"])
    assert len(data) == 22
    parsed = parse_stream(proto, data)
    header = {f["name"]: f["value"] for f in parsed["header"]}
    body = {f["name"]: f["value"] for f in parsed["body"]}
    assert header["flags"] == 1
    assert header["typeId"] == 2
    assert header["connId"] == 3
    assert body["protoId"] == 100
    assert body["year"] == 2026
    assert body["month"] == 8
    assert body["day"] == 5
    assert body["hour"] == 12
    assert body["minute"] == 30
    assert body["second"] == 45
    assert body["ms"] == 500
```

- [ ] **Step 7: Run tests to verify they pass**

Run: `pytest tests/test_storage.py tests/test_model.py tests/test_stream_serializer.py -v`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add data/configs/device_status_demo.xml data/configs/device_status_demo.meta.json tests/test_storage.py tests/test_model.py tests/test_stream_serializer.py
git rm data/configs/config.xml data/configs/config.meta.json data/configs/trade_msg_demo.xml data/configs/trade_msg_demo.meta.json 2>/dev/null
git commit -m "feat: add device_status_demo config, drop old demo configs"
```

---

### Task 6: `core/excel_import.py` — new column aliases

**Files:**
- Modify: `core/excel_import.py` (full file rewrite)
- Test: `tests/test_excel_import.py` (full file rewrite)

**Interfaces:**
- Consumes: `FieldNode.from_dict`, `ModelError` from Task 1.
- Produces: `parse_excel_fields(file_bytes) -> list[FieldNode]`, `ExcelImportError`.

- [ ] **Step 1: Write the failing test file**

Replace `tests/test_excel_import.py` entirely with:

```python
import io

import openpyxl
import pytest

from core.excel_import import ExcelImportError, parse_excel_fields


def _make_xlsx(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_parse_basic_fields():
    data = _make_xlsx([
        ["字段名", "字段英文名", "字段类型", "缩放比例", "单位", "默认值", "大小端"],
        ["消息类型", "msgType", "uint16", 1, "", "0", "big"],
        ["账号", "account", "uint32", "", "", "", ""],
    ])
    fields = parse_excel_fields(data)
    assert len(fields) == 2
    assert fields[0].name == "msgType"
    assert fields[0].label == "消息类型"
    assert fields[0].type == "uint16"
    assert fields[0].scale == 1
    assert fields[0].endian == 1
    assert fields[1].name == "account"
    assert fields[1].type == "uint32"


def test_parse_skip_parse_and_hidden_variants():
    data = _make_xlsx([
        ["name", "type", "不解析", "不显示"],
        ["a", "uint8", "是", "否"],
        ["b", "uint8", "0", "1"],
        ["c", "uint8", "", ""],
    ])
    fields = parse_excel_fields(data)
    assert fields[0].skip_parse is True
    assert fields[0].hidden is False
    assert fields[1].skip_parse is False
    assert fields[1].hidden is True
    assert fields[2].skip_parse is False
    assert fields[2].hidden is False


def test_parse_endian_variants():
    data = _make_xlsx([
        ["name", "type", "大小端"],
        ["a", "uint8", "0"],
        ["b", "uint8", "小"],
        ["c", "uint8", ""],
    ])
    fields = parse_excel_fields(data)
    assert fields[0].endian == 0
    assert fields[1].endian == 0
    assert fields[2].endian == 1


def test_invalid_endian_raises_with_row_number():
    data = _make_xlsx([
        ["name", "type", "大小端"],
        ["a", "uint8", "sideways"],
    ])
    with pytest.raises(ExcelImportError, match="第 2 行"):
        parse_excel_fields(data)


def test_unrecognized_column_becomes_extra():
    data = _make_xlsx([
        ["name", "type", "owner"],
        ["a", "uint8", "teamA"],
    ])
    fields = parse_excel_fields(data)
    assert fields[0].extra == {"owner": "teamA"}


def test_desc_column_becomes_extra_not_structured():
    data = _make_xlsx([
        ["name", "type", "描述"],
        ["a", "uint8", "some text"],
    ])
    fields = parse_excel_fields(data)
    assert fields[0].desc == []
    assert fields[0].extra == {"描述": "some text"}


def test_blank_row_skipped():
    data = _make_xlsx([
        ["name", "type"],
        ["a", "uint8"],
        [None, None],
        ["b", "uint8"],
    ])
    fields = parse_excel_fields(data)
    assert [f.name for f in fields] == ["a", "b"]


def test_missing_name_column_raises():
    data = _make_xlsx([
        ["type", "scale"],
        ["uint8", 1],
    ])
    with pytest.raises(ExcelImportError):
        parse_excel_fields(data)


def test_missing_type_raises_with_row_number():
    data = _make_xlsx([
        ["name", "type"],
        ["a", ""],
    ])
    with pytest.raises(ExcelImportError, match="第 2 行"):
        parse_excel_fields(data)


def test_invalid_scale_raises():
    data = _make_xlsx([
        ["name", "type", "scale"],
        ["a", "uint8", "not-a-number"],
    ])
    with pytest.raises(ExcelImportError):
        parse_excel_fields(data)


def test_empty_sheet_returns_empty_list():
    data = _make_xlsx([])
    assert parse_excel_fields(data) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_excel_import.py -v`
Expected: FAIL — old `_HEADER_ALIASES`/coercion helpers don't recognize the new columns and old `FieldNode.from_dict` calls fail with the old `length`-based schema.

- [ ] **Step 3: Rewrite `core/excel_import.py`**

Replace the entire file with:

```python
"""Import Body field rows from an Excel spreadsheet.

Each row represents one field; each column represents a field attribute.
The header row's column names are matched (English key or Chinese label,
case-insensitive) against the known Field attributes; any unrecognized
column becomes a per-field custom attribute (same "extra" mechanism used
by the XML <Field> extra attributes / editor's custom columns). The
structured `desc` enum list is not supported via Excel import -- a
"desc"/"描述" column, if present, becomes a custom attribute like any
other unrecognized column.
"""
import io

import openpyxl

from core.model import FieldNode, ModelError

_HEADER_ALIASES = {
    "label": "label", "字段名": "label", "字段中文名": "label",
    "name": "name", "字段英文名": "name", "英文名": "name",
    "type": "type", "类型": "type", "字段类型": "type",
    "scale": "scale", "缩放比例": "scale", "缩放": "scale",
    "unit": "unit", "单位": "unit",
    "exp": "exp",
    "default": "default", "默认值": "default",
    "skip_parse": "skip_parse", "不解析": "skip_parse", "不解析本字段": "skip_parse",
    "hidden": "hidden", "不显示": "hidden", "不显示本字段": "hidden",
    "endian": "endian", "大小端": "endian", "字节序": "endian",
}

_TRUE_STRINGS = ("true", "1", "是", "yes", "y")
_FALSE_STRINGS = ("false", "0", "否", "no", "n")

_ENDIAN_BIG_STRINGS = ("1", "big", "大", "大端")
_ENDIAN_LITTLE_STRINGS = ("0", "little", "小", "小端")


class ExcelImportError(ValueError):
    pass


def _cell_text(value):
    if value is None:
        return ""
    return str(value).strip()


def _coerce_bool(value, default=False):
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE_STRINGS:
        return True
    if text in _FALSE_STRINGS:
        return False
    return default


def _coerce_endian(value, row_num):
    if value is None or value == "":
        return 1
    text = str(value).strip().lower()
    if text in _ENDIAN_BIG_STRINGS:
        return 1
    if text in _ENDIAN_LITTLE_STRINGS:
        return 0
    raise ExcelImportError("第 %d 行的 endian/大小端 不是合法取值: %r" % (row_num, value))


def parse_excel_fields(file_bytes):
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    except Exception as e:
        raise ExcelImportError("无法读取 Excel 文件: %s" % e)

    sheet = workbook.active
    rows = list(sheet.iter_rows(values_only=True))
    if not rows:
        return []

    header_cells = rows[0]
    column_keys = []
    extra_headers = []
    for cell in header_cells:
        text = _cell_text(cell)
        key = _HEADER_ALIASES.get(text.lower(), _HEADER_ALIASES.get(text))
        if key:
            column_keys.append(key)
            extra_headers.append(None)
        else:
            column_keys.append(None)
            extra_headers.append(text or None)

    if "name" not in column_keys:
        raise ExcelImportError("Excel 缺少 name/字段英文名 列，无法识别字段名")

    fields = []
    for row_idx, row in enumerate(rows[1:], start=2):
        row_dict = {"extra": {}}
        for col_idx, value in enumerate(row):
            key = column_keys[col_idx] if col_idx < len(column_keys) else None
            if key == "skip_parse":
                row_dict["skip_parse"] = _coerce_bool(value, default=False)
            elif key == "hidden":
                row_dict["hidden"] = _coerce_bool(value, default=False)
            elif key == "endian":
                row_dict["endian"] = _coerce_endian(value, row_idx)
            elif key:
                row_dict[key] = _cell_text(value)
            else:
                header_name = extra_headers[col_idx] if col_idx < len(extra_headers) else None
                if header_name:
                    row_dict["extra"][header_name] = _cell_text(value)

        if not row_dict.get("name"):
            continue

        try:
            fields.append(FieldNode.from_dict(row_dict))
        except ModelError as e:
            raise ExcelImportError("第 %d 行: %s" % (row_idx, e))

    return fields
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_excel_import.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add core/excel_import.py tests/test_excel_import.py
git commit -m "feat: update Excel import for 11-attribute field model"
```

---

### Task 7: `static/js/tree_table.js` — editor tree table for the new attribute set

**Files:**
- Modify: `static/js/tree_table.js` (full file rewrite)

**Interfaces:**
- Consumes: none (pure frontend, reads/writes plain JS objects matching `FieldNode.to_dict()`/`GroupNode.to_dict()` shape from Task 1).
- Produces: `TreeTable.renderSection(container, nodes, extraColumns, typeOptions, onChange)`, `TreeTable.addColumn(nodes, key)`, `TreeTable.removeColumn(nodes, key)`, `TreeTable.cleanNode(node)` — same exported names as before, consumed by `static/js/editor.js` (Task 8) unchanged.

- [ ] **Step 1: Read the current file to confirm exact helper names**

Read `static/js/tree_table.js` in full before editing (needed to preserve `emptyExtra`, `walkAll`, `input()`, `td()`, `disabledCell()`, `buildAddRow`, `renderSection` orchestration exactly, since only `CORE_COLUMNS`, `newField`, `cleanNode`, `buildFieldRow`, `buildGroupRow`, and `buildRows` change).

- [ ] **Step 2: Manual verification checkpoint (no automated test for this file)**

This file has no existing automated test coverage (confirmed: no `tests/test_tree_table*` file exists, and there is no JS test runner in this project). Verification for this task happens in Task 11's end-to-end manual pass. Proceed directly to implementation.

- [ ] **Step 3: Rewrite `static/js/tree_table.js`**

Replace the entire file with:

```javascript
(function (global) {
  "use strict";

  var CORE_COLUMNS = [
    { key: "name", label: "字段英文名" },
    { key: "label", label: "字段名" },
    { key: "type", label: "类型" },
    { key: "scale", label: "缩放比例" },
    { key: "unit", label: "单位" },
    { key: "exp", label: "exp" },
    { key: "default", label: "默认值" },
    { key: "skip_parse", label: "不解析" },
    { key: "hidden", label: "不显示" },
    { key: "endian", label: "大小端" },
    { key: "repeat", label: "重复次数" },
    { key: "desc", label: "描述" },
  ];

  function emptyExtra(extraColumns) {
    var extra = {};
    extraColumns.forEach(function (col) { extra[col] = ""; });
    return extra;
  }

  function newField(extraColumns) {
    return {
      kind: "field", name: "new_field", label: "", type: "uint8", scale: 1,
      unit: "", exp: "", default: "0", skip_parse: false, hidden: false,
      endian: 1, desc: [], extra: emptyExtra(extraColumns),
    };
  }

  function newGroup(extraColumns) {
    return {
      kind: "group", name: "new_group", repeat: "1", desc: "",
      extra: emptyExtra(extraColumns), children: [], _expanded: true,
    };
  }

  function cleanNode(node) {
    if (node.kind === "field") {
      var scale = parseFloat(node.scale);
      if (isNaN(scale)) scale = 1;
      return {
        kind: "field", name: node.name, label: node.label || "", type: node.type,
        scale: scale, unit: node.unit || "", exp: node.exp || "",
        default: node.default == null || node.default === "" ? "0" : String(node.default),
        skip_parse: !!node.skip_parse, hidden: !!node.hidden,
        endian: node.endian ? 1 : 0,
        desc: (node.desc || []).map(function (d) { return { key: d.key, value: d.value }; }),
        extra: Object.assign({}, node.extra),
      };
    }
    return {
      kind: "group", name: node.name, repeat: String(node.repeat || "1"),
      desc: node.desc || "", extra: Object.assign({}, node.extra),
      children: node.children.map(cleanNode),
    };
  }

  function walkAll(nodes, fn) {
    nodes.forEach(function (node) {
      fn(node);
      if (node.kind === "group") walkAll(node.children, fn);
    });
  }

  function addColumn(nodes, key) {
    walkAll(nodes, function (node) {
      if (!(key in node.extra)) node.extra[key] = "";
    });
  }

  function removeColumn(nodes, key) {
    walkAll(nodes, function (node) {
      delete node.extra[key];
    });
  }

  function input(value, oninput, extraAttrs) {
    var el = document.createElement("input");
    el.type = "text";
    el.className = "form-control form-control-sm";
    el.value = value == null ? "" : value;
    if (extraAttrs) {
      Object.keys(extraAttrs).forEach(function (k) { el.setAttribute(k, extraAttrs[k]); });
    }
    el.addEventListener("input", function () { oninput(el.value); });
    return el;
  }

  function td(child) {
    var cell = document.createElement("td");
    cell.appendChild(child);
    return cell;
  }

  function disabledCell(text) {
    var cell = document.createElement("td");
    cell.className = "text-muted small-muted";
    cell.textContent = text;
    return cell;
  }

  function descSummary(desc) {
    if (!desc || !desc.length) return "(未设置)";
    return desc.map(function (d) { return d.key + "=" + d.value; }).join(", ");
  }

  function buildDescEditorRow(node, level, extraColumns, rerender) {
    var tr = document.createElement("tr");
    var cell = document.createElement("td");
    cell.colSpan = CORE_COLUMNS.length + extraColumns.length + 1;
    cell.style.paddingLeft = (level * 20 + 24) + "px";

    var table = document.createElement("table");
    table.className = "table table-sm table-borderless mb-1";
    var tbody = document.createElement("tbody");
    (node.desc || []).forEach(function (item, i) {
      var row = document.createElement("tr");
      var keyTd = document.createElement("td");
      keyTd.style.width = "120px";
      keyTd.appendChild(input(item.key, function (v) { item.key = v; }));
      row.appendChild(keyTd);
      var valTd = document.createElement("td");
      valTd.appendChild(input(item.value, function (v) { item.value = v; }));
      row.appendChild(valTd);
      var delTd = document.createElement("td");
      delTd.style.width = "60px";
      var delBtn = document.createElement("button");
      delBtn.className = "btn btn-sm btn-outline-danger";
      delBtn.textContent = "×";
      delBtn.addEventListener("click", function () {
        node.desc.splice(i, 1);
        rerender();
      });
      delTd.appendChild(delBtn);
      row.appendChild(delTd);
      tbody.appendChild(row);
    });
    table.appendChild(tbody);
    cell.appendChild(table);

    var addBtn = document.createElement("button");
    addBtn.className = "btn btn-sm btn-outline-primary";
    addBtn.textContent = "+ 添加枚举项";
    addBtn.addEventListener("click", function () {
      if (!node.desc) node.desc = [];
      node.desc.push({ key: "", value: "" });
      rerender();
    });
    cell.appendChild(addBtn);

    tr.appendChild(cell);
    return tr;
  }

  function buildFieldRow(node, level, parentArray, idx, extraColumns, typeOptions, rerender) {
    var tr = document.createElement("tr");

    var nameCell = document.createElement("td");
    nameCell.style.paddingLeft = (level * 20 + 8) + "px";
    nameCell.appendChild(input(node.name, function (v) { node.name = v; }));
    tr.appendChild(nameCell);

    tr.appendChild(td(input(node.label, function (v) { node.label = v; })));

    var typeSel = document.createElement("select");
    typeSel.className = "form-select form-select-sm";
    typeOptions.forEach(function (t) {
      var opt = document.createElement("option");
      opt.value = t;
      opt.textContent = t;
      if (t === node.type) opt.selected = true;
      typeSel.appendChild(opt);
    });
    typeSel.addEventListener("change", function () { node.type = typeSel.value; });
    tr.appendChild(td(typeSel));

    tr.appendChild(td(input(node.scale, function (v) { node.scale = v; }, { type: "number", step: "any" })));
    tr.appendChild(td(input(node.unit, function (v) { node.unit = v; })));
    tr.appendChild(td(input(node.exp, function (v) { node.exp = v; })));
    tr.appendChild(td(input(node.default, function (v) { node.default = v; })));

    var skipCheck = document.createElement("input");
    skipCheck.type = "checkbox";
    skipCheck.className = "form-check-input";
    skipCheck.checked = !!node.skip_parse;
    skipCheck.title = "解析时跳过该字段（仅占位，不出现在结果里）";
    skipCheck.addEventListener("change", function () { node.skip_parse = skipCheck.checked; });
    tr.appendChild(td(skipCheck));

    var hiddenCheck = document.createElement("input");
    hiddenCheck.type = "checkbox";
    hiddenCheck.className = "form-check-input";
    hiddenCheck.checked = !!node.hidden;
    hiddenCheck.title = "解析结果中隐藏该字段（仍会解析）";
    hiddenCheck.addEventListener("change", function () { node.hidden = hiddenCheck.checked; });
    tr.appendChild(td(hiddenCheck));

    var endianSel = document.createElement("select");
    endianSel.className = "form-select form-select-sm";
    [[1, "大端"], [0, "小端"]].forEach(function (pair) {
      var opt = document.createElement("option");
      opt.value = pair[0];
      opt.textContent = pair[1];
      if (pair[0] === (node.endian ? 1 : 0)) opt.selected = true;
      endianSel.appendChild(opt);
    });
    endianSel.addEventListener("change", function () { node.endian = parseInt(endianSel.value, 10); });
    tr.appendChild(td(endianSel));

    tr.appendChild(disabledCell("-"));

    var descTd = document.createElement("td");
    var descBtn = document.createElement("button");
    descBtn.className = "btn btn-sm btn-outline-secondary";
    descBtn.textContent = descSummary(node.desc) + (node._descExpanded ? " ▲" : " ▼");
    descBtn.addEventListener("click", function () {
      node._descExpanded = !node._descExpanded;
      rerender();
    });
    descTd.appendChild(descBtn);
    tr.appendChild(descTd);

    extraColumns.forEach(function (col) {
      tr.appendChild(td(input(node.extra[col], function (v) { node.extra[col] = v; })));
    });

    var delBtn = document.createElement("button");
    delBtn.className = "btn btn-sm btn-outline-danger";
    delBtn.textContent = "删除";
    delBtn.addEventListener("click", function () {
      parentArray.splice(idx, 1);
      rerender();
    });
    tr.appendChild(td(delBtn));
    return tr;
  }

  function buildGroupRow(node, level, parentArray, idx, extraColumns, rerender) {
    var tr = document.createElement("tr");
    tr.className = "tree-row-group";

    var nameCell = document.createElement("td");
    nameCell.style.paddingLeft = (level * 20) + "px";
    var toggle = document.createElement("span");
    toggle.className = "tree-toggle";
    toggle.textContent = node._expanded === false ? "▶" : "▼";
    toggle.addEventListener("click", function () {
      node._expanded = node._expanded === false ? true : false;
      rerender();
    });
    nameCell.appendChild(toggle);
    nameCell.appendChild(input(node.name, function (v) { node.name = v; }));
    tr.appendChild(nameCell);

    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("分组"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(disabledCell("-"));
    tr.appendChild(td(input(node.repeat, function (v) { node.repeat = v; }, { placeholder: "3 或 ref:字段名" })));
    tr.appendChild(td(input(node.desc, function (v) { node.desc = v; })));

    extraColumns.forEach(function (col) {
      tr.appendChild(td(input(node.extra[col], function (v) { node.extra[col] = v; })));
    });

    var delBtn = document.createElement("button");
    delBtn.className = "btn btn-sm btn-outline-danger";
    delBtn.textContent = "删除";
    delBtn.addEventListener("click", function () {
      parentArray.splice(idx, 1);
      rerender();
    });
    tr.appendChild(td(delBtn));
    return tr;
  }

  function buildAddRow(nodes, level, extraColumns, typeOptions, rerender) {
    var tr = document.createElement("tr");
    var cell = document.createElement("td");
    cell.colSpan = CORE_COLUMNS.length + extraColumns.length + 1;
    cell.style.paddingLeft = (level * 20) + "px";

    var addFieldBtn = document.createElement("button");
    addFieldBtn.className = "btn btn-sm btn-outline-primary me-2";
    addFieldBtn.textContent = "+ 添加字段";
    addFieldBtn.addEventListener("click", function () {
      nodes.push(newField(extraColumns));
      rerender();
    });
    cell.appendChild(addFieldBtn);

    var addGroupBtn = document.createElement("button");
    addGroupBtn.className = "btn btn-sm btn-outline-secondary";
    addGroupBtn.textContent = "+ 添加分组";
    addGroupBtn.addEventListener("click", function () {
      nodes.push(newGroup(extraColumns));
      rerender();
    });
    cell.appendChild(addGroupBtn);

    tr.appendChild(cell);
    return tr;
  }

  function buildRows(nodes, level, extraColumns, typeOptions, rerender, rows) {
    nodes.forEach(function (node, idx) {
      if (node.kind === "field") {
        rows.push(buildFieldRow(node, level, nodes, idx, extraColumns, typeOptions, rerender));
        if (node._descExpanded) {
          rows.push(buildDescEditorRow(node, level, extraColumns, rerender));
        }
      } else {
        rows.push(buildGroupRow(node, level, nodes, idx, extraColumns, rerender));
        if (node._expanded !== false) {
          buildRows(node.children, level + 1, extraColumns, typeOptions, rerender, rows);
          rows.push(buildAddRow(node.children, level + 1, extraColumns, typeOptions, rerender));
        }
      }
    });
  }

  function renderSection(container, nodes, extraColumns, typeOptions, onChange) {
    function rerender() {
      renderSection(container, nodes, extraColumns, typeOptions, onChange);
      if (onChange) onChange();
    }

    container.innerHTML = "";
    var table = document.createElement("table");
    table.className = "table table-bordered table-sm tree-table";
    var thead = document.createElement("thead");
    var headRow = document.createElement("tr");
    CORE_COLUMNS.forEach(function (col) {
      var th = document.createElement("th");
      th.textContent = col.label;
      headRow.appendChild(th);
    });
    extraColumns.forEach(function (col) {
      var th = document.createElement("th");
      th.textContent = col;
      headRow.appendChild(th);
    });
    headRow.appendChild(document.createElement("th"));
    thead.appendChild(headRow);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    var rows = [];
    buildRows(nodes, 0, extraColumns, typeOptions, rerender, rows);
    rows.forEach(function (row) { tbody.appendChild(row); });
    tbody.appendChild(buildAddRow(nodes, 0, extraColumns, typeOptions, rerender));
    table.appendChild(tbody);

    container.appendChild(table);
  }

  global.TreeTable = { renderSection: renderSection, addColumn: addColumn, removeColumn: removeColumn, cleanNode: cleanNode };
})(window);
```

- [ ] **Step 4: Commit**

```bash
git add static/js/tree_table.js
git commit -m "feat: rewrite editor tree table for 11-attribute field model"
```

---

### Task 8: `static/js/editor.js` type fallback + `templates/editor.html` hint text

**Files:**
- Modify: `static/js/editor.js` (one-line change)
- Modify: `templates/editor.html` (one-line change)

**Interfaces:**
- Consumes: `TreeTable.renderSection`/`cleanNode` from Task 7 (interface unchanged).
- Produces: no new interface — cosmetic-only changes so the fallback type list and Excel-import hint text match the new model before `/api/types` loads.

- [ ] **Step 1: Read `static/js/editor.js` to find the exact `TYPE_OPTIONS` line**

Read the file, locate the line `var TYPE_OPTIONS = ["int", "string", "bcd", "hex"];` (or equivalent).

- [ ] **Step 2: Update the fallback type list**

```javascript
Edit static/js/editor.js:
old: var TYPE_OPTIONS = ["int", "string", "bcd", "hex"];
new: var TYPE_OPTIONS = ["uint4", "uint8", "uint16", "uint32", "int8", "int16", "int32", "string", "hex", "bcd"];
```

(`"int"` is intentionally kept out of the *fallback* list here only if it was purely cosmetic before `/api/types` loads — but since `int` remains a registered type used as a `TypeDef` `base`, keep it too, so users can still pick it as a TypeDef base before the live registry loads. Final line:)

```javascript
var TYPE_OPTIONS = ["uint4", "uint8", "uint16", "uint32", "int8", "int16", "int32", "int", "string", "hex", "bcd"];
```

- [ ] **Step 3: Update the Excel-import hint text in `templates/editor.html`**

Read the file, find the line containing `每行一个字段，首行为列名`, and replace it:

```html
Edit templates/editor.html:
old: <span class="small-muted ms-2">每行一个字段，首行为列名（如 名称/类型/长度/单位/字节序/说明/展示），导入会替换整个 Body</span>
new: <span class="small-muted ms-2">每行一个字段，首行为列名（如 字段名/字段英文名/字段类型/缩放比例/单位/exp/默认值/不解析/不显示/大小端），导入会替换整个 Body</span>
```

- [ ] **Step 4: Manual verification checkpoint**

No automated test covers this file. Verify visually in Task 11.

- [ ] **Step 5: Commit**

```bash
git add static/js/editor.js templates/editor.html
git commit -m "chore: update editor type fallback list and Excel-import hint text"
```

---

### Task 9: `static/js/parse.js` — `label`/`desc_text`/`hidden` in results

**Files:**
- Modify: `static/js/parse.js` (targeted rewrite of `RESULT_COLUMNS`, `formatLength`, `fieldResultRow`, `groupHeaderRow`, `instanceLabelRow`, `buildResultRows`)

**Interfaces:**
- Consumes: parse result dicts from `core/stream_parser.py` (Task 3): field dicts now have `label`, `unit`, `bit_length`, `hidden`, and optional `desc_text`; group dicts unchanged (`name`, `desc`, `repeat_count`, `instances`).
- Produces: no new interface — this is a leaf consumer.

- [ ] **Step 1: Read `static/js/parse.js` in full**

Confirm exact current helper boundaries (`RESULT_COLUMNS`, `formatLength`, `fieldResultRow`, `groupHeaderRow`, `instanceLabelRow`, `buildResultRows`, `renderResultTable`, `loadConfigOptions`) before editing, since only the first five change.

- [ ] **Step 2: Replace `RESULT_COLUMNS` and remove `formatLength`**

```javascript
Edit static/js/parse.js:
old: var RESULT_COLUMNS = ["名称", "位偏移", "长度", "类型", "原始HEX", "解析值", "说明"];
new: var RESULT_COLUMNS = ["名称", "字段名", "位偏移", "位长度", "类型", "原始HEX", "解析值", "说明"];
```

Delete the `formatLength(node)` function entirely (it read `node.unit === "bit"`/`node.length`, both gone from the result dict).

- [ ] **Step 3: Replace `fieldResultRow`**

```javascript
function fieldResultRow(node, level) {
  var tr = document.createElement("tr");
  var cells = [
    node.name,
    node.label || "",
    node.bit_offset,
    node.bit_length,
    node.type,
    node.raw_hex,
    node.value,
    node.desc_text || "",
  ];
  cells.forEach(function (val, i) {
    var td = document.createElement("td");
    if (i === 0) td.style.paddingLeft = (level * 20 + 8) + "px";
    td.textContent = val == null ? "" : val;
    tr.appendChild(td);
  });
  return tr;
}
```

- [ ] **Step 4: Replace `groupHeaderRow` and `instanceLabelRow`**

```javascript
function groupHeaderRow(node, level) {
  var tr = document.createElement("tr");
  tr.className = "tree-row-group";
  var nameTd = document.createElement("td");
  nameTd.style.paddingLeft = (level * 20) + "px";
  nameTd.textContent = node.name + " [分组 x" + node.repeat_count + "]";
  tr.appendChild(nameTd);
  for (var i = 0; i < RESULT_COLUMNS.length - 2; i++) tr.appendChild(document.createElement("td"));
  var descTd = document.createElement("td");
  descTd.textContent = node.desc || "";
  tr.appendChild(descTd);
  return tr;
}

function instanceLabelRow(groupName, index, level) {
  var tr = document.createElement("tr");
  var td0 = document.createElement("td");
  td0.style.paddingLeft = (level * 20) + "px";
  td0.className = "small-muted";
  td0.textContent = groupName + "[" + index + "]";
  tr.appendChild(td0);
  for (var i = 0; i < RESULT_COLUMNS.length - 1; i++) tr.appendChild(document.createElement("td"));
  return tr;
}
```

- [ ] **Step 5: Update `buildResultRows`'s visibility filter**

Find the field branch inside `buildResultRows` and change the filter condition:

```javascript
old: if (node.visible !== false) rows.push(fieldResultRow(node, level));
new: if (!node.hidden) rows.push(fieldResultRow(node, level));
```

- [ ] **Step 6: Manual verification checkpoint**

No automated test covers this file. Verify visually in Task 11.

- [ ] **Step 7: Commit**

```bash
git add static/js/parse.js
git commit -m "feat: show label/desc_text in parse results, filter by hidden flag"
```

---

### Task 10: `static/js/serialize.js` — `label`/`unit`/`default` display, skip `skip_parse` rows

**Files:**
- Modify: `static/js/serialize.js` (targeted rewrite of `formatLength`, `buildFieldInputRow`, `renderFieldsTable`'s header row and row-building loop)

**Interfaces:**
- Consumes: field-definition dicts from `Protocol.to_dict()` -> `FieldNode.to_dict()` (Task 1): `name`, `label`, `type`, `unit`, `default`, `skip_parse`.
- Produces: no new interface — `collectValues()` continues to read `input[data-field-name]` elements from the DOM; since `skip_parse` fields no longer render an input, they're naturally absent from the collected values, matching what `serialize_stream` (Task 4) now expects.

- [ ] **Step 1: Read `static/js/serialize.js` in full**

Confirm exact boundaries of `formatLength`, `buildFieldInputRow`, `renderFieldsTable`, `renderFields`, `loadSelectedConfig`, `collectValues`, `formatHexSpaced` before editing — only the first three change.

- [ ] **Step 2: Remove `formatLength` and replace `buildFieldInputRow`**

Delete the `formatLength(node)` function entirely (it read `node.unit === "bit"`/`node.length`, both gone from the field-definition dict).

```javascript
function buildFieldInputRow(node) {
  var tr = document.createElement("tr");
  [node.name, node.label || "", node.type, node.unit || ""].forEach(function (text) {
    var td = document.createElement("td");
    td.textContent = text;
    tr.appendChild(td);
  });
  var valueTd = document.createElement("td");
  var input = document.createElement("input");
  input.className = "form-control form-control-sm";
  input.dataset.fieldName = node.name;
  input.value = node.default == null ? "" : node.default;
  valueTd.appendChild(input);
  tr.appendChild(valueTd);
  return tr;
}
```

- [ ] **Step 3: Update `renderFieldsTable`'s header row and skip `skip_parse` fields**

Locate the header row markup (`<th>名称</th><th>类型</th><th>长度</th><th>说明</th><th>取值</th>`) and the `tbody` population loop; replace both:

```javascript
old: thead.innerHTML = "<tr><th>名称</th><th>类型</th><th>长度</th><th>说明</th><th>取值</th></tr>";
new: thead.innerHTML = "<tr><th>名称</th><th>字段名</th><th>类型</th><th>单位</th><th>取值</th></tr>";
```

```javascript
old: nodes.forEach(function (node) {
       if (node.kind === "field") tbody.appendChild(buildFieldInputRow(node));
     });
new: nodes.forEach(function (node) {
       if (node.kind === "field" && !node.skip_parse) tbody.appendChild(buildFieldInputRow(node));
     });
```

- [ ] **Step 4: Manual verification checkpoint**

No automated test covers this file. Verify visually in Task 11.

- [ ] **Step 5: Commit**

```bash
git add static/js/serialize.js
git commit -m "feat: show label/unit/default in serialize field table, hide skip_parse rows"
```

---

### Task 11: End-to-end manual verification

**Files:** none (verification only).

**Interfaces:** exercises the full stack built in Tasks 1-10 through the running Flask app.

- [ ] **Step 1: Run the full automated test suite**

Run: `pytest -v`
Expected: all tests pass (Tasks 1-6's suites plus any pre-existing untouched tests like `test_storage.py`'s other cases).

- [ ] **Step 2: Start the dev server**

Run: `python app.py` (or the project's existing run command — check `app.py`'s `if __name__ == "__main__":` block for the exact invocation) and open the app in a browser.

- [ ] **Step 3: Editor page walkthrough**

- Open the editor, load the `device_status_demo` config (now the only entry besides any the user previously created).
- Confirm the Header/Body tables render 3 and 8 rows respectively, with the new 12-column layout (name/label/type/scale/unit/exp/default/skip_parse/hidden/endian/repeat/desc).
- Add one ad-hoc field: set `skip_parse` checked, `hidden` unchecked, `default="9"`; add another field with `scale=0.1`; add a third field, click into its desc cell, add two `{key,value}` enum rows via "+ 添加枚举项", confirm they persist after collapsing/re-expanding.
- Save the config under a new slug (e.g. `manual_check`) and confirm no console errors.

- [ ] **Step 4: Serialize page walkthrough**

- Go to `/serialize`, select `device_status_demo`.
- Confirm the field table shows name/label/type/unit/取值 columns and no input row for any `skip_parse` field (none in this demo, so all 11 rows should render).
- Fill in values matching Task 5's `test_roundtrip_device_status_demo_config` (`flags=1, typeId=2, connId=3, protoId=100, year=2026, month=8, day=5, hour=12, minute=30, second=45, ms=500`), click "生成十六进制流", confirm a 22-byte hex string is produced (44 hex characters).

- [ ] **Step 5: Parse page walkthrough**

- Go to `/parse`, select `device_status_demo`, paste the hex string produced in Step 4.
- Confirm the result table shows the new columns (名称/字段名/位偏移/位长度/类型/原始HEX/解析值/说明) and that all field values match what was entered in Step 4.
- Load the `manual_check` config saved in Step 3 with a matching hex string; confirm the `hidden` field's row is absent from the display, and that the `skip_parse` field never appears at all.

- [ ] **Step 6: Excel import walkthrough**

- On the editor page, build a small `.xlsx` with columns `字段英文名`/`字段类型`/`大小端` and two rows, import it, confirm the Body table replaces with the imported rows and `endian` reflects the imported value.

- [ ] **Step 7: Report results**

No commit for this task (verification only) — report the outcome (pass/fail per step) back to the user.

---

## Self-Review

**Spec coverage:**
- 11 attributes, defaults, XML omit-default rules -> Task 1. ✓
- Built-in `uint4/8/16/32`/`int8/16/32` types, `int`/`string`/`bcd`/`hex` preserved -> Task 2. ✓
- `resolve_field_type` simplification, `endian` int->string, `skip_parse`/`hidden`/`scale`/`desc_text` in `_parse_field` -> Task 3. ✓
- `skip_parse` auto-fill from `default`, `scale` reversal in `_serialize_field` -> Task 4. ✓
- New `device_status_demo.xml`/`.meta.json`, old configs deleted, 22-byte end-to-end roundtrip -> Task 5. ✓
- Excel import 11-attribute aliases, `desc` unsupported (falls to `extra`) -> Task 6. ✓
- Editor tree table (11 columns, desc sub-editor, checkboxes, endian select) -> Task 7. ✓
- Editor type fallback list + Excel-import hint text -> Task 8. ✓
- Parse-page `label`/`desc_text`/`hidden` filter -> Task 9. ✓
- Serialize-page `label`/`unit`/`default` display, `skip_parse` row suppression -> Task 10. ✓
- End-to-end manual pass across all three pages -> Task 11. ✓
- YAGNI items from spec (no reserved-bit type, no `GroupNode`/`Protocol`/`TypeDef` changes, no config migration tool, exact-match-only `desc`) — none of the tasks above introduce any of these; confirmed absent by design throughout.

**Placeholder scan:** No "TBD"/"TODO"/"add appropriate handling" phrases in any task; every code step contains complete, runnable code; every XML/JSON fixture is fully spelled out (including the `device_status_demo.xml` byte layout and `.meta.json` contents).

**Type/signature consistency:** `FieldNode.__init__` signature (Task 1) is used identically across Tasks 2-6, 9, 10 test code and the design doc's attribute table. `resolve_field_type(field, type_defs) -> (base_type, bit_length, endian)` (3-tuple, Task 3) is consumed with the same 3-tuple unpack in Task 4's `_serialize_field`. `TreeTable.{renderSection, addColumn, removeColumn, cleanNode}` (Task 7) match the names Task 8's `editor.js` already calls (unchanged, verified not to need edits beyond the `TYPE_OPTIONS` line). Result-dict keys added in Task 3 (`label`, `hidden`, `desc_text`, `bit_length`) are exactly the keys Task 9's `parse.js` reads.
