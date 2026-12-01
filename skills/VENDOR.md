# Vendored skills (copied, not plugins)
Checked monthly against upstream; update by re-copying and diffing.

| skills | source | version |
|---|---|---|
| grilling,to-spec,to-tickets,tdd,diagnosing-bugs,code-review,writing-for-agents,handoff,wizard,research,setup-matt-pocock-skills | github.com/mattpocock/skills | v1.3.2 (d1478fc) |
| pr | github.com/mattpocock/skills (v1.3.2, d1478fc); its Summary section is adapted from humanlayer's `show-me` skill, github.com/humanlayer/skills (see `skills/pr/CREDITS.md`) | v1.3.2 (d1478fc) |
| receiving-code-review, verification-before-completion | github.com/obra/superpowers | v7.0.2 (22f0b463) |
| differential-review, fp-check, supply-chain-risk-auditor | github.com/trailofbits/skills (CC-BY-SA-4.0, attribution kept) | main (149d7b2) |

Ideas (not copied text): root cause first, no fixes without it, repeated failed fixes mean question the design — from `systematic-debugging` in github.com/obra/superpowers (v7.0.2), in the implementer, checker and `orchestrate` prompts.

Licences: the mattpocock, humanlayer and obra skills are MIT (copyright their authors, licence texts in `skills/LICENSE-mattpocock-skills`, `skills/LICENSE-humanlayer` and `skills/LICENSE-obra-superpowers`; local changes marked in git history, e.g. `pr`
has the no-AI-traces line and the full PR template). The Trail of Bits skills are CC-BY-SA-4.0: each keeps its `LICENSE` file, and changes to them
stay under CC-BY-SA-4.0. The rest of Lonca is MIT (see `LICENSE`).
