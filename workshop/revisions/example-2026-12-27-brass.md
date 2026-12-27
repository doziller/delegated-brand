Example proposal for the Hessling bundle in `example/`.

```
Concept: example/glossary/color/brass.md (generated.at 2026-10-20T09:00:00Z)
Proposed by: human:tobias-renner
What happens: The rule said "Never for text below 18 px. It fails contrast on Paper", which
  implies brass text is fine from 18 px. Computed from the token values, brass #b08d57 on
  Paper #f4f1ea is 2.74:1. That fails even the 3:1 that WCAG allows for large text, and
  WCAG's large-text threshold is 18 pt (about 24 px), not 18 px.
Proposal: narrow. No brass for text on Paper at any size. Brass stays as a field for the one
  action element, with the label in Cast Iron (5.44:1 on brass). State the contrast reason
  as x-brand-token-because and the readable label as x-brand-token-requires.
Decision: narrowed on 2026-12-27 by human:tobias-renner.
```

How it was found matters. The error was in the rule as approved on 2026-10-22. No token change caused it, and `check_bundle.py` did not report it: the check notices when an approved rule or its values change, not whether the approved text was true. It was found by computing the contrast by hand. The new conditions let the check notice the next time a value makes the stated reason untrue.
