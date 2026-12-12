"""Owner controls shared with the scheduler; no process or laptop startup logic."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from html import escape

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from vacancy_bot.db.tables import SourceRunRow, VacancyRow
from vacancy_bot.pipeline import RunResult
from vacancy_bot.sources.base import Source

MOSCOW = timezone(timedelta(hours=3))


def _time(value: datetime | None) -> str:
    return value.astimezone(MOSCOW).strftime("%d.%m.%Y %H:%M МСК") if value else "нет"


class CollectionControl:
    def __init__(
        self,
        sm: async_sessionmaker,
        sources: list[Source],
        runner: Callable[[list[Source]], Awaitable[list[RunResult]]],
        *,
        next_run: Callable[[], datetime | None] = lambda: None,
        inactive: tuple[str, ...] = (),
    ) -> None:
        self._sm = sm
        self._sources = tuple(sources)
        self._by_name = {s.name: s for s in sources}
        self._runner = runner
        self._next_run = next_run
        self._inactive = inactive
        self._lock = asyncio.Lock()
        self._scheduled_requests = 0
        self._running: str | None = None

    @property
    def source_names(self) -> tuple[str, ...]:
        return tuple(self._by_name)

    @property
    def busy(self) -> bool:
        return self._lock.locked() or self._scheduled_requests > 0

    async def run_manual(
        self, name: str, acknowledge: Callable[[], Awaitable[None]] | None = None,
    ) -> RunResult | None:
        source = self._by_name[name]  # validate before reserving or acknowledging
        if self.busy:
            return None
        # Waiting scheduler requests count as busy, including the lock handoff.
        async with self._lock:
            self._running = name
            try:
                if acknowledge is not None:
                    await acknowledge()
                results = await self._runner([source])
                if len(results) != 1 or results[0].source != name:
                    raise RuntimeError("collector returned an unexpected source result")
                return results[0]
            finally:
                self._running = None

    async def run_scheduled(self) -> None:
        # A manual collection delays the scheduled one instead of discarding it.
        self._scheduled_requests += 1
        try:
            async with self._lock:
                self._running = "все источники"
                try:
                    await self._runner(list(self._sources))
                finally:
                    self._running = None
        finally:
            self._scheduled_requests -= 1

    async def pending_count(self) -> int:
        async with self._sm() as s:
            return await s.scalar(
                select(func.count()).select_from(VacancyRow).where(
                    VacancyRow.accepted, VacancyRow.is_open, VacancyRow.notified_at.is_(None),
                )
            )

    async def health_messages(self) -> list[str]:
        async with self._sm() as s:
            latest_ids = select(func.max(SourceRunRow.id)).group_by(SourceRunRow.source)
            latest = {
                r.source: r for r in (await s.execute(
                    select(SourceRunRow).where(SourceRunRow.id.in_(latest_ids))
                )).scalars()
            }
            successes = dict((await s.execute(
                select(SourceRunRow.source, func.max(SourceRunRow.finished_at))
                .where(SourceRunRow.ok).group_by(SourceRunRow.source)
            )).all())
        pending = await self.pending_count()
        lines = [
            "<b>Состояние парсера</b>",
            f"Сбор: {escape(self._running) if self._running else 'сейчас не идёт'}",
            f"Очередь отправки: {pending}",
            f"Следующий сбор: {_time(self._next_run())}",
            "Работает, пока запущен Docker.",
            "",
        ]
        for name in self.source_names:
            label = escape(name[:80])
            run = latest.get(name)
            if run is None:
                lines.append(f"⚪ {label}: ещё не запускался")
                continue
            status = f"✅ получено {run.fetched}" if run.ok else "❗ ошибка"
            lines.append(f"<b>{label}</b>: {status}")
            lines.append(f"Попытка: {_time(run.finished_at)}; успех: {_time(successes.get(name))}")
            if not run.ok and run.error:
                lines.append(escape(run.error.replace("\n", " ")[:120]))
        if self._inactive:
            lines.extend(["", "Выключены / не подключены:"])
            lines.extend(escape(name[:80]) for name in self._inactive)
        pages, page = [], ""
        for line in lines:
            candidate = page + ("\n" if page else "") + line
            if len(candidate) > 4000:
                pages.append(page)
                page = line
            else:
                page = candidate
        if page:
            pages.append(page)
        return pages
