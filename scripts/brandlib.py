"""Shared helpers for the bundle scripts."""

from __future__ import annotations

import hashlib
import json
import math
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

# Because: a reason. If it stops holding, the rule may be stricter than it
# needs to be (warning). Requires: a requirement. If it breaks, the check fails.
CONDITION_KEYS = ("x-brand-token-because", "x-brand-token-requires")
PRIMITIVE_GROUPS = {"primitive"}


class TokenError(ValueError):
    """Invalid or ambiguous token data."""


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise TokenError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def read_token_json(path: Path) -> dict:
    def invalid_constant(value):
        raise TokenError(f"non-finite JSON number {value}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs,
                          parse_constant=invalid_constant)
    except (OSError, ValueError, RecursionError) as exc:
        raise TokenError(str(exc)) from exc
    if not isinstance(data, dict):
        raise TokenError("token file must be a JSON object")
    return data


def flatten_tokens(node: dict, prefix: str = "", inherited_type=None) -> dict[str, dict]:
    """Return {dotted.path: token}.

    A group's $type is kept apart as $group-type, because an alias takes the
    type of its target before the type of its group (DTCG 2025.10, 5.2.2).
    A group that uses $extends or $ref is kept as an entry that does not resolve.
    """
    out = {}
    group_type = node.get("$type", inherited_type)
    for key in ("$extends", "$ref"):
        if key in node:
            out[prefix or "(root)"] = {"$unsupported": key}
    for key, value in node.items():
        if (key.startswith("$") and key != "$root") or not isinstance(value, dict):
            continue
        if not key or "." in key or "{" in key or "}" in key:
            raise TokenError(f"ambiguous token/group name {key!r}")
        path = f"{prefix}.{key}" if prefix else key
        if "$value" in value:
            out[path] = {**value, "$group-type": group_type}
        else:
            out.update(flatten_tokens(value, path, group_type))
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
    """Read the token file that index.md names, or raise TokenError."""
    meta, _ = split(root / "index.md") if (root / "index.md").exists() else (None, "")
    ref = (meta or {}).get("x-brand-tokens")
    if not ref:
        raise TokenError("index.md has no x-brand-tokens key")
    path = (root / str(ref)).resolve()
    if root.resolve() not in path.parents:
        raise TokenError(f"x-brand-tokens points outside the bundle: {ref}")
    try:
        return flatten_tokens(read_token_json(path))
    except (TokenError, RecursionError) as exc:
        raise TokenError(f"{path.name}: {exc}") from exc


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


def conditions(meta: dict, key: str) -> list:
    raw = meta.get(key, [])
    return raw if isinstance(raw, list) else [raw]


def token_paths(meta: dict) -> list[str]:
    """The tokens a rule relies on: its token, its depends list and its conditions."""
    depends = meta.get("x-brand-token-depends")
    paths = [meta.get("x-brand-token")] + (depends if isinstance(depends, list) else [depends])
    for key in CONDITION_KEYS:
        for cond in conditions(meta, key):
            pair = cond.get("contrast") if isinstance(cond, dict) else None
            paths += pair if isinstance(pair, list) else []
    return sorted({p for p in paths if isinstance(p, str) and p})


def legacy_token_fingerprint(meta: dict, tokens: dict[str, dict]) -> str | None:
    """SHA-256 over the resolved values of the tokens a rule relies on, or None if it uses none."""
    paths = token_paths(meta)
    if not paths:
        return None
    values = {path: resolve_token(tokens, path) for path in paths}
    payload = json.dumps(values, sort_keys=True, ensure_ascii=False)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


TOKEN_FINGERPRINT_PREFIX = "v2:sha256:"
HEX_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")

# Types of the fields of composite tokens. Other composite types carry the type
# of a nested alias in the fingerprint instead of checking it.
FIELD_TYPES = {
    "shadow": {"color": "color", "offsetX": "dimension", "offsetY": "dimension",
               "blur": "dimension", "spread": "dimension"},
    "border": {"color": "color", "width": "dimension", "style": "strokeStyle"},
    "gradient": {"color": "color", "position": "number"},
}


def canonical_hex(value: str) -> str:
    """#ABC, #aabbcc and #aabbccff are one colour."""
    digits = value[1:].lower()
    if len(digits) < 6:
        digits = "".join(c * 2 for c in digits)
    return "#" + (digits[:6] if digits[6:] == "ff" else digits)


