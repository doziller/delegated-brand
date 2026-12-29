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
  - an x-brand-approvers in index.md that is not a list of human: actors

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
    owner of the bundle, nor listed in x-brand-approvers in index.md. If an
    owner is a team and there is no list, membership is unknown and the
    check stays silent
  - a bundle with approved rules in a repository whose CODEOWNERS has no
    active entry for it (command line only; skipped outside a repository)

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
APPROVER_RE = re.compile(r"^human:\S+$")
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


def unexpected_approver(by: str, owners: list, approvers: list[str]) -> bool:
    """True if a human approver is certainly not one the bundle names.

    The id is self-declared, so this finds mistakes and careless forgeries.
    It does not prove who approved.
    """
    if not by.startswith("human:"):
        return False
    known = {str(o) for o in owners if o} | set(approvers)
    if not known or by in known:
        return False
    # Who belongs to a team is not in the bundle. Only a list settles it.
    return bool(approvers) or not any(k.startswith("team:") for k in known)


def codeowners_covers(text: str, bundle: str) -> bool:
    """True if CODEOWNERS has an active entry for the bundle or a part of it.

    bundle is the path from the repository root, "" for the root itself. As on
    GitHub, the last matching line wins, and a line without owners removes
    them. The placeholders of the template (@your-...) do not count.
    """
    whole, part = False, False
    for raw in text.splitlines():
        fields = raw.split("#", 1)[0].split()
        if not fields:
            continue
        owned = any("@" in o and not o.startswith("@your-") for o in fields[1:])
        path = re.sub(r"/?\*{1,2}$", "", fields[0]).strip("/")
        if path in ("", bundle) or bundle.startswith(path + "/") or fields[0] == "*.md":
            whole, part = owned, False
        elif not bundle or path.startswith(bundle + "/"):
            part = part or owned
    return whole or part


def codeowners_warnings(root: Path) -> list[str]:
    """Warn if approvals exist but nobody has to review changes to them."""
    repo = next((p for p in (root, *root.parents) if (p / ".git").exists() or (p / ".github").is_dir()), None)
    if repo is None:
        return []
    approved = any(events(fm) for md in root.rglob("*.md") if md.name not in RESERVED
                   for fm in [split(md)[0]] if fm)
    if not approved:
        return []
    bundle = "" if root == repo else root.relative_to(repo).as_posix()
    file = next((repo / p for p in CODEOWNERS_PATHS if (repo / p).is_file()), None)
    if file and codeowners_covers(file.read_text(encoding="utf-8"), bundle):
        return []
    where = file.relative_to(repo).as_posix() if file else "CODEOWNERS (missing)"
    return [f"{where}: no active entry for {bundle or 'this bundle'}; anyone who can edit the files "
            "can approve rules in any name. Name real owners and require their review in branch protection"]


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
        errors.append("index.md: x-brand-approvers must be a list of human: actors")
        approvers = []
    default_vis = (meta or {}).get("x-brand-visibility-default")
    if default_vis is not None and default_vis not in VOCAB["x-brand-visibility"]:
        errors.append(f"index.md: x-brand-visibility-default {default_vis!r} is not public, internal or restricted")

    referenced: set[str] = set()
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
        if unexpected_approver(str(latest["by"]), [owner, bundle_owner], approvers):
            warnings.append(f"{rel}: latest approval is by {latest['by']}, who is neither the owner of the rule "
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
