from __future__ import annotations

import base64
from collections.abc import Sequence
import textwrap
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

from careerkit.jobs.adapters.platforms.saramin import (
    SaraminAdapter,
    SaraminCompanyInfo,
    extract_company_from_detail,
    extract_csn_from_html,
    extract_detail_fields,
    extract_detail_sections,
    extract_jd_body,
    extract_jd_sections,
    extract_position_from_detail,
    format_company_markdown,
    parse_search_html,
)
from careerkit.jobs.application.company_info import parse_company_file, validate_company


SEARCH_CARD_HTML = textwrap.dedent("""\
    <svg xmlns="http://www.w3.org/2000/svg" style="display:none"></svg>
    <div id="list_54600001" class="recruit_container list_link recruit"
         data-data_layer="keyword_free|paid_n" data-rec_idx=54600001>
        <a href="/job-search/view?rec_idx=54600001" class="link">
            <div class="list">
                <p class="tit">회사명 <strong>백엔드</strong> 개발자 모집</p>
                <div class="meta">
                    <span>서울 중구 외</span><span>사내대출</span>
                </div>
                <div class="corp">
                    <span class="corp_name">샘플회사</span>
                </div>
                <div class="applicant"><span class="date">D-6</span></div>
            </div>
        </a>
    </div>
    <div id="list_54600002" class="recruit_container list_link recruit"
         data-data_layer="keyword_free|paid_n" data-rec_idx=54600002>
        <a href="/job-search/view?rec_idx=54600002" class="link">
            <div class="list">
                <p class="tit">[그룹명] 백엔드 개발자 채용</p>
                <div class="meta">
                    <span>서울 강남구</span><span>신입·경력</span><span>대졸↑</span>
                </div>
                <div class="corp">
                    <span class="corp_name">다른샘플회사</span>
                </div>
                <div class="applicant"><span class="date">~09.20(일)</span></div>
            </div>
        </a>
    </div>
    <div id="list_54700001" class="recruit_container list_link recruit"
         data-data_layer="keyword_free|paid_n" data-rec_idx=54700001>
        <a href="/job-search/view?rec_idx=54700001" class="link">
            <div class="list">
                <p class="tit">시니어 백엔드 개발자</p>
                <div class="meta">
                    <span>서울 성동구</span><span>경력3년↑</span><span>대졸↑</span>
                </div>
                <div class="corp">
                    <span class="corp_name">테스트회사</span>
                </div>
                <div class="applicant"><span class="date">D-14</span></div>
            </div>
        </a>
    </div>
""")

SEARCH_CARD_HTML_PAGE_2 = textwrap.dedent("""\
    <div id="list_54700002" class="recruit_container list_link recruit"
         data-data_layer="keyword_free|paid_n" data-rec_idx=54700002>
        <a href="/job-search/view?rec_idx=54700002" class="link">
            <div class="list">
                <p class="tit">플랫폼 백엔드 엔지니어</p>
                <div class="meta">
                    <span>서울 강남구</span><span>경력 5~10년</span><span>대졸↑</span>
                </div>
                <div class="corp">
                    <span class="corp_name">페이지투컴퍼니</span>
                </div>
                <div class="applicant"><span class="date">D-10</span></div>
            </div>
        </a>
    </div>
""")


def _search_card_html(job_id: int) -> str:
    return textwrap.dedent(
        f"""\
        <div id="list_{job_id}" class="recruit_container list_link recruit"
             data-data_layer="keyword_free|paid_n" data-rec_idx={job_id}>
            <a href="/job-search/view?rec_idx={job_id}" class="link">
                <div class="list">
                    <p class="tit">Backend Engineer {job_id}</p>
                    <div class="meta">
                        <span>서울 강남구</span><span>경력5년↑</span><span>대졸↑</span>
                    </div>
                    <div class="corp">
                        <span class="corp_name">테스트회사</span>
                    </div>
                </div>
            </a>
        </div>
        """
    )

DETAIL_PAGE_HTML = textwrap.dedent("""\
    <html>
    <head><title>[회사명] 백엔드 개발자 채용 (D-30) - 사람인</title></head>
    <body>
    <span class="corp_name">테스트회사</span>
    <a href="/job-search/company-info-view?csn=VGVzdENvbXBhbnlDc24xMjM0NQ==">기업정보</a>
    <dl>
        <dt class="tit">근무형태</dt>
        <dd class="desc">정규직</dd>
        <dt class="tit">급여</dt>
        <dd class="desc">면접 후 결정</dd>
        <dt class="tit">지역</dt>
        <dd class="desc">서울 강남구</dd>
        <dt class="tit">경력</dt>
        <dd class="desc">경력 1~4년</dd>
        <dt class="tit">우대사항</dt>
        <dd class="desc">해당직무 근무경험</dd>
        <dt class="tit">전형절차</dt>
        <dd class="desc">서류전형 1차 인터뷰 2차 인터뷰 최종합격</dd>
        <dt class="tit">급여제도</dt>
        <dd class="desc">인센티브제,4대 보험</dd>
        <dt class="tit">조직문화</dt>
        <dd class="desc">수평적 조직문화,야근강요 안함</dd>
    </dl>
    <script>
        var detailContents_50000001 = {
            contents: 'PGI+7YWM7Iqk7Yq47ZqM7IKsPC9iPjxicj7rsLHsl5Trk5wg6rCc67Cc7J6QIOyxhOyaqQ==',
            mobile_contents_yn: ''
        };
    </script>
    </body>
    </html>
""")



def _detail_html(*, job_id: str, encoded_body: str, detail_pairs: tuple[tuple[str, str], ...] = ()) -> str:
    detail_html = "".join(
        f'<dt class="tit">{label}</dt><dd class="desc">{value}</dd>'
        for label, value in detail_pairs
    )
    return textwrap.dedent(f"""\
        <html>
        <body>
        <dl>{detail_html}</dl>
        <script>
            var detailContents_{job_id} = {{
                contents: '{encoded_body}',
                mobile_contents_yn: ''
            }};
        </script>
        </body>
        </html>
    """)


def _encode_body(html: str) -> str:
    return base64.b64encode(html.encode(encoding="utf-8")).decode(encoding="utf-8")


COMPANY_JSONLD_HTML = textwrap.dedent("""\
    <html>
    <head><title>(주)테스트회사 기업정보</title></head>
    <body>
    <script type="application/ld+json">
    {
        "@context": "http://schema.org",
        "@type": "Organization",
        "name": "(주)테스트회사 기업정보",
        "legalName": "(주)테스트회사",
        "foundingDate": "2016-04-01",
        "numberOfEmployees": {"@type": "QuantitativeValue", "value": "120"},
        "founder": {"@type": "Person", "name": "홍길동"},
        "address": {"@type": "PostalAddress", "name": "서울 강남구 테헤란로 1"},
        "makesOffer": {"@type": "Offer", "name": "IT서비스"},
        "sameAs": ["https://example.com/"],
        "description": "기업형태 : 중소기업, 스타트업, 업종 : IT서비스"
    }
    </script>
    </body>
    </html>
""")


