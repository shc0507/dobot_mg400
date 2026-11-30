[中文](0007-bilingual-documentation.md)

# 0007: Bilingual documentation

## Status

Accepted: 2026-10-30.

## Context

Lab operators use Chinese and English. Procedures and interface details must stay consistent between both languages.

## Decision

The root README pair uses English `README.md` and Chinese `README.ch.md`. Other human documents use Chinese `X.md` and English `X.en.md` beside it. Change both files in each pair in the same PR.

- Scope: the root README pair, `docs/*.md`, `docs/adr/*.md`, and `firmware/**/README.md`.
- Agent context in `AGENTS.md`, `PRODUCT.md`, `DESIGN.md`, `docs/agents/**`, `docs/agent-connect/**`, and `.agents/**` stays English only. `GLOSSARY.md` contains bilingual terminology tables. `tests/fixtures/**` is exempt.
- Keep the same heading structure, tables, code blocks, numbers, and technical identifiers. Write numbers as digits in both languages. Code comments may be translated.
- The first line links to the other language. English body links use English anchors. English document targets use `.en.md`, except for the root `README.md`.
- `scripts/check_doc_pairs.py` runs through pytest in CI. It checks pair existence, ordered fenced code after comment removal, inline code sets, ASCII numbers outside code, link targets, and heading counts by level.
- Link comparison ignores fragments and treats `.md` and `.en.md` targets as the same document. The checker uses the current file's location to identify root README links. It treats `README.md` and `README.ch.md` as the same document.
- The checker permits missing pairs only through `docs/agents/doc-pairs-pending.txt`. The file exists only while a pair is missing. Until a pair exists, edit the Chinese file. Remove its pending entry when you add the missing pair file.
- Write Chinese with `jianming-zhongwen` and English with `asd-ste100`. Keep instructions concise and current. Store run outcomes in issue comments, not instruction pages.

## Consequences

CI detects structural and technical drift. Reviewers still check translation meaning, because matching structure does not prove equivalent instructions.
