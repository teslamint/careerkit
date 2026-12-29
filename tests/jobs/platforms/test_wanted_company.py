from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

import pytest

from careerkit.jobs.adapters.platforms.wanted import (
    WANTED_BASE_URL,
    format_wanted_company_markdown,
    wanted_company_http,
    wanted_company_matches,
    wanted_search_company_id,
)


def _flight_html(dehydrate_state: dict, *, text_rows: dict[str, str] | None = None) -> str:
    """Build an App Router page whose flight stream carries ``dehydrateState``."""
    flight = "0:" + json.dumps({"dehydrateState": dehydrate_state}, ensure_ascii=False) + "\n"
    for row_id, text in (text_rows or {}).items():
        flight += f"{row_id}:T{len(text.encode('utf-8')):x},{text}"
    return f"<script>self.__next_f.push([1,{json.dumps(flight, ensure_ascii=False)}])</script>"


def _make_wanted_company_html(info: dict, summary: dict) -> str:
    queries = [
        {"queryKey": ["companyInfo", "12345"], "state": {"data": info}},
        {"queryKey": ["companySummary", "abc123"], "state": {"data": summary}},
        {"queryKey": ["companyHire", "12345"], "state": {"data": {"jobs": []}}},
    ]
    return _flight_html({"mutations": [], "queries": queries})


SAMPLE_INFO = {
    "name": "테스트랩스(커넥팅)",
    "industryName": "IT, 컨텐츠",
    "foundedYear": 2018,
    "age": 8,
    "status": "RUNNING",
    "location": "서울 강남구",
    "mainTags": [{"id": 1, "title": "50명이하", "tag_category_id": 3}],
    "companyTags": [
        {"id": 2, "title": "스톡옵션", "tag_category_id": 7},
        {"id": 1, "title": "50명이하", "tag_category_id": 3},
    ],
    "description": "글로벌 소셜 플랫폼",
    "link": "https://example.com",
    "address": {"full_location": "서울 강남구 언주로 540"},
}

SAMPLE_SUMMARY = {
    "detail": {
        "foundedYear": 2018,
        "npsEmployeeCount": 24,
        "totalSales": 3833582000,
        "salary": 48002444,
        "hiredCount": 15,
        "leftCount": 13,
    },
    "salary": {"salary": 48002444, "source": "NPS"},
    "employee": {"total": 24, "hired": 15, "left": 13},
    "sales": {"total": 3833582000, "source": "KODATA", "updatedAt": "2023-12-31"},
}


class _FakeHttp:
    def __init__(self, text: str):
        self._text = text

    def request_text(self, url: str, **kw) -> str:
        return self._text

    def request_json(self, url: str, **kw) -> dict:
        raise NotImplementedError


class _FakeSearchApi:
    def __init__(self, payload: Any):
        self._payload = payload
        self.urls: list[str] = []

    def request_text(self, url: str, **kw) -> str:
        raise AssertionError("company search must use the JSON API")

    def request_json(self, url: str, **kw) -> Any:
        self.urls.append(url)
        return self._payload


