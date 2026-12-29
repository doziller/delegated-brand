#!/usr/bin/env python3
"""Approve a brand rule and bind the approval to its current content.

Sets the status (stable by default, or deprecated to approve a retirement),
then adds a verified entry with the actor, the time and a content hash
(x-brand-hash) of the rule as it now stands. The hash covers the text and
every field except verified, including status and stale_after. If anyone
later changes the rule, check_bundle.py finds that the hash no longer
matches and fails until someone approves again. Link targets are not covered:
repointing a link does not void an approval.

If the rule points at tokens (x-brand-token, x-brand-token-depends), the
entry also records a fingerprint of their resolved values
(x-brand-token-seen). The values stay with the design system; when one
changes, check_bundle.py warns that the rule needs a re-read. A rule whose
tokens do not resolve or whose conditions do not hold is not approved. That
includes a stated reason (x-brand-token-because): check_bundle.py only warns
when one stops holding, so the rule stays in use, but approving it again
needs the reason corrected first, because the reason is part of what the
person approves. A broken requirement (x-brand-token-requires) is refused
the same way and also fails the check. A retirement (--status deprecated)
needs neither.

Run it only as the person (or process, for limits) who approves. The script
records the name it is given. It does not verify who runs it, so an entry
alone does not prove that this person approved. Who may approve which files is
enforced on GitHub with CODEOWNERS and branch protection, not by this script.
An agent never runs it, under any id, not even when asked to.

Usage:
    approve.py RULE_FILE --by human:<id> [--at 2026-11-19T12:00:00Z] [--status deprecated]
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from brandlib import (CONDITION_KEYS, TokenError, TokenResolver, bad_references, broken_conditions,  # noqa: E402
                      content_hash, find_bundle_root, load_tokens, malformed_fields,
                      split, token_fingerprint, token_paths)

ACTOR_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:\S+$")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("rule", type=Path)
    parser.add_argument("--by", required=True, help='actor, e.g. "human:jane-doe"')
    parser.add_argument("--at", help="RFC 3339 time; default: now (UTC)")
    parser.add_argument("--status", choices=["stable", "deprecated"], default="stable",
                        help="status the approval confirms; default: stable")
    args = parser.parse_args()

    if not ACTOR_RE.match(args.by):
        print("error: --by must be an actor such as human:jane-doe", file=sys.stderr)
        return 2
    meta, _ = split(args.rule)
    if not meta or not meta.get("type"):
        print(f"error: {args.rule} is not a rule (no frontmatter with type)", file=sys.stderr)
        return 2
    if isinstance(meta.get("verified"), dict):
        print("error: write verified as a list (one '- {...}' line per entry) before approving", file=sys.stderr)
        return 2

    at = args.at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Before any write: refuse broken tokens and conditions that do not hold.
    # A retirement needs neither.
    seen = ""
    root = find_bundle_root(args.rule)
    try:
        if args.status == "stable":
            failed = malformed_fields(meta)
            if not failed and token_paths(meta):
                if root is None:
                    raise TokenError("the rule cites tokens, but no index.md above it has x-brand-tokens")
                tokens = load_tokens(root)
                failed = bad_references(meta, tokens)
            if not failed and token_paths(meta):
                resolver = TokenResolver(tokens)
                seen = f', x-brand-token-seen: "{token_fingerprint(meta, tokens, resolver)}"'
                failed = [f"{key} {text}" for key in CONDITION_KEYS
                          for text in broken_conditions(meta, resolver, key)]
            if failed:
                raise TokenError("; ".join(failed))
    except (TokenError, RecursionError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    # Set the status first: it is part of what the person approves.
    text = args.rule.read_text(encoding="utf-8")
    end = text.find("\n---", 4)
    head, rest = text[: end + 1], text[end + 1:]
    lines = head.splitlines(keepends=True)
    if any(line.startswith("status:") for line in lines):
        lines = [(f"status: {args.status}\n" if line.startswith("status:") else line) for line in lines]
    else:
        lines.append(f"status: {args.status}\n")
    args.rule.write_text("".join(lines) + rest, encoding="utf-8")

    entry = f'  - {{ by: "{args.by}", at: "{at}", x-brand-hash: "{content_hash(args.rule)}"{seen} }}\n'
    if any(line.startswith("verified:") for line in lines):
        i = next(i for i, line in enumerate(lines) if line.startswith("verified:")) + 1
        while i < len(lines) and lines[i].startswith("  - "):
            i += 1
        lines.insert(i, entry)
    else:
        lines.append("verified:\n")
        lines.append(entry)

    args.rule.write_text("".join(lines) + rest, encoding="utf-8")
    print(f"approved {args.rule} as {args.status} by {args.by} at {at}")
    print("note: this name was not verified; CODEOWNERS and branch protection decide who may approve")
    return 0


if __name__ == "__main__":
    sys.exit(main())
