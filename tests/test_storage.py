import pytest

from core import storage
from core.model import FieldNode, Protocol


@pytest.fixture(autouse=True)
def isolated_config_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "CONFIG_DIR", str(tmp_path))
    yield tmp_path


def _proto(name="demo"):
    return Protocol(name=name, body=[FieldNode("a", "hex", 1)])


def test_save_new_config_generates_slug_from_name():
    slug = storage.save_config(_proto("demo protocol"))
    assert slug == "demo-protocol"
    assert storage.config_exists(slug)


def test_save_new_config_deduplicates_slug():
    slug1 = storage.save_config(_proto("demo"))
    slug2 = storage.save_config(_proto("demo"))
    assert slug1 == "demo"
    assert slug2 == "demo-2"


def test_save_with_explicit_slug_updates_existing():
    slug = storage.save_config(_proto("demo"))
    meta_before = storage._read_meta(slug)
    storage.save_config(_proto("demo renamed"), slug=slug)
    meta_after = storage._read_meta(slug)
    assert meta_after["name"] == "demo renamed"
    assert meta_after["created_at"] == meta_before["created_at"]


def test_load_config_roundtrip():
    slug = storage.save_config(_proto("demo"))
    loaded = storage.load_config(slug)
    assert loaded.name == "demo"
    assert loaded.body[0].name == "a"


def test_load_missing_config_raises():
    with pytest.raises(storage.StorageError):
        storage.load_config("does-not-exist")


def test_list_configs_returns_metadata():
    storage.save_config(_proto("first"))
    storage.save_config(_proto("second"))
    configs = storage.list_configs()
    slugs = {c["slug"] for c in configs}
    assert slugs == {"first", "second"}


def test_delete_config_removes_files():
    slug = storage.save_config(_proto("demo"))
    storage.delete_config(slug)
    assert not storage.config_exists(slug)
    with pytest.raises(storage.StorageError):
        storage.delete_config(slug)
