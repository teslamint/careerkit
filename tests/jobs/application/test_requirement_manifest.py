from __future__ import annotations

import pytest

from careerkit.jobs.application.requirement_manifest import (
    RequirementKind,
    aggregate_parent_matches,
    extract_requirement_manifest,
    without_main_duty,
)


def test_extract_requirement_manifest_maps_sections_to_fixed_kinds() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- Python 백엔드 개발 경험
- 필수: 대용량 트래픽 처리 경험

## 주요 업무
- 결제 서비스 운영

## 우대 사항
- Kafka 사용 경험
""".strip()
    )

    assert [item.text for item in manifest.parents] == [
        "Python 백엔드 개발 경험",
        "필수: 대용량 트래픽 처리 경험",
        "결제 서비스 운영",
        "Kafka 사용 경험",
    ]
    assert [item.kind for item in manifest.parents] == [
        RequirementKind.REQUIRED,
        RequirementKind.REQUIRED,
        RequirementKind.MAIN_DUTY,
        RequirementKind.PREFERRED,
    ]
    assert manifest.parents[1].decisive is True
    assert manifest.parents[2].kind is RequirementKind.MAIN_DUTY
    assert manifest.ambiguous_qualifications is False


def test_extract_requirement_manifest_assigns_stable_distinct_ids_and_skips_empty_sections() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격요건
- Python
- Python

## 우대사항

## 주요업무
- Python
""".strip()
    )

    assert [item.id for item in manifest.parents] == [
        "required-001",
        "required-002",
        "main_duty-001",
    ]
    assert len({item.id for item in manifest.parents}) == 3
    assert [item.text for item in manifest.parents] == ["Python", "Python", "Python"]


def test_extract_requirement_manifest_splits_composite_requirements_and_nested_bullets() -> None:
    jd_markdown = """
## 자격 요건
- Python, FastAPI / Django · PostgreSQL; AWS
  - Redis
  - Docker
""".strip()
    manifest = extract_requirement_manifest(jd_markdown)

    parent = manifest.parents[0]
    children = [item for item in manifest.items if item.parent_id == parent.id]

    assert parent.assessable is False
    assert [item.text for item in children] == [
        "Python",
        "FastAPI",
        "Django",
        "PostgreSQL",
        "AWS",
        "Redis",
        "Docker",
    ]
    assert [item.id for item in children] == [
        "required-001.1",
        "required-001.2",
        "required-001.3",
        "required-001.4",
        "required-001.5",
        "required-001.6",
        "required-001.7",
    ]
    assert len({item.id for item in children}) == len(children)
    for child in children:
        assert child.source_span is not None
        start, end = child.source_span
        assert jd_markdown[start:end] == child.text
    assert aggregate_parent_matches(
        manifest,
        {
            children[0].id: "충족",
            children[1].id: "충족",
            children[2].id: "부분",
            children[3].id: "없음",
            children[4].id: "충족",
            children[5].id: "부분",
            children[6].id: "충족",
        },
    ) == {parent.id: "부분"}


def test_extract_requirement_manifest_marks_prose_only_qualifications_as_ambiguous() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
고객 중심으로 협업하고 빠르게 배우는 분을 찾습니다.
팀과 열린 커뮤니케이션이 중요합니다.
""".strip()
    )

    assert manifest.parents == ()
    assert manifest.leaves == ()
    assert manifest.ambiguous_qualifications is True


def test_extract_requirement_manifest_parses_unicode_bullet_and_ignores_unknown_headings() -> None:
    manifest = extract_requirement_manifest(
        """
## 포지션 소개
• 소개 bullet

## 주요 업무
• 레거시 bullet 업무

