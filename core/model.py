"""Protocol field dictionary model: XML <-> internal tree <-> JSON dict."""
import xml.etree.ElementTree as ET

FIELD_CORE_ATTRS = ("name", "type", "length", "unit", "endian", "desc")
GROUP_CORE_ATTRS = ("name", "repeat", "desc")
TYPEDEF_CORE_ATTRS = ("name", "base", "bits", "endian", "desc")

VALID_UNITS = ("byte", "bit")


class ModelError(ValueError):
    pass


class FieldNode(object):
    kind = "field"

    def __init__(self, name, type, length, endian="", desc="", extra=None, unit="", visible=True):
        self.name = name
        self.type = type
        self.length = length
        self.unit = unit or "byte"
        self.endian = endian
        self.desc = desc
        self.extra = dict(extra) if extra else {}
        self.visible = visible
        if self.unit not in VALID_UNITS:
            raise ModelError(
                "字段 %s 的 unit 必须是 byte 或 bit，实际为 %r" % (name, self.unit)
            )

    def to_dict(self):
        d = {
            "kind": self.kind,
            "name": self.name,
            "type": self.type,
            "length": self.length,
            "unit": self.unit,
            "endian": self.endian,
            "desc": self.desc,
            "visible": self.visible,
            "extra": dict(self.extra),
        }
        return d

    @classmethod
    def from_dict(cls, d):
        name = d.get("name") or ""
        if not name:
            raise ModelError("字段 name 不能为空")
        length = d.get("length", 0)
        try:
            length = int(length)
        except (TypeError, ValueError):
            raise ModelError("字段 %s 的 length 必须是整数" % name)
        return cls(
            name=name,
            type=d.get("type") or "hex",
            length=length,
            unit=d.get("unit") or "byte",
            endian=d.get("endian") or "",
            desc=d.get("desc") or "",
            extra=d.get("extra") or {},
            visible=bool(d.get("visible", True)),
        )

    def to_xml_element(self):
        el = ET.Element("Field")
        el.set("name", self.name)
        el.set("type", self.type)
        el.set("length", str(self.length))
        if self.unit and self.unit != "byte":
            el.set("unit", self.unit)
        if self.endian:
            el.set("endian", self.endian)
        if self.desc:
            el.set("desc", self.desc)
        if not self.visible:
            el.set("visible", "false")
        for k, v in self.extra.items():
            el.set(k, v)
        return el

    @classmethod
    def from_xml_element(cls, el):
        attrib = dict(el.attrib)
        name = attrib.pop("name", "")
        if not name:
            raise ModelError("<Field> 缺少 name 属性")
        length_raw = attrib.pop("length", None)
        if length_raw is None:
            length = 0
        else:
            try:
                length = int(length_raw)
            except ValueError:
                raise ModelError("字段 %s 的 length 不是合法整数: %r" % (name, length_raw))
        type_ = attrib.pop("type", "hex")
        unit = attrib.pop("unit", "")
        endian = attrib.pop("endian", "")
        desc = attrib.pop("desc", "")
        visible = attrib.pop("visible", "true").strip().lower() not in ("false", "0", "")
        return cls(
            name=name, type=type_, length=length, unit=unit,
            endian=endian, desc=desc, extra=attrib, visible=visible,
        )


class GroupNode(object):
    kind = "group"

    def __init__(self, name, repeat, desc="", children=None, extra=None):
        self.name = name
        self.repeat = repeat
        self.desc = desc
        self.children = list(children) if children else []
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
        repeat = str(d.get("repeat") or "1")
        _validate_repeat(name, repeat)
        children = [_node_from_dict(c) for c in d.get("children") or []]
        return cls(
            name=name,
            repeat=repeat,
            desc=d.get("desc") or "",
            children=children,
            extra=d.get("extra") or {},
        )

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
        repeat = attrib.pop("repeat", None)
        if repeat is None:
            raise ModelError("分组 %s 缺少 repeat 属性" % name)
        _validate_repeat(name, repeat)
        desc = attrib.pop("desc", "")
        children = [_node_from_xml_element(child_el) for child_el in el]
        return cls(name=name, repeat=repeat, desc=desc, children=children, extra=attrib)


