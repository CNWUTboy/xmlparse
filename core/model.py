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


def _coerce_bool(value, default=False):
    """Coerce dict-sourced values (bool/int/str) into a proper bool.

    Mirrors from_xml_element's string-comparison approach: for strings,
    only "0"/"false"/"False"/"" (etc.) count as falsy so that the string
    "0" does not become truthy via plain bool("0").
    """
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false")
    return bool(value)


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
            skip_parse=_coerce_bool(d.get("skip_parse", False)),
            hidden=_coerce_bool(d.get("hidden", False)),
            endian=1 if _coerce_bool(d.get("endian", True)) else 0,
            desc=desc, extra=d.get("extra") or {},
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