## 자격 요건
• 레거시 bullet 자격
""".strip()
    )

    assert len(manifest.parents) == 2
    assert manifest.parents[0].text == "레거시 bullet 업무"
    assert manifest.parents[0].kind == RequirementKind.MAIN_DUTY
    assert manifest.parents[1].text == "레거시 bullet 자격"
    assert manifest.parents[1].kind == RequirementKind.REQUIRED
    assert manifest.ambiguous_qualifications is False


def test_extract_requirement_manifest_parses_middle_dot_bullets() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
· 백엔드 개발 경력 3년 이상
· 관계형 스키마 모델링 실무

## 우대사항
· 퍼블릭 클라우드 리소스 운영
""".strip()
    )

    assert [item.text for item in manifest.parents] == [
        "백엔드 개발 경력 3년 이상",
        "관계형 스키마 모델링 실무",
        "퍼블릭 클라우드 리소스 운영",
    ]
    assert [item.kind for item in manifest.parents] == [
        RequirementKind.REQUIRED,
        RequirementKind.REQUIRED,
        RequirementKind.PREFERRED,
    ]
    assert manifest.ambiguous_qualifications is False


def test_extract_requirement_manifest_ignores_unknown_headings_and_administrative_rows() -> None:
    manifest = extract_requirement_manifest(
        """
## 소개
- 우리 팀 소개

## 자격 요건
- 서류 제출 가능하신 분
- 경력증명서 제출 가능자

## 참고
- 기타 안내
""".strip()
    )

    assert manifest.parents == ()
    assert manifest.ambiguous_qualifications is False


def test_plain_lines_under_a_requirement_subgroup_label_are_items() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
[기술 역량]
Python 개발 경험
SQL 작성 경험

## 우대사항
[우대 사항]
Docker 사용 경험
""".strip()
    )

    assert [(item.kind, item.text) for item in manifest.parents] == [
        (RequirementKind.REQUIRED, "Python 개발 경험"),
        (RequirementKind.REQUIRED, "SQL 작성 경험"),
        (RequirementKind.PREFERRED, "Docker 사용 경험"),
    ]
    assert manifest.ambiguous_qualifications is False


def test_plain_lines_before_a_square_section_divider_are_items() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
[기술 역량]
Python 개발 경험
■ 우대사항
- Docker 사용 경험
""".strip()
    )

    assert [(item.kind, item.text) for item in manifest.parents] == [
        (RequirementKind.REQUIRED, "Python 개발 경험"),
        (RequirementKind.PREFERRED, "Docker 사용 경험"),
    ]


def test_plain_lines_under_a_section_label_in_the_introduction_stay_out() -> None:
    manifest = extract_requirement_manifest(
        """
## 포지션 소개
[이런 분과 함께하고 싶습니다]
함께 성장할 분을 찾습니다.
채용 플랫폼에서 예상 면접 질문을 확인해 보세요!

## 자격 요건
- 백엔드 개발 경력 5년 이상
""".strip()
    )

    assert [item.text for item in manifest.parents] == ["백엔드 개발 경력 5년 이상"]


def test_plain_lines_mixed_with_bullets_under_a_label_stay_out() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
[필수 역량]
아래 조건을 모두 갖춘 분을 찾습니다.
- 백엔드 개발 경력 5년 이상
""".strip()
    )

    assert [item.text for item in manifest.parents] == ["백엔드 개발 경력 5년 이상"]
    assert manifest.ambiguous_qualifications is True


def test_plain_lines_after_a_closing_bracket_label_stay_out() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
[필수 역량]
백엔드 개발 경력 5년 이상

[근무 조건]
정규직
""".strip()
    )

    assert [item.text for item in manifest.parents] == ["백엔드 개발 경력 5년 이상"]
    assert manifest.ambiguous_qualifications is True


def test_extract_requirement_manifest_keeps_plain_required_lines_ambiguous_even_with_decisive_markers() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
필수: 빠르게 배우고 협업할 수 있는 분
must communicate clearly with the team

## 주요 업무
- API 개발
""".strip()
    )

    assert [item.text for item in manifest.parents] == ["API 개발"]
    assert manifest.parents[0].kind is RequirementKind.MAIN_DUTY
    assert manifest.ambiguous_qualifications is True


def test_extract_requirement_manifest_ignores_plain_and_bullet_information_missing() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
정보 없음
- 정보 없음

## 주요 업무
- 정보 없음

## 우대사항
- 정보 없음
""".strip()
    )

    assert manifest.parents == ()
    assert manifest.leaves == ()
    assert manifest.ambiguous_qualifications is False