class TypeDef(object):
    """Config-level custom type: gives a type name a fixed bit width (and
    optionally a default endian) without touching Python code. Fields
    reference it by name via their `type` attribute; see
    stream_parser._resolve_field_type for how it's applied."""

    def __init__(self, name, base, bits=None, endian="", desc=""):
        self.name = name
        self.base = base
        self.bits = bits
        self.endian = endian
        self.desc = desc

    def to_dict(self):
        return {
            "name": self.name,
            "base": self.base,
            "bits": self.bits,
            "endian": self.endian,
            "desc": self.desc,
        }

    @classmethod
    def from_dict(cls, d):
        name = d.get("name") or ""
        if not name:
            raise ModelError("自定义类型 name 不能为空")
        base = d.get("base") or ""
        if not base:
            raise ModelError("自定义类型 %s 缺少 base" % name)
        bits = d.get("bits")
        if bits is not None and bits != "":
            try:
                bits = int(bits)
            except (TypeError, ValueError):
                raise ModelError("自定义类型 %s 的 bits 必须是整数" % name)
        else:
            bits = None
        return cls(name=name, base=base, bits=bits, endian=d.get("endian") or "", desc=d.get("desc") or "")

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
        attrib = dict(el.attrib)
        name = attrib.pop("name", "")
        if not name:
            raise ModelError("<TypeDef> 缺少 name 属性")
        base = attrib.pop("base", "")
        if not base:
            raise ModelError("自定义类型 %s 缺少 base 属性" % name)
        bits_raw = attrib.pop("bits", None)
        if bits_raw is None or bits_raw == "":
            bits = None
        else:
            try:
                bits = int(bits_raw)
            except ValueError:
                raise ModelError("自定义类型 %s 的 bits 不是合法整数: %r" % (name, bits_raw))
        endian = attrib.pop("endian", "")
        desc = attrib.pop("desc", "")
        return cls(name=name, base=base, bits=bits, endian=endian, desc=desc)


def _validate_repeat(name, repeat):
    if repeat.startswith("ref:"):
        if not repeat[4:]:
            raise ModelError("分组 %s 的 repeat 引用字段名不能为空" % name)
        return
    try:
        int(repeat)
    except ValueError:
        raise ModelError(
            "分组 %s 的 repeat 必须是整数或 ref:字段名，实际为 %r" % (name, repeat)
        )


def _node_from_dict(d):
    kind = d.get("kind")
    if kind == "field":
        return FieldNode.from_dict(d)
    if kind == "group":
        return GroupNode.from_dict(d)
    raise ModelError("未知节点类型: %r" % kind)


def _node_from_xml_element(el):
    if el.tag == "Field":
        return FieldNode.from_xml_element(el)
    if el.tag == "Group":
        return GroupNode.from_xml_element(el)
    raise ModelError("未知 XML 元素: <%s>" % el.tag)


class Protocol(object):
    def __init__(self, name="", version="", desc="", header=None, body=None, types=None):
        self.name = name
        self.version = version
        self.desc = desc
        self.header = list(header) if header else []
        self.body = list(body) if body else []
        self.types = list(types) if types else []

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
            name=d.get("name") or "",
            version=d.get("version") or "",
            desc=d.get("desc") or "",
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
            for typedef in self.types:
                types_el.append(typedef.to_xml_element())
        header_el = ET.SubElement(root, "Header")
        for node in self.header:
            header_el.append(node.to_xml_element())
        body_el = ET.SubElement(root, "Body")
        for node in self.body:
            body_el.append(node.to_xml_element())
        _indent(root)
        return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")

    @classmethod
    def from_xml_bytes(cls, xml_bytes):
        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError as e:
            raise ModelError("XML 格式错误: %s" % e)
        if root.tag != "Protocol":
            raise ModelError("根元素必须是 <Protocol>，实际为 <%s>" % root.tag)
        types_el = root.find("Types")
        header_el = root.find("Header")
        body_el = root.find("Body")
        types = [TypeDef.from_xml_element(el) for el in types_el] if types_el is not None else []
        header = [_node_from_xml_element(el) for el in header_el] if header_el is not None else []
        body = [_node_from_xml_element(el) for el in body_el] if body_el is not None else []
        return cls(
            name=root.get("name", ""),
            version=root.get("version", ""),
            desc=root.get("desc", ""),
            types=types,
            header=header,
            body=body,
        )


def _indent(elem, level=0):
    """In-place pretty-print indent for ElementTree (Python 3.6 has no built-in)."""
    i = "\n" + level * "  "
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = i + "  "
        for child in elem:
            _indent(child, level + 1)
            if not child.tail or not child.tail.strip():
                child.tail = i + "  "
        if not elem[-1].tail or not elem[-1].tail.strip():
            elem[-1].tail = i
    else:
        if level and (not elem.tail or not elem.tail.strip()):
            elem.tail = i
