"""Shared helpers for the bundle scripts."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

# OKF v0.3 §4 requires YAML 1.2 with the core schema. PyYAML implements
# YAML 1.1, where values such as yes, on, 010 or 1:20 parse as booleans or
# numbers. This loader keeps PyYAML but resolves plain scalars by the
# YAML 1.2 core schema. Timestamps stay, because OKF consumers must accept
# native timestamps (§5).


class Yaml12Loader(yaml.SafeLoader):
    pass


Yaml12Loader.yaml_implicit_resolvers = {
    first: [(tag, rx) for tag, rx in resolvers
            if tag not in ("tag:yaml.org,2002:bool", "tag:yaml.org,2002:int",
                           "tag:yaml.org,2002:float")]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
Yaml12Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))
Yaml12Loader.add_implicit_resolver(
    "tag:yaml.org,2002:int", re.compile(r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$"),
    list("-+0123456789"))
Yaml12Loader.add_implicit_resolver(
    "tag:yaml.org,2002:float",
    re.compile(r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?"
               r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$"),
    list("-+.0123456789"))


def _construct_int(loader, node):
    value = loader.construct_scalar(node)
    if value.startswith("0o"):
        return int(value[2:], 8)
    if value.startswith("0x"):
        return int(value[2:], 16)
    return int(value)


def _construct_bool(loader, node):
    return loader.construct_scalar(node).lower() == "true"


Yaml12Loader.add_constructor("tag:yaml.org,2002:int", _construct_int)
Yaml12Loader.add_constructor("tag:yaml.org,2002:bool", _construct_bool)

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
    data = yaml.load(text[4:end], Loader=Yaml12Loader)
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


# Token values a rule relies on. The values belong to the design system and
# stay out of the content hash. An approval records a fingerprint of the
# resolved values the approver saw (x-brand-token-seen), so a later change of
# value flags the rule for a re-read without voiding the approval.

ALIAS_RE = re.compile(r"^\{([^{}]+)\}$")


def flatten_tokens(node: dict, prefix: str = "") -> dict[str, dict]:
    """Return {dotted.path: token} for every object that has $value."""
    out: dict[str, dict] = {}
    for key, value in node.items():
        if key.startswith("$") or not isinstance(value, dict):
            continue
        path = f"{prefix}.{key}" if prefix else key
        if "$value" in value:
            out[path] = value
        else:
            out.update(flatten_tokens(value, path))
    return out


def find_bundle_root(path: Path) -> Path | None:
    """Return the nearest folder above path whose index.md names a token file."""
    for folder in path.resolve().parents:
        index = folder / "index.md"
        if index.exists():
            meta, _ = split(index)
            if meta and meta.get("x-brand-tokens"):
                return folder
    return None


def load_tokens(root: Path) -> dict[str, dict]:
    meta, _ = split(root / "index.md")
    ref = (meta or {}).get("x-brand-tokens")
    if not ref:
        return {}
    return flatten_tokens(json.loads((root / str(ref)).read_text(encoding="utf-8")))


def resolve_token(tokens: dict[str, dict], path: str, seen: tuple = ()):
    """Follow {alias} references to the final $value, or None if it does not resolve."""
    token = tokens.get(path)
    if token is None or path in seen:
        return None
    value = token.get("$value")
    match = ALIAS_RE.match(value) if isinstance(value, str) else None
    if match:
        return resolve_token(tokens, match.group(1), seen + (path,))
    return value


def token_paths(meta: dict) -> list[str]:
    """The tokens a rule relies on: x-brand-token plus x-brand-token-depends."""
    paths = []
    if meta.get("x-brand-token"):
        paths.append(str(meta["x-brand-token"]))
    depends = meta.get("x-brand-token-depends") or []
    if isinstance(depends, str):
        depends = [depends]
    paths += [str(d) for d in depends if d]
    return sorted(set(paths))


def token_fingerprint(meta: dict, tokens: dict[str, dict]) -> str | None:
    """SHA-256 over the resolved values of the tokens a rule relies on, or None if it uses none."""
    paths = token_paths(meta)
    if not paths:
        return None
    values = {path: resolve_token(tokens, path) for path in paths}
    payload = json.dumps(values, sort_keys=True, ensure_ascii=False)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()
