---
type: Brand Term
title: Brass
description: The one brass element on a surface, like the crank on a grinder.
tags: [color]
x-brand-token: color.brand-accent
x-brand-token-depends: [color.surface]
x-brand-rule-type: limit
x-brand-knowledge: implementation
status: stable
generated: { by: "human:tobias-renner", at: "2026-10-20T09:00:00Z" }
verified:
  - { by: "human:anna-hessling", at: "2026-10-22T14:30:00Z", x-brand-hash: "sha256:a06ce6c14d848f0c50e0c22ce9addf9928a706e638911352168def14a236b57b" }
  - { by: "human:tobias-renner", at: "2026-12-11T17:30:00Z", x-brand-hash: "sha256:557b78cc97a2b823403febe239feeeb4b20d918d24ae28b674e85c3555c3b9c6", x-brand-token-seen: "sha256:1fb4b89c8a95f278ef46d988ed8ed2ef3ec00ee902fb85610a821f8dbc48cdce" }
stale_after: "2027-10-01T00:00:00Z"
sources:
  - id: brand-book
    resource: https://example.com/hessling/brand-book-2026.pdf
    title: Hessling brand book 2026
    author: "team:hessling-brand"
---

# When

One element per surface: the action we want, or the one number that matters. "Request a quote". "40 years of spare parts". On packaging, the crank illustration.[^brand-book]

# When not

- Never as a background. Brass on large areas looks like gold, and Hessling is not a luxury brand.
- Never for text below 18 px. It fails contrast on Paper.
- Never for warnings or errors. Those come from the design system.

# Agent may decide

Which element on a surface gets the brass, as long as it is the action or the number that matters most.

# Why

Every Hessling grinder has a brass crank. It is the part people touch. On a page, brass marks the part people should act on.

# Rejected

- **A brass gradient for a "premium" look.** Tested on packaging in 2024. Dealers said it looked like a gift set, not a tool.
- **Brass for every button.** With several brass elements, none stood out.

Values: [`color.brand-accent`](../../tokens.json) for the brass, [`color.surface`](../../tokens.json) for the contrast claim.

[^brand-book]: Hessling brand book 2026
