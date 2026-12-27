---
type: Brand Term
title: Brass
description: The one brass element on a surface, like the crank on a grinder.
tags: [color]
x-brand-token: color.brand-accent
x-brand-token-depends: [color.surface]
x-brand-token-because: [{ contrast: [color.brand-accent, color.surface], below: 3 }]
x-brand-token-requires: [{ contrast: [color.text, color.brand-accent], at-least: 4.5 }]
x-brand-rule-type: limit
x-brand-knowledge: implementation
status: stable
generated: { by: "human:tobias-renner", at: "2026-12-27T10:00:00Z" }
verified:
  - { by: "human:anna-hessling", at: "2026-10-22T14:30:00Z", x-brand-hash: "sha256:a06ce6c14d848f0c50e0c22ce9addf9928a706e638911352168def14a236b57b" }
  - { by: "human:tobias-renner", at: "2026-12-11T17:30:00Z", x-brand-hash: "sha256:557b78cc97a2b823403febe239feeeb4b20d918d24ae28b674e85c3555c3b9c6", x-brand-token-seen: "sha256:1fb4b89c8a95f278ef46d988ed8ed2ef3ec00ee902fb85610a821f8dbc48cdce" }
  - { by: "human:tobias-renner", at: "2026-12-27T11:00:00Z", x-brand-hash: "sha256:32b0a22d975c5d9444ad780f645cea1182382f4d9c126d997dac3eeb0dc526e5", x-brand-token-seen: "v2:sha256:d9ef3ae2adecc4b869d2d9b0acae98a6085c6f7cdfd1e18265b6ab2f893488d8" }
stale_after: "2027-10-01T00:00:00Z"
sources:
  - id: brand-book
    resource: https://example.com/hessling/brand-book-2026.pdf
    title: Hessling brand book 2026
    author: "team:hessling-brand"
---

# When

One element per surface: the action we want, or the one number that matters, as a brass field with its label in [Cast Iron](cast-iron.md). "Request a quote". "40 years of spare parts". On packaging, the crank illustration.[^brand-book]

# When not

- Never as a background. Brass on large areas looks like gold, and Hessling is not a luxury brand.
- Never for text on Paper, at any size. Brass on Paper stays below 3:1, too weak even for large text.
- Never for warnings or errors. Those come from the design system.

# Agent may decide

Which element on a surface gets the brass, as long as it is the action or the number that matters most. Whether a brass button also gets a Cast Iron outline.

# Why

Every Hessling grinder has a brass crank. It is the part people touch. On a page, brass marks the part people should act on.

# Rejected

- **A brass gradient for a "premium" look.** Tested on packaging in 2024. Dealers said it looked like a gift set, not a tool.
- **Brass for every button.** With several brass elements, none stood out.
- **Brass text for large headlines.** The earlier version allowed brass text from 18 px. On Paper it fails contrast at every size, so it was narrowed on 2026-12-27. See `workshop/revisions/example-2026-12-27-brass.md`.

Values: [`color.brand-accent`](../../tokens.json) for the brass, [`color.surface`](../../tokens.json) for the contrast claim, [`color.text`](../../tokens.json) for the label.

[^brand-book]: Hessling brand book 2026
