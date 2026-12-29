#!/usr/bin/env python3
"""Check that a brand bundle, its rules and its token file agree.

Errors (exit 1):
  - an approved rule whose content no longer matches the hash stored in its
    latest approval (x-brand-hash in verified): the text or fields changed
    after approval. The fields include status and stale_after, so a moved
    review date or a retired rule set back to stable also fails. The last
    approved version in Git applies until someone approves again with
    scripts/approve.py.
  - an approved rule whose generated date is newer than its latest approval
  - an x-brand-token that does not resolve, or points at a primitive
  - a token file that is not unambiguous JSON, or a token that does not
    resolve: missing target, alias cycle, conflicting $type, null or
    non-finite value, also inside composite values
  - a condition that is malformed, and an x-brand-token-requires condition
    that does not hold
  - an x-brand-rule-type, x-brand-knowledge or x-brand-visibility value
    outside its vocabulary
  - derived knowledge (x-brand-knowledge: derived) that carries a rule type
  - an x-brand-owner that is not a human: or team: actor
  - an x-brand-approvers in index.md that is not a list of human: or
    process: actors

Warnings (exit 0, or 1 with --strict):
  - an approval without x-brand-hash: it is not bound to the content, so a
    later change cannot be detected
  - a stable rule that was never approved
  - a retired (deprecated) concept whose retirement was never approved
  - a draft that carries earlier approvals: an approved rule may have been
    set back to draft and changed
  - a public semantic token that no brand term points at
  - an approved rule whose token values changed since approval: the
    fingerprint of the resolved values in x-brand-token-seen no longer
    matches. The value belongs to the design system; the rule needs a re-read
  - an x-brand-token-because condition that no longer holds: the rule may be
    stricter than it needs to be. It stays in use and gets a re-read;
    --strict fails on it, and approve.py refuses to approve the rule again
    until the reason is corrected
  - an approval with an earlier fingerprint, which does not cover types and
    nested aliases
  - an approved rule that points at tokens but whose approval does not
    record their values (no x-brand-token-seen)
  - a latest approval by a person who is neither the owner of the rule, the
    owner of the bundle, nor listed in x-brand-approvers in index.md; or by
    a process that is not listed there
  - approvals that could not be compared with a name, because index.md has
    no x-brand-owner, or because the owner is a team and there is no list
  - approved rules without an owner in CODEOWNERS (command line only). Needs
    a .git or .github folder in the bundle or above it; skipped otherwise

What this check cannot know: who actually ran approve.py, whether branch
protection on GitHub requires the review CODEOWNERS asks for, and whether the
text of a rule relies on a token it does not list. Token values belong to
the design system and are not part of a rule's approval; a changed value
gives a warning, not an error. Anyone who can edit the files can also
re-approve them. Restrict that with CODEOWNERS and branch protection.

Usage:
    check_bundle.py BUNDLE_ROOT [--strict]

The rule types follow the Brand Infrastructure Report 2026, Table 9.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from brandlib import (PRIMITIVE_GROUPS, TOKEN_FINGERPRINT_PREFIX, TokenError, TokenResolver,  # noqa: E402
                          bad_references, broken_conditions, content_hash, legacy_token_fingerprint,
                          load_tokens, malformed_fields, split, token_fingerprint, token_paths)
except ImportError:
    print("check_bundle.py needs PyYAML: pip install pyyaml", file=sys.stderr)
    sys.exit(2)

VOCAB = {
    "x-brand-rule-type": {"limit", "default", "principle", "preference"},
    "x-brand-knowledge": {"strategic", "implementation", "derived"},
    "x-brand-visibility": {"public", "internal", "restricted"},
}
OWNER_RE = re.compile(r"^(human|team):\S+$")
APPROVER_RE = re.compile(r"^(human|process):\S+$")
RESERVED = {"index.md", "log.md"}
# GitHub uses the first of these it finds.
CODEOWNERS_PATHS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")


def parse_time(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def events(meta: dict) -> list[dict]:
    raw = meta.get("verified") or []
    if isinstance(raw, dict):
        raw = [raw]
    return [e for e in raw if isinstance(e, dict) and e.get("by") and parse_time(e.get("at"))]


def approver_known(by: str, owners: list, approvers: list[str]) -> bool | None:
    """True if the bundle names this approver, False if not, None if it cannot tell.

    The name is self-declared, so this finds mistakes and careless forgeries.
    It does not prove who approved, and it does not say who may approve what.
    """
    if by in approvers:
        return True
    if by.startswith("process:"):
        return False
    known = {str(o) for o in owners if o}
    if by in known:
        return True
    # Who belongs to a team is not in the bundle. Only a list settles it.
    if not approvers and (not known or any(k.startswith("team:") for k in known)):
        return None
    return False


def codeowners_regex(pattern: str) -> re.Pattern | None:
    """Translate a CODEOWNERS pattern. None for syntax GitHub does not support."""
    body = pattern.strip("/")
    if not body or pattern.startswith("!") or any(c in pattern for c in "[]\\"):
        return None
    # A slash at the start or in the middle ties the pattern to the root.
    out = "" if "/" in pattern.rstrip("/") else "(?:.*/)?"
    parts = body.split("/")
    for n, part in enumerate(parts):
        last = n == len(parts) - 1
        if part == "**":
            out += ".*" if last else "(?:.*/)?"
            continue
        out += "".join({"*": "[^/]*", "?": "[^/]"}.get(c, re.escape(c)) for c in part)
        if not last:
            out += "/"
    if pattern.endswith("/"):
        out += "/.*"
    elif "*" not in parts[-1]:
        out += "(?:/.*)?"  # a file, or a folder with everything in it; docs/* stays on one level
    return re.compile(out)


def codeowners_covers(text: str, path: str) -> bool:
    """True if CODEOWNERS names an owner for this file (path from the repository root).

    As on GitHub, the last matching line decides, and a line without owners
    removes them. The placeholders of the template (@your-...) do not count.
    """
    owned = False
    for raw in text.splitlines():
        fields = raw.split("#", 1)[0].split()
        regex = codeowners_regex(fields[0]) if fields else None
        if regex and regex.fullmatch(path):
            owned = any("@" in o and not o.startswith("@your-") for o in fields[1:])
    return owned


def codeowners_warnings(root: Path) -> list[str]:
    """Warn if approved rules exist that nobody has to review on GitHub."""
    repo = next((p for p in (root, *root.parents) if (p / ".git").exists() or (p / ".github").is_dir()), None)
    if repo is None:
        return []
    approved = []
    for md in sorted(root.rglob("*.md")):
        fm = split(md)[0] if md.name not in RESERVED else None
        if fm and fm.get("type") and fm.get("status") != "draft" and events(fm):
            approved.append(md.relative_to(repo).as_posix())
    file = next((repo / p for p in CODEOWNERS_PATHS if (repo / p).is_file()), None)
    text = file.read_text(encoding="utf-8") if file else ""
    open_rules = [p for p in approved if not codeowners_covers(text, p)]
    if not open_rules:
        return []
    where = file.relative_to(repo).as_posix() if file else "CODEOWNERS (missing)"
    return [f"{where}: no owner for {len(open_rules)} of {len(approved)} approved rules, for example "
            f"{open_rules[0]}; anyone who can edit them can approve them in any name. Name real owners "
            "and require their review in branch protection"]


def check(root: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    meta, _ = split(root / "index.md") if (root / "index.md").exists() else (None, "")
    token_name = Path(str((meta or {}).get("x-brand-tokens"))).name
    try:
        tokens = load_tokens(root)
    except TokenError as exc:
        # Go on without tokens, so a broken token file cannot hide a changed rule.
        tokens = None
        errors.append(str(exc))
    resolver = TokenResolver(tokens or {})
    broken = resolver.problems()
    errors += [f"{token_name}: {path} does not resolve: {reason}" for path, reason in broken.items()]

    bundle_owner = (meta or {}).get("x-brand-owner")
    if bundle_owner is not None and not OWNER_RE.match(str(bundle_owner)):
        errors.append(f"index.md: x-brand-owner {bundle_owner!r} must be a human: or team: actor")
    approvers = (meta or {}).get("x-brand-approvers")
    if approvers is None:
        approvers = []
    elif not isinstance(approvers, list) or not all(APPROVER_RE.match(str(a)) for a in approvers):
        errors.append("index.md: x-brand-approvers must be a list of human: or process: actors")
        approvers = []
    default_vis = (meta or {}).get("x-brand-visibility-default")
    if default_vis is not None and default_vis not in VOCAB["x-brand-visibility"]:
        errors.append(f"index.md: x-brand-visibility-default {default_vis!r} is not public, internal or restricted")

    referenced: set[str] = set()
    unchecked: list[str] = []
    for md in sorted(root.rglob("*.md")):
        rel = md.relative_to(root)
        if md.name in RESERVED or any(part.startswith(".") for part in rel.parts):
            continue
        fm, _ = split(md)
        if not fm or not fm.get("type"):
            continue
        status = fm.get("status") or "stable"
        rule_type = fm.get("x-brand-rule-type")

        for key, allowed in VOCAB.items():
            value = fm.get(key)
            if value is not None and value not in allowed:
                errors.append(f"{rel}: {key} {value!r} is not one of {', '.join(sorted(allowed))}")
        if fm.get("x-brand-knowledge") == "derived" and rule_type:
            errors.append(f"{rel}: derived knowledge must not carry x-brand-rule-type; it is not a rule")
        owner = fm.get("x-brand-owner")
        if owner is not None and not OWNER_RE.match(str(owner)):
            errors.append(f"{rel}: x-brand-owner {owner!r} must be a human: or team: actor")

        malformed = malformed_fields(fm)
        errors += [f"{rel}: {text}" for text in malformed]
        if tokens is not None:
            errors += [f"{rel}: {text}" for text in bad_references(fm, tokens)]
        if isinstance(fm.get("x-brand-token"), str) and status != "deprecated":
            referenced.add(fm["x-brand-token"])

        if status == "draft" and rule_type and events(fm):
            warnings.append(f"{rel}: draft with earlier approvals. If this rule was approved before, "
                            "the last approved version in Git still applies; check the history")
        retired = status == "deprecated"
        hashed = any(e.get("x-brand-hash") for e in events(fm))
        if not ((status == "stable" and rule_type) or retired or (hashed and status != "draft")):
            continue
        what = "retired concept" if retired else (rule_type or "concept")

        allowed_schemes = {"human"} | ({"process"} if rule_type == "limit" else set())
        approvals = [e for e in events(fm) if str(e["by"]).split(":", 1)[0] in allowed_schemes]
        if not approvals:
            if retired:
                warnings.append(f"{rel}: retirement was never approved; "
                                "approve with scripts/approve.py --status deprecated")
            else:
                warnings.append(f"{rel}: stable {what} that was never approved")
            continue
        latest = max(reversed(approvals), key=lambda e: parse_time(e["at"]))
        known = approver_known(str(latest["by"]), [owner, bundle_owner], approvers)
        if known is None:
            unchecked.append(str(rel))
        elif not known:
            warnings.append(f"{rel}: latest approval is by {latest['by']}, neither the owner of the rule "
                            "or the bundle nor listed in x-brand-approvers")
        generated = fm.get("generated") or {}
        gen_at = parse_time(generated.get("at")) if isinstance(generated, dict) else None
        if gen_at and parse_time(latest["at"]) < gen_at:
            errors.append(f"{rel}: approved {what} was regenerated after its latest approval; "
                          "the last approved version in Git applies until it is approved again")
            continue
        stored = latest.get("x-brand-hash")
        if not stored:
            warnings.append(f"{rel}: approval is not bound to the content (no x-brand-hash); "
                            "re-approve with scripts/approve.py")
        elif stored != content_hash(md):
            errors.append(f"{rel}: approved {what} changed after approval (content hash differs); "
                          "the last approved version in Git applies until it is approved again")
            continue

        relies_on = token_paths(fm)
        if relies_on and not retired and not malformed and not any(
                p in broken or p not in resolver.tokens for p in relies_on):
            errors += [f"{rel}: requirement {text}" for text in
                       broken_conditions(fm, resolver, "x-brand-token-requires")]
            warnings += [f"{rel}: stated reason {text}" for text in
                         broken_conditions(fm, resolver, "x-brand-token-because")]
            current = token_fingerprint(fm, tokens, resolver)
            seen = latest.get("x-brand-token-seen")
            if not seen:
                warnings.append(f"{rel}: approval does not record the token values it saw "
                                "(no x-brand-token-seen); re-approve with scripts/approve.py")
            elif str(seen).startswith("sha256:"):
                # No v2 baseline exists: verify legacy behavior AND request real review.
                warnings.append(f"{rel}: legacy token fingerprint; re-approve after reviewing for v2")
                if seen != legacy_token_fingerprint(fm, tokens):
                    warnings.append(f"{rel}: a token value this rule relies on changed since approval (legacy)")
            elif not str(seen).startswith(TOKEN_FINGERPRINT_PREFIX):
                errors.append(f"{rel}: unsupported token fingerprint version")
            elif seen != current:
                warnings.append(f"{rel}: a token value this rule relies on changed since approval "
                                f"({', '.join(token_paths(fm))}); re-read the rule and approve again "
                                "if it still holds")

    if unchecked:
        reason = ("the owner is a team and x-brand-approvers does not list its members" if bundle_owner
                  else "x-brand-owner is missing")
        warnings.append(f"index.md: approver not checked for {len(unchecked)} rule(s), for example "
                        f"{unchecked[0]}: {reason}")

    for path in sorted(set(tokens or {}) - set(broken)):
        public = (tokens[path].get("$extensions") or {}).get("x-brand-visibility", "public") == "public"
        if public and path.split(".")[0] not in PRIMITIVE_GROUPS and path not in referenced:
            warnings.append(f"{token_name}: semantic token {path} has no brand term")
    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--strict", action="store_true", help="exit 1 on warnings")
    args = parser.parse_args()

    root = args.bundle.resolve()
    errors, warnings = check(root)
    warnings += codeowners_warnings(root)
    for line in errors:
        print(f"ERROR   {line}")
    for line in warnings:
        print(f"WARNING {line}")
    print(f"{len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors or (args.strict and warnings) else 0


if __name__ == "__main__":
    sys.exit(main())
