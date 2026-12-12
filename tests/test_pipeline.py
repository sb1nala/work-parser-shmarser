from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from vacancy_bot.config import load_config
from vacancy_bot.db import repo
from vacancy_bot.db.tables import PostingRow, SourceRunRow, VacancyRow
from vacancy_bot.domain import Employment, Posting, WorkFormat
from vacancy_bot.pipeline import process_postings, run_source

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def hours(n: int) -> datetime:
    return T0 + timedelta(hours=n)


@pytest.fixture(scope="module")
def cfg():
    return load_config(Path("config/config.yaml"))


def mk(**o) -> Posting:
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
    return replace(base, **o)


class FakeSource:
    def __init__(self, name, result):
        self.name = name
        self.result = result

    async def fetch(self):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


async def all_vacancies(s):
    return (await s.execute(select(VacancyRow).order_by(VacancyRow.id))).scalars().all()


async def test_first_run_is_quiet(session, cfg):
    batch = [mk(external_id=str(i), company=f"Co{i}") for i in range(3)]
    n = await process_postings(session, "hh", batch, cfg, T0)
    assert n == 3
    assert await repo.unnotified(session) == []


async def test_second_run_new_posting_is_unnotified(session, cfg):
    batch = [mk(external_id=str(i), company=f"Co{i}") for i in range(3)]
    await process_postings(session, "hh", batch, cfg, T0)
    new = mk(external_id="99", company="NewCo")
    assert await process_postings(session, "hh", [*batch, new], cfg, hours(1)) is None
    un = await repo.unnotified(session)
    assert [v.company for v in un] == ["NewCo"]


async def test_same_vacancy_from_two_sources_merges(session, cfg):
    await process_postings(session, "hh", [mk()], cfg, T0)
    await process_postings(
        session,
        "tbank",
        [mk(source="tbank", external_id="t1", title="стажер аналитик данных")],
        cfg,
        T0,
    )
    vs = await all_vacancies(session)
    assert len(vs) == 1
    ps = (await session.execute(select(PostingRow))).scalars().all()
    assert len(ps) == 2 and {p.vacancy_id for p in ps} == {vs[0].id}


async def test_duplicate_postings_in_one_batch(session, cfg):
    await process_postings(session, "hh", [mk(), mk()], cfg, T0)
    assert len(await all_vacancies(session)) == 1


async def test_disappeared_posting_closes_vacancy(session, cfg):
    await process_postings(session, "hh", [mk()], cfg, T0)
    await process_postings(session, "hh", [], cfg, hours(1))
    (v,) = await all_vacancies(session)
    await session.refresh(v)
    assert v.is_open is False


LATER = 200  # hours; past the shipped reopen_after_hours (168)


async def test_new_season_same_title_is_reopened(session, cfg):
    await process_postings(session, "hh", [mk()], cfg, T0)
    await process_postings(session, "hh", [], cfg, hours(1))
    await process_postings(session, "hh", [mk(external_id="2")], cfg, hours(LATER))
    un = await repo.unnotified(session)
    assert len(un) == 1 and un[0].reopened is True and un[0].is_open


async def test_new_posting_soon_after_close_is_not_reopened(session, cfg):
    await process_postings(session, "hh", [mk()], cfg, T0)
    await process_postings(session, "hh", [], cfg, hours(1))
    await process_postings(session, "hh", [mk(external_id="2")], cfg, hours(2))
    un = await repo.unnotified(session)
    assert len(un) == 1 and un[0].reopened is False and un[0].is_open


async def test_closed_posting_reappears_reopens_vacancy(session, cfg):
    await process_postings(session, "hh", [mk()], cfg, T0)
    await process_postings(session, "hh", [], cfg, hours(1))
    (v,) = await all_vacancies(session)
    v.status = "hidden"
    await session.flush()
    await process_postings(session, "hh", [mk()], cfg, hours(LATER))
    await session.refresh(v)
    assert v.is_open and v.reopened and v.notified_at is None and v.status == "new"


