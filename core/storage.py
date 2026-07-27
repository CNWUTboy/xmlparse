"""Filesystem-backed CRUD for saved protocol XML configs.

Each config is stored as data/configs/<slug>.xml plus a sidecar
data/configs/<slug>.meta.json (name, desc, created_at, updated_at).
No database needed for a single-user/small-team internal tool.
"""
import json
import os
import re
import datetime

from core.model import Protocol

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(BASE_DIR, "data", "configs")

_SLUG_RE = re.compile(r"[^a-zA-Z0-9_\-]+")


class StorageError(ValueError):
    pass


def _ensure_dir():
    if not os.path.isdir(CONFIG_DIR):
        os.makedirs(CONFIG_DIR)


def _slugify(name):
    slug = _SLUG_RE.sub("-", name or "").strip("-").lower()
    return slug or "config"


def _xml_path(slug):
    return os.path.join(CONFIG_DIR, slug + ".xml")


def _meta_path(slug):
    return os.path.join(CONFIG_DIR, slug + ".meta.json")


def config_exists(slug):
    return os.path.isfile(_xml_path(slug))


def _unique_slug(base):
    _ensure_dir()
    slug = base
    n = 2
    while config_exists(slug):
        slug = "%s-%d" % (base, n)
        n += 1
    return slug


def list_configs():
    _ensure_dir()
    result = []
    for fname in os.listdir(CONFIG_DIR):
        if not fname.endswith(".meta.json"):
            continue
        slug = fname[: -len(".meta.json")]
        meta = _read_meta(slug)
        meta["slug"] = slug
        result.append(meta)
    result.sort(key=lambda m: m.get("updated_at", ""), reverse=True)
    return result


def _read_meta(slug):
    path = _meta_path(slug)
    if not os.path.isfile(path):
        return {"name": slug, "desc": "", "created_at": "", "updated_at": ""}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_config(protocol, slug=None, desc=None):
    """Create (slug=None) or update (slug given) a saved config. Returns the slug used."""
    _ensure_dir()
    now = datetime.datetime.utcnow().isoformat()
    if slug and config_exists(slug):
        meta = _read_meta(slug)
        meta["name"] = protocol.name or meta.get("name", slug)
        meta["desc"] = protocol.desc if desc is None else desc
        meta["updated_at"] = now
    else:
        slug = _unique_slug(_slugify(slug or protocol.name))
        meta = {
            "name": protocol.name or slug,
            "desc": protocol.desc if desc is None else desc,
            "created_at": now,
            "updated_at": now,
        }
    with open(_xml_path(slug), "wb") as f:
        f.write(protocol.to_xml_bytes())
    with open(_meta_path(slug), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return slug


def load_config(slug):
    path = _xml_path(slug)
    if not os.path.isfile(path):
        raise StorageError("配置不存在: %r" % slug)
    with open(path, "rb") as f:
        return Protocol.from_xml_bytes(f.read())


def delete_config(slug):
    if not config_exists(slug):
        raise StorageError("配置不存在: %r" % slug)
    os.remove(_xml_path(slug))
    if os.path.isfile(_meta_path(slug)):
        os.remove(_meta_path(slug))
