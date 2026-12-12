import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from vacancy_bot.db.tables import SourceRunRow, VacancyRow
from vacancy_bot.pipeline import RunResult

NOW = datetime(2026, 12, 12, 10, tzinfo=UTC)


def control(sm, runner, **kwargs):
    from vacancy_bot.control import CollectionControl

    return CollectionControl(sm, [SimpleNamespace(name="hh")], runner, **kwargs)


async def test_manual_uses_only_selected_source_and_rejects_overlap(sm):
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def runner(sources):
        calls.append([s.name for s in sources])
        started.set()
        await release.wait()
        return [RunResult("hh", True, 12, None, None)]

    c = control(sm, runner)
    task = asyncio.create_task(c.run_manual("hh"))
    await started.wait()
    assert c.busy
    assert await c.run_manual("hh") is None
    release.set()
    result = await task
    assert result.ok and result.fetched == 12
    assert calls == [["hh"]] and not c.busy


async def test_scheduled_run_waits_for_manual_run(sm):
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def runner(sources):
        calls.append([s.name for s in sources])
        started.set()
        if len(calls) == 1:
            await release.wait()
        return [RunResult("hh", True, 0, None, None)]

    c = control(sm, runner)
    manual = asyncio.create_task(c.run_manual("hh"))
    await started.wait()
    scheduled = asyncio.create_task(c.run_scheduled())
    await asyncio.sleep(0)
    assert len(calls) == 1
    release.set()
    await asyncio.gather(manual, scheduled)
    assert len(calls) == 2 and not c.busy


async def test_manual_rejected_while_scheduled_run_in_progress(sm):
    entered, release = asyncio.Event(), asyncio.Event()

    async def runner(sources):
        entered.set()
        await release.wait()
        return []

    c = control(sm, runner)
    task = asyncio.create_task(c.run_scheduled())
    await entered.wait()
    assert await c.run_manual("hh") is None
    release.set()
    await task


async def test_cancelled_run_releases_lock(sm):
    entered = asyncio.Event()

    async def runner(sources):
        entered.set()
        await asyncio.Event().wait()

    c = control(sm, runner)
    task = asyncio.create_task(c.run_manual("hh"))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not c.busy


async def test_manual_cannot_queue_during_scheduled_lock_handoff(sm):
    entered, first_release, second_release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls = 0

    async def runner(sources):
        nonlocal calls
        calls += 1
        entered.set()
        if calls == 1:
            await first_release.wait()
        elif calls == 2:
            await second_release.wait()
        return [RunResult("hh", True, 0, None, None)]

    c = control(sm, runner)
    first = asyncio.create_task(c.run_manual("hh"))
    await entered.wait()
    scheduled = asyncio.create_task(c.run_scheduled())
    await asyncio.sleep(0)  # scheduler is waiting on the first manual run
    first_release.set()
    competing = asyncio.create_task(c.run_manual("hh"))
    try:
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert competing.done() and competing.result() is None
    finally:
        second_release.set()
        await asyncio.gather(first, scheduled, competing)


async def test_cancelling_waiting_scheduled_run_does_not_leave_busy_state(sm):
    entered, release = asyncio.Event(), asyncio.Event()

    async def runner(sources):
        entered.set()
        await release.wait()
        return [RunResult("hh", True, 0, None, None)]

    c = control(sm, runner)
    first = asyncio.create_task(c.run_manual("hh"))
    await entered.wait()
    scheduled = asyncio.create_task(c.run_scheduled())
    await asyncio.sleep(0)
    scheduled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await scheduled
    release.set()
    await first
    assert not c.busy


@pytest.mark.parametrize("where", ["runner", "acknowledgement"])
async def test_failed_run_or_acknowledgement_releases_lock(sm, where):
    async def runner(sources):
        raise RuntimeError("runner")

    async def acknowledge():
        if where == "acknowledgement":
            raise RuntimeError("acknowledgement")

    c = control(sm, runner)
    with pytest.raises(RuntimeError, match=where):
        await c.run_manual("hh", acknowledge)
    assert not c.busy


async def test_unknown_source_never_calls_runner(sm):
    async def runner(sources):
        pytest.fail("must not collect")

    c = control(sm, runner)
    with pytest.raises(KeyError):
        await c.run_manual("hh; shutdown")


async def test_acknowledgement_occurs_after_lock_and_before_collection(sm):
    calls = []

    async def runner(sources):
        calls.append("collect")
        return [RunResult("hh", True, 0, None, None)]

    c = control(sm, runner)

    async def acknowledge():
        assert c.busy
        assert await c.run_manual("hh") is None
        calls.append("ack")

    await c.run_manual("hh", acknowledge)
    assert calls == ["ack", "collect"]


async def test_health_shows_latest_failure_last_success_pending_and_next_run(sm):
    async with sm() as s:
        s.add_all([
            SourceRunRow(source="hh", started_at=NOW, finished_at=NOW, ok=True, fetched=116),
            SourceRunRow(source="hh", started_at=NOW + timedelta(hours=1),
                         finished_at=NOW + timedelta(hours=1), ok=False, fetched=0,
                         error="<b>failed & unavailable</b>"),
            VacancyRow(dedup_key="a", company="Co", title="T", url="https://x", cities=[],
                       work_formats=[], accepted=True, flags=[]),
            VacancyRow(dedup_key="b", company="Co", title="T", url="https://x", cities=[],
                       work_formats=[], accepted=False, flags=[]),
        ])
        await s.commit()

    async def runner(sources):
        pytest.fail("health must not fetch")

    c = control(sm, runner, next_run=lambda: NOW + timedelta(hours=4), inactive=("sber",))
    pages = await c.health_messages()
    text = "\n".join(pages)
    assert "hh" in text and "ошибка" in text.lower()
    assert "12.12.2026 13:00 МСК" in text and "12.12.2026 17:00 МСК" in text
    assert "Очередь отправки: 1" in text
    assert "&lt;b&gt;failed &amp; unavailable&lt;/b&gt;" in text and "<b>failed" not in text
    assert "sber" in text and "не подключены" in text
    assert await c.pending_count() == 1


async def test_health_missing_history_and_large_source_list_are_bounded(sm):
    from vacancy_bot.control import CollectionControl

    async def runner(sources):
        pytest.fail("health must not fetch")

    c = CollectionControl(sm, [SimpleNamespace(name=f"src{i}" + "&" * 80) for i in range(80)], runner)
    pages = await c.health_messages()
    assert len(pages) > 1 and all(len(p) <= 4000 for p in pages)
    assert "ещё не запускался" in "\n".join(pages)