async def test_closed_posting_back_soon_reopens_silently(session, cfg):
    await process_postings(session, "hh", [mk()], cfg, T0)  # quiet run: notified_at = T0
    await process_postings(session, "hh", [], cfg, hours(4))
    (v,) = await all_vacancies(session)
    v.status = "hidden"
    await session.flush()
    await process_postings(session, "hh", [mk()], cfg, hours(8))
    await session.refresh(v)
    assert v.is_open and v.reopened is False
    assert v.notified_at == T0 and v.status == "hidden"
    assert await repo.unnotified(session) == []


async def test_reappeared_posting_attaches_to_other_open_vacancy(session, cfg):
    await process_postings(session, "hh", [mk()], cfg, T0)
    await process_postings(session, "hh", [], cfg, hours(1))
    await process_postings(session, "tbank", [mk(source="tbank", external_id="t1")], cfg, hours(2))
    await process_postings(session, "hh", [mk()], cfg, hours(3))
    p = await repo.find_posting(session, "hh", "1")
    vs = await all_vacancies(session)
    open_vs = [v for v in vs if v.is_open]
    assert len(open_vs) == 1
    assert p.is_open and p.vacancy_id == open_vs[0].id
    ps = (await session.execute(select(PostingRow).where(PostingRow.is_open))).scalars().all()
    assert len(ps) == 2 and {x.vacancy_id for x in ps} == {open_vs[0].id}


async def test_failed_fetch_closes_nothing(sm, cfg):
    async with sm() as s:
        await process_postings(s, "hh", [mk()], cfg, T0)
        await s.commit()
    res = await run_source(sm, FakeSource("hh", TimeoutError("boom")), cfg, lambda: T0)
    assert res.ok is False and res.quiet_count is None and res.fetched == 0
    assert res.error == "TimeoutError: boom"
    async with sm() as s:
        (v,) = await all_vacancies(s)
        assert v.is_open
        runs = (await s.execute(select(SourceRunRow))).scalars().all()
        assert [r.ok for r in runs] == [False]


async def test_run_source_success(sm, cfg):
    res = await run_source(sm, FakeSource("hh", [mk()]), cfg, lambda: T0)
    assert res.ok and res.fetched == 1 and res.quiet_count == 1 and res.error is None
    async with sm() as s:
        st = await repo.get_source_state(s, "hh")
        assert st.initialized and st.last_nonempty_at == T0
        assert (await s.execute(select(SourceRunRow))).scalar_one().ok


async def test_run_source_passes_source_empty_alert_threshold(sm, cfg):
    quiet = FakeSource("tg_x", [])
    quiet.empty_alert_after_hours = 720
    assert (await run_source(sm, quiet, cfg, lambda: T0)).empty_alert_after_hours == 720
    plain = FakeSource("hh", [])
    assert (await run_source(sm, plain, cfg, lambda: T0)).empty_alert_after_hours is None


async def test_rejected_posting_stored_with_reason(session, cfg):
    await process_postings(session, "hh", [mk(title="Senior Data Scientist")], cfg, T0)
    (v,) = await all_vacancies(session)
    assert v.accepted is False and v.reject_reason == "seniority"


def legacy_relevance(cfg):
    return replace(cfg, criteria=replace(
        cfg.criteria, data_role_keywords=(), ambiguous_role_patterns=(),
        excluded_role_patterns=("1с", "бизнес-аналитик"),
    ))


async def test_known_posting_refiltered_without_resetting_owner_history(session, cfg):
    p = mk(title="Стажер финансовый аналитик / бухгалтер")
    await process_postings(session, "hh", [p], legacy_relevance(cfg), T0)
    (v,) = await all_vacancies(session)
    v.status = "interesting"
    await session.flush()
    await process_postings(session, "hh", [p], cfg, hours(1))
    await session.refresh(v)
    assert not v.accepted and v.reject_reason == "excluded_role"
    assert v.status == "interesting" and v.notified_at == T0
    assert v.first_seen_at == T0 and v.is_open and not v.reopened
    assert await repo.unnotified(session) == []