@pytest.mark.parametrize(
    ("leaf_matches", "expected"),
    [
        ({"required-001.1": "충족", "required-001.2": "충족"}, "충족"),
        ({"required-001.1": "없음", "required-001.2": "없음"}, "없음"),
        ({"required-001.1": "충족", "required-001.2": "없음"}, "부분"),
    ],
)
def test_aggregate_parent_matches_uses_parent_rows_only(
    leaf_matches: dict[str, str],
    expected: str,
) -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- Python / Django
""".strip()
    )

    assert aggregate_parent_matches(manifest, leaf_matches) == {"required-001": expected}


def test_extract_requirement_manifest_preserves_atomic_slashes() -> None:
    jd_markdown = """
## 자격 요건
- CI/CD, FastAPI / Django
""".strip()

    manifest = extract_requirement_manifest(jd_markdown)

    parent = manifest.parents[0]
    children = [item for item in manifest.items if item.parent_id == parent.id]

    assert [item.text for item in children] == ["CI/CD", "FastAPI", "Django"]
    for child in children:
        assert child.source_span is not None
        start, end = child.source_span
        assert jd_markdown[start:end] == child.text


def test_extract_requirement_manifest_splits_bare_slash_composites() -> None:
    jd_markdown = """
## 자격 요건
- Python/Java, AWS/GCP
""".strip()

    manifest = extract_requirement_manifest(jd_markdown)

    parent = manifest.parents[0]
    children = [item for item in manifest.items if item.parent_id == parent.id]

    assert [item.text for item in children] == ["Python", "Java", "AWS", "GCP"]


def test_without_main_duty_removes_main_duty_keeps_required_and_preferred() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- Python 개발 경험

## 주요 업무
- 결제 서비스 운영

## 우대 사항
- Kafka 경험
""".strip()
    )

    filtered = without_main_duty(manifest)

    assert len(filtered.parents) == 2
    assert all(p.kind != RequirementKind.MAIN_DUTY for p in filtered.parents)
    assert filtered.parents[0].text == "Python 개발 경험"
    assert filtered.parents[1].text == "Kafka 경험"
    assert all(item.kind != RequirementKind.MAIN_DUTY for item in filtered.items)
    assert all(leaf.kind != RequirementKind.MAIN_DUTY for leaf in filtered.leaves)


def test_without_main_duty_preserves_ambiguous_qualifications() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
빠르게 배우는 분을 찾습니다.
""".strip()
    )

    assert manifest.ambiguous_qualifications is True
    filtered = without_main_duty(manifest)
    assert filtered.ambiguous_qualifications is True


def test_without_main_duty_on_main_duty_only_returns_empty() -> None:
    manifest = extract_requirement_manifest(
        """
## 주요 업무
- 결제 서비스 운영
- 배포 파이프라인 관리
""".strip()
    )

    filtered = without_main_duty(manifest)

    assert filtered.parents == ()
    assert filtered.leaves == ()
    assert filtered.items == ()


def test_bracket_boundary_unknown_resets_kind_and_excludes_items() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- Python 개발 경험 3년 이상

[근무 환경]
- 주체적으로 문제를 해결하는 분
- 유연한 커뮤니케이션이 가능한 분
""".strip()
    )

    assert len(manifest.parents) == 1
    assert manifest.parents[0].text == "Python 개발 경험 3년 이상"
    assert manifest.parents[0].kind == RequirementKind.REQUIRED
    assert manifest.ambiguous_qualifications is True


def test_bracket_subgroups_opening_a_required_section_keep_its_kind() -> None:
    manifest = extract_requirement_manifest(
        """
## 주요 업무
[서비스 개발]
- 결제 API 개발

## 자격 요건
[기술 역량]
- 백엔드 개발 경력 5년 이상

[협업 역량]
- 문서로 설계를 공유한 경험

## 우대사항
- 초당 수천 건 요청 처리 경험
""".strip()
    )

    assert [(item.text, item.kind) for item in manifest.parents] == [
        ("백엔드 개발 경력 5년 이상", RequirementKind.REQUIRED),
        ("문서로 설계를 공유한 경험", RequirementKind.REQUIRED),
        ("초당 수천 건 요청 처리 경험", RequirementKind.PREFERRED),
    ]
    assert manifest.ambiguous_qualifications is False


