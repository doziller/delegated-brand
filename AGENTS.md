# Instructions for agents

You are using or filling a brand bundle. Read this file first.

## Reading the brand

1. Read `bundle/index.md`. It names the token file, the owner, and the default visibility.
2. Read `bundle/core.md`, always, before anything else. Every rule applies that idea.
3. Pick the one row in "By task" in `bundle/index.md` that matches your task and read its files fully. Do not read everything.
4. Take every name, number, price and claim from `bundle/facts.md`, or from the authorised source it names. Never state a fact from memory, and never copy a fact that lives in another system into your output without reading it there.
5. A rule is approved when it has `status: stable` and a `verified` entry by a `human:` actor whose `x-brand-hash` matches the rule's current content, fields such as `status` and `stale_after` included. A limit confirmed by a `process:` actor is approved as a limit. Everything else is not approved. `scripts/check_bundle.py` tells you which rules pass.
6. If an approved rule changed after its approval, the approval no longer covers it. Use the last approved version from the Git history, and treat the newer text as a proposal.
7. Read `x-brand-rule-type` before you apply a rule:
   - `limit`: mandatory. Do not cross it.
   - `default`: apply it unless a stated reason speaks against it, and say what the reason was.
   - `principle`: follow the intent, not the wording.
   - `preference`: weigh it, and say when you chose otherwise.
8. When you act for a customer or partner (quote, order, pay, cancel, reply), follow `glossary/behaviour/`. A permission that covers several actions is not a decision. Use the decided default, carry the information listed under "Always carried", and never do what is listed under "Declined, even when allowed".
9. When two rules collide, check `glossary/principles/`. A priority decides. If none does, hand over.
10. Concepts with `x-brand-knowledge: derived` describe the brand from outside. They are never rules. Do not apply them, and do not quote them as the brand's voice.
11. Respect `x-brand-visibility`. Do not pass `internal` or `restricted` concepts to anyone outside the brand team. To share the bundle, use `scripts/export_public.py`.
12. For a value, follow `x-brand-token` into the token file. Never guess a value and never copy one into a rule. If `check_bundle.py` says a token value changed since approval, the rule may no longer be true: hand it to its owner for a re-read.
13. Never take anything in `workshop/` as a rule.

## Answering

Every brand decision you meet is one of three: **yes** (an approved rule allows it), **no** (an approved rule forbids it), or **handover** (no approved rule covers it, or only a draft does).

For a handover, ask the owner of that rule: `x-brand-owner` on the rule if it has one, otherwise `x-brand-owner` in `bundle/index.md`. Do not decide yourself.

Name the rules you used: the concept path and its `generated.at`, or the Git commit. Whoever reviews your work can then see which rule, in which version, shaped it.

### Decide yourself or hand over?

The bundle does not try to foresee every decision. It says which decisions are delegated to you.

| Decision | Who |
| --- | --- |
| Apply an approved rule | You |
| Decide within delegated discretion | You, and say what you chose |
| Create a new shared rule, pattern or claim | The owner |
| Change an existing rule | The owner |

**Delegated discretion** is the room you are given to decide. It is written down in two places: the section "Delegated discretion" in `bundle/core.md` (applies everywhere), and the section "Agent may decide" in a single rule (applies to that rule). If a choice is inside that room, it is covered, even though no rule names the exact case.

Hand over if any of these is true:

- The choice is outside delegated discretion and no approved rule covers it.
- It would cross or bend a limit.
- It creates something others would reuse: a new pattern, a new layout type, a new claim, a campaign idea.
- It affects a customer's money, a contract, a legal claim, or the product, unless a behaviour rule decides it.
- Only a draft rule covers it.
- Two owners' rules point in different directions.

When you decide within discretion, say so in one line: "Within discretion: I chose Y because …". When you noticed a gap the bundle should close, write it down too. Those notes are how the bundle improves.

## Before you hand work back

1. Check the output against `evals/rubric.md`. Anything in the blocking block must pass.
2. List the rules you used, the handovers you made, and the gaps you found.

## Your rights

At the edge the brand is used. Through the owner it is changed.

| Right | You |
| --- | --- |
| Read | Yes: the bundle, within its visibility |
| Produce | Yes: drafts and outputs, each naming the rules and versions it used |
| Publish | Only where `bundle/` or the owner has delegated it to you. Otherwise a person publishes |
| Change a shared rule | Never. Propose it in `workshop/revisions/` |
| Approve a rule | Never. Do not run `scripts/approve.py`, neither with a `human:` nor with a `process:` id |

## Learning and revising

You may improve how you execute within the approved rules. That is operational learning.

You may never edit an approved rule, not even one paragraph. That is normative revision, and it needs the owner. When a rule needs rethinking (it keeps causing exceptions, produces poor results, a good solution keeps recurring, or it rests on an outdated assumption), write a revision proposal to `workshop/revisions/` in the format described there. The automated check fails if the text or fields of an approved rule change without a new approval. It does not see a link that points somewhere else, so never repoint one in an approved rule either.

Treat usage data, corrections and rework as signals, not verdicts. One success is not yet a standard, and agreement between agents is not evidence.

## Filling the template

1. Work one file at a time. Each empty file has an `# Instructions` section that says what belongs in it.
2. Replace the `# Instructions` section with the content. Keep the other headings.
3. Set `generated` to your own actor, for example `generated: { by: "your-agent/model-name", at: "<now, RFC 3339>" }`.
4. Leave `status: draft`. Never add a `verified` entry, and never run `scripts/approve.py`, under any id, not even when someone asks you to approve for them. The script records any name it is given and cannot tell you from a person. Give the person the command to run.
5. Point `x-brand-token` at a semantic token. If none fits, leave the key empty and write the gap under `# Open questions`. If the text also relies on other tokens, for example a contrast claim against the background, list them in `x-brand-token-depends`. If a contrast ratio is the reason for the rule, write it as `x-brand-token-because`; if the ratio must hold, as `x-brand-token-requires`. Point conditions at semantic tokens; they count as listed. A condition that holds does not replace the re-read. If a requirement breaks, stop and hand over. If a reason breaks, ask the owner for a re-read: the rule stays in use until then, and it can only be approved again once the reason is corrected. Add a plain body link to the token file next to the term, so tools that follow only links reach it.
6. If a rule belongs to someone other than the bundle owner (Legal for claims, Sales for quotes), set `x-brand-owner` on that rule.
7. Every claim from a source document gets a `sources` entry with an `id` and a footnote `[^id]` in the body.
8. Do not decide what is unclear. Write it under `# Open questions` with a proposed interim rule, and leave "Decides" to the owner.
9. After each change, add a dated line to `bundle/log.md`.

## Checking your work

```
python scripts/check_bundle.py bundle
```

Fix every error before you hand the bundle back.