async def test_known_rejected_posting_can_become_relevant(session, cfg):
    p = mk(title="Аналитик маркетплейсов")
    await process_postings(session, "hh", [p], cfg, T0)
    (v,) = await all_vacancies(session)
    assert not v.accepted
    p = replace(p, description="SQL для анализа данных", raw={"updated": True})
    await process_postings(session, "hh", [p], cfg, hours(1))
    await session.refresh(v)
    assert v.accepted and v.reject_reason is None
    assert [row.id for row in await repo.unnotified(session)] == [v.id]
    posting = await repo.find_posting(session, "hh", "1")
    assert posting.raw == {"updated": True}


async def test_known_posting_refreshes_uncertainty_without_resending(session, cfg):
    p = mk(title="Стажер-аналитик")
    await process_postings(session, "hh", [p], cfg, T0)
    (v,) = await all_vacancies(session)
    assert "relevance_unknown" in v.flags
    await process_postings(session, "hh", [replace(p, description="SQL для анализа данных")], cfg, hours(1))
    await session.refresh(v)
    assert "relevance_unknown" not in v.flags
    assert v.notified_at == T0 and await repo.unnotified(session) == []


async def test_changed_verdict_detaches_from_merged_vacancy(session, cfg):
    p = mk(title="Аналитик маркетплейсов")
    old = legacy_relevance(cfg)
    await process_postings(session, "hh", [p], old, T0)
    await process_postings(session, "tbank", [replace(p, source="tbank", external_id="t1")], old, T0)
    (original,) = await all_vacancies(session)
    original.status = "applied"
    await session.flush()
    await process_postings(session, "hh", [p], cfg, hours(1))
    await session.refresh(original)
    hh = await repo.find_posting(session, "hh", "1")
    other = await repo.find_posting(session, "tbank", "t1")
    assert original.accepted and original.is_open and other.vacancy_id == original.id
    assert hh.vacancy_id != original.id and hh.is_open
    detached = await repo.get_vacancy(session, hh.vacancy_id)
    assert not detached.accepted and detached.reject_reason == "not_relevant"
    assert detached.status == "applied" and detached.notified_at == T0
    assert detached.first_seen_at == T0 and not detached.reopened
    assert await repo.unnotified(session) == []


async def test_revived_posting_also_uses_current_relevance_rules(session, cfg):
    p = mk(title="Стажер финансовый аналитик / бухгалтер")
    old = legacy_relevance(cfg)
    await process_postings(session, "hh", [p], old, T0)
    await process_postings(session, "hh", [], old, hours(1))
    await process_postings(session, "hh", [p], cfg, hours(2))
    (v,) = await all_vacancies(session)
    assert v.is_open and not v.accepted and v.notified_at == T0
    assert not v.reopened and await repo.unnotified(session) == []


async def test_refilter_can_split_a_previously_detached_merged_vacancy(session, cfg):
    p = mk(title="Аналитик маркетплейсов")
    old = legacy_relevance(cfg)
    await process_postings(session, "hh", [p], old, T0)
    await process_postings(session, "tbank", [replace(p, source="tbank", external_id="t1")], old, T0)
    await process_postings(session, "hh", [p], cfg, hours(1))
    hh = await repo.find_posting(session, "hh", "1")
    detached = await repo.get_vacancy(session, hh.vacancy_id)
    # A same-verdict posting from another source can join a previously split vacancy.
    session.add(PostingRow(
        vacancy_id=detached.id, source="sber", external_id="s1", url="https://sber.test/1",
        raw={}, is_open=True, first_seen_at=T0, last_seen_at=T0,
    ))
    tbank = await repo.find_posting(session, "tbank", "t1")
    # Prevent rejoining that vacancy: another hh posting already belongs to it.
    session.add(PostingRow(
        vacancy_id=tbank.vacancy_id, source="hh", external_id="h2", url="https://hh.ru/2",
        raw={}, is_open=True, first_seen_at=T0, last_seen_at=T0,
    ))
    await session.flush()
    await process_postings(session, "hh", [
        replace(p, description="SQL для анализа данных"),
        replace(p, external_id="h2", description="SQL для анализа данных"),
    ], cfg, hours(2))
    await session.refresh(hh)
    changed = await repo.get_vacancy(session, hh.vacancy_id)
    assert changed.id != detached.id and changed.accepted
    assert not detached.accepted and detached.is_open
    assert changed.notified_at == T0 and changed.first_seen_at == T0
    assert await repo.unnotified(session) == []