@pytest.mark.parametrize("label", ["필수 조건", "자격 조건"])
def test_qualification_condition_label_opens_a_bracket_subgroup(label: str) -> None:
    manifest = extract_requirement_manifest(
        f"""
## 자격 요건
[{label}]
- 백엔드 개발 경력 5년 이상
""".strip()
    )

    assert [(item.text, item.kind) for item in manifest.parents] == [
        ("백엔드 개발 경력 5년 이상", RequirementKind.REQUIRED)
    ]
    assert manifest.ambiguous_qualifications is False


def test_non_requirement_label_closes_a_bracket_subgroup_section() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
[기술 역량]
- 백엔드 개발 경력 5년 이상

[근무 조건]
- 정규직
""".strip()
    )

    assert [item.text for item in manifest.parents] == ["백엔드 개발 경력 5년 이상"]
    assert manifest.ambiguous_qualifications is True


def test_bracket_subgroups_apply_only_to_required_sections() -> None:
    manifest = extract_requirement_manifest(
        """
## 주요 업무
[서비스 개발]
- 결제 API 개발

## 자격 요건
- 백엔드 개발 경력 5년 이상

[근무 환경]
- 주체적으로 문제를 해결하는 분
""".strip()
    )

    assert [item.text for item in manifest.parents] == ["백엔드 개발 경력 5년 이상"]
    assert manifest.ambiguous_qualifications is True


@pytest.mark.parametrize(
    "label", ["복리후생", "근무 환경", "채용 절차", "회사 소개", "기술 스택", "개발 환경은요", "근무 조건"]
)
def test_non_requirement_bracket_label_closes_section_even_as_first_line(label: str) -> None:
    manifest = extract_requirement_manifest(
        f"""
## 자격 요건
[{label}]
- 유연 근무제
""".strip()
    )

    assert manifest.parents == ()
    assert manifest.ambiguous_qualifications is True


@pytest.mark.parametrize(
    "label",
    [
        "Tech Stack",
        "Benefits",
        "팀 문화",
        "보상 및 처우 기준",
        "입사 후 담당 업무",
        "이런 경험을 할 수 있어요",
        "커리어 성장 비용 지원",
        "기술 블로그",
        "협업 방식",
        "동료와 성장하는 경험의 장",
        "팀에서 사용하는 기술",
        "채용 조건",
        "우대 조건",
    ],
)
def test_unlisted_bracket_label_closes_section_even_as_first_line(label: str) -> None:
    manifest = extract_requirement_manifest(
        f"""
## 자격 요건
[{label}]
- 항목
""".strip()
    )

    assert manifest.parents == ()
    assert manifest.ambiguous_qualifications is True


def test_square_divider_ends_bracket_subgroup_mode() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
[기술 역량]
- 백엔드 개발 경력 5년 이상
■ 우대사항
- 초당 수천 건 요청 처리 경험
■ 자격요건
[협업 역량]
- 문서로 설계를 공유한 경험
""".strip()
    )

    assert [item.text for item in manifest.parents] == ["백엔드 개발 경력 5년 이상", "초당 수천 건 요청 처리 경험"]
    assert manifest.ambiguous_qualifications is True


def test_later_unlisted_label_closes_a_bracket_subgroup_section() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
[기술 역량]
1. 백엔드 개발 경력 5년 이상
[협업 역량]
2. 문서로 설계를 공유한 경험
[커리어 성장 비용 지원]
- 교육비 지원
""".strip()
    )

    assert [item.text for item in manifest.parents] == ["백엔드 개발 경력 5년 이상", "문서로 설계를 공유한 경험"]
    assert manifest.ambiguous_qualifications is True


def test_unknown_bracket_without_heading_does_not_open_a_section() -> None:
    manifest = extract_requirement_manifest(
        """
