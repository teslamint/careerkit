from __future__ import annotations

import base64
from collections.abc import Mapping
import html as html_lib
from html.parser import HTMLParser
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from careerkit.jobs.adapters.http import HttpClient, UrllibHttpClient
from careerkit.jobs.application.search import PaginatedItems, SearchCandidate, StopReason, page_fingerprint

SARAMIN_MOBILE_BASE = "https://m.saramin.co.kr"
SARAMIN_HEADERS = {
    "Accept": "application/json, text/html, */*",
    "Referer": f"{SARAMIN_MOBILE_BASE}/",
}
_MAX_PAGES = 1000
_MAX_SECONDS = 600
_LOGGER = logging.getLogger(__name__)
_EXPERIENCE_RE = re.compile(
    r"경력\s*(\d+)\s*[~-]\s*(\d+)\s*년"
    r"|신입[·\s]*경력"
    r"|경력\s*(\d+)\s*년\s*(?:이상|↑)"
    r"|경력\s*무관"
    r"|신입"
    r"|^경력$"
)


def _normalize_count(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if not isinstance(value, str):
        return None
    normalized = re.sub(r"\s+", "", value).replace(",", "")
    if not re.fullmatch(r"[0-9]+", normalized):
        return None
    try:
        return int(normalized)
    except ValueError:
        return None




@dataclass(frozen=True)
class SaraminJDSections:
    introduction: tuple[str, ...] = ()
    main_duties: tuple[str, ...] = ()
    requirements: tuple[str, ...] = ()
    preferred: tuple[str, ...] = ()


_SECTION_ALIASES = {
    "주요업무": "main_duties",
    "담당업무": "main_duties",
    "업무내용": "main_duties",
    "직무상세": "main_duties",
    "자격요건": "requirements",
    "지원자격": "requirements",
    "필수요건": "requirements",
    "필수사항": "requirements",
    "필요역량/경험": "requirements",
    # Label variants measured on live postings; unrecognised ones left their
    # items under the previous section (usually 주요 업무).
    "필요요건": "requirements",
    "필요역량": "requirements",
    "필요경험": "requirements",
    "필수역량": "requirements",
    "필수자격": "requirements",
    "필수자격요건": "requirements",
    "필수조건": "requirements",
    "지원요건": "requirements",
    "우대사항": "preferred",
    "우대조건": "preferred",
    "우대요건": "preferred",
    "선호역량/경험": "preferred",
    "우대역량": "preferred",
    "우대자격요건": "preferred",
}
# Saramin's posting template joins these into one heading, so the plain
# boundary names never match and the rows below them read as requirements.
# Their content (employment type, hours, pay) still matters to screening, so the
# line parser files it under 포지션 소개 instead of dropping it. Bare "제출서류",
# "접수방법", "급여조건" and "처우" are left out: some postings resume their
# requirement list after them without a new heading.
# "근무시간및형태" opens the fixed condition block (hours, pay, licences, military
# service) of the public job-board template, whose requirement label comes first.
# Its later "기타우대내용" label is left unmapped: no boundary follows it, so the
# application and footer lines would be read as 우대 items.
_CONDITION_HEADINGS = frozenset({"근무조건및근무환경", "근무조건및환경", "근무시간및형태"})
_SECTION_BOUNDARIES = {
    "근무조건",
    "근무환경",
    *_CONDITION_HEADINGS,
    "전형절차및제출서류",
    "전형절차및접수방법",
    "전형절차및유의사항",
    "채용절차및접수방법",
    "접수기간및방법",
    "필수제출서류",
    "유의사항",
    "기타유의사항",
    "복리후생",
    "혜택",
    "혜택및복지",
    "복지및혜택",
    "전형절차",
    "채용절차",
    "마감일및근무지",
    "회사소개",
    "기업소개",
}
# Bullet markers are written as escapes: U+2022, U+25E6, and U+318D. The publish
# guard's morphological layer tags a bare Hangul jamo as a proper noun.
_SOURCE_BULLET_RE = re.compile(r"^(?:[-*+\u2022\u25e6\u318d]\s*)+")


def _empty_sections() -> SaraminJDSections:
    return SaraminJDSections()


def _append_section(sections: dict[str, list[str]], section_name: str, values: list[str]) -> None:
    if not values:
        return
    sections[section_name].extend(values)


def _normalize_saramin_heading(text: str) -> str:
    clean = html_lib.unescape(re.sub(r"<[^>]+>", " ", text)).strip()
    clean = re.sub(r"^[^\w]+", "", clean)
    previous = None
    while clean != previous:
        previous = clean
        clean = re.sub(r"^\d+\s*[.)]\s*", "", clean)
        clean = re.sub(r"^[\[(（]+\s*", "", clean)
        clean = re.sub(r"\s*[\])）]+$", "", clean)
    return re.sub(r"\s+", "", clean).strip().rstrip(":：")


def _fragment_lines(fragment: str) -> list[str]:
    normalized = fragment
    normalized = re.sub(r"<br\s*/?>", "\n", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"<(?:li)[^>]*>", "\n- ", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"</(?:li|p|div|ul|ol|table|tr|section|h[1-6])>", "\n", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"<(?:p|div|ul|ol|table|tr|section|h[1-6])[^>]*>", "\n", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"<[^>]+>", " ", normalized)
    normalized = html_lib.unescape(normalized)
    lines: list[str] = []
    for raw_line in normalized.splitlines():
        clean = re.sub(r"\s+", " ", raw_line).strip()
        if clean:
            lines.append(clean)
    return lines




def _strip_source_bullet(line: str) -> str:
    return _SOURCE_BULLET_RE.sub("", line).strip()


def _section_lines(fragment: str, target: str, *, from_detail: bool) -> list[str]:
    lines = _fragment_lines(fragment)
    if target == "introduction":
        return [clean for clean in (_strip_source_bullet(line) for line in lines) if clean]
    if from_detail or target in {"main_duties", "preferred"}:
        formatted: list[str] = []
        for line in lines:
            clean = _strip_source_bullet(line)
            if clean:
                formatted.append(f"- {clean}")
        return formatted
    return [
        _SOURCE_BULLET_RE.sub("- ", line) if _SOURCE_BULLET_RE.match(line) else line
        for line in lines
        if _strip_source_bullet(line)
    ]

def _body_html(html: str, job_id: str) -> str:
    pattern = rf"detailContents_{re.escape(job_id)}\s*=\s*\{{\s*contents:\s*'([A-Za-z0-9+/=]+)'"
    match = re.search(pattern, html)
    if not match:
        return ""
    try:
        decoded = base64.b64decode(match.group(1), validate=True).decode("utf-8")
    except Exception:
        return ""
    if "<" not in decoded:
        return ""
    return decoded


# A two-column body table puts each row's label in its first cell. A row whose
# label names a working condition is moved out of the open section. Other labels
# (a required-skills label, a job track) introduce requirement rows of their own.
_CONDITION_ROW_LABELS = frozenset(
    {
        "고용형태",
        "근무형태",
        "급여",
        "연봉",
        "근무지",
        "근무지역",
        "근무시간",
        "근무요일/시간",
        "모집인원",
        "채용인원",
        "접수방법",
        "접수기간",
    }
)
# Exactly two cells: a label cell, then one value cell that holds no cell of its
# own. A header row with more columns, or a one-cell row, is not a label/value pair.
_TABLE_ROW_RE = re.compile(
    r"<tr[^>]*>\s*<t[dh][^>]*>((?:(?!</?t[dhr]\b).)*?)</t[dh]>"
    r"\s*<t[dh][^>]*>((?:(?!</?t[dhr]\b).)*?)</t[dh]>\s*</tr>",
    re.IGNORECASE | re.DOTALL,
)
# Private-use characters cannot occur in posting text, so these mark the start
# and end of one condition row in the line stream.
_CONDITION_ROW_START = "\ue000"
_CONDITION_ROW_END = "\ue001"


def _is_condition_row_label(label: str) -> bool:
    # "기술 스택 · 전형 절차" style labels join the process with another item.
    return label in _CONDITION_ROW_LABELS or label.endswith("전형절차")


def _is_plain_condition_value(value_html: str) -> bool:
    # A value holding a section heading must keep switching sections, so such a
    # row is left unmarked and the line parser reads it as before. A value with a
    # nested table never matches the row pattern.
    return not any(
        heading in _SECTION_ALIASES or heading in _SECTION_BOUNDARIES or heading in _CONDITION_HEADINGS
        for heading in map(_normalize_saramin_heading, _fragment_lines(value_html))
    )


def _mark_condition_rows(body_html: str) -> str:
    def mark(match: re.Match[str]) -> str:
        if not _is_condition_row_label(_normalize_saramin_heading(match.group(1))):
            return match.group(0)
        if not _is_plain_condition_value(match.group(2)):
            return match.group(0)
        return f"<p>{_CONDITION_ROW_START}</p>{match.group(0)}<p>{_CONDITION_ROW_END}</p>"

    return _TABLE_ROW_RE.sub(mark, body_html)


def _sections_from_body_lines(body_html: str) -> SaraminJDSections:
    sections: dict[str, list[str]] = {
        "introduction": [],
        "main_duties": [],
        "requirements": [],
        "preferred": [],
    }
    active_section: str | None = None
    saw_section = False
    # Inside a table row labelled with a working condition or the process. Only
    # that row leaves a duties, requirements, or preferred section: its lines go
    # to 포지션 소개, label included, for screening to read, and the open section
    # continues after the row.
    in_condition_row = False
    divert_condition_row = False
    for line in _fragment_lines(_mark_condition_rows(body_html)):
        if line == _CONDITION_ROW_START:
            in_condition_row = True
            divert_condition_row = saw_section and active_section in {"main_duties", "requirements", "preferred"}
            continue
        if line == _CONDITION_ROW_END:
            in_condition_row = False
            continue
        if in_condition_row and divert_condition_row:
            item = _strip_source_bullet(line)
            if item:
                sections["introduction"].append(item)
            continue
        heading = _normalize_saramin_heading(line)
        if heading in _SECTION_ALIASES:
            active_section = _SECTION_ALIASES[heading]
            saw_section = True
            continue
        if heading in _CONDITION_HEADINGS and saw_section:
            active_section = "introduction"
            continue
        if heading in _SECTION_BOUNDARIES:
            active_section = None
            continue
        item = _strip_source_bullet(line)
        if active_section is None:
            if not saw_section and item:
                sections["introduction"].append(item)
            continue
        if item:
            sections[active_section].append(item if active_section == "introduction" else f"- {item}")
    return SaraminJDSections(
        introduction=tuple(sections["introduction"]) if saw_section else (),
        main_duties=tuple(sections["main_duties"]),
        requirements=tuple(sections["requirements"]),
        preferred=tuple(sections["preferred"]),
    )


def _line_section_targets(body_html: str) -> set[str]:
    return {
        _SECTION_ALIASES[heading]
        for heading in map(_normalize_saramin_heading, _fragment_lines(body_html))
        if heading in _SECTION_ALIASES
    }


def _sections_from_body_html(body_html: str) -> SaraminJDSections:
    if not body_html:
        return _empty_sections()
    matches = []
    for match in re.finditer(r"<(h[1-6]|strong|b)[^>]*>(.*?)</\1>", body_html, re.IGNORECASE | re.DOTALL):
        tag_name = match.group(1).lower()
        if tag_name.startswith("h"):
            matches.append(match)
            continue
        if _normalize_saramin_heading(match.group(2)) in _SECTION_ALIASES:
            matches.append(match)
    if not matches:
        return _sections_from_body_lines(body_html)
    sections: dict[str, list[str]] = {
        "introduction": [],
        "main_duties": [],
        "requirements": [],
        "preferred": [],
    }
    _append_section(sections, "introduction", _section_lines(body_html[: matches[0].start()], "introduction", from_detail=False))
    for index, match in enumerate(matches):
        heading = _normalize_saramin_heading(match.group(2))
        target = _SECTION_ALIASES.get(heading, "introduction")
        content_start = match.end()
        content_end = matches[index + 1].start() if index + 1 < len(matches) else len(body_html)
        content = body_html[content_start:content_end]
        if target == "introduction":
            _append_section(sections, target, _section_lines(content, target, from_detail=False))
            continue
        # A plain-text boundary or condition line inside a heading's block ends
        # the section; otherwise hours and process notes written as paragraphs
        # under an <h2> requirement heading read as requirements. The rest of
        # the block goes to 포지션 소개 rather than being dropped: this path
        # used to keep it, and it can carry pay and location that screening reads.
        # A plain section heading starts that section again, so the lines after a
        # condition block are not all filed as 포지션 소개.
        segments: list[tuple[str, list[str]]] = [(target, [])]
        for line in _fragment_lines(content):
            line_heading = _normalize_saramin_heading(line)
            if line_heading in _SECTION_ALIASES:
                segments.append((_SECTION_ALIASES[line_heading], []))
                continue
            if segments[-1][0] != "introduction" and (
                line_heading in _CONDITION_HEADINGS or line_heading in _SECTION_BOUNDARIES
            ):
                segments.append(("introduction", []))
                if line_heading in _CONDITION_HEADINGS:
                    continue
            segments[-1][1].append(line)
        for segment_target, lines in segments:
            block = "".join(f"<p>{html_lib.escape(line)}</p>" for line in lines)
            _append_section(sections, segment_target, _section_lines(block, segment_target, from_detail=False))
    structured_sections = SaraminJDSections(
        introduction=tuple(sections["introduction"]),
        main_duties=tuple(sections["main_duties"]),
        requirements=tuple(sections["requirements"]),
        preferred=tuple(sections["preferred"]),
    )
    line_sections = _sections_from_body_lines(body_html)
    # Choose by the section headings each parser recognised, not by which
    # sections ended up non-empty: a boundary that empties a section must not
    # hand the body to the parser that missed a heading.
    line_targets = _line_section_targets(body_html)
    structured_targets = {
        _SECTION_ALIASES[heading]
        for heading in (_normalize_saramin_heading(match.group(2)) for match in matches)
        if heading in _SECTION_ALIASES
    }
    return line_sections if len(line_targets) > len(structured_targets) else structured_sections


def extract_jd_sections(html: str, job_id: str) -> SaraminJDSections:
    return _sections_from_body_html(_body_html(html, job_id))


# The detail cell renders a collapsed summary and a hidden freeform block. Its
# chrome ("상세보기", a blind "더보기" button) is text, not a requirement, and the
# freeform block repeats the section labels as plain lines, so a cell read as one
# block puts every 우대 item under 자격 요건.
_DETAIL_UI_LABELS = frozenset({"상세보기", "더보기", "접기", "펼치기"})


class _DetailChromeParser(HTMLParser):
    def __init__(self, fragment: str) -> None:
        super().__init__(convert_charrefs=False)
        self.fragment = fragment
        self.lines = [0]
        self.lines.extend(index + 1 for index, char in enumerate(fragment) if char == "\n")
        self.stacks: dict[str, list[int]] = {"div": [], "span": []}
        self.elements: list[tuple[int, int, bool]] = []

    def _offset(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in self.stacks:
            return
        marker = "crop_button" if tag == "div" else "blind"
        chrome = any(name == "class" and marker in (value or "").lower().split()
                     for name, value in attrs)
        self.stacks[tag].append(len(self.elements))
        self.elements.append((self._offset(), 0, chrome))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # Empty elements cannot contain UI text and must not consume a later close.
        pass

    def handle_endtag(self, tag: str) -> None:
        stack = self.stacks.get(tag)
        if stack:
            index = stack.pop()
            start, _, chrome = self.elements[index]
            end = self.fragment.find(">", self._offset()) + 1
            self.elements[index] = (start, end, chrome)


def _strip_detail_chrome(fragment: str) -> str:
    parser = _DetailChromeParser(fragment)
    try:
        parser.feed(fragment)
        parser.close()
    except AssertionError:
        # CPython 3.12.0 asserts on unknown marked sections such as "<![Python";
        # keep the original text rather than losing every requirement in the cell.
        return fragment
    chunks: list[str] = []
    cursor = 0
    # Starts are already ordered. Unclosed elements retain their content instead
    # of discarding the remainder of a malformed job description.
    for start, end, chrome in parser.elements:
        if chrome and end > cursor:
            if start >= cursor:
                chunks.append(fragment[cursor:start])
            cursor = end
    chunks.append(fragment[cursor:])
    return "".join(chunks)


def _append_detail_value(sections: dict[str, list[str]], target: str, value: str) -> None:
    current: str | None = target
    collected: list[str] = []

    def flush() -> None:
        if current == "introduction":
            _append_section(sections, current, list(collected))
        elif current:
            _append_section(sections, current, [f"- {item}" for item in collected])
        collected.clear()

    for line in _fragment_lines(_strip_detail_chrome(value)):
        heading = _normalize_saramin_heading(line)
        if heading in _DETAIL_UI_LABELS:
            continue
        if heading in _SECTION_ALIASES:
            flush()
            current = _SECTION_ALIASES[heading]
            continue
        if heading in _CONDITION_HEADINGS:
            flush()
            current = "introduction"
            continue
        if heading in _SECTION_BOUNDARIES:
            flush()
            current = None
            continue
        item = _strip_source_bullet(line)
        if item:
            collected.append(item)
    flush()


def extract_detail_sections(html: str) -> SaraminJDSections:
    pairs = re.findall(
        r'<dt class="tit">([^<]+)</dt>\s*<dd class="desc">\s*(.*?)\s*</dd>',
        html,
        re.DOTALL,
    )
    sections: dict[str, list[str]] = {
        "introduction": [],
        "main_duties": [],
        "requirements": [],
        "preferred": [],
    }
    for label, value in pairs:
        target = _SECTION_ALIASES.get(_normalize_saramin_heading(label))
        if target is None:
            continue
        _append_detail_value(sections, target, value)
    return SaraminJDSections(
        introduction=tuple(sections["introduction"]),
        main_duties=tuple(sections["main_duties"]),
        requirements=tuple(sections["requirements"]),
        preferred=tuple(sections["preferred"]),
    )


@dataclass(frozen=True)
class SaraminAdapter:
    name: str = "saramin"
    supports_search: bool = True

    def native_role_mapping(self) -> dict[str, object]:
        return {}

    def search(
        self,
        query: str,
        *,
        config: Any,
        state: Any,
        http: HttpClient | None = None,
    ) -> PaginatedItems:
        del state
        http_client = http or config.http_client
        platform = config.platforms[self.name]
        filters = getattr(config, "filters", {})
        min_experience = filters.get("api_min_experience")
        max_experience = filters.get("api_max_experience")
        all_items: list[dict] = []
        seen_ids: set[str] = set()
        seen_pages: set[tuple[str, ...]] = set()
        page = 1
        pages_fetched = 0
        deadline = time.monotonic() + _MAX_SECONDS
        observed_count: int | None = None
        saw_count = False
        counts_valid = True

        def result(*, complete: bool, stop_reason: StopReason) -> PaginatedItems:
            _LOGGER.info("Saramin search finished query=%r pages=%d collected=%d stop=%s", query, pages_fetched, len(all_items), stop_reason)
            total_count = observed_count if saw_count and counts_valid else None
            return PaginatedItems(
                items=tuple(self._to_candidate(item, platform.base_url) for item in all_items),
                total_count=total_count,
                complete=complete,
                pages_fetched=pages_fetched,
                stop_reason=stop_reason,
            )

        while True:
            if pages_fetched >= _MAX_PAGES:
                return result(complete=False, stop_reason="safety_page_limit")
            now = time.monotonic()
            if now >= deadline:
                return result(complete=False, stop_reason="safety_time_limit")
            request_timeout = max(1, min(15, int(deadline - now)))
            params = {
                "searchword": query,
                "searchType": "search",
                "page": page,
            }
            if min_experience not in (None, "") and max_experience not in (None, ""):
                params["exp_cd"] = 2
                params["exp_min"] = min_experience
                params["exp_max"] = max_experience
                params["exp_none"] = "y"
            query_string = urlencode(params)
            try:
                data = http_client.request_json(
                    f"{SARAMIN_MOBILE_BASE}/search/get-recruit-list?{query_string}",
                    headers=SARAMIN_HEADERS,
                    timeout=request_timeout,
                )
            except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
                _LOGGER.warning("Saramin search failed query=%r page=%d: %s", query, page, exc)
                if not all_items:
                    raise
                return result(complete=False, stop_reason="request_error")
            pages_fetched += 1
            if time.monotonic() >= deadline:
                return result(complete=False, stop_reason="safety_time_limit")
            if not isinstance(data, Mapping):
                counts_valid = False
                return result(complete=False, stop_reason="malformed_response")
            count = _normalize_count(data.get("count"))
            if count is None:
                counts_valid = False
            elif not saw_count:
                observed_count = count
                saw_count = True
            elif observed_count != count:
                counts_valid = False
            inner_html = data.get("innerHTML")
            if not isinstance(inner_html, str):
                counts_valid = False
                return result(complete=False, stop_reason="malformed_response")
            if not inner_html.strip():
                return result(complete=True, stop_reason="api_end")
            parsed = parse_search_html(inner_html)
            if not parsed:
                return result(complete=False, stop_reason="malformed_page")
            fingerprint = page_fingerprint(parsed)
            if fingerprint in seen_pages:
                return result(complete=False, stop_reason="repeated_page")
            seen_pages.add(fingerprint)
            new_items: list[dict] = []
            for item in parsed:
                item_id = str(item.get("id", ""))
                if item_id in seen_ids:
                    continue
                seen_ids.add(item_id)
                new_items.append(item)
            if not new_items:
                return result(complete=False, stop_reason="no_new_items")
            all_items.extend(new_items)
            _LOGGER.info("Saramin search query=%r page=%d collected=%d interval=%.1fs", query, page, len(all_items), float(config.rate_limits.get(self.name, 0.0)))
            page += 1
            if pages_fetched >= _MAX_PAGES:
                return result(complete=False, stop_reason="safety_page_limit")
            delay = float(config.rate_limits.get(self.name, 0.0))
            if delay > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return result(complete=False, stop_reason="safety_time_limit")
                time.sleep(min(delay, remaining))

    def _to_candidate(self, item: dict, base_url: str) -> SearchCandidate:
        rec_idx = str(item.get("id", ""))
        return SearchCandidate(
            platform=self.name,
            job_id=rec_idx,
            raw_id=rec_idx,
            title=(item.get("title") or "").strip(),
            company=(item.get("company") or "").strip(),
            experience=(item.get("experience") or "").strip(),
            url=f"{base_url}/zf_user/jobs/relay/view?rec_idx={rec_idx}",
        )


def parse_search_html(inner_html: str) -> list[dict]:
    cards = re.split(r'(?=<div\s+id="list_\d+"\s+class="recruit_container)', inner_html)
    results: list[dict] = []
    for card in cards:
        rec_match = re.search(r'data-rec_idx=(\d+)', card)
        if not rec_match:
            continue
        rec_idx = rec_match.group(1)
        title_match = re.search(r'class="tit">(.*?)</p>', card, re.DOTALL)
        title = ""
        if title_match:
            title = re.sub(r"<[^>]+>", "", title_match.group(1)).strip()
        company_match = re.search(r'class="corp_name">(.*?)</span>', card, re.DOTALL)
        company = ""
        if company_match:
            company = re.sub(r"<[^>]+>", "", company_match.group(1)).strip()
        meta_match = re.search(r'class="meta">(.*?)</div>', card, re.DOTALL)
        experience = ""
        if meta_match:
            spans = re.findall(r"<span>([^<]+)</span>", meta_match.group(1))
            for span in spans:
                if _EXPERIENCE_RE.search(span):
                    experience = span.strip()
                    break
        results.append({
            "id": rec_idx,
            "title": title,
            "company": company,
            "experience": experience,
        })
    return results


def extract_csn_from_html(html: str) -> str | None:
    match = re.search(r"csn=([A-Za-z0-9+/=]+)", html)
    return match.group(1) if match else None


def extract_detail_fields(html: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    pairs = re.findall(
        r'<dt class="tit">([^<]+)</dt>\s*<dd class="desc">\s*(.*?)\s*</dd>',
        html,
        re.DOTALL,
    )
    for label, value in pairs:
        # The 급여 cell appends a tooltip with the legal minimum wage after the
        # offered amount; drop it so the notice is never read as the offer.
        # Only that salary tooltip is cut: other cells keep text after theirs.
        value = re.split(
            r'<div\s+class="toolTipWrap\s+salary_wrap\b', value, maxsplit=1
        )[0]
        clean = re.sub(r"<[^>]+>", " ", value)
        clean = re.sub(r"\s+", " ", clean).strip()
        fields[label.strip()] = clean
    if "경력" not in fields:
        meta = re.search(
            r'<meta\s+name="description"\s+content="([^"]*)"',
            html,
        )
        if meta:
            exp = re.search(r"경력:([^,]+)", meta.group(1))
            if exp:
                fields["경력"] = exp.group(1).strip()
    return fields


def extract_jd_body(html: str, job_id: str) -> str:
    decoded = _body_html(html, job_id)
    if not decoded:
        return ""
    return "\n".join(_fragment_lines(decoded))


def extract_company_from_detail(html: str) -> str:
    match = re.search(r'class="corp_name[^"]*"[^>]*>([^<]+)', html)
    if match:
        return match.group(1).strip()
    return ""


def extract_position_from_detail(html: str) -> str:
    title_match = re.search(r"<title>([^<]+)</title>", html)
    if not title_match:
        return ""
    raw = title_match.group(1).strip()
    raw = re.sub(r"\s*\(D-\d+\)\s*", " ", raw)
    raw = re.sub(r"\s*-\s*사람인\s*$", "", raw)
    raw = re.sub(r"^\[[^\]]+\]\s*", "", raw)
    return raw.strip()


@dataclass(frozen=True)
class SaraminCompanyInfo:
    name: str = ""
    industry: str = ""
    company_type: str = ""
    founded_date: str = ""
    employee_count: int | None = None
    avg_salary_manwon: int | None = None
    ceo: str = ""
    address: str = ""
    homepage: str = ""


def saramin_company_http(
    csn: str,
    http: HttpClient | None = None,
) -> SaraminCompanyInfo:
    client = http or UrllibHttpClient()
    page_html = client.request_text(
        f"{SARAMIN_MOBILE_BASE}/job-search/company-info-view?csn={csn}",
        headers={"Referer": f"{SARAMIN_MOBILE_BASE}/"},
    )
    info = _parse_company_jsonld(page_html)
    try:
        salary_data = client.request_json(
            f"{SARAMIN_MOBILE_BASE}/job-search/get-average-salary?csn={csn}",
            headers={"Referer": f"{SARAMIN_MOBILE_BASE}/"},
        )
        salary_html = salary_data.get("html", "")
        salary_text = re.sub(r"<[^>]+>", "", salary_html)
        salary_match = re.search(r"(\d[\d,]+)\s*만원", salary_text)
        if salary_match:
            info = SaraminCompanyInfo(
                name=info.name,
                industry=info.industry,
                company_type=info.company_type,
                founded_date=info.founded_date,
                employee_count=info.employee_count,
                avg_salary_manwon=int(salary_match.group(1).replace(",", "")),
                ceo=info.ceo,
                address=info.address,
                homepage=info.homepage,
            )
    except (OSError, RuntimeError, ValueError):
        pass
    return info


def _parse_company_jsonld(html: str) -> SaraminCompanyInfo:
    jsonld_blocks = re.findall(
        r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>',
        html,
        re.DOTALL,
    )
    for block in jsonld_blocks:
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        if data.get("@type") != "Organization":
            continue
        description = data.get("description", "")
        company_type = ""
        type_match = re.search(r"기업형태\s*:\s*([^,|\"]+)", description)
        if type_match:
            company_type = type_match.group(1).strip()
        employees_raw = data.get("numberOfEmployees") or {}
        employee_count = None
        if isinstance(employees_raw, dict):
            try:
                employee_count = int(employees_raw.get("value", 0))
            except (ValueError, TypeError):
                pass
        same_as = data.get("sameAs") or []
        homepage = ""
        if isinstance(same_as, list) and same_as:
            homepage = same_as[0]
        founder = data.get("founder") or {}
        ceo = ""
        if isinstance(founder, dict):
            ceo = (founder.get("name") or "").strip()
        address_raw = data.get("address") or {}
        address = ""
        if isinstance(address_raw, dict):
            address = (address_raw.get("name") or "").strip()
        return SaraminCompanyInfo(
            name=(data.get("legalName") or data.get("name") or "").strip(),
            industry=(data.get("makesOffer", {}).get("name") or "").strip() if isinstance(data.get("makesOffer"), dict) else "",
            company_type=company_type,
            founded_date=(data.get("foundingDate") or "").strip(),
            employee_count=employee_count,
            ceo=ceo,
            address=address,
            homepage=homepage,
        )
    return SaraminCompanyInfo()


def format_company_markdown(info: SaraminCompanyInfo) -> str:
    founded_year = ""
    if info.founded_date and len(info.founded_date) >= 4:
        founded_year = info.founded_date[:4]
    display_type = info.company_type
    lines = [
        f"# {info.name}",
        "",
        "## 기업 정보",
        "",
        "| 항목 | 내용 |",
        "|------|------|",
    ]
    if info.industry:
        lines.append(f"| 업종 | {info.industry} |")
    if display_type:
        lines.append(f"| 기업형태 | {display_type} |")
    lines.append("| 스타트업 여부 | 아니오 |")
    if founded_year:
        lines.append(f"| 설립 | {founded_year}년 |")
    if info.employee_count is not None:
        lines.append(f"| 직원수 | {info.employee_count:,}명 |")
    if info.ceo:
        lines.append(f"| 대표자 | {info.ceo} |")
    if info.address:
        lines.append(f"| 주소 | {info.address} |")
    if info.homepage:
        lines.append(f"| 홈페이지 | {info.homepage} |")
    if info.avg_salary_manwon is not None:
        lines.extend([
            "",
            "## 연봉 정보",
            "",
            f"평균 연봉 **{info.avg_salary_manwon:,}만원**",
        ])
    lines.extend([
        "",
        "---",
        "",
        f"*추출일: 사람인 모바일 API*",
        f"*출처: {SARAMIN_MOBILE_BASE}*",
        "",
    ])
    return "\n".join(lines)
