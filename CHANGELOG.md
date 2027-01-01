# Changelog

All notable changes to this project will be documented in this file.
Format based on [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

### Security
- Lock `filelock` 4.6.2, `cross-spawn` 7.1.2, and `minimatch` 11.0.17 (via `eslint` 10.17.0) to clear open Dependabot advisories in `uv.lock` and `package-lock.json`.

### Added
- `LOCAL_LLM_REQUEST_OPTIONS` sends extra request-body fields to an OpenAI-compatible local endpoint, so a reasoning model's budget can be lowered per server naming (`chat_template_kwargs`, `reasoning_effort`) instead of a knob this code would have to enumerate.
- `--resume` flag for auto.py: resume from last incomplete run with stage-based skip
- Experience range filtering via `search_config.yaml` (`filters.min_experience_upper`, `filters.max_experience`)
- Notification system (`notifications.py`): alerts when recommended postings found
- `--dry-run`, `--search-only`, `--no-classify`, `--stop-on-error` flags for auto.py
- `career-resume verify-content` accepts any generated document (`--all-lines` checks claims outside blockquotes) and fails on `forbidden_terms` from the verifier config on every line (#28).

### Changed
- State persistence: atomic state file writes with `os.replace` and directory fsync
- JD pipeline refactored into modular extractors (`ce_wanted.py`, `ce_saramin.py`, `ce_thevc.py`, `ce_jd_files.py`)
- `DiscoveredJob` base class introduced for `JobPosting` and `QueueItem` (`models.py`)
- Search helpers extracted to `search_helpers.py` (shared page load + DOM scraping)
- JD content parsing extracted to `jd_content.py` (metadata, frontmatter, status)
- Search dedup logic consolidated in `search_helpers.py`
- `parse_remember_experience` moved to `jd_content.py`

### Removed
- Remove the unreachable semantic screening validator and its dead gate tests (#35).

### Fixed
- Saramin extraction recognises more qualification labels (`필요 요건`, `필요 역량`, `필수 역량`, `필수 자격`, `우대 자격요건`, and others measured on live postings) and reads `직무 상세` as duties. Items under an unrecognised label had stayed under 주요 업무, so screening did not assess them as requirements. The public job-board template's `[근무시간 및 형태]` block, with its hours and pay, now goes to 포지션 소개 instead of the requirements (#83).
- The requirement manifest reads plain lines as items when a `[...]` label that names a section, such as `[기술 역량]` or `[우대 사항]`, opens a block with no bullet or numbered line under a requirement heading. A posting that listed every requirement that way had produced no assessable requirement and could not be screened (#82).
- A Saramin posting laid out as a two-column table no longer files its employment type, pay, location, headcount, or process rows under the section above them. Those rows end the section and stay in 포지션 소개 for screening (#80).
- The requirement manifest reads U+318D (HANGUL LETTER ARAEA) as a list marker, with or without a following space. A posting that wrote every requirement with that glyph had produced no assessable requirement and could not be screened (#78).
- `screening lint` no longer raises `stack-cut-review` for a line that says stack mismatch was *not* the cut reason, and skips `crypto-industry-recommended` for closed postings (#66).
- A `num_ctx` field in `LOCAL_LLM_REQUEST_OPTIONS` no longer reaches the prompt-size warning: a string value raised `TypeError` after a successful response and lost it, and an integer value warned against a server-side window this code cannot know (#64).
- An ordinary `career-jobs run auto` run keeps pending URLs an earlier run left behind instead of overwriting them with its own batch; a URL leaves the list only when this batch finished it (#71).
- Saramin extraction keeps the 근무형태, 급여, and 근무일수 detail fields in 포지션 소개 when the posting body has its own introduction; before, those fields were dropped and screening could not see a stated salary (#73).
- Wanted extraction works again after Wanted moved its pages to the App Router: postings come from the details API, company profiles from the page's streamed `dehydrateState` (with hoisted long text resolved), and company search from the search API (#77).
- Listing records skips dot-directories that other tools leave inside the record store, instead of failing the whole listing on an invalid id (#77).
- Saramin's 급여 detail field no longer carries the site's legal minimum-wage tooltip after the offered amount, so the notice is not stored as part of the salary (#74).
- The Saramin tooltip cut applies only to the 급여 field's own tooltip, so text after a tooltip in any other detail field is kept (#75).
- Saramin extraction ends a requirement or preference section at the template's joined headings (`근무조건 및 근무환경`, `전형절차 및 제출서류`, `접수기간 및 방법`, `유의사항` and similar). Before, the employment type, work hours, location, salary, and application steps below them were stored as requirements and screened against the resume (#79).
- `summary rebuild` no longer fails on a legacy `migration_source` path that holds an embedded NUL character (#71).
- Saramin detail cells route the bracketed section labels inside one cell, so a collapsed 자격요건 cell no longer files 우대 items under 자격 요건 or stores "상세보기"/"더보기" chrome as requirements (#63).
- A demoted screening row drops the citation the evidence check rejected instead of keeping it beside `없음` (#63).
- A requirement written with a category noun such as "Application 개발 경력" keeps its 충족 claim instead of being demoted on a word the résumé never needs to write (#63).
- Saramin detail cleanup no longer rescans the text for each unclosed `crop_button` div or `blind` span, so a malformed posting cannot stall extraction, and it keeps a cell's requirements when the HTML parser raises `AssertionError` on an unknown marked section such as `<![Python experience` (CPython 3.12.0) (#65).
- Continue the screening provider chain after contract-invalid output and retry once with quality issue codes (#34, #36); `probe_screening_provider_contract` may now report quality retries as retried.
- `career-jobs record show` reports `screening_provider`, and the derived screening summary marks fallback verdicts with `(fallback)` (#27).

- Search query normalization keeps stack terms (`PHP Laravel 백엔드` is sent verbatim), widens only to a bare role word, and reports widened queries in the run diagnostics (#26).
- Reject malformed posting URLs without stopping extraction of the remaining batch or browser-origin candidates.
- Resolve legacy stored postings only from their own posting path, not from addresses embedded in query strings.
- Reject empty or malformed GroupBy posting data during extraction and report its status as unknown.
- Summary rebuild falls back to the record creation date when a legacy source filename is too long.
- Resume logic with stage-based skip and protected status files
- Per-link exception isolation in search helpers
- `ensure_company_info` connected to Playwright-based extraction
- Investment section preserved for startups (enrich instead of replace)