[기술 역량]
- 백엔드 개발 경력 5년 이상
""".strip()
    )

    assert manifest.parents == ()
    assert manifest.ambiguous_qualifications is False


def test_wanted_bracket_label_preserves_required_section() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- Python 개발 경험 3년 이상

[이런 분과 함께하고 싶어요]
- 주체적으로 문제를 해결하는 분
- 유연한 커뮤니케이션이 가능한 분
""".strip()
    )

    assert len(manifest.parents) == 3
    assert manifest.parents[0].text == "Python 개발 경험 3년 이상"
    assert manifest.parents[1].text == "주체적으로 문제를 해결하는 분"
    assert manifest.parents[2].text == "유연한 커뮤니케이션이 가능한 분"
    assert all(p.kind == RequirementKind.REQUIRED for p in manifest.parents)
    assert manifest.ambiguous_qualifications is False


def test_bracket_boundary_known_maps_to_section_kind() -> None:
    manifest = extract_requirement_manifest(
        """
[자격 요건]
- Python 개발 경험

[우대사항]
- Kafka 경험
""".strip()
    )

    assert len(manifest.parents) == 2
    assert manifest.parents[0].kind == RequirementKind.REQUIRED
    assert manifest.parents[0].text == "Python 개발 경험"
    assert manifest.parents[1].kind == RequirementKind.PREFERRED
    assert manifest.parents[1].text == "Kafka 경험"


def test_bracket_heading_echo_preserves_kind() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- Python 개발 경험

[자격 요건]
- Django 경험
""".strip()
    )

    assert len(manifest.parents) == 2
    assert all(p.kind == RequirementKind.REQUIRED for p in manifest.parents)
    assert manifest.ambiguous_qualifications is False


def test_bracket_boundary_sets_ambiguous_when_leaving_required() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건

[팀 소개]
- 우리 팀은 이렇습니다
""".strip()
    )

    assert manifest.parents == ()
    assert manifest.ambiguous_qualifications is True


def test_bracket_boundary_no_ambiguous_when_leaving_non_required() -> None:
    manifest = extract_requirement_manifest(
        """
## 우대사항
- Kafka 경험

[팀 소개]
- 우리 팀은 이렇습니다
""".strip()
    )

    assert len(manifest.parents) == 1
    assert manifest.parents[0].text == "Kafka 경험"
    assert manifest.ambiguous_qualifications is False


def test_indented_bracket_line_not_treated_as_boundary() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- Python 개발 경험
  [세부 사항]
- Django 경험
""".strip()
    )

    assert len(manifest.parents) == 2
    assert manifest.parents[0].text == "Python 개발 경험"
    assert manifest.parents[1].text == "Django 경험"


def test_bracket_in_markdown_link_not_treated_as_boundary() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- Python 개발 경험
[회사 소개](https://example.com)
- Django 경험
""".strip()
    )

    assert len(manifest.parents) == 2
    assert manifest.parents[0].text == "Python 개발 경험"
    assert manifest.parents[1].text == "Django 경험"


def test_bracket_boundary_resets_parent_index() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- Python, Django

[근무 환경]
- 열정적인 분

## 우대사항
- Kafka 경험
""".strip()
    )

    parent = manifest.parents[0]
    children = [i for i in manifest.items if i.parent_id == parent.id]
    assert len(children) == 2
    assert children[0].text == "Python"
    assert children[1].text == "Django"
    assert len(manifest.parents) == 2
    assert manifest.parents[1].text == "Kafka 경험"
    assert manifest.parents[1].kind == RequirementKind.PREFERRED


def test_wanted_bracket_label_preserves_across_sections() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건

[이런 분과 함께하고 싶습니다]
- Java 백엔드 개발 경험
- RESTful API 설계 경험

## 우대사항

[이런 분이면 더 좋습니다]
- 클라우드 플랫폼 경험
""".strip()
    )

    assert len(manifest.parents) == 3
    assert manifest.parents[0].kind == RequirementKind.REQUIRED
    assert manifest.parents[1].kind == RequirementKind.REQUIRED
    assert manifest.parents[2].kind == RequirementKind.PREFERRED
    assert manifest.ambiguous_qualifications is False


def test_mixed_heading_and_bracket_sections() -> None:
    manifest = extract_requirement_manifest(
        """
## 주요 업무
- API 개발

[자격 요건]
- 3년 이상 경력

## 우대사항
- AWS 경험
""".strip()
    )

    assert len(manifest.parents) == 3
    assert manifest.parents[0].kind == RequirementKind.MAIN_DUTY
    assert manifest.parents[1].kind == RequirementKind.REQUIRED
    assert manifest.parents[2].kind == RequirementKind.PREFERRED