class TestParseSearchHtml:
    def test_extracts_cards_from_html(self) -> None:
        results = parse_search_html(SEARCH_CARD_HTML)
        assert len(results) == 3

    def test_first_card_fields(self) -> None:
        results = parse_search_html(SEARCH_CARD_HTML)
        card = results[0]
        assert card["id"] == "54600001"
        assert "백엔드" in card["title"]
        assert card["company"] == "샘플회사"

    def test_second_card_has_experience(self) -> None:
        results = parse_search_html(SEARCH_CARD_HTML)
        card = results[1]
        assert card["id"] == "54600002"
        assert card["experience"] == "신입·경력"

    def test_first_card_no_experience(self) -> None:
        results = parse_search_html(SEARCH_CARD_HTML)
        assert results[0]["experience"] == ""

    def test_third_card_arrow_experience(self) -> None:
        results = parse_search_html(SEARCH_CARD_HTML)
        assert results[2]["experience"] == "경력3년↑"
        assert results[2]["company"] == "테스트회사"

    def test_empty_html_returns_empty(self) -> None:
        assert parse_search_html("") == []
        assert parse_search_html("<div>no cards</div>") == []


class TestDetailPageParsing:
    def test_extract_company(self) -> None:
        assert extract_company_from_detail(DETAIL_PAGE_HTML) == "테스트회사"

    def test_extract_position(self) -> None:
        position = extract_position_from_detail(DETAIL_PAGE_HTML)
        assert "백엔드 개발자 채용" in position
        assert "사람인" not in position

    def test_extract_csn(self) -> None:
        csn = extract_csn_from_html(DETAIL_PAGE_HTML)
        assert csn == "VGVzdENvbXBhbnlDc24xMjM0NQ=="

    def test_extract_fields(self) -> None:
        fields = extract_detail_fields(DETAIL_PAGE_HTML)
        assert fields["근무형태"] == "정규직"
        assert fields["지역"] == "서울 강남구"
        assert fields["경력"] == "경력 1~4년"

    def test_extract_experience_from_meta_fallback(self) -> None:
        html_no_dt = textwrap.dedent("""\
            <html>
            <head>
            <meta name="description" content="테스트회사, 백엔드 개발자, 경력:경력 1~4년, 학력:대졸이상, 면접 후 결정" >
            </head>
            <body>
            <dl>
                <dt class="tit">지역</dt>
                <dd class="desc">서울 강남구</dd>
            </dl>
            </body></html>
        """)
        fields = extract_detail_fields(html_no_dt)
        assert fields["경력"] == "경력 1~4년"
        assert fields["지역"] == "서울 강남구"

    def test_extract_experience_dt_takes_priority(self) -> None:
        fields = extract_detail_fields(DETAIL_PAGE_HTML)
        assert fields["경력"] == "경력 1~4년"

    def test_extract_salary_drops_minimum_wage_tooltip(self) -> None:
        html = textwrap.dedent("""\
            <dl>
                <dt class="tit">급여</dt>
                <dd class="desc">
                    연봉 4,000 만원 (주 40시간)
                    <div class="toolTipWrap salary_wrap">
                        <span class="badge salary_badge"><span class="blind">급여</span></span>
                        <div class="toolTip type2">
                            <div class="cont">
                                <p>근무 시간 주 40시간 기준 최저임금은 1,000원 입니다.</p>
                            </div>
                            <button type="button" class="btnClose"><span class="blind">닫기</span></button>
                        </div>
                    </div>
                </dd>
            </dl>
        """)
        fields = extract_detail_fields(html)
        assert fields["급여"] == "연봉 4,000 만원 (주 40시간)"

    def test_extract_fields_keeps_text_after_other_tooltips(self) -> None:
        html = textwrap.dedent("""\
            <dl>
                <dt class="tit">근무일수</dt>
                <dd class="desc">
                    주 5일
                    <div class="toolTipWrap"><div class="toolTip"><p>안내</p></div></div>
                    (월~금)
                </dd>
            </dl>
        """)
        fields = extract_detail_fields(html)
        assert fields["근무일수"] == "주 5일 안내 (월~금)"

    def test_extract_jd_body(self) -> None:
        body = extract_jd_body(DETAIL_PAGE_HTML, "50000001")
        assert len(body) > 0

    def test_extract_jd_body_missing_returns_empty(self) -> None:
        assert extract_jd_body("<html></html>", "99999") == ""

    def test_extract_jd_body_separates_list_items(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<p>■ 자격요건</p><ul><li>Python 백엔드 개발 경험</li><li>SQL 활용 능력</li></ul>"
            ),
        )

        body = extract_jd_body(html, "123")

        assert body.splitlines() == [
            "■ 자격요건",
            "- Python 백엔드 개발 경험",
            "- SQL 활용 능력",
        ]


