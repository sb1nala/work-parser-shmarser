import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy.ext.asyncio import async_sessionmaker

from vacancy_bot.bot.handlers import build_router
from vacancy_bot.bot.messages import format_quiet_summary
from vacancy_bot.bot.notifier import send_unnotified
from vacancy_bot.config import AppConfig, load_config
from vacancy_bot.control import CollectionControl
from vacancy_bot.db import repo
from vacancy_bot.db.session import make_sessionmaker
from vacancy_bot.health import health_alert
from vacancy_bot.pipeline import RunResult, format_error, run_source
from vacancy_bot.settings import get_settings
from vacancy_bot.sources.base import Source
from vacancy_bot.sources.registry import build_sources, make_ru_ca_client

log = logging.getLogger(__name__)


async def _notify(bot: Bot, owner_id: int, text: str) -> bool:
    """Send a message to the owner. Returns False (and logs) if sending failed."""
    try:
        await bot.send_message(owner_id, text)
    except Exception:
        log.exception("sending message to owner failed")
        return False
    return True


async def run_cycle(
    bot: Bot,
    sm: async_sessionmaker,
    sources: list[Source],
    cfg: AppConfig,
    owner_id: int,
    now: Callable[[], datetime],
) -> list[RunResult]:
    results: list[RunResult] = []
    delivery_enabled = True
    for src in sources:
        started = now()
        try:
            result = await run_source(sm, src, cfg, now)
        except Exception as exc:
            log.exception("source %s crashed", src.name)
            error = format_error(exc)
            result = RunResult(src.name, ok=False, fetched=0, error=error, quiet_count=None)
            try:
                async with sm() as s:
                    await repo.record_run(s, src.name, started, now(), False, error, 0)
                    await s.commit()
            except Exception:
                log.exception("recording crashed source %s failed", src.name)
        results.append(result)
        try:
            if result.quiet_count is not None:
                await _notify(bot, owner_id, format_quiet_summary(src.name, result.quiet_count))
            async with sm() as s:
                alert = await health_alert(s, result, cfg, now())
                # persist the state transition only once the owner has been told,
                # otherwise the next cycle detects it again and retries the alert
                if alert is None or await _notify(bot, owner_id, alert):
                    await s.commit()
                else:
                    await s.rollback()
        except Exception:
            log.exception("post-processing of source %s failed", src.name)
        if result.ok and delivery_enabled:
            delivery_enabled = await _deliver_pending(bot, sm, owner_id, now, source=src.name)
    if delivery_enabled:
        await _deliver_pending(bot, sm, owner_id, now)
    return results


async def _deliver_pending(
    bot: Bot, sm: async_sessionmaker, owner_id: int,
    now: Callable[[], datetime], *, source: str | None = None,
) -> bool:
    try:
        sent = await send_unnotified(bot, sm, owner_id, now, source=source, raise_on_error=True)
    except Exception:
        log.exception("sending vacancies failed; postponing remaining deliveries until the next cycle")
        return False
    log.info("notification batch after %s: sent %d", source or "cycle", sent)
    return True


def _utcnow() -> datetime:
    return datetime.now(UTC)


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    settings = get_settings()
    cfg = load_config(settings.config_path)
    sm = make_sessionmaker(settings.database_url)
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode="HTML"))
    dp = Dispatcher()

    async with httpx.AsyncClient(timeout=30.0) as http, make_ru_ca_client() as ru_ca_http:
        sources = build_sources(cfg, http, settings, ru_ca_http)
        log.info("sources: %s", [s.name for s in sources])
        scheduler = AsyncIOScheduler()
        job = None

        async def collect(selected: list[Source]) -> list[RunResult]:
            return await run_cycle(bot, sm, selected, cfg, settings.owner_id, _utcnow)

        names = {source.name for source in sources}
        control = CollectionControl(
            sm, sources, collect,
            next_run=lambda: getattr(job, "next_run_time", None),
            inactive=tuple(
                name for name in cfg.sources if name not in names
                and (name != "telegram" or not any(n.startswith("tg_") for n in names))
            ),
        )
        job = scheduler.add_job(
            control.run_scheduled,
            "interval",
            hours=cfg.schedule_every_hours,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=None,  # a late run (e.g. after sleep) still runs, once
            next_run_time=_utcnow(),
        )
        dp.include_router(build_router(sm, settings.owner_id, control))
        scheduler.start()
        try:
            await dp.start_polling(bot)
        finally:
            scheduler.shutdown(wait=False)
            await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