def test_new_section_kinds_basic_qualifications() -> None:
    manifest = extract_requirement_manifest(
        """
## Basic Qualifications
- 3 years backend experience
""".strip()
    )

    assert len(manifest.parents) == 1
    assert manifest.parents[0].kind == RequirementKind.REQUIRED


def test_new_section_kinds_key_responsibilities() -> None:
    manifest = extract_requirement_manifest(
        """
## Key Responsibilities
- Build APIs
""".strip()
    )

    assert len(manifest.parents) == 1
    assert manifest.parents[0].kind == RequirementKind.MAIN_DUTY


def test_extract_requirement_manifest_parses_unicode_bullet() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
• 백엔드 개발 7년 이상 경력
• RDBMS 설계 및 성능 최적화
""".strip()
    )

    assert len(manifest.parents) == 2
    assert manifest.parents[0].text == "백엔드 개발 7년 이상 경력"
    assert manifest.parents[1].text == "RDBMS 설계 및 성능 최적화"
    assert manifest.ambiguous_qualifications is False


def test_extract_requirement_manifest_parses_numbered_list_dot() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
1. Java / Spring Boot 기반 서버 개발 경력 5년 이상
2. REST API 설계 경험

## 우대사항
1. AWS 환경 배포 경험
""".strip()
    )

    assert len(manifest.parents) == 3
    assert manifest.parents[0].kind == RequirementKind.REQUIRED
    assert manifest.parents[1].kind == RequirementKind.REQUIRED
    assert manifest.parents[2].kind == RequirementKind.PREFERRED
    assert manifest.parents[0].text == "Java / Spring Boot 기반 서버 개발 경력 5년 이상"
    assert manifest.parents[1].text == "REST API 설계 경험"
    assert manifest.parents[2].text == "AWS 환경 배포 경험"


def test_extract_requirement_manifest_parses_numbered_list_paren() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
1) Python 백엔드 개발 경험
2) Docker 운영 경험
""".strip()
    )

    assert len(manifest.parents) == 2
    assert manifest.parents[0].text == "Python 백엔드 개발 경험"
    assert manifest.parents[1].text == "Docker 운영 경험"


def test_extract_requirement_manifest_numbered_list_composite_splitting() -> None:
    jd_markdown = """
## 자격 요건
1. Python / Django, PostgreSQL
""".strip()

    manifest = extract_requirement_manifest(jd_markdown)

    parent = manifest.parents[0]
    children = [item for item in manifest.items if item.parent_id == parent.id]

    assert parent.assessable is False
    assert [item.text for item in children] == ["Python", "Django", "PostgreSQL"]
    for child in children:
        assert child.source_span is not None
        start, end = child.source_span
        assert jd_markdown[start:end] == child.text


def test_extract_requirement_manifest_numbered_list_without_main_duty() -> None:
    manifest = extract_requirement_manifest(
        """
## 주요 업무
1. API 개발
2. 서비스 운영

## 자격 요건
1. Python 3년 이상
""".strip()
    )

    filtered = without_main_duty(manifest)

    assert len(filtered.parents) == 1
    assert filtered.parents[0].text == "Python 3년 이상"
    assert filtered.parents[0].kind == RequirementKind.REQUIRED


def test_extract_requirement_manifest_numbered_list_ignored_outside_sections() -> None:
    manifest = extract_requirement_manifest(
        """
## 포지션 소개
1. 세계최초 Medical LLM 1위
2. NVIDIA 공동연구

## 자격 요건
1. Java 개발 5년 이상
""".strip()
    )

    assert len(manifest.parents) == 1
    assert manifest.parents[0].text == "Java 개발 5년 이상"
    assert manifest.parents[0].kind == RequirementKind.REQUIRED


def test_extract_requirement_manifest_mixed_bullet_and_numbered() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- Python 개발 경험
1. Java 개발 경험

## 우대사항
• Kafka 경험
2) Redis 경험
""".strip()
    )

    assert len(manifest.parents) == 4
    assert manifest.parents[0].text == "Python 개발 경험"
    assert manifest.parents[1].text == "Java 개발 경험"
    assert manifest.parents[2].text == "Kafka 경험"
    assert manifest.parents[3].text == "Redis 경험"


