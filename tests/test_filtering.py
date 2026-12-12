from dataclasses import replace
from pathlib import Path

import pytest

from vacancy_bot.config import load_config
from vacancy_bot.domain import Employment, Posting, WorkFormat
from vacancy_bot.filtering import evaluate


@pytest.fixture(scope="module")
def criteria():
    return load_config(Path("config/config.yaml")).criteria


def make_posting(**overrides) -> Posting:
    base = Posting(
        source="hh",
        external_id="1",
        url="https://example.com/1",
        company="Компания",
        title="Стажёр-аналитик данных",
        cities=("Москва",),
        work_formats=frozenset({WorkFormat.HYBRID}),
        employment=Employment.INTERNSHIP,
        experience_years_min=0,
        description="",
        published_at=None,
        raw={},
    )
    return replace(base, **overrides)


def test_accepts_typical_internship(criteria):
    d = evaluate(make_posting(), criteria)
    assert d.accepted
    assert d.flags == ()


def test_rejects_senior(criteria):
    d = evaluate(make_posting(title="Senior Data Scientist"), criteria)
    assert not d.accepted and d.reason == "seniority"


def test_rejects_1c_analyst(criteria):
    d = evaluate(make_posting(title="Стажёр аналитик 1С"), criteria)
    assert d.reason == "excluded_role"


def test_rejects_business_analyst_even_in_bank(criteria):
    d = evaluate(make_posting(company="Сбер", title="Бизнес-аналитик стажёр"), criteria)
    assert d.reason == "excluded_role"


def test_accepts_risk_analyst_in_bank(criteria):
    d = evaluate(make_posting(company="Т-Банк", title="Стажёр риск-аналитик"), criteria)
    assert d.accepted


def test_rejects_irrelevant_title(criteria):
    d = evaluate(make_posting(title="Стажёр frontend-разработчик"), criteria)
    assert d.reason == "not_relevant"


def test_ml_does_not_match_html(criteria):
    d = evaluate(make_posting(title="HTML-верстальщик стажёр"), criteria)
    assert d.reason == "not_relevant"


def test_ml_matches_ml_engineer(criteria):
    d = evaluate(make_posting(title="ML-инженер стажёр"), criteria)
    assert d.accepted


def test_rejects_experience_over_zero(criteria):
    d = evaluate(make_posting(experience_years_min=1), criteria)
    assert d.reason == "experience"


def test_remote_from_any_city(criteria):
    d = evaluate(
        make_posting(cities=("Казань",), work_formats=frozenset({WorkFormat.REMOTE})),
        criteria,
    )
    assert d.accepted


def test_rejects_office_outside_allowed_cities(criteria):
    d = evaluate(
        make_posting(cities=("Казань",), work_formats=frozenset({WorkFormat.OFFICE})),
        criteria,
    )
    assert d.reason == "location"


def test_accepts_hybrid_in_tver(criteria):
    d = evaluate(make_posting(cities=("Тверь",)), criteria)
    assert d.accepted


def test_unknown_format_passes_with_flag(criteria):
    d = evaluate(
        make_posting(work_formats=frozenset(), cities=("Казань",)), criteria
    )
    assert d.accepted
    assert "format_unknown" in d.flags


def test_unknown_city_passes_with_flag(criteria):
    d = evaluate(make_posting(cities=()), criteria)
    assert d.accepted
    assert "city_unknown" in d.flags


def test_unknown_experience_without_level_word_flags(criteria):
    d = evaluate(
        make_posting(title="Аналитик данных", experience_years_min=None), criteria
    )
    assert d.accepted
    assert "experience_unknown" in d.flags


def test_unknown_experience_with_level_word_no_flag(criteria):
    d = evaluate(
        make_posting(title="Стажёр аналитик", experience_years_min=None), criteria
    )
    assert "experience_unknown" not in d.flags


def test_rejects_disallowed_employment(criteria):
    d = evaluate(make_posting(employment=Employment.OTHER), criteria)
    assert d.reason == "employment"


def test_channel_post_without_level_word_rejected(criteria):
    d = evaluate(
        make_posting(
            title="Осталось несколько дней, чтобы подать заявку на AI Analytics Week",
            employment=None,
            experience_years_min=None,
            require_level_keyword=True,
        ),
        criteria,
    )
    assert d.reason == "no_level_keyword"


def test_channel_post_with_level_word_accepted(criteria):
    d = evaluate(
        make_posting(
            title="Стажёр-аналитик данных",
            experience_years_min=None,
            require_level_keyword=True,
        ),
        criteria,
    )
    assert d.accepted


def test_site_post_unaffected_by_level_rule(criteria):
    d = evaluate(
        make_posting(title="Аналитик данных", experience_years_min=None), criteria
    )
    assert d.accepted
    assert "experience_unknown" in d.flags


def level_rule_decision(criteria, **kw):
    return evaluate(
        make_posting(title="Аналитик данных", require_level_keyword=True, **kw), criteria
    )