class TestSaraminAdapter:
    def test_supports_search(self) -> None:
        adapter = SaraminAdapter()
        assert adapter.supports_search is True
        assert adapter.name == "saramin"

    def test_search_returns_candidates(self) -> None:
        http = StubSearchHttp([
            {"count": "3", "innerHTML": SEARCH_CARD_HTML},
            {"count": "3", "innerHTML": ""},
        ])
        config = SimpleNamespace(
            http_client=http,
            platforms={"saramin": SimpleNamespace(base_url="https://www.saramin.co.kr")},
            rate_limits={},
            filters={},
        )
        result = SaraminAdapter().search("백엔드", config=config, state=None, http=http)
        assert len(result.items) == 3
        assert result.items[0].platform == "saramin"
        assert result.items[0].job_id == "54600001"
        assert "백엔드" in result.items[0].title
        assert result.items[0].company == "샘플회사"

    def test_search_url_format(self) -> None:
        http = StubSearchHttp([
            {"count": "3", "innerHTML": SEARCH_CARD_HTML},
            {"count": "3", "innerHTML": ""},
        ])
        config = SimpleNamespace(
            http_client=http,
            platforms={"saramin": SimpleNamespace(base_url="https://www.saramin.co.kr")},
            rate_limits={},
            filters={},
        )
        result = SaraminAdapter().search("백엔드", config=config, state=None, http=http)
        assert result.items[0].url == f"{config.platforms['saramin'].base_url}/zf_user/jobs/relay/view?rec_idx=54600001"

    def test_search_empty_response(self) -> None:
        http = StubSearchHttp("", count="0")
        config = SimpleNamespace(
            http_client=http,
            platforms={"saramin": SimpleNamespace(base_url="https://www.saramin.co.kr")},
            rate_limits={},
            filters={},
        )
        result = SaraminAdapter().search("없는키워드", config=config, state=None, http=http)
        assert len(result.items) == 0

    def test_not_query_independent(self) -> None:
        assert getattr(SaraminAdapter(), "query_independent", False) is False

    def test_search_omits_native_experience_params_without_minimum(self) -> None:
        http = StubSearchHttp([{"count": "0", "innerHTML": ""}])
        SaraminAdapter().search(
            "백엔드",
            config=_config(http, api_min_experience=None, api_max_experience=10),
            state=None,
            http=http,
        )
        query = parse_qs(urlparse(http.urls[0]).query)
        assert "exp_cd" not in query
        assert "exp_min" not in query
        assert "exp_max" not in query
        assert "exp_none" not in query

    def test_search_omits_native_experience_params_without_maximum(self) -> None:
        http = StubSearchHttp([{"count": "0", "innerHTML": ""}])
        SaraminAdapter().search(
            "백엔드",
            config=_config(http, api_min_experience=5, api_max_experience=None),
            state=None,
            http=http,
        )
        query = parse_qs(urlparse(http.urls[0]).query)
        assert "exp_cd" not in query
        assert "exp_min" not in query
        assert "exp_max" not in query
        assert "exp_none" not in query

    def test_search_serializes_configured_experience_range_on_first_and_next_pages(self, monkeypatch) -> None:
        http = StubSearchHttp([
            {"count": "4", "innerHTML": SEARCH_CARD_HTML},
            {"count": "4", "innerHTML": SEARCH_CARD_HTML_PAGE_2},
            {"count": "4", "innerHTML": ""},
        ])
        config = _config(http, api_min_experience=5, api_max_experience=10)
        config.rate_limits = {"saramin": 1.5}
        sleeps: list[float] = []
        monkeypatch.setattr("careerkit.jobs.adapters.platforms.saramin.time.sleep", sleeps.append)
        result = SaraminAdapter().search(
            "백엔드",
            config=config,
            state=None,
            http=http,
        )
        assert [item.job_id for item in result.items] == ["54600001", "54600002", "54700001", "54700002"]
        first_query = parse_qs(urlparse(http.urls[0]).query)
        second_query = parse_qs(urlparse(http.urls[1]).query)
        assert first_query["page"] == ["1"]
        assert second_query["page"] == ["2"]
        assert first_query["exp_cd"] == ["2"]
        assert first_query["exp_min"] == ["5"]
        assert first_query["exp_max"] == ["10"]
        assert first_query["exp_none"] == ["y"]
        assert second_query["exp_cd"] == ["2"]
        assert second_query["exp_min"] == ["5"]
        assert second_query["exp_max"] == ["10"]
        assert second_query["exp_none"] == ["y"]

        assert parse_qs(urlparse(http.urls[2]).query)["page"] == ["3"]
        assert sleeps == [1.5, 1.5]
        for url in http.urls:
            query = parse_qs(urlparse(url).query)
            assert query["exp_cd"] == ["2"]
            assert query["exp_min"] == ["5"]
            assert query["exp_max"] == ["10"]
            assert query["exp_none"] == ["y"]

    def test_search_serializes_browser_captured_experience_contract(self) -> None:
        http = StubSearchHttp([{"count": "0", "innerHTML": ""}])
        SaraminAdapter().search(
            "백엔드",
            config=_config(http, api_min_experience=5, api_max_experience=10),
            state=None,
            http=http,
        )
        assert "exp_cd=2&exp_min=5&exp_max=10&exp_none=y" in http.urls[0]

    def test_search_returns_partial_items_after_second_page_failure_and_keeps_career_params(self) -> None:
        http = StubSearchHttp([
            {"count": "4", "innerHTML": SEARCH_CARD_HTML},
            RuntimeError("page 2 unavailable"),
        ])
        result = SaraminAdapter().search(
            "백엔드",
            config=_config(http, api_min_experience=5, api_max_experience=10),
            state=None,
            http=http,
        )
        assert [item.job_id for item in result.items] == ["54600001", "54600002", "54700001"]
        assert result.complete is False
        assert result.pages_fetched == 1
        assert result.stop_reason == "request_error"
        assert result.total_count == 4
        first_query = parse_qs(urlparse(http.urls[0]).query)
        second_query = parse_qs(urlparse(http.urls[1]).query)
        assert first_query["exp_cd"] == ["2"]
        assert first_query["exp_min"] == ["5"]
        assert first_query["exp_max"] == ["10"]
        assert first_query["exp_none"] == ["y"]
        assert second_query["exp_cd"] == ["2"]
        assert second_query["exp_min"] == ["5"]
        assert second_query["exp_max"] == ["10"]
        assert second_query["exp_none"] == ["y"]

    def test_search_fetches_past_five_pages_until_empty_api_page(self) -> None:
        http = StubSearchHttp([
            {"count": "6", "innerHTML": _search_card_html(job_id)}
            for job_id in range(1, 7)
        ] + [{"count": "6", "innerHTML": ""}])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert [item.job_id for item in result.items] == [str(job_id) for job_id in range(1, 7)]
        assert result.pages_fetched == 7
        assert result.total_count == 6
        assert result.complete is True
        assert result.stop_reason == "api_end"
        assert [parse_qs(urlparse(url).query)["page"] for url in http.urls] == [
            [str(page)] for page in range(1, 8)
        ]

    def test_search_treats_count_as_advisory_and_keeps_collecting(self) -> None:
        http = StubSearchHttp([
            {"count": "1", "innerHTML": _search_card_html(1)},
            {"count": "1", "innerHTML": _search_card_html(2)},
            {"count": "1", "innerHTML": ""},
        ])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert [item.job_id for item in result.items] == ["1", "2"]
        assert result.pages_fetched == 3
        assert result.total_count == 1
        assert result.stop_reason == "api_end"

    def test_search_returns_none_total_count_for_missing_invalid_or_conflicting_counts(self) -> None:
        http = StubSearchHttp([
            {"innerHTML": _search_card_html(1)},
            {"count": "not-a-number", "innerHTML": _search_card_html(2)},
            {"innerHTML": ""},
        ])
        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )
        assert [item.job_id for item in result.items] == ["1", "2"]
        assert result.pages_fetched == 3
        assert result.stop_reason == "api_end"
        assert result.total_count is None

        for first_count, second_count in [(-1, -1), ("1", "2"), ("²", "²")]:
            http = StubSearchHttp([
                {"count": first_count, "innerHTML": _search_card_html(1)},
                {"count": second_count, "innerHTML": _search_card_html(2)},
                {"count": second_count, "innerHTML": ""},
            ])
            result = SaraminAdapter().search(
                "백엔드", config=_config(http), state=None, http=http
            )
            assert [item.job_id for item in result.items] == ["1", "2"]
            assert result.pages_fetched == 3
            assert result.total_count is None

    def test_search_preserves_integer_total_count(self) -> None:
        http = StubSearchHttp([
            {"count": 2, "innerHTML": _search_card_html(1)},
            {"count": 2, "innerHTML": ""},
        ])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert result.total_count == 2

    def test_search_normalizes_valid_count_strings(self) -> None:
        http = StubSearchHttp([
            {"count": " 1,234 ", "innerHTML": _search_card_html(1)},
            {"count": "1234", "innerHTML": ""},
        ])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert result.total_count == 1234

    def test_search_returns_malformed_response_for_invalid_envelopes(self) -> None:
        responses = [
            None,
            [],
            {"count": "1"},
            {"count": "1", "innerHTML": None},
            {"count": "1", "innerHTML": 123},
        ]
        for response in responses:
            http = StubSearchHttp([response])
            result = SaraminAdapter().search(
                "백엔드", config=_config(http), state=None, http=http
            )
            assert result.items == ()
            assert result.pages_fetched == 1
            assert result.complete is False
            assert result.stop_reason == "malformed_response"
            assert result.total_count is None

    def test_search_returns_malformed_page_for_non_empty_unparseable_html(self) -> None:
        http = StubSearchHttp([{"count": "1", "innerHTML": "<div>no cards</div>"}])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert result.items == ()
        assert result.complete is False
        assert result.stop_reason == "malformed_page"

    def test_search_stops_on_repeated_page_and_keeps_partial_items(self) -> None:
        http = StubSearchHttp([
            {"count": "2", "innerHTML": _search_card_html(1)},
            {"count": "2", "innerHTML": _search_card_html(1)},
        ])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert [item.job_id for item in result.items] == ["1"]
        assert result.pages_fetched == 2
        assert result.complete is False
        assert result.stop_reason == "repeated_page"

    def test_search_keeps_new_ids_from_partial_overlap(self) -> None:
        http = StubSearchHttp([
            {"count": "3", "innerHTML": _search_card_html(1) + _search_card_html(2)},
            {"count": "3", "innerHTML": _search_card_html(2) + _search_card_html(3)},
            {"count": "3", "innerHTML": ""},
        ])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert [item.job_id for item in result.items] == ["1", "2", "3"]
        assert result.stop_reason == "api_end"

    def test_search_stops_when_page_has_no_new_ids(self) -> None:
        http = StubSearchHttp([
            {"count": "2", "innerHTML": _search_card_html(1) + _search_card_html(2)},
            {"count": "2", "innerHTML": _search_card_html(2) + _search_card_html(1)},
        ])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert [item.job_id for item in result.items] == ["1", "2"]
        assert result.pages_fetched == 2
        assert result.complete is False
        assert result.stop_reason == "no_new_items"

    def test_search_reraises_first_page_request_error(self) -> None:
        http = StubSearchHttp([RuntimeError("page 1 unavailable")])

        with pytest.raises(RuntimeError, match="page 1 unavailable"):
            SaraminAdapter().search("백엔드", config=_config(http), state=None, http=http)

    def test_search_preserves_candidates_before_later_malformed_response(self) -> None:
        malformed_responses = [
            None,
            [],
            {"count": "2"},
            {"count": "2", "innerHTML": None},
            {"count": "2", "innerHTML": 123},
        ]
        for malformed_response in malformed_responses:
            http = StubSearchHttp([
                {"count": "2", "innerHTML": _search_card_html(1)},
                malformed_response,
            ])
            result = SaraminAdapter().search(
                "백엔드", config=_config(http), state=None, http=http
            )
            assert [item.job_id for item in result.items] == ["1"]
            assert result.pages_fetched == 2
            assert result.complete is False
            assert result.stop_reason == "malformed_response"

    def test_search_preserves_candidates_before_later_malformed_page(self) -> None:
        http = StubSearchHttp([
            {"count": "2", "innerHTML": _search_card_html(1)},
            {"count": "2", "innerHTML": "<div>no cards</div>"},
        ])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert [item.job_id for item in result.items] == ["1"]
        assert result.pages_fetched == 2
        assert result.complete is False
        assert result.stop_reason == "malformed_page"

    def test_search_stops_at_page_safety_limit(self) -> None:
        http = StubSearchHttp([
            {"count": "1000", "innerHTML": _search_card_html(job_id)}
            for job_id in range(1000)
        ])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert len(result.items) == 1000
        assert result.pages_fetched == 1000
        assert len(http.urls) == 1000
        assert parse_qs(urlparse(http.urls[-1]).query)["page"] == ["1000"]
        assert result.complete is False
        assert result.stop_reason == "safety_page_limit"

    def test_search_stops_at_time_safety_limit(self, monkeypatch) -> None:
        calls: list[None] = []

        def fake_monotonic() -> float:
            calls.append(None)
            return 0.0 if len(calls) <= 3 else 600.0

        monkeypatch.setattr("careerkit.jobs.adapters.platforms.saramin.time.monotonic", fake_monotonic)
        http = StubSearchHttp([
            {"count": "2", "innerHTML": _search_card_html(1)},
            {"count": "2", "innerHTML": _search_card_html(2)},
        ])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert [item.job_id for item in result.items] == ["1"]
        assert result.pages_fetched == 1
        assert result.complete is False
        assert result.stop_reason == "safety_time_limit"

    def test_search_reports_safety_after_slow_response(self, monkeypatch) -> None:
        calls: list[None] = []

        def fake_monotonic() -> float:
            calls.append(None)
            return 0.0 if len(calls) <= 2 else 600.0

        monkeypatch.setattr("careerkit.jobs.adapters.platforms.saramin.time.monotonic", fake_monotonic)
        http = StubSearchHttp([{"count": "0", "innerHTML": ""}])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert result.items == ()
        assert result.pages_fetched == 1
        assert result.complete is False
        assert result.stop_reason == "safety_time_limit"

    def test_search_bounds_request_timeout_to_deadline(self, monkeypatch) -> None:
        calls: list[None] = []

        def fake_monotonic() -> float:
            calls.append(None)
            return 0.0 if len(calls) == 1 else 599.0

        monkeypatch.setattr("careerkit.jobs.adapters.platforms.saramin.time.monotonic", fake_monotonic)
        http = StubSearchHttp([{"count": "0", "innerHTML": ""}])

        result = SaraminAdapter().search(
            "백엔드", config=_config(http), state=None, http=http
        )

        assert http.timeouts == [1]
        assert result.complete is True
        assert result.stop_reason == "api_end"

    def test_search_caps_rate_limit_sleep_to_remaining_deadline(self, monkeypatch) -> None:
        calls: list[None] = []
        sleeps: list[float] = []

        def fake_monotonic() -> float:
            calls.append(None)
            return 0.0 if len(calls) <= 3 else 599.0

        monkeypatch.setattr("careerkit.jobs.adapters.platforms.saramin.time.monotonic", fake_monotonic)
        monkeypatch.setattr("careerkit.jobs.adapters.platforms.saramin.time.sleep", sleeps.append)
        http = StubSearchHttp([
            {"count": "1", "innerHTML": _search_card_html(1)},
            {"count": "1", "innerHTML": ""},
        ])
        config = _config(http)
        config.rate_limits = {"saramin": 10.0}

        result = SaraminAdapter().search(
            "백엔드", config=config, state=None, http=http
        )

        assert sleeps == [1.0]
        assert result.stop_reason == "api_end"