def test_wanted_bracket_label_experience_variant_preserves_required_section() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건

[이런 경험이 있는 분을 찾습니다]
- Python 개발 경험 3년 이상
- CI/CD 파이프라인 운영 경험
""".strip()
    )

    assert [item.text for item in manifest.parents] == [
        "Python 개발 경험 3년 이상",
        "CI/CD 파이프라인 운영 경험",
    ]
    assert all(p.kind == RequirementKind.REQUIRED for p in manifest.parents)
    assert manifest.ambiguous_qualifications is False


def test_wanted_bracket_label_join_variant_preserves_main_duty_section() -> None:
    manifest = extract_requirement_manifest(
        """
## 주요 업무

[합류하시면 이런 역할을 합니다]
- 서비스 백엔드 설계 및 구현
""".strip()
    )

    assert [item.text for item in manifest.parents] == ["서비스 백엔드 설계 및 구현"]
    assert manifest.parents[0].kind == RequirementKind.MAIN_DUTY


def test_extract_requirement_manifest_parses_black_square_bullet() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
■ Python 개발 경험 3년 이상
■ 장애 대응 경험
""".strip()
    )

    assert [item.text for item in manifest.parents] == [
        "Python 개발 경험 3년 이상",
        "장애 대응 경험",
    ]
    assert all(p.kind == RequirementKind.REQUIRED for p in manifest.parents)
    assert manifest.ambiguous_qualifications is False


def test_extract_requirement_manifest_parses_arae_a_bullet_without_space() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
\u318d백엔드 개발 경력 5년 이상
\u318d RDBMS 설계 경험
""".strip()
    )

    assert [item.text for item in manifest.parents] == [
        "백엔드 개발 경력 5년 이상",
        "RDBMS 설계 경험",
    ]
    assert all(p.kind == RequirementKind.REQUIRED for p in manifest.parents)


def test_spaced_bullet_markers_still_need_a_space() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- 서버 개발 경험
-1년 이상이면 무관
""".strip()
    )

    assert [item.text for item in manifest.parents] == ["서버 개발 경험"]


def test_extract_requirement_manifest_black_square_parent_with_dash_children() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
■ 컨테이너 운영 경험
  - 배포 파이프라인 운영 경험이 필요합니다
""".strip()
    )

    assert [item.text for item in manifest.parents] == ["컨테이너 운영 경험"]
    children = [item for item in manifest.items if item.parent_id is not None]
    assert [child.text for child in children] == [
        "배포 파이프라인 운영 경험이 필요합니다"
    ]


def test_filled_square_section_header_switches_kind_instead_of_becoming_item() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
■ Python 개발 경험 3년 이상

■ 우대사항
■ Kafka 운영 경험
""".strip()
    )

    assert [item.text for item in manifest.parents] == [
        "Python 개발 경험 3년 이상",
        "Kafka 운영 경험",
    ]
    assert manifest.parents[0].kind == RequirementKind.REQUIRED
    assert manifest.parents[1].kind == RequirementKind.PREFERRED


def test_filled_square_section_header_opens_section_without_markdown_heading() -> None:
    manifest = extract_requirement_manifest(
        """
■ 자격요건
- Python 개발 경험 3년 이상

■ 우대사항
- Kafka 운영 경험
""".strip()
    )

    assert [item.text for item in manifest.parents] == [
        "Python 개발 경험 3년 이상",
        "Kafka 운영 경험",
    ]
    assert manifest.parents[0].kind == RequirementKind.REQUIRED
    assert manifest.parents[1].kind == RequirementKind.PREFERRED


def test_dash_bullet_named_like_section_stays_a_requirement_item() -> None:
    manifest = extract_requirement_manifest(
        """
## 자격 요건
- 우대사항
- Python 개발 경험 3년 이상
""".strip()
    )

    assert [item.text for item in manifest.parents] == [
        "우대사항",
        "Python 개발 경험 3년 이상",
    ]
    assert all(p.kind == RequirementKind.REQUIRED for p in manifest.parents)