async def test_converging_decisions_rejoin_without_duplicate_notification(session, cfg):
    p = mk(title="Аналитик маркетплейсов")
    other = replace(p, source="tbank", external_id="t1")
    await process_postings(session, "hh", [p], cfg, T0)
    await process_postings(session, "tbank", [other], cfg, T0)
    assert len(await all_vacancies(session)) == 1  # both rejected
    await process_postings(session, "hh", [replace(p, description="SQL для анализа данных")], cfg, hours(1))
    (first,) = await repo.unnotified(session)
    await repo.mark_notified(session, first.id, hours(1))
    await process_postings(session, "tbank", [replace(other, description="SQL для анализа данных")], cfg, hours(2))
    assert await repo.unnotified(session) == []
    hh = await repo.find_posting(session, "hh", "1")
    tbank = await repo.find_posting(session, "tbank", "t1")
    assert hh.vacancy_id == tbank.vacancy_id


async def test_merged_posting_refreshes_flags_and_display(session, cfg):
    p = mk(title="Стажер-аналитик", url="https://hh.ru/1")
    old = legacy_relevance(cfg)
    other = replace(p, source="tbank", external_id="t1", url="https://tbank.test/1")
    await process_postings(session, "hh", [p], old, T0)
    await process_postings(session, "tbank", [other], old, T0)
    await process_postings(session, "hh", [p], cfg, hours(1))
    (v,) = await all_vacancies(session)
    assert "relevance_unknown" in v.flags
    await process_postings(session, "tbank", [replace(other, description="SQL для анализа данных")], cfg, hours(2))
    await session.refresh(v)
    assert "relevance_unknown" not in v.flags
    assert v.url == other.url and v.notified_at == T0


async def test_split_repairs_remaining_vacancy_link(session, cfg):
    p = mk(title="Аналитик маркетплейсов", url="https://hh.ru/1")
    other = replace(p, source="tbank", external_id="t1", url="https://tbank.test/1")
    old = legacy_relevance(cfg)
    await process_postings(session, "hh", [p], old, T0)
    await process_postings(session, "tbank", [other], old, T0)
    (original,) = await all_vacancies(session)
    await process_postings(session, "hh", [p], cfg, hours(1))
    await session.refresh(original)
    assert original.accepted and original.url == other.url


async def test_refilter_preserves_conflicting_manual_choices_without_resending(session, cfg):
    p = mk(title="Аналитик маркетплейсов")
    other = replace(p, source="tbank", external_id="t1")
    await process_postings(session, "hh", [p], cfg, T0)
    await process_postings(session, "tbank", [other], cfg, T0)
    (original,) = await all_vacancies(session)
    await process_postings(session, "hh", [replace(p, description="SQL для анализа данных")], cfg, hours(1))
    (first,) = await repo.unnotified(session)
    first.status = "applied"
    original.status = "hidden"
    await repo.mark_notified(session, first.id, hours(1))
    await process_postings(session, "tbank", [replace(other, description="SQL для анализа данных")], cfg, hours(2))
    await session.refresh(original)
    assert first.status == "applied" and original.status == "hidden"
    assert original.accepted and original.notified_at == hours(1)
    assert await repo.unnotified(session) == []


@pytest.mark.parametrize("converge", [False, True])
async def test_new_source_joins_notified_split_survivor(session, cfg, converge):
    p = mk(title="Аналитик маркетплейсов")
    other = replace(p, source="tbank", external_id="t1")
    await process_postings(session, "hh", [p], cfg, T0)
    await process_postings(session, "tbank", [other], cfg, T0)
    await process_postings(session, "sber", [], cfg, T0)
    accepted = replace(p, description="SQL для анализа данных")
    await process_postings(session, "hh", [accepted], cfg, hours(1))
    (first,) = await repo.unnotified(session)
    await repo.mark_notified(session, first.id, hours(1))
    if converge:
        await process_postings(session, "tbank", [replace(other, description=accepted.description)], cfg, hours(2))
    await process_postings(session, "sber", [replace(accepted, source="sber", external_id="s1")], cfg, hours(3))
    assert await repo.unnotified(session) == []
    hh = await repo.find_posting(session, "hh", "1")
    sber = await repo.find_posting(session, "sber", "s1")
    assert hh.vacancy_id == sber.vacancy_id


