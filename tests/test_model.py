import pytest

from core.model import FieldNode, GroupNode, ModelError, Protocol, TypeDef


SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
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
</Protocol>""".encode("utf-8")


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


def test_field_from_dict_string_zero_is_falsy():
    # Regression test: plain bool("0") is True in Python, which previously
    # caused from_dict to silently invert skip_parse/hidden/endian when
    # given string "0" values (e.g. from JSON/form data).
    field = FieldNode.from_dict({
        "name": "a", "type": "uint8",
        "skip_parse": "0", "hidden": "0", "endian": "0",
    })
    assert field.skip_parse is False
    assert field.hidden is False
    assert field.endian == 0


def test_field_from_dict_truthy_variants_still_true():
    for skip_parse, hidden, endian in [
        ("1", "1", "1"),
        (1, 1, 1),
        (True, True, True),
    ]:
        field = FieldNode.from_dict({
            "name": "a", "type": "uint8",
            "skip_parse": skip_parse, "hidden": hidden, "endian": endian,
        })
        assert field.skip_parse is True
        assert field.hidden is True
        assert field.endian == 1


def test_field_from_dict_falsy_non_string_variants():
    field = FieldNode.from_dict({
        "name": "a", "type": "uint8",
        "skip_parse": 0, "hidden": False, "endian": 0,
    })
    assert field.skip_parse is False
    assert field.hidden is False
    assert field.endian == 0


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


def test_device_status_demo_config_field_layout():
    from core import storage

    proto = storage.load_config("device_status_demo")
    assert [f.name for f in proto.header] == ["flags", "typeId", "connId"]
    assert [f.type for f in proto.header] == ["uint32", "uint32", "uint8"]
    assert [f.name for f in proto.body] == [
        "protoId", "year", "month", "day", "hour", "minute", "second", "ms",
        "testBit1", "testBit2", "testBit3", "testBit4", "testUint24",
    ]
    assert [f.type for f in proto.body] == [
        "uint32", "uint16", "uint8", "uint8", "uint8", "uint8", "uint8", "uint16",
        "bit1", "bit2", "bit3", "bit4", "uint24",
    ]
    assert [t.name for t in proto.types] == ["bit1", "bit2", "bit3", "bit4", "uint24"]
    assert [t.bits for t in proto.types] == [1, 2, 3, 4, 24]