def test_level_rule_passes_internship_employment_without_level_word(criteria):
    d = level_rule_decision(criteria, employment=Employment.INTERNSHIP, experience_years_min=None)
    assert d.accepted


def test_level_rule_passes_zero_experience_without_level_word(criteria):
    d = level_rule_decision(criteria, employment=Employment.FULL, experience_years_min=0)
    assert d.accepted


def test_level_rule_rejects_when_neither_level_word_internship_nor_zero_experience(criteria):
    d = level_rule_decision(criteria, employment=Employment.FULL, experience_years_min=None)
    assert d.reason == "no_level_keyword"
    d = level_rule_decision(criteria, employment=None, experience_years_min=None)
    assert d.reason == "no_level_keyword"


def test_teamlead_titles_are_rejected_as_seniority(criteria):
    for title in ("Тимлид DS-команды IMV", "Team Lead аналитики", "Teamlead ML"):
        assert evaluate(make_posting(title=title), criteria).reason == "seniority"


@pytest.mark.parametrize("title", [
    "Стажёр финансовый аналитик / бухгалтер (Программа развития менеджмента)",
    "Junior accountant / analyst",
    "Стажер бухгалтер-аналитик",
])
def test_accountant_roles_rejected_even_with_data_tools(criteria, title):
    d = evaluate(make_posting(title=title, description="SQL, Python, анализ данных"), criteria)
    assert not d.accepted and d.reason == "excluded_role"


@pytest.mark.parametrize("title", [
    "Менеджер-аналитик маркетплейсов Wildberries и Ozon",
    "HR Стажер (блок C&B, аналитика, метрики, Excel)",
    "Стажер финансовый аналитик",
])
def test_ambiguous_roles_need_analytical_tasks_and_skills(criteria, title):
    d = evaluate(make_posting(title=title, description="Excel, работа с документами"), criteria)
    assert not d.accepted and d.reason == "not_relevant"


def test_real_analytics_in_ambiguous_domain_passes(criteria):
    d = evaluate(make_posting(
        title="Аналитик маркетплейсов",
        description="Использовать SQL для анализа данных и проверять гипотезы.",
    ), criteria)
    assert d.accepted and "relevance_unknown" not in d.flags


def test_description_can_reveal_data_internship_with_generic_title(criteria):
    d = evaluate(make_posting(
        title="Стажер в команду экспериментов",
        description="<p>SQL</p><p>Анализ <b>данных</b>, A/B-тестирование.</p>",
    ), criteria)
    assert d.accepted and "relevance_unknown" not in d.flags


def test_tools_alone_do_not_make_irrelevant_job_analytical(criteria):
    d = evaluate(make_posting(title="Стажер в отдел продаж", description="SQL и Python"), criteria)
    assert not d.accepted


def test_generic_analyst_without_description_kept_with_warning(criteria):
    d = evaluate(make_posting(title="Стажер-аналитик", description=""), criteria)
    assert d.accepted and "relevance_unknown" in d.flags


def test_accountants_mentioned_in_data_role_description_are_not_excluded(criteria):
    d = evaluate(make_posting(description="Работать с бухгалтерами; анализ данных в SQL."), criteria)
    assert d.accepted and "relevance_unknown" not in d.flags


def test_data_role_in_marketplace_is_not_rejected_for_its_domain(criteria):
    d = evaluate(make_posting(title="Стажер аналитик данных маркетплейсов"), criteria)
    assert d.accepted and "relevance_unknown" not in d.flags


@pytest.mark.parametrize("title", ["Стажер риск-аналитик", "Junior ML engineer", "Data analyst"])
def test_explicit_data_titles_do_not_need_description(criteria, title):
    d = evaluate(make_posting(title=title), criteria)
    assert d.accepted and "relevance_unknown" not in d.flags


def test_html_and_substrings_cannot_fake_description_evidence(criteria):
    d = evaluate(make_posting(
        title="Аналитик маркетплейсов",
        description='<span data-tool="SQL">NoSQL</span> Работа с каталогом.',
    ), criteria)
    assert not d.accepted


def test_task_without_skill_does_not_confirm_ambiguous_role(criteria):
    d = evaluate(make_posting(
        title="Стажер финансовый аналитик", description="Анализ данных и подготовка отчётов",
    ), criteria)
    assert not d.accepted


def test_url_only_description_does_not_fail_with_warnings_as_errors(criteria):
    d = evaluate(make_posting(description="https://example.com/internship"), criteria)
    assert d.accepted


def test_hidden_html_is_not_analytical_evidence(criteria):
    d = evaluate(make_posting(
        title="Аналитик маркетплейсов",
        description="<script>SQL</script><style>анализ данных</style>Ведение каталога.",
    ), criteria)
    assert not d.accepted


def test_description_entities_are_normalized(criteria):
    d = evaluate(make_posting(
        title="Аналитик маркетплейсов", description="Power&nbsp;BI и анализ данных",
    ), criteria)
    assert d.accepted and "relevance_unknown" not in d.flags