# --- merging rules: same source never merges, verdicts must agree ---------------


async def open_vacancies(s):
    return [v for v in await all_vacancies(s) if v.is_open]


async def test_same_source_different_teams_are_separate(session, cfg):
    batch = [
        mk(source="sber", external_id="a", company="Сбер",
           title="Стажер Data Scientist (Управление риск-моделирования)"),
        mk(source="sber", external_id="b", company="Сбер", title="Стажер Data Scientist (SberDevices)"),
    ]
    await process_postings(session, "sber", batch, cfg, T0)
    assert len(await open_vacancies(session)) == 2


async def test_same_source_same_title_twice_is_separate(session, cfg):
    await process_postings(session, "hh", [mk(external_id="1"), mk(external_id="2")], cfg, T0)
    vs = await open_vacancies(session)
    assert len(vs) == 2
    assert sorted(v.dedup_key for v in vs) == [
        "компания|стажер аналитик данных",
        "компания|стажер аналитик данных#hh:2",
    ]
    ps = (await session.execute(select(PostingRow))).scalars().all()
    assert len({p.vacancy_id for p in ps}) == 2


async def test_cross_source_different_verdict_is_separate(session, cfg):
    # live case: a rejected posting (experience 1+) must not swallow a passing one
    rejected = mk(source="tbank", external_id="t1", title="Data analyst", experience_years_min=1)
    await process_postings(session, "tbank", [rejected], cfg, T0)
    await process_postings(session, "hh", [], cfg, T0)  # initialize hh
    await process_postings(
        session, "hh", [mk(external_id="h1", title="Data analyst", experience_years_min=0)], cfg,
        hours(1),
    )
    vs = await open_vacancies(session)
    assert sorted(v.accepted for v in vs) == [False, True]
    un = await repo.unnotified(session)
    assert [v.title for v in un] == ["Data analyst"] and un[0].accepted
    assert un[0].dedup_key == "компания|data analyst#hh:h1"


async def test_ingest_uses_run_source_name(session, cfg):
    await process_postings(session, "tbank", [mk(source="other", external_id="x")], cfg, T0)
    p = await repo.find_posting(session, "tbank", "x")
    assert p is not None and p.source == "tbank"
    await process_postings(session, "tbank", [], cfg, hours(1))
    await session.refresh(p)
    assert p.is_open is False


async def test_reappeared_posting_with_other_verdict_gets_own_vacancy(session, cfg):
    await process_postings(session, "hh", [mk()], cfg, T0)
    await process_postings(session, "hh", [], cfg, hours(1))
    await process_postings(
        session, "tbank", [mk(source="tbank", external_id="t1", experience_years_min=3)], cfg,
        hours(2),
    )
    await process_postings(session, "hh", [mk()], cfg, hours(3))
    p = await repo.find_posting(session, "hh", "1")
    vs = await open_vacancies(session)
    assert len(vs) == 2
    own = next(v for v in vs if v.id == p.vacancy_id)
    assert p.is_open and own.accepted and own.dedup_key.endswith("#hh:1")


async def test_quiet_run_silences_only_vacancies_of_its_batch(session, cfg):
    await process_postings(session, "hh", [], cfg, T0)  # hh initialized, nothing yet
    await process_postings(session, "hh", [mk(company="HhCo")], cfg, hours(1))  # to be announced
    n = await process_postings(
        session, "tbank", [mk(source="tbank", external_id="t1", company="TbCo")], cfg, hours(1)
    )
    assert n == 1
    assert [v.company for v in await repo.unnotified(session)] == ["HhCo"]


async def test_timeout_without_message_gets_readable_error(sm, cfg):
    res = await run_source(sm, FakeSource("hh", TimeoutError()), cfg, lambda: T0)
    assert res.error == f"TimeoutError: no response within {cfg.source_timeout_seconds}s"


async def test_error_without_message_is_type_name(sm, cfg):
    res = await run_source(sm, FakeSource("hh", RuntimeError()), cfg, lambda: T0)
    assert res.error == "RuntimeError"