def test_search_reports_progress_and_partial_error(caplog):
    caplog.set_level("INFO")
    http = StubSearchHttp([
        {"count": "3", "innerHTML": SEARCH_CARD_HTML},
        RuntimeError("page unavailable"),
    ])
    result = SaraminAdapter().search("backend", config=_config(http), state=None)
    assert len(result.items) == 3
    assert result.stop_reason == "request_error"
    assert "page=1 collected=3" in caplog.text
    assert "page unavailable" in caplog.text
    assert "stop=request_error" in caplog.text


def test_search_reports_normal_completion(caplog):
    caplog.set_level("INFO")
    http = StubSearchHttp([{"count": "0", "innerHTML": ""}])
    result = SaraminAdapter().search("backend", config=_config(http), state=None)
    assert result.complete
    assert "stop=api_end" in caplog.text


class TestCompanyInfo:
    def test_parse_jsonld(self) -> None:
        from careerkit.jobs.adapters.platforms.saramin import _parse_company_jsonld

        info = _parse_company_jsonld(COMPANY_JSONLD_HTML)
        assert info.name == "(주)테스트회사"
        assert info.founded_date == "2016-04-01"
        assert info.employee_count == 120
        assert info.ceo == "홍길동"
        assert info.industry == "IT서비스"
        assert info.homepage == "https://example.com/"

    def test_company_type_from_description(self) -> None:
        from careerkit.jobs.adapters.platforms.saramin import _parse_company_jsonld

        info = _parse_company_jsonld(COMPANY_JSONLD_HTML)
        assert "중소기업" in info.company_type

    def test_format_company_markdown_roundtrip(self, tmp_path: Path) -> None:
        info = SaraminCompanyInfo(
            name="테스트회사",
            industry="IT서비스",
            company_type="중소기업",
            founded_date="2020-03-15",
            employee_count=150,
            avg_salary_manwon=5000,
            ceo="홍길동",
            address="서울 강남구",
            homepage="https://test.com",
        )
        md = format_company_markdown(info)
        path = tmp_path / "테스트회사.md"
        path.write_text(md, encoding="utf-8")

        parsed = parse_company_file(path)
        assert parsed.name == "테스트회사"
        assert parsed.founded_year == 2020
        assert parsed.employee_current == 150
        assert parsed.avg_salary == 5000
        assert parsed.industry == "IT서비스"

    def test_roundtrip_completeness_above_70(self, tmp_path: Path) -> None:
        info = SaraminCompanyInfo(
            name="완결회사",
            industry="제조업",
            company_type="중견기업",
            founded_date="2010-06-01",
            employee_count=500,
            avg_salary_manwon=6000,
            ceo="김사장",
            address="서울 송파구",
            homepage="https://example.com",
        )
        md = format_company_markdown(info)
        path = tmp_path / "완결회사.md"
        path.write_text(md, encoding="utf-8")

        parsed = parse_company_file(path)
        result = validate_company(parsed, path)
        assert result.completeness_score >= 70

    def test_startup_type_not_emitted(self, tmp_path: Path) -> None:
        info = SaraminCompanyInfo(
            name="벤처사",
            industry="IT",
            company_type="스타트업",
            founded_date="2022-01-01",
            employee_count=30,
            ceo="대표",
            address="서울",
            homepage="",
        )
        md = format_company_markdown(info)
        assert "스타트업 여부 | 아니오" in md

        path = tmp_path / "벤처사.md"
        path.write_text(md, encoding="utf-8")
        parsed = parse_company_file(path)
        assert parsed.is_startup is False

    def test_startup_type_completeness_safe(self, tmp_path: Path) -> None:
        info = SaraminCompanyInfo(
            name="스타트업사",
            industry="광고",
            company_type="스타트업",
            founded_date="2019-05-01",
            employee_count=50,
            ceo="CEO",
            address="서울",
            homepage="",
        )
        md = format_company_markdown(info)
        path = tmp_path / "스타트업사.md"
        path.write_text(md, encoding="utf-8")

        parsed = parse_company_file(path)
        result = validate_company(parsed, path)
        assert result.completeness_score >= 70