class TestWantedCompanyHttp:
    def test_parses_full_data(self):
        html = _make_wanted_company_html(SAMPLE_INFO, SAMPLE_SUMMARY)
        info = wanted_company_http(12345, http=_FakeHttp(html))

        assert info.company_id == 12345
        assert info.name == "테스트랩스(커넥팅)"
        assert info.industry == "IT, 컨텐츠"
        assert info.founded_year == 2018
        assert info.location == "서울 강남구 언주로 540"
        assert info.employee_count == 24
        assert info.avg_salary_manwon == 4800
        assert info.hired_1y == 15
        assert info.left_1y == 13
        assert info.total_sales_eok == 38.3
        assert info.sales_year == "2023"
        assert "50명이하" in info.tags
        assert "스톡옵션" in info.tags
        assert info.description == "글로벌 소셜 플랫폼"
        assert info.homepage == "https://example.com"

    def test_tags_deduplicated(self):
        html = _make_wanted_company_html(SAMPLE_INFO, SAMPLE_SUMMARY)
        info = wanted_company_http(12345, http=_FakeHttp(html))
        assert info.tags.count("50명이하") == 1

    def test_salary_won_to_manwon(self):
        html = _make_wanted_company_html(SAMPLE_INFO, SAMPLE_SUMMARY)
        info = wanted_company_http(12345, http=_FakeHttp(html))
        assert info.avg_salary_manwon == 4800

    def test_sales_won_to_eok(self):
        html = _make_wanted_company_html(SAMPLE_INFO, SAMPLE_SUMMARY)
        info = wanted_company_http(12345, http=_FakeHttp(html))
        assert info.total_sales_eok == 38.3

    def test_missing_flight_payload_raises(self):
        with pytest.raises(ValueError, match="missing Wanted flight payload"):
            wanted_company_http(12345, http=_FakeHttp("<html></html>"))

    def test_missing_company_info_query_raises(self):
        html = _flight_html({"mutations": [], "queries": []})
        with pytest.raises(ValueError, match="companyInfo"):
            wanted_company_http(12345, http=_FakeHttp(html))

    def test_adjacent_text_rows_are_split_by_byte_length(self):
        # Text rows carry no trailing newline, so two rows can sit back to back.
        first = "첫 번째 긴 소개 문단입니다. " * 5
        description = "두 번째 긴 소개 문단입니다. " * 5
        info = dict(SAMPLE_INFO, description="$b")
        queries = [
            {"queryKey": ["companyInfo", "12345"], "state": {"data": info}},
            {"queryKey": ["companySummary", "abc123"], "state": {"data": SAMPLE_SUMMARY}},
        ]
        html = _flight_html({"queries": queries}, text_rows={"a": first, "b": description})
        result = wanted_company_http(12345, http=_FakeHttp(html))
        assert result.description == description.strip()

    def test_id_less_hint_row_between_text_rows_is_skipped(self):
        # Real streams carry hint rows such as ':HL[...]' with no row id.
        description = "세 번째 줄 뒤의 회사 소개 문단입니다. " * 5
        info = dict(SAMPLE_INFO, description="$b")
        queries = [
            {"queryKey": ["companyInfo", "12345"], "state": {"data": info}},
            {"queryKey": ["companySummary", "abc123"], "state": {"data": SAMPLE_SUMMARY}},
        ]
        first = "앞 줄 본문입니다. " * 3
        flight = (
            "0:" + json.dumps({"dehydrateState": {"queries": queries}}, ensure_ascii=False) + "\n"
            + f"a:T{len(first.encode('utf-8')):x},{first}"
            + ':HL["https://asset.example/chunk.css","style"]\n'
            + f"b:T{len(description.encode('utf-8')):x},{description}"
        )
        html = f"<script>self.__next_f.push([1,{json.dumps(flight, ensure_ascii=False)}])</script>"
        result = wanted_company_http(12345, http=_FakeHttp(html))
        assert result.description == description.strip()

    def test_truncated_text_row_raises(self):
        info = dict(SAMPLE_INFO, description="$a")
        queries = [{"queryKey": ["companyInfo", "12345"], "state": {"data": info}}]
        flight = "0:" + json.dumps({"dehydrateState": {"queries": queries}}, ensure_ascii=False) + "\n" + "a:T5,hel"
        html = f"<script>self.__next_f.push([1,{json.dumps(flight)}])</script>"
        with pytest.raises(ValueError, match="truncated"):
            wanted_company_http(12345, http=_FakeHttp(html))

    def test_unterminated_final_row_raises(self):
        # A stream cut inside a text row header ("a:T") leaves an unterminated
        # model row; registering "a" as a model id would hide the missing text.
        info = dict(SAMPLE_INFO, description="$a")
        queries = [{"queryKey": ["companyInfo", "12345"], "state": {"data": info}}]
        flight = "0:" + json.dumps({"dehydrateState": {"queries": queries}}, ensure_ascii=False) + "\n" + "a:T"
        html = f"<script>self.__next_f.push([1,{json.dumps(flight)}])</script>"
        with pytest.raises(ValueError, match="truncated"):
            wanted_company_http(12345, http=_FakeHttp(html))

    def test_reference_absent_from_the_stream_raises(self):
        info = dict(SAMPLE_INFO, description="$a")
        queries = [{"queryKey": ["companyInfo", "12345"], "state": {"data": info}}]
        with pytest.raises(ValueError, match="unresolved"):
            wanted_company_http(12345, http=_FakeHttp(_flight_html({"queries": queries})))

    def test_reference_to_an_outlined_model_row_does_not_fail_the_lookup(self):
        # "$<id>" can also point at another model row (an object or array) in an
        # unrelated query; that must not break the company lookup.
        queries = [
            {"queryKey": ["companyInfo", "12345"], "state": {"data": SAMPLE_INFO}},
            {"queryKey": ["companySummary", "abc123"], "state": {"data": SAMPLE_SUMMARY}},
            {"queryKey": ["companyHire", "12345"], "state": {"data": "$c"}},
        ]
        flight = (
            "0:" + json.dumps({"dehydrateState": {"queries": queries}}, ensure_ascii=False) + "\n"
            + 'c:{"jobs":[]}\n'
        )
        html = f"<script>self.__next_f.push([1,{json.dumps(flight, ensure_ascii=False)}])</script>"
        result = wanted_company_http(12345, http=_FakeHttp(html))
        assert result.name == "테스트랩스(커넥팅)"

    def test_escaped_dollar_string_is_unescaped(self):
        # Flight prefixes a plain string that starts with "$" with one more "$".
        info = dict(SAMPLE_INFO, description="$$100 투자 유치")
        queries = [
            {"queryKey": ["companyInfo", "12345"], "state": {"data": info}},
            {"queryKey": ["companySummary", "abc123"], "state": {"data": SAMPLE_SUMMARY}},
        ]
        result = wanted_company_http(12345, http=_FakeHttp(_flight_html({"queries": queries})))
        assert result.description == "$100 투자 유치"

    def test_hoisted_description_reference_is_resolved(self):
        # Long strings are hoisted into a separate text row and referenced as "$<id>".
        description = "긴 회사 소개 문단입니다. " * 10
        info = dict(SAMPLE_INFO, description="$2f")
        queries = [
            {"queryKey": ["companyInfo", "12345"], "state": {"data": info}},
            {"queryKey": ["companySummary", "abc123"], "state": {"data": SAMPLE_SUMMARY}},
        ]
        html = _flight_html({"queries": queries}, text_rows={"2f": description})
        result = wanted_company_http(12345, http=_FakeHttp(html))
        assert result.description == description.strip()

    def test_empty_summary_produces_none_fields(self):
        html = _make_wanted_company_html(SAMPLE_INFO, {})
        info = wanted_company_http(12345, http=_FakeHttp(html))
        assert info.name == "테스트랩스(커넥팅)"
        assert info.avg_salary_manwon is None
        assert info.total_sales_eok is None
        assert info.hired_1y is None

    def test_zero_salary_preserves_zero(self):
        summary = {
            "detail": {},
            "salary": {"salary": 0, "source": "NPS"},
            "employee": {"total": 11, "hired": 3, "left": 0},
            "sales": {"total": 0, "source": "KODATA", "updatedAt": "2024-12-31"},
        }
        html = _make_wanted_company_html(SAMPLE_INFO, summary)
        info = wanted_company_http(12345, http=_FakeHttp(html))
        assert info.avg_salary_manwon == 0
        assert info.total_sales_eok == 0.0

    def test_zero_left_preserves_zero(self):
        summary = dict(SAMPLE_SUMMARY)
        summary["employee"] = {"total": 11, "hired": 3, "left": 0}
        html = _make_wanted_company_html(SAMPLE_INFO, summary)
        info = wanted_company_http(12345, http=_FakeHttp(html))
        assert info.left_1y == 0

    def test_null_location_and_address_produce_empty_location(self):
        info = dict(SAMPLE_INFO, location=None, address=None)
        html = _make_wanted_company_html(info, SAMPLE_SUMMARY)
        result = wanted_company_http(12345, http=_FakeHttp(html))
        assert result.location == ""

    def test_string_company_id_coerced(self):
        html = _make_wanted_company_html(SAMPLE_INFO, SAMPLE_SUMMARY)
        info = wanted_company_http("12345", http=_FakeHttp(html))
        assert info.company_id == 12345


