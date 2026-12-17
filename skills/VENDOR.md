# Vendored skills (copied, not plugins)
Ideas and standards adapted from [ozstack](https://github.com/selimozten/ozstack) (MIT, Copyright (c) 2026 Selim Özten; licence in `standards/LICENSE-ozstack`): `standards/engineering.md` and `standards/signal.md` (read by path), the Focus and Risks slots in author and reviewer briefs, review rounds that repeat until one finds nothing new, the PR self-review record, merge ordering (independent, chained, blocked), the reviewer reading the repo's `REVIEW.md`, and the skill format check (`.github/skills-check.py`).
Checked monthly against upstream; update by re-copying and diffing.

| skills | source | version |
|---|---|---|
| grilling | github.com/mattpocock/skills | v1.3.2 (d1478fc) |
| pr | github.com/mattpocock/skills (v1.3.2, d1478fc); its Summary section is adapted from humanlayer's `show-me` skill, github.com/humanlayer/skills (see `skills/pr/CREDITS.md`) | v1.3.2 (d1478fc) |
| differential-review, fp-check, supply-chain-risk-auditor | github.com/trailofbits/skills (CC-BY-SA-4.0, attribution kept) | main (149d7b2) |

Ideas (not copied text): root cause first, no fixes without it, repeated failed fixes mean question the design — from `systematic-debugging` in github.com/obra/superpowers (v7.0.2), in the implementer, checker and `orchestrate` prompts. Write the test first and see it fail (`test-driven-development`, obra/superpowers v7.0.2, and `tdd`, mattpocock/skills v1.3.2) in the implementer prompt; judge every review comment on its merits and push back with evidence (`receiving-code-review`, obra/superpowers v7.0.2) in `orchestrate` step 6. Evidence before saying done (`verification-before-completion`, obra/superpowers v7.0.2) was already in `AGENTS.md` and the verifier. The skills themselves were removed on 1 Dec 2026 (owner decision D-1: unused by every lead in 14 days).

Licences: the mattpocock and humanlayer skills are MIT (the obra licence stays for the credited ideas) (copyright their authors, licence texts in `skills/LICENSE-mattpocock-skills`, `skills/LICENSE-humanlayer` and `skills/LICENSE-obra-superpowers`; local changes marked in git history, e.g. `pr`
has the no-AI-traces line and the full PR template). The Trail of Bits skills are CC-BY-SA-4.0: each keeps its `LICENSE` file, and changes to them
stay under CC-BY-SA-4.0. The rest of Lonca is MIT (see `LICENSE`).
