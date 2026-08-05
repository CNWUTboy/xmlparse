import pytest

from core.model import FieldNode, GroupNode, ModelError, Protocol, TypeDef


SAMPLE_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<Protocol name="demo" version="1.0" desc="demo proto">
  <Types>
    <TypeDef name="u4" base="int" bits="4" desc="4-bit uint"/>
    <TypeDef name="u16le" base="int" bits="16" endian="little"/>
  </Types>
  <Header>
    <Field name="msgType" type="int" length="2" endian="big" desc="type" owner="teamA"/>
  </Header>
  <Body>
    <Field name="account" type="string" length="4" desc="acct"/>
    <Group name="items" repeat="ref:itemCount" desc="items">
      <Field name="code" type="string" length="2"/>
      <Field name="amt" type="bcd" length="1"/>
    </Group>
  </Body>
</Protocol>"""


def test_parse_xml_preserves_extra_attrs():
    proto = Protocol.from_xml_bytes(SAMPLE_XML)
    assert proto.name == "demo"
    header_field = proto.header[0]
    assert isinstance(header_field, FieldNode)
    assert header_field.extra == {"owner": "teamA"}

    group = proto.body[1]
    assert isinstance(group, GroupNode)
    assert group.repeat == "ref:itemCount"
    assert len(group.children) == 2

    assert len(proto.types) == 2
    assert proto.types[0].name == "u4"
    assert proto.types[0].base == "int"
    assert proto.types[0].bits == 4
    assert proto.types[1].endian == "little"


def test_xml_roundtrip_via_dict():
    proto = Protocol.from_xml_bytes(SAMPLE_XML)
    d = proto.to_dict()
    proto2 = Protocol.from_dict(d)
    xml2 = proto2.to_xml_bytes()
    proto3 = Protocol.from_xml_bytes(xml2)
    assert proto3.to_dict() == d


def test_field_missing_length_defaults_to_zero():
    proto = Protocol.from_xml_bytes(
        b'<Protocol name="x"><Header><Field name="a" type="int"/></Header><Body/></Protocol>'
    )
    field = proto.header[0]
    assert field.length == 0
    assert field.unit == "byte"


def test_field_unit_roundtrip():
    proto = Protocol.from_xml_bytes(
        b'<Protocol name="x"><Header>'
        b'<Field name="a" type="int" length="4" unit="bit"/>'
        b"</Header><Body/></Protocol>"
    )
    field = proto.header[0]
    assert field.unit == "bit"
    assert field.length == 4
    xml = proto.to_xml_bytes()
    assert b'unit="bit"' in xml


def test_field_invalid_unit_raises():
    with pytest.raises(ModelError):
        FieldNode.from_dict({"name": "a", "type": "int", "length": 4, "unit": "nibble"})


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
            b'<Group name="g" repeat="not-a-number"><Field name="a" type="hex" length="1"/></Group>'
            b"</Body></Protocol>"
        )


def test_field_from_dict_requires_name():
    with pytest.raises(ModelError):
        FieldNode.from_dict({"type": "int", "length": 1})


def test_group_ref_repeat_with_empty_name_raises():
    with pytest.raises(ModelError):
        GroupNode.from_dict({"name": "g", "repeat": "ref:", "children": []})


def test_field_visible_defaults_true():
    proto = Protocol.from_xml_bytes(
        b'<Protocol name="x"><Header><Field name="a" type="int" length="1"/></Header><Body/></Protocol>'
    )
    assert proto.header[0].visible is True


def test_field_visible_false_roundtrip():
    proto = Protocol.from_xml_bytes(
        b'<Protocol name="x"><Header>'
        b'<Field name="a" type="int" length="1" visible="false"/>'
        b"</Header><Body/></Protocol>"
    )
    field = proto.header[0]
    assert field.visible is False
    xml = proto.to_xml_bytes()
    assert b'visible="false"' in xml


def test_field_visible_true_omitted_from_xml():
    proto = Protocol(name="x", header=[FieldNode("a", "int", 1, visible=True)])
    xml = proto.to_xml_bytes()
    assert b"visible" not in xml


def test_field_visible_false_from_dict():
    field = FieldNode.from_dict({"name": "a", "type": "int", "length": 1, "visible": False})
    assert field.visible is False


def test_trade_msg_demo_config_field_layout():
    from core import storage

    proto = storage.load_config("trade_msg_demo")

    def total_bits(fields):
        return sum(f.length if f.unit == "bit" else f.length * 8 for f in fields)

    assert len(proto.header) == 4
    assert total_bits(proto.header) == 16
    assert len(proto.body) == 9
    assert total_bits(proto.body) == 96