class TestFormatWantedCompanyMarkdown:
    def test_contains_required_sections(self):
        html = _make_wanted_company_html(SAMPLE_INFO, SAMPLE_SUMMARY)
        info = wanted_company_http(12345, http=_FakeHttp(html))
        md = format_wanted_company_markdown(info)
        assert "# 테스트랩스(커넥팅)" in md
        assert "4,800만원" in md
        assert "24명" in md
        assert "38.3억원" in md
        assert "2018년" in md


class TestWantedCompanyMatches:
    def test_exact_name_and_industry_match_returns_true(self):
        html = _make_wanted_company_html(SAMPLE_INFO, SAMPLE_SUMMARY)
        info = wanted_company_http(12345, http=_FakeHttp(html))

        assert wanted_company_matches(
            info,
            "테스트랩스(커넥팅)",
            verify_industry="IT",
        ) is True

    def test_location_only_corroboration_returns_true(self):
        html = _make_wanted_company_html(SAMPLE_INFO, SAMPLE_SUMMARY)
        info = wanted_company_http(12345, http=_FakeHttp(html))

        assert wanted_company_matches(
            info,
            "테스트랩스(커넥팅)",
            verify_location="서울 강남구",
        ) is True

    def test_name_mismatch_returns_false(self):
        html = _make_wanted_company_html(SAMPLE_INFO, SAMPLE_SUMMARY)
        info = wanted_company_http(12345, http=_FakeHttp(html))

        assert wanted_company_matches(
            info,
            "다른회사",
            verify_industry="IT",
        ) is False

    def test_unsafe_detail_text_returns_false(self):
        unsafe_info = dict(SAMPLE_INFO)
        unsafe_info["industryName"] = "IT|보안"
        html = _make_wanted_company_html(unsafe_info, SAMPLE_SUMMARY)
        info = wanted_company_http(12345, http=_FakeHttp(html))

        assert wanted_company_matches(
            info,
            "테스트랩스(커넥팅)",
            verify_industry="IT",
        ) is False

    def test_invalid_metrics_return_false(self):
        bad_summary = dict(SAMPLE_SUMMARY)
        bad_summary["detail"] = dict(SAMPLE_SUMMARY["detail"], foundedYear=1799)
        bad_summary["salary"] = {"salary": 10_000_010_000, "source": "NPS"}
        html = _make_wanted_company_html(SAMPLE_INFO, bad_summary)
        info = wanted_company_http(12345, http=_FakeHttp(html))

        assert wanted_company_matches(
            info,
            "테스트랩스(커넥팅)",
            verify_industry="IT",
        ) is False