class StubSearchHttp:
    def __init__(self, responses: str | Sequence[dict | Exception], count: str = "0") -> None:
        if isinstance(responses, list):
            self.responses = list(responses)
        else:
            self.responses = [{"count": count, "innerHTML": responses}]
        self.urls: list[str] = []
        self.timeouts: list[object] = []

    def request_json(self, url: str, **kwargs) -> dict:
        self.urls.append(url)
        self.timeouts.append(kwargs.get("timeout"))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def request_text(self, url: str, **kwargs) -> str:
        return ""


class TestSaraminSectionExtraction:
    def test_extract_jd_sections_splits_alias_headings_and_keeps_unclassified_prose(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>담당업무</h2><ul><li>API 개발</li><li>장애 대응</li></ul>"
                "<h2>지원자격</h2><p>Python 경험</p><ul><li>FastAPI 경험</li></ul>"
                "<h2>우대조건</h2><p>AWS 경험</p>"
                "<h2>기타</h2><p>팀 소개</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.main_duties == ("- API 개발", "- 장애 대응")
        assert sections.requirements == ("Python 경험", "- FastAPI 경험")
        assert sections.preferred == ("- AWS 경험",)
        assert sections.introduction == ("팀 소개",)

    def test_extract_jd_sections_preserves_html_boundaries_before_tag_removal(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>주요업무</h2><ul><li>서비스 운영</li><li>품질 개선</li></ul>"
                "<h2>자격요건</h2><p>문서화 역량</p><p>ㆍ코드 리뷰</p><p>협업 역량</p>"
                "<h2>우대사항</h2><p>커뮤니케이션</p><br>테스트 자동화"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.main_duties == ("- 서비스 운영", "- 품질 개선")
        assert sections.requirements == ("문서화 역량", "- 코드 리뷰", "협업 역량")
        assert sections.preferred == ("- 커뮤니케이션", "- 테스트 자동화")

    def test_extract_jd_sections_reads_plain_text_icon_headings(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<div>모집분야</div>"
                "<div>📋 주요업무</div><div>• API 개발</div>"
                "<div>📋 자격요건</div><div>• Python 경험</div>"
                "<div>🏠 근무조건</div><div>• 정규직</div>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.main_duties == ("- API 개발",)
        assert sections.requirements == ("- Python 경험",)
        assert sections.preferred == ()

    @pytest.mark.parametrize(
        ("heading", "section"),
        [
            ("필요 요건", "requirements"),
            ("필요 역량", "requirements"),
            ("필요 경험", "requirements"),
            ("필수 역량", "requirements"),
            ("필수 자격", "requirements"),
            ("📋 필수 자격요건", "requirements"),
            ("■ 필수 조건", "requirements"),
            ("지원 요건", "requirements"),
            ("우대 역량", "preferred"),
            ("📋 우대 자격요건", "preferred"),
        ],
    )
    def test_extract_jd_sections_reads_plain_requirement_label_variants(
        self, heading: str, section: str
    ) -> None:
        # Job-board templates name the qualifications block several ways. An
        # unrecognised label leaves its items under the previous section.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<p>주요업무</p><p>- API 개발</p>"
                f"<p>{heading}</p><p>- 서버 운영 경험</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.main_duties == ("- API 개발",)
        assert getattr(sections, section) == ("- 서버 운영 경험",)

    def test_extract_jd_sections_keeps_public_board_conditions_out_of_requirements(
        self,
    ) -> None:
        # The public job-board template lists hours, pay and service conditions
        # after the requirement label, then an unbounded 우대 label and the
        # application method. None of that is a requirement.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<p>[직무내용]</p><p>- API 개발</p>"
                "<p>[필수 자격]</p><p>- Spring Boot</p>"
                "<p>[근무시간 및 형태]</p><p>주 5일 근무</p>"
                "<p>[급여조건]</p><p>연봉 협의</p>"
                "<p>[기타 우대내용]</p><p>- 클라우드 경험</p>"
                "<p>[접수 방법]</p><p>온라인</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Spring Boot",)
        assert sections.preferred == ()
        assert "연봉 협의" in sections.introduction

    @pytest.mark.parametrize("tag", ["h2", "strong"])
    def test_extract_jd_sections_ends_a_heading_block_at_plain_condition_lines(
        self, tag: str
    ) -> None:
        # When the requirement heading is a tag, the boundary and condition
        # lines under it are plain paragraphs. They still end the block.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                f"<{tag}>자격요건</{tag}><p>- Python 경험</p>"
                "<p>[근무시간 및 형태]</p><p>주 5일 근무</p>"
                "<p>전형절차 및 유의사항</p><p>서류 심사</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Python 경험",)
        assert "주 5일 근무" in sections.introduction
        assert "서류 심사" in sections.introduction

    @pytest.mark.parametrize("tag", ["h2", "strong"])
    def test_extract_jd_sections_reopens_a_section_after_a_plain_boundary(
        self, tag: str
    ) -> None:
        # A plain section heading later in the same tag block starts its own
        # section again, so a condition line in between does not push the
        # rest of the requirements into 포지션 소개.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                f"<{tag}>자격요건</{tag}><p>Python 경험</p>"
                "<p>근무조건</p><p>정규직</p>"
                "<p>자격요건</p><p>Docker 경험</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("Python 경험", "Docker 경험")
        assert "정규직" in sections.introduction
        assert "자격요건" not in sections.introduction

    def test_extract_jd_sections_reads_duty_detail_label_after_requirements(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<p>지원 요건</p><p>- 백엔드 경력 5년 이상</p>"
                "<p>직무 상세</p><p>- API 설계와 구현</p>"
                "<p>유의사항</p><p>- 허위 기재 시 취소</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- 백엔드 경력 5년 이상",)
        assert sections.main_duties == ("- API 설계와 구현",)

    @pytest.mark.parametrize(
        "heading",
        [
            "🏠 근무조건 및 근무환경",
            "근무조건 및 환경",
            "전형절차 및 제출서류",
            "전형절차 및 접수방법",
            "🚀 채용절차 및 접수방법",
            "접수기간 및 방법",
            "📋 필수 제출서류",
            "🛎️ 유의사항",
            "기타 유의사항",
        ],
    )
    def test_extract_jd_sections_stops_requirements_at_compound_condition_headings(
        self, heading: str
    ) -> None:
        # Saramin's template joins these into one heading; the lines under them
        # are conditions or application steps, not requirements.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<div>📋 주요업무</div><div>• API 개발</div>"
                "<div>📋 자격요건</div><div>• Python 경험</div>"
                f"<div>{heading}</div><div>• 근무형태</div><div>계약직</div>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.main_duties == ("- API 개발",)
        assert sections.requirements == ("- Python 경험",)

    def test_extract_jd_sections_keeps_condition_rows_in_introduction(self) -> None:
        # Employment type and pay under a joined condition heading leave the
        # requirements but must stay in the JD, where screening reads them.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<div>📋 자격요건</div><div>• Python 경험</div>"
                "<div>🏠 근무조건 및 근무환경</div><div>• 근무형태</div><div>프리랜서(계약직)</div>"
                "<div>• 급여</div><div>연봉 5,000만원</div>"
                "<div>🚀 채용절차 및 접수방법</div><div>- 서류전형</div>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Python 경험",)
        assert "프리랜서(계약직)" in sections.introduction
        assert "연봉 5,000만원" in sections.introduction
        assert "- 서류전형" not in sections.introduction

    def test_extract_jd_sections_keeps_requirements_when_a_boundary_empties_a_section(self) -> None:
        # The line parser finds the plain-text 자격요건 heading that the heading
        # parser misses. A boundary emptying 우대사항 must not hand the body back
        # to the heading parser, which would file 자격요건 under 담당업무.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>담당업무</h2><p>API 개발</p>"
                "<p>자격요건</p><p>Python 경험</p>"
                "<h2>우대사항</h2>"
                "<p>근무조건 및 환경</p><p>계약직</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.main_duties == ("- API 개발",)
        assert sections.requirements == ("- Python 경험",)
        assert sections.preferred == ()

    def test_extract_jd_sections_stops_eligibility_table_at_condition_heading(self) -> None:
        # The template's 지원자격 table (학력/성별/연령) is followed by a
        # 근무조건 및 근무환경 table whose rows must not become requirements.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>모집부문 및 자격요건</h2>"
                "<p>주요업무</p><p>- API 개발</p>"
                "<p>자격요건</p><p>- Python 경험</p>"
                "<p>우대사항</p><p>- AWS 경험</p>"
                "<h2>지원자격</h2><table><tr><td><b>학력</b></td><td>대졸 이상</td></tr></table>"
                "<h2>근무조건 및 근무환경</h2>"
                "<table><tr><td><b>근무형태</b></td><td>계약직</td></tr>"
                "<tr><td><b>급여</b></td><td>면접후 결정</td></tr></table>"
                "<h2>전형절차 및 제출서류</h2><p>서류전형</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")
        requirements = sections.requirements

        assert "- 계약직" not in requirements
        assert "- 면접후 결정" not in requirements
        assert "- 서류전형" not in requirements
        assert "- Python 경험" in requirements
        # Known limit: the 지원자격 table rows stay under 자격 요건.
        assert "- 학력 대졸 이상" in requirements
        assert "근무형태 계약직" in sections.introduction

    def test_extract_jd_sections_ends_a_section_at_a_condition_table_row_label(self) -> None:
        # Some postings lay the body out as a two-column table: a label cell and
        # a content cell per row. Rows labelled with a condition (employment
        # type, pay, location) or the process must not continue 우대사항, and
        # their text must stay in the JD for screening.
        def row(label: str, content: str) -> str:
            return f'<tr><td class="lbl">{label}</td><td class="cnt">{content}</td></tr>'

        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>포지션 및 자격요건</h2><table><tbody>"
                + row("주요 업무", "<ul><li>- API 개발</li></ul>")
                + row("지원 자격", "<ul><li>- Python 경험</li></ul>")
                + row("우대 사항", "<ul><li>- AWS 경험</li></ul>")
                + row("기술 스택 · 전형 절차", "<div><span>Python</span><span>Redis</span></div>"
                      "<div><span>서류</span> <span>→</span> <span>면접</span></div>")
                + row("고용형태", "<div><span>프리랜서</span></div>")
                + row("급여", "<div><span>면접 후 결정</span></div>")
                + row("근무지", "<div><span>재택 근무</span></div>")
                + "</tbody></table><h2>유의사항</h2><p>허위사실이 발견될 경우 채용이 취소될 수 있습니다.</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.main_duties == ("- API 개발",)
        assert sections.requirements == ("- Python 경험",)
        assert sections.preferred == ("- AWS 경험",)
        assert "프리랜서" in sections.introduction
        assert "면접 후 결정" in sections.introduction
        assert "재택 근무" in sections.introduction

    def test_extract_jd_sections_keeps_rows_under_a_non_condition_table_label(self) -> None:
        # A label that is not a working condition, such as "필수 경험과 역량",
        # introduces requirement rows of its own and must not end the section.
        def row(label: str, content: str) -> str:
            return f'<tr><td class="lbl">{label}</td><td class="cnt">{content}</td></tr>'

        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>포지션 및 자격요건</h2><table><tbody>"
                + row("주요 업무", "<ul><li>- API 개발</li></ul>")
                + row("지원 자격", "<ul><li>- Python 경험</li></ul>")
                + row("필수 경험과 역량", "<ul><li>- Docker 경험</li></ul>")
                + "</tbody></table>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Python 경험", "- 필수 경험과 역량", "- Docker 경험")

    def test_extract_jd_sections_resumes_the_section_after_a_condition_table_row(self) -> None:
        # A condition row between two requirement rows moves only its own row to
        # 포지션 소개. The next non-condition row returns to the section above.
        def row(label: str, content: str) -> str:
            return f'<tr><td class="lbl">{label}</td><td class="cnt">{content}</td></tr>'

        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>포지션 및 자격요건</h2><table><tbody>"
                + row("지원 자격", "<p>Python 경험</p>")
                + row("급여", "<p>면접 후 결정</p>")
                + row("필수 경험과 역량", "<p>Docker 경험</p>")
                + "</tbody></table>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Python 경험", "- 필수 경험과 역량", "- Docker 경험")
        assert "급여" in sections.introduction
        assert "면접 후 결정" in sections.introduction

    def test_extract_jd_sections_resumes_an_inline_row_after_a_condition_table_row(self) -> None:
        # A requirement row whose label and value share one line, right after a
        # condition row, must return to the section above.
        def row(label: str, content: str) -> str:
            return f'<tr><td class="lbl">{label}</td><td class="cnt">{content}</td></tr>'

        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>포지션 및 자격요건</h2><table><tbody>"
                + row("지원 자격", "<p>Python 경험</p>")
                + row("급여", "<p>면접 후 결정</p>")
                + row("필수 경험과 역량", "Docker 경험")
                + "</tbody></table>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Python 경험", "- 필수 경험과 역량 Docker 경험")
        assert "면접 후 결정" in sections.introduction

    def test_extract_jd_sections_leaves_condition_rows_after_a_closed_section_alone(self) -> None:
        # A condition row after a boundary has already closed the section is not
        # part of any requirement list. It must not reopen 포지션 소개. The plain
        # section labels make the line parser read this body, as on real pages.
        def row(label: str, content: str) -> str:
            return f'<tr><td class="lbl">{label}</td><td class="cnt">{content}</td></tr>'

        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>모집부문 및 자격요건</h2>"
                "<p>주요업무</p><p>- API 개발</p>"
                "<p>자격요건</p><p>- Python 경험</p>"
                "<h2>접수기간 및 방법</h2><table><tbody>"
                + row("접수방법", "<p>온라인 접수</p>")
                + "</tbody></table>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.main_duties == ("- API 개발",)
        assert sections.requirements == ("- Python 경험",)
        assert "온라인 접수" not in sections.introduction
        assert "접수방법" not in sections.introduction

    def test_extract_jd_sections_reads_a_condition_row_with_a_nested_table_as_before(self) -> None:
        # A row whose value holds its own table cannot be bounded by the first
        # row end. It is not moved, so no part of it is split off: the result
        # matches the parser before condition rows were handled.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>모집부문 및 자격요건</h2>"
                "<p>주요업무</p><p>- API 개발</p>"
                "<p>자격요건</p><p>- Python 경험</p>"
                "<table><tr><td>급여</td><td><p>면접 후 결정</p>"
                "<table><tr><td>기본급</td><td>협의</td></tr></table>"
                "<p>성과급 별도</p></td></tr></table>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.introduction == ("모집부문 및 자격요건",)
        assert sections.requirements == (
            "- Python 경험",
            "- 급여",
            "- 면접 후 결정",
            "- 기본급 협의",
            "- 성과급 별도",
        )

    def test_extract_jd_sections_keeps_section_headings_inside_a_condition_row(self) -> None:
        # A section heading inside a condition row still switches the section.
        # Such a row is not moved, so the result matches the parser before
        # condition rows were handled and the items after it land in 우대사항.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>모집부문 및 자격요건</h2>"
                "<p>주요업무</p><p>- API 개발</p>"
                "<p>자격요건</p><p>- Python</p>"
                "<table><tr><td>근무지</td><td><p>서울</p><p>우대사항</p><p>- AWS</p></td></tr></table>"
                "<p>- Kafka</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Python", "- 근무지", "- 서울")
        assert sections.preferred == ("- AWS", "- Kafka")

    def test_extract_jd_sections_reads_multi_column_condition_rows_as_before(self) -> None:
        # A row with more than one value cell is a table with column headers,
        # not a label and its value. It is read as before, column by column.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>모집부문 및 자격요건</h2>"
                "<p>주요업무</p><p>- API 개발</p>"
                "<p>자격요건</p><p>- Python 경험</p>"
                "<table><tr><th>모집인원</th><th>필수 역량</th><th>경력</th></tr>"
                "<tr><td>1명</td><td>Docker 경험</td><td>3년</td></tr></table>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == (
            "- Python 경험",
            "- 모집인원 필수 역량 경력",
            "- 1명 Docker 경험 3년",
        )

    def test_extract_jd_sections_reads_a_single_cell_condition_row_as_before(self) -> None:
        # A one-cell row (a heading placed in a table) has no value cell.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>모집부문 및 자격요건</h2>"
                "<p>주요업무</p><p>- API 개발</p>"
                "<p>자격요건</p><p>- Python 경험</p>"
                "<table><tr><td>근무지</td></tr></table><p>- Docker 경험</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Python 경험", "- 근무지", "- Docker 경험")

    def test_extract_jd_sections_moves_an_inline_condition_row_out_of_requirements(self) -> None:
        # A condition row whose label and value share one line is still a
        # condition row. The plain section labels make the line parser read it.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>모집부문 및 자격요건</h2>"
                "<p>주요업무</p><p>- API 개발</p>"
                "<p>자격요건</p><p>- Python 경험</p>"
                "<table><tr><td>급여</td><td>면접 후 결정</td></tr></table>"
                "<p>- Docker 경험</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Python 경험", "- Docker 경험")
        assert "급여 면접 후 결정" in sections.introduction

    def test_extract_jd_sections_reads_plain_text_sections_inside_generic_headings(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>모집부문 / 상세내용</h2>"
                "<div>업무내용</div><div>• API 개발</div>"
                "<div>필요 역량/경험</div><div>• Python 경험</div>"
                "<div>선호 역량/경험</div><div>• AWS 경험</div>"
                "<div>마감일 및 근무지</div><div>2026년 8월 31일</div>"
                "<h2>복지 및 혜택</h2><div>식대 지원</div>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.main_duties == ("- API 개발",)
        assert sections.requirements == ("- Python 경험",)
        assert sections.preferred == ("- AWS 경험",)



    def test_extract_jd_sections_drops_marker_only_lines(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<div>자격요건</div><div>•</div><div>Python 경험</div>"
                "<div>우대사항</div><div>-</div><div>AWS 경험</div>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Python 경험",)
        assert sections.preferred == ("- AWS 경험",)

    def test_extract_jd_sections_drops_repeated_and_unspaced_markers(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<div>자격요건</div><div>•Python 경험</div><div>- • AWS 경험</div>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Python 경험", "- AWS 경험")

    def test_extract_detail_sections_keeps_condition_rows_in_introduction(self) -> None:
        # A detail cell can carry pay under a joined condition heading; the row
        # must reach 포지션 소개 rather than vanish with the boundary.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body("<p>ignored</p>"),
            detail_pairs=(("자격요건", "Python 경험<br>근무조건 및 환경<br>급여: 연봉 5,000만원"),),
        )

        sections = extract_detail_sections(html)

        assert sections.requirements == ("- Python 경험",)
        assert sections.introduction == ("급여: 연봉 5,000만원",)

    def test_extract_jd_sections_splits_adjacent_headings_into_separate_lines(self) -> None:
        # Two adjacent <h2> headings must not merge into one line, or the line
        # parser misses the condition heading and keeps its rows as requirements.
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>담당업무</h2><p>API 개발</p><p>자격요건</p><p>Python 경험</p>"
                "<h2>우대사항</h2><h2>근무조건 및 환경</h2><p>연봉 5,000만원</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.main_duties == ("- API 개발",)
        assert sections.requirements == ("- Python 경험",)
        assert sections.preferred == ()
        assert sections.introduction == ("연봉 5,000만원",)

    def test_extract_detail_sections_drops_marker_only_rows(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body("<p>ignored</p>"),
            detail_pairs=(("자격요건", "<ul><li></li><li>Python 경험</li></ul>"),),
        )

        sections = extract_detail_sections(html)

        assert sections.requirements == ("- Python 경험",)

    def test_extract_jd_sections_normalizes_bracketed_parenthesized_and_numbered_headings(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>[자격요건]</h2><ul><li>Python</li></ul>"
                "<h2>(우대사항)</h2><p>AWS</p>"
                "<h2>2. 담당업무</h2><ul><li>서비스 개발</li></ul>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.main_duties == ("- 서비스 개발",)
        assert sections.requirements == ("- Python",)
        assert sections.preferred == ("- AWS",)

    def test_extract_detail_sections_normalizes_bracketed_parenthesized_and_numbered_labels(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body("<p>ignored</p>"),
            detail_pairs=(
                ("[자격요건]", "Python"),
                ("(우대사항)", "AWS"),
                ("2. 담당업무", "서비스 개발"),
            ),
        )

        sections = extract_detail_sections(html)

        assert sections.main_duties == ("- 서비스 개발",)
        assert sections.requirements == ("- Python",)
        assert sections.preferred == ("- AWS",)

    def test_extract_jd_sections_normalizes_combined_numbered_and_wrapped_headings(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>1. [자격요건]</h2><ul><li>Python</li></ul>"
                "<h2>1) (우대사항)</h2><p>AWS</p>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- Python",)
        assert sections.preferred == ("- AWS",)

    def test_extract_jd_sections_ignores_inline_strong_or_b_in_requirement_content(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body(
                "<h2>자격요건</h2><ul><li><strong>필수</strong> Python 경험</li></ul>"
            ),
        )

        sections = extract_jd_sections(html, "123")

        assert sections.requirements == ("- 필수 Python 경험",)
        assert sections.introduction == ()

    def test_extract_jd_sections_missing_or_invalid_body_returns_empty_sections(self) -> None:
        missing = extract_jd_sections("<html></html>", "123")
        invalid = extract_jd_sections(_detail_html(job_id="123", encoded_body="bm90IGJhc2U2NA=="), "123")

        assert missing.main_duties == ()
        assert missing.requirements == ()
        assert missing.preferred == ()
        assert missing.introduction == ()
        assert invalid == missing

    def test_extract_detail_sections_maps_detail_fields_to_sections(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body("<p>ignored</p>"),
            detail_pairs=(
                ("담당업무", "API 개발<br>장애 대응"),
                ("자격요건", "Python 경험<br>FastAPI 경험"),
                ("우대사항", "AWS 경험"),
            ),
        )

        sections = extract_detail_sections(html)

        assert sections.main_duties == ("- API 개발", "- 장애 대응")
        assert sections.requirements == ("- Python 경험", "- FastAPI 경험")
        assert sections.preferred == ("- AWS 경험",)
        assert sections.introduction == ()

    def test_extract_detail_sections_routes_bracketed_labels_inside_one_cell(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body("<p>ignored</p>"),
            detail_pairs=(
                (
                    "자격요건",
                    "<div class=\"crop_button\">상세보기</div>"
                    "<button type=\"button\" class=\"btn_expand\">"
                    "<span class=\"blind\">더보기</span></button>"
                    "<div class=\"desc_detail hidden\"><div class=\"freeform\">"
                    "[자격요건]<br />-Python 경험<br />-FastAPI 경험<br /><br />"
                    "[우대요건]<br />-Kafka 운영 경험<br />"
                    "</div></div>",
                ),
            ),
        )

        sections = extract_detail_sections(html)

        assert sections.requirements == ("- Python 경험", "- FastAPI 경험")
        assert sections.preferred == ("- Kafka 운영 경험",)

    def test_extract_detail_sections_ignores_collapsed_cell_chrome(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body("<p>ignored</p>"),
            detail_pairs=(
                (
                    "자격요건",
                    "<div class=\"crop_button\">상세보기</div>"
                    "<button type=\"button\" class=\"btn_expand\">"
                    "<span class=\"blind\">더보기</span></button>"
                    "<div class=\"desc_detail hidden\"><div class=\"freeform\">"
                    "-Python 경험"
                    "</div></div>",
                ),
            ),
        )

        sections = extract_detail_sections(html)

        assert sections.requirements == ("- Python 경험",)

    def test_extract_detail_sections_stops_collecting_at_a_boundary_heading(self) -> None:
        html = _detail_html(
            job_id="123",
            encoded_body=_encode_body("<p>ignored</p>"),
            detail_pairs=(("자격요건", "Python 경험<br>근무조건<br>주 5일"),),
        )

        sections = extract_detail_sections(html)

        assert sections.requirements == ("- Python 경험",)

def _config(
    http: StubSearchHttp,
    *,
    api_min_experience: int | None = None,
    api_max_experience: int | None = None,
):
    return SimpleNamespace(
        http_client=http,
        platforms={"saramin": SimpleNamespace(base_url="https://www.saramin.co.kr")},
        rate_limits={},
        filters={
            "api_min_experience": api_min_experience,
            "api_max_experience": api_max_experience,
        },
    )


@pytest.mark.parametrize("tag,marker", [("div", "crop_button"), ("span", "blind")])
def test_detail_chrome_unclosed_elements_preserve_requirements(tag: str, marker: str) -> None:
    fragment = f'<{tag} class="{marker}">' * 6400 + "Python experience"
    sections = extract_detail_sections(
        '<dt class="tit">자격요건</dt><dd class="desc">' + fragment + '</dd>'
    )
    assert sections.requirements == ("- Python experience",)


@pytest.mark.parametrize("fragment,expected", [
    ('before<div class="crop_button">outer<div>inner</div>tail</div>after', 'beforeafter'),
    ("before<SPAN CLASS='blind extra'>hidden</SPAN>after", 'beforeafter'),
    ('<div class="crop_button_extra">keep</div>', '<div class="crop_button_extra">keep</div>'),
    ('<div class="crop_button">unclosed<span class="blind">hidden</span>keep',
     '<div class="crop_button">unclosedkeep'),
    ('a\n<div class="crop_button">hidden</div>\nb&amp;c', 'a\n\nb&amp;c'),
    ('<span class="blind"/>keep</span>', '<span class="blind"/>keep</span>'),
    ('<div class="crop_button"><span class="blind"></div>hidden</span>keep', 'keep'),
    ('<!-- <span class="blind"> -->keep', '<!-- <span class="blind"> -->keep'),
])
def test_detail_chrome_preserves_non_ui_content(fragment: str, expected: str) -> None:
    from careerkit.jobs.adapters.platforms.saramin import _strip_detail_chrome

    assert _strip_detail_chrome(fragment) == expected


def test_detail_chrome_parser_assertion_keeps_requirements(monkeypatch: pytest.MonkeyPatch) -> None:
    from html.parser import HTMLParser

    # CPython 3.12.0 raises AssertionError for "<![Python experience"; later patch
    # releases do not, so inject the 3.12.0 behaviour to exercise the guard anywhere.
    def feed(self: HTMLParser, data: str) -> None:
        raise AssertionError("unknown status keyword 'Python ' in marked section")

    monkeypatch.setattr(HTMLParser, "feed", feed)
    sections = extract_detail_sections(
        '<dt class="tit">자격요건</dt><dd class="desc"><![Python experience</dd>'
    )
    assert sections.requirements == ("- <![Python experience",)


@pytest.mark.parametrize("tag,marker", [("div", "crop_button"), ("span", "blind")])
def test_detail_chrome_unclosed_tags_finish_within_budget(tag: str, marker: str) -> None:
    import subprocess
    import sys

    # A subprocess bounds regressions without timing small, scheduler-sensitive calls.
    code = (
        "from careerkit.jobs.adapters.platforms.saramin import _strip_detail_chrome; "
        f"fragment = '<{tag} class=\"{marker}\">' * 20000 + 'keep'; "
        "assert _strip_detail_chrome(fragment) == fragment"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=10, capture_output=True)
