"""Shared helpers for the bundle scripts."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

from ruamel.yaml import YAML

# OKF v0.3 §4 requires YAML 1.2 with the core schema. PyYAML implements
# YAML 1.1, where values such as yes, on or 010 parse differently.
_YAML = YAML(typ="safe", pure=True)
_YAML.version = (1, 2)

LINK_RE = re.compile(r"\[([^\]]*)\]\([^)\s]+\)")
TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[Tt ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2}))?$")

# Left out of the content hash: only the approvals themselves. status and
# stale_after count, so an agent cannot move a review date or set a retired
# rule back to stable without invalidating the approval.
HASH_EXCLUDED = {"verified"}

# Keys whose values OKF reads as timestamps (§5). A quoted string and a YAML
# timestamp with the same meaning hash the same.
TIME_KEYS = {"at", "stale_after", "last_modified", "from", "to"}


def split(path: Path) -> tuple[dict | None, str]:
    """Return (frontmatter, body). Frontmatter is None if the file has none."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---", 4)
    if end == -1:
        return None, text
    data = _YAML.load(text[4:end])
    body = text[end + 4:]
    return (data if isinstance(data, dict) else None), body


def canonical_time(value) -> str | None:
    """Return a timestamp as UTC 'YYYY-MM-DDTHH:MM:SSZ', or None if it is not one."""
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    elif isinstance(value, str) and TIME_RE.match(value.strip()):
        s = value.strip().replace("z", "Z").replace("t", "T")
        if len(s) == 10:
            s += "T00:00:00Z"
        dt = datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T"))
    else:
        return None
    dt = dt.astimezone(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%S.%fZ" if dt.microsecond else "%Y-%m-%dT%H:%M:%SZ"
    return dt.strftime(fmt)


def _plain(value, key: str | None = None):
    if key in TIME_KEYS:
        t = canonical_time(value)
        if t is not None:
            return t
    if isinstance(value, (datetime, date)):
        return canonical_time(value)
    if isinstance(value, dict):
        return {str(k): _plain(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def content_hash(path: Path) -> str:
    """SHA-256 over the rule's meaning: frontmatter without approvals, plus the body.

    Frontmatter: every key except verified, as JSON with sorted keys;
    timestamps in one canonical UTC form. Body: the text of inline links
    without their targets, trimmed, with line endings normalized and trailing
    whitespace removed per line. Link targets are left out so that moving
    files or exporting a public copy, which removes links to internal
    concepts, does not invalidate an approval. The cost: repointing a link to
    a different concept does not invalidate it either.
    """
    meta, body = split(path)
    kept = {k: v for k, v in (meta or {}).items() if k not in HASH_EXCLUDED}
    body = LINK_RE.sub(lambda m: m.group(1), body)
    normalized_body = "\n".join(line.rstrip() for line in body.strip().splitlines())
    payload = json.dumps(_plain(kept), sort_keys=True, ensure_ascii=False) + "\n---\n" + normalized_body
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()