class TestWantedSearchCompanyId:
    def _make_search_html(self, results: list[dict]) -> "_FakeSearchApi":
        return _FakeSearchApi({"total_count": len(results), "data": results})

    def test_exact_match_returns_id(self):
        html = self._make_search_html([
            {"id": 12345, "name": "테스트랩스", "industry_name": "IT", "location": "서울"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_industry="IT", http=html
        )
        assert result == 12345

    def test_name_mismatch_returns_none(self):
        html = self._make_search_html([
            {"id": 9999, "name": "다른회사", "industry_name": "IT", "location": "서울"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_industry="IT", http=html
        )
        assert result is None

    def test_no_corroboration_returns_none(self):
        html = self._make_search_html([
            {"id": 12345, "name": "테스트랩스", "industry_name": "금융", "location": "부산"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_industry="IT", verify_location="서울", http=html
        )
        assert result is None

    def test_no_verify_fields_rejects_name_only_match(self):
        html = self._make_search_html([
            {"id": 12345, "name": "테스트랩스"},
        ])
        result = wanted_search_company_id("테스트랩스", http=html)
        assert result is None

    def test_http_failure_returns_none(self):
        class _FailHttp:
            def request_text(self, url, **kw):
                raise AssertionError("company search must use the JSON API")

            def request_json(self, url, **kw):
                raise OSError("network down")

        result = wanted_search_company_id("테스트랩스", verify_industry="IT", http=_FailHttp())
        assert result is None

    def test_empty_results_returns_none(self):
        html = self._make_search_html([])
        result = wanted_search_company_id("테스트랩스", http=html)
        assert result is None

    def test_location_only_match_returns_id(self):
        html = self._make_search_html([
            {"id": 12345, "name": "테스트랩스", "location": "서울"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_location="서울", http=html
        )
        assert result == 12345

    def test_industry_wrong_but_location_right_returns_id(self):
        html = self._make_search_html([
            {"id": 12345, "name": "테스트랩스", "industry_name": "금융", "location": "서울"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_industry="IT", verify_location="서울", http=html
        )
        assert result == 12345

    def test_industry_only_no_match_returns_none(self):
        html = self._make_search_html([
            {"id": 12345, "name": "테스트랩스", "industry_name": "금융"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_industry="IT", http=html
        )
        assert result is None

    def test_industry_substring_false_positive_returns_none(self):
        html = self._make_search_html([
            {"id": 12345, "name": "테스트랩스", "industry_name": "Retail"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_industry="AI", http=html
        )
        assert result is None

    def test_camelcase_industry_key_accepted(self):
        html = self._make_search_html([
            {"id": 12345, "name": "테스트랩스", "industryName": "IT"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_industry="IT", http=html
        )
        assert result == 12345

    def test_skips_first_non_match_finds_second(self):
        html = self._make_search_html([
            {"id": 1111, "name": "다른회사", "industry_name": "IT"},
            {"id": 12345, "name": "테스트랩스", "industry_name": "IT"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_industry="IT", http=html
        )
        assert result == 12345

    def test_hierarchical_location_match_returns_id(self):
        html = self._make_search_html([
            {"id": 12345, "name": "테스트랩스", "location": "서울 강남구 언주로 540"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_location="서울 강남구", http=html
        )
        assert result == 12345

    def test_malformed_result_name_returns_none_without_raising(self):
        html = self._make_search_html([
            {"id": 12345, "name": 1234, "industry_name": "IT"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_industry="IT", http=html
        )
        assert result is None

    def test_malformed_result_id_returns_none_without_raising(self):
        html = self._make_search_html([
            {"id": "abc", "name": "테스트랩스", "industry_name": "IT"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_industry="IT", http=html
        )
        assert result is None

    def test_non_list_data_returns_none(self):
        api = _FakeSearchApi({"data": {"id": 12345, "name": "테스트랩스"}})
        assert wanted_search_company_id("테스트랩스", verify_industry="IT", http=api) is None

    def test_non_object_payload_returns_none(self):
        api = _FakeSearchApi([{"id": 12345, "name": "테스트랩스", "industry_name": "IT"}])
        assert wanted_search_company_id("테스트랩스", verify_industry="IT", http=api) is None

    def test_queries_the_company_search_api(self):
        api = self._make_search_html([{"id": 12345, "name": "테스트랩스", "industry_name": "IT"}])
        wanted_search_company_id("테스트랩스", verify_industry="IT", http=api)
        assert api.urls == [f"{WANTED_BASE_URL}/api/chaos/search/v1/company?query={quote('테스트랩스')}"]

    def test_continues_after_malformed_result_row(self):
        html = self._make_search_html([
            {"id": "abc", "name": "테스트랩스", "industry_name": "IT"},
            {"id": 12345, "name": "테스트랩스", "industry_name": "IT"},
        ])
        result = wanted_search_company_id(
            "테스트랩스", verify_industry="IT", http=html
        )
        assert result == 12345
