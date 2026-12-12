from pathlib import Path

import yaml

from vacancy_bot.config import load_config
from vacancy_bot.domain import Employment, Posting, WorkFormat
from vacancy_bot.filtering import evaluate


def test_load_shipped_config():
    cfg = load_config(Path("config/config.yaml"))
    assert "москва" in cfg.criteria.office_cities
    assert cfg.criteria.max_experience_years == 0
    assert Employment.PART in cfg.criteria.allowed_employment
    assert cfg.company_aliases["пао сбербанк"] == "сбер"
    assert "hh" in cfg.sources
    assert "стажер" in cfg.criteria.level_keywords
    assert "стажёр" not in cfg.criteria.level_keywords


def test_shipped_hh_queries_are_narrowed():
    # hh caps a search at 2000 results; every shipped query is limited to the owner's
    # regions or to remote work so it stays under the cap
    queries = load_config(Path("config/config.yaml")).sources["hh"]["queries"]
    assert queries
    for q in queries:
        assert q["text"]
        assert q.get("area") == [1, 1783] or q.get("work_format") == "REMOTE"
        assert q["order_by"] == "publication_time"
    assert {q.get("work_format") for q in queries} == {None, "REMOTE"}


def test_old_config_keeps_previous_relevance_behavior(tmp_path):
    data = yaml.safe_load(Path("config/config.yaml").read_text(encoding="utf-8"))
    for key in ("data_role_keywords", "ambiguous_role_patterns", "analytical_skills", "analytical_tasks"):
        data["criteria"].pop(key, None)
    path = tmp_path / "old.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    criteria = load_config(path).criteria
    assert criteria.data_role_keywords == ()
    p = Posting(
        source="hh", external_id="1", url="https://hh.ru/vacancy/1", company="Co",
        title="Аналитик маркетплейсов", cities=("Москва",),
        work_formats=frozenset({WorkFormat.REMOTE}), employment=Employment.FULL,
        experience_years_min=0, description="", published_at=None, raw={},
    )
    decision = evaluate(p, criteria)
    assert decision.accepted and "relevance_unknown" not in decision.flags


def test_reopen_window(tmp_path):
    cfg = load_config(Path("config/config.yaml"))
    assert cfg.reopen_after_hours == 168
    assert "данных" not in cfg.criteria.direction_keywords
    text = Path("config/config.yaml").read_text(encoding="utf-8")
    no_window = tmp_path / "c.yaml"
    no_window.write_text(
        "\n".join(line for line in text.splitlines() if not line.startswith("reopen_after_hours")),
        encoding="utf-8",
    )
    assert load_config(no_window).reopen_after_hours == 168