class TokenResolver:
    """Resolve whole and nested aliases; reject ambiguous graphs.

    This is not a full external token-format validator. Only hex values of
    the color type are normalized, never other strings.
    """
    def __init__(self, tokens):
        self.tokens = tokens
        self.cache = {}

    def resolve(self, path, active=()):
        if path in active:
            raise TokenError("alias cycle: " + " -> ".join((*active, path)))
        if path in self.cache:
            return self.cache[path]
        if path not in self.tokens:
            raise TokenError(f"missing token {{{path}}}")
        node = self.tokens[path]
        if "$unsupported" in node:
            raise TokenError(f"{path}: {node['$unsupported']} is not supported")
        if not isinstance(node.get("$extensions", {}), dict):
            raise TokenError(f"{path}: $extensions must be an object")
        typ = node.get("$type")
        if typ is not None and (not isinstance(typ, str) or not typ):
            raise TokenError(f"{path}: invalid $type")
        value = node["$value"]
        active = (*active, path)
        alias = ALIAS_RE.fullmatch(value) if isinstance(value, str) else None
        if alias:
            target = self.resolve(alias.group(1), active)
            if typ is not None and typ != target["type"]:
                raise TokenError(f"{path}: alias type {typ!r} conflicts with {target['type']!r}")
            result = target
        else:
            typ = node.get("$group-type") if typ is None else typ
            if not isinstance(typ, str) or not typ:
                raise TokenError(f"{path}: no effective $type")
            result = {"type": typ, "value": self._value(value, active, typ)}
        self.cache[path] = result
        return result

    def _value(self, value, active, expected=None):
        if isinstance(value, str):
            match = ALIAS_RE.fullmatch(value)
            if match:
                target = self.resolve(match.group(1), active)
                if expected is not None and expected != target["type"]:
                    raise TokenError(f"{active[-1]}: nested alias type {target['type']!r}, expected {expected!r}")
                # For unknown composite fields carry the child type as well; do not
                # claim alias/inlining equivalence without a field type contract.
                return target["value"] if expected else {"$resolved-alias": target}
            if expected == "color" and HEX_COLOR.fullmatch(value):
                return canonical_hex(value)
            return value
        if isinstance(value, float) and not math.isfinite(value):
            raise TokenError(f"{active[-1]}: non-finite numeric value")
        if value is None:
            raise TokenError(f"{active[-1]}: null token value")
        if isinstance(value, list):
            return [self._value(v, active, expected if expected in FIELD_TYPES else None) for v in value]
        if isinstance(value, dict):
            if "$ref" in value:
                raise TokenError(f"{active[-1]}: $ref is not supported; use a {{token.path}} alias")
            if "$resolved-alias" in value:
                raise TokenError(f"{active[-1]}: reserved internal key $resolved-alias")
            field_types = FIELD_TYPES.get(expected, {})
            return {k: self._value(v, active, field_types.get(k)) for k, v in value.items()}
        return value

    def problems(self) -> dict[str, str]:
        """Return {path: reason} for every token that does not resolve."""
        out = {}
        for path in sorted(self.tokens):
            try:
                self.resolve(path)
            except RecursionError:
                out[path] = "nested too deeply"
            except TokenError as exc:
                out[path] = str(exc)
        return out


def token_fingerprint(meta: dict, tokens: dict[str, dict], resolver=None) -> str | None:
    paths = token_paths(meta)
    if not paths:
        return None
    resolver = resolver or TokenResolver(tokens)
    values = {path: resolver.resolve(path) for path in paths}
    payload = json.dumps(values, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return TOKEN_FINGERPRINT_PREFIX + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def contrast(resolver: TokenResolver, first: str, second: str) -> float:
    """WCAG 2 contrast ratio of two opaque hex colours."""
    lums = []
    for path in (first, second):
        token = resolver.resolve(path)
        value = token["value"]
        if token["type"] != "color" or not re.fullmatch(r"#[0-9a-f]{6}", str(value)):
            raise TokenError(f"{path} is not an opaque hex colour")
        rgb = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        rgb = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        lums.append(0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2])
    return (max(lums) + 0.05) / (min(lums) + 0.05)


def malformed_fields(meta: dict) -> list[str]:
    """Token fields of a rule that do not have the expected form."""
    out = []
    if not isinstance(meta.get("x-brand-token", ""), (str, type(None))):
        out.append("x-brand-token must be a token path")
    depends = meta.get("x-brand-token-depends")
    if not (depends is None or isinstance(depends, str)
            or isinstance(depends, list) and all(isinstance(d, str) and d for d in depends)):
        out.append("x-brand-token-depends must be a list of token paths")
    for key in CONDITION_KEYS:
        for cond in conditions(meta, key):
            limits = [k for k in ("below", "at-least") if isinstance(cond, dict) and k in cond]
            limit = cond[limits[0]] if len(limits) == 1 else None
            pair = cond.get("contrast") if isinstance(cond, dict) else None
            if not (limit is not None and set(cond) == {"contrast", limits[0]}
                    and isinstance(pair, list) and len(pair) == 2
                    and all(isinstance(p, str) and p for p in pair) and pair[0] != pair[1]
                    and type(limit) in (int, float) and 1 < limit <= 21):
                out.append(f"{key} {cond!r} is malformed; write {{ contrast: [token, token], "
                           "below or at-least: ratio } with two tokens and a ratio above 1 and up to 21")
    return out


def bad_references(meta: dict, tokens: dict[str, dict]) -> list[str]:
    """Token paths of a rule that do not exist or are not semantic tokens."""
    out = []
    for path in token_paths(meta):
        key = "x-brand-token" if path == meta.get("x-brand-token") else "x-brand-token-depends or condition"
        if path not in tokens:
            out.append(f"{key} {path!r} does not exist in the token file")
        elif path.split(".")[0] in PRIMITIVE_GROUPS:
            out.append(f"{key} {path!r} is a primitive; point at a semantic token")
    return out


def broken_conditions(meta: dict, resolver: TokenResolver, key: str) -> list[str]:
    """Well-formed conditions under key that do not hold or cannot be evaluated."""
    out = []
    for cond in conditions(meta, key):
        first, second = cond["contrast"]
        kind = "below" if "below" in cond else "at-least"
        try:
            ratio = contrast(resolver, first, second)
        except TokenError as exc:
            out.append(f"cannot be evaluated: {exc}")
            continue
        if not (ratio < cond[kind] if kind == "below" else ratio >= cond[kind]):
            out.append(f"does not hold: contrast of {first} and {second} is {ratio:.2f}, stated {kind} {cond[kind]:g}")
    return out
