"""Avito careers: canonical /publications/ lists and a public publication API.

The former /vacancies/ URLs redirect to /publications/. Listings remain server-
rendered Bitrix cards with data-vacancy-id, geo, section, format and internship
flags. The main page's section totals cross-check full direction pages; its
preview cards alone are incomplete. All configured directions are scanned so
internships outside the kept analytics/ML directions are still discovered.

UUID detail URLs now embed the public careers.avito.ru frontend. Its published
bootstrap reads GET /service-ats-public-api/aviwork/v1/publications/{uuid} without
credentials. We use only that read endpoint, never response forms or auth.
The response contains public content attributes and vacancies[].id: the old
numeric vacancy URL identity. Preserve each linked numeric ID across migration,
including publications combining several old openings, and deduplicate repeats.
The new UUID URL becomes the link, not the posting identity.

The new API supplies updatedAt but no publication date or employment kind. Those
stay unknown (except explicitly flagged internships); never invent datePosted
from updatedAt. Numeric legacy cards retain their validated JobPosting HTML path.
Malformed/failed API items, missing cards or counts and truncated direction lists
fail the entire fetch. Redirects are not followed, even on injected clients.
Requests are paced, including list-to-API transitions. raw is an explicit metadata
allowlist and never includes publication descriptions or response-form payloads.
"""
import asyncio
import json
import re
from datetime import UTC, datetime
from html import unescape

import httpx
from bs4 import BeautifulSoup
from bs4.element import Tag

from vacancy_bot.domain import Employment, Posting, WorkFormat

SITE_URL = "https://career.avito.com"
LIST_URL = f"{SITE_URL}/publications/"
PUBLICATION_API = "https://careers.avito.ru/service-ats-public-api/aviwork/v1/publications"
COMPANY = "Авито"

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_VACANCY_HREF = re.compile(rf"^/(?:vacancies|publications)/([a-z0-9-]+)/(\d+|{_UUID})/$", re.I)
_EMPLOYMENT = {
    "FULL_TIME": Employment.FULL,
    "PART_TIME": Employment.PART,
    "CONTRACTOR": Employment.PROJECT,
    "INTERN": Employment.INTERNSHIP,
}
_FLAGS = {"Да": True, "Нет": False}
_SPACES = re.compile(r"\s+")


def _norm(value: str) -> str:
    return value.strip().lower().replace("ё", "е")


def _formats(label: str) -> frozenset[WorkFormat]:
    """Formats the card label states; a label that names none of them says nothing."""
    text = _norm(label)
    found = set()
    if "гибрид" in text:
        found.add(WorkFormat.HYBRID)
    if "удален" in text:  # удалённая работа, удалёнка
        found.add(WorkFormat.REMOTE)
    if "офис" in text:
        found.add(WorkFormat.OFFICE)
    return frozenset(found)


def _aware(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # the site speaks UTC when told nothing


def _attr(card: Tag, name: str) -> str:
    value = card.get(name)
    if not isinstance(value, str):
        raise ValueError(f"card has no {name}")
    return value.strip()


def _parse_card(card: Tag) -> dict:
    internal_id = _attr(card, "data-vacancy-id")
    if not internal_id.isdigit():
        raise ValueError(f"data-vacancy-id {internal_id!r} is not a number")
    geo = _attr(card, "data-vacancy-geo")
    flag = _attr(card, "data-vacancy-intern")
    if flag not in _FLAGS:
        raise ValueError(f"data-vacancy-intern {flag!r} is neither Да nor Нет")
    links = [
        (m, a.get_text(" ", strip=True))
        for a in card.find_all("a", href=True)
        if (m := _VACANCY_HREF.match(str(a["href"])))
    ]
    if not links:
        raise ValueError("card has no vacancy link")
    title = next((t for _, t in links if t), "")
    if not title:
        raise ValueError("card title is empty")
    direction, url_id = (value.lower() for value in links[0][0].groups())
    labels = [
        _SPACES.sub(" ", e.get_text(" ", strip=True))
        for e in card.find_all(class_="vacancies-section__item-format")
    ]
    return {
        "id": internal_id,
        "url_id": url_id,
        "path": links[0][0].group(0),
        "direction": direction,
        "title": title,
        "section": str(card.get("data-vacancy-section") or "").strip(),
        "team": str(card.get("data-vacancy-team") or "").strip() or None,
        "cities": tuple(c for c in (p.strip() for p in geo.split(",")) if c),
        "format": ", ".join(label for label in labels if label) or None,
        "intern": _FLAGS[flag],
    }


def _json_ld(soup: BeautifulSoup) -> dict:
    """The JobPosting object of a vacancy page."""
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        # deliberate: a broken block of any kind (even a non-JobPosting one) fails the fetch
        # loudly; the pages are machine-generated, so garbage there means the layout changed
        data = json.loads(script.string or script.get_text())
        for obj in data if isinstance(data, list) else [data]:
            kind = obj.get("@type") if isinstance(obj, dict) else None
            if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                return obj
    raise ValueError("page has no JobPosting block (page layout changed?)")


def _employment(value: object) -> Employment | None:
    for kind in value if isinstance(value, list) else [value]:
        if isinstance(kind, str) and kind in _EMPLOYMENT:
            return _EMPLOYMENT[kind]
    return None


def _map(card: dict, page: str, require_level: bool = False) -> Posting:
    ld = _json_ld(BeautifulSoup(page, "html.parser"))
    posted = ld.get("datePosted")
    if posted is not None and not isinstance(posted, str):
        raise ValueError("datePosted is not a string")
    description = ld.get("description")
    if description is not None and not isinstance(description, str):
        raise ValueError("description is not a string")
    description = (description or "").strip()
    if not description and not posted:
        raise ValueError("neither description nor datePosted found (page layout changed?)")
    employment = _employment(ld.get("employmentType"))
    return Posting(
        source="avito",
        external_id=card["url_id"],
        url=f"{SITE_URL}{card['path']}",
        company=COMPANY,
        title=card["title"],
        cities=card["cities"],
        work_formats=_formats(card["format"] or ""),
        employment=Employment.INTERNSHIP if card["intern"] else employment,
        experience_years_min=None,
        description=description,
        published_at=_aware(posted) if posted else None,
        require_level_keyword=require_level,
        raw={
            "id": card["id"],
            "url_id": card["url_id"],
            "title": card["title"],
            "direction": card["section"] or None,
            "team": card["team"],
            "cities": list(card["cities"]),
            "format": card["format"],
            "intern": card["intern"],
            "employment_type": ld.get("employmentType")
            if isinstance(ld.get("employmentType"), str)
            else None,
            "date_posted": posted,
        },
    )


def _map_publication(card: dict, data: dict, require_level: bool) -> list[Posting]:
    publication_id = data["publicationId"]
    if not isinstance(publication_id, str) or publication_id.lower() != card["url_id"].lower():
        raise ValueError("publicationId does not match the listed UUID")
    if data["status"] != "published":
        raise ValueError("listed publication is not published")
    title = data["title"]
    if not isinstance(title, str) or not title.strip():
        raise ValueError("publication title is missing")
    vacancies = data["vacancies"]
    if not isinstance(vacancies, list) or not vacancies:
        raise ValueError("publication has no linked legacy vacancy IDs")
    ids = []
    for vacancy in vacancies:
        value = vacancy["id"]
        if type(value) is not int or value <= 0 or value in ids:
            raise ValueError("linked vacancy IDs must be distinct positive integers")
        ids.append(value)
    attrs = data["content"]["attributes"]
    parts = []
    for field in ("team_description", "responsibilities", "requirements", "conditions"):
        value = attrs.get(field)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"content.attributes.{field} is not a string")
        if value:
            text = BeautifulSoup(value, "html.parser").get_text("\n", strip=True) if "<" in value else value
            text = unescape(text).strip()
            if text:
                parts.append(text)
    if not parts:
        raise ValueError("publication has no description (schema changed?)")
    formats = attrs.get("work_format")
    if formats is not None and (
        not isinstance(formats, list) or any(not isinstance(f, str) for f in formats)
    ):
        raise ValueError("content.attributes.work_format is not a list of strings")
    label = ", ".join(formats) if formats else card["format"] or ""
    # vacancies[].id is the old numeric URL identity. A publication may combine
    # several legacy openings: retain each ID rather than closing the others.
    return [Posting(
        source="avito", external_id=str(legacy_id),
        url=f"{LIST_URL}{card['direction']}/{publication_id.lower()}/",
        company=COMPANY, title=title.strip(), cities=card["cities"],
        work_formats=_formats(label),
        employment=Employment.INTERNSHIP if card["intern"] else None,
        experience_years_min=None, description="\n\n".join(parts), published_at=None,
        require_level_keyword=require_level,
        raw={
            "id": card["id"], "url_id": card["url_id"], "legacy_vacancy_id": legacy_id,
            "title": title.strip(), "direction": card["section"] or None,
            "team": card["team"], "cities": list(card["cities"]), "format": label or None,
            "intern": card["intern"], "employment_type": None, "date_posted": None,
        },
    ) for legacy_id in ids]


class AvitoSource:
    name = "avito"

    def __init__(self, http: httpx.AsyncClient, params: dict, delay: float = 0.3) -> None:
        self._http = http
        self._params = params
        self._delay = delay
        self._requested = False

    async def _get(self, url: str) -> httpx.Response:
        if self._requested:
            await asyncio.sleep(self._delay)
        self._requested = True
        resp = await self._http.get(url, follow_redirects=False)
        resp.raise_for_status()
        return resp

    async def _section_counts(self) -> dict[str, int]:
        resp = await self._get(LIST_URL)
        counts: dict[str, int] = {}
        try:
            soup = BeautifulSoup(resp.text, "html.parser")
            for head in soup.find_all(class_="vacancies-section__title"):
                name = head.find("h2")
                count = head.find(class_="vacancies-section__items-count")
                if name is None or count is None:
                    raise ValueError("section header without name or count")
                counts[name.get_text(strip=True)] = int(count.get_text(strip=True))
        except ValueError as exc:
            raise RuntimeError(
                f"avito: malformed main page: {type(exc).__name__}: {str(exc)[:100]}"
            ) from exc
        if not counts:
            raise RuntimeError(
                "avito: no section counts on the main page (page layout changed?)"
            )
        return counts

    async def _direction(self, slug: str) -> list[dict]:
        resp = await self._get(f"{LIST_URL}{slug}/")
        try:
            soup = BeautifulSoup(resp.text, "html.parser")
            cards = [_parse_card(c) for c in soup.find_all(attrs={"data-vacancy-id": True})]
            linked = {
                m.group(2).lower()
                for a in soup.find_all("a", href=True)
                if (m := _VACANCY_HREF.match(str(a["href"])))
            }
            if linked != {c["url_id"] for c in cards}:
                # a card that lost its data-vacancy-id would otherwise be dropped silently
                raise ValueError(
                    f"{len(linked)} vacancy links but {len(cards)} parsed cards "
                    "(page layout changed?)"
                )
            return cards
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise RuntimeError(
                f"avito: malformed direction page {slug}: {type(exc).__name__}: {str(exc)[:100]}"
            ) from exc

    async def _detail(self, card: dict) -> list[Posting]:
        require_level = bool(self._params.get("require_level_keyword", False))
        if not card["url_id"].isdigit():
            resp = await self._get(f"{PUBLICATION_API}/{card['url_id'].lower()}")
            try:
                return _map_publication(card, resp.json(), require_level)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise RuntimeError(
                    f"avito: malformed publication {card['url_id']}: "
                    f"{type(exc).__name__}: {str(exc)[:100]}"
                ) from exc
        resp = await self._get(f"{SITE_URL}{card['path']}")
        try:
            return [_map(card, resp.text, require_level)]
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise RuntimeError(
                f"avito: malformed vacancy {card['url_id']}: {type(exc).__name__}: {str(exc)[:100]}"
            ) from exc

    async def fetch(self) -> list[Posting]:
        self._requested = False
        counts = await self._section_counts()
        keep = set(self._params.get("keep_directions") or [])
        listed: dict[str, dict] = {}
        for slug in self._params.get("directions") or []:
            for card in await self._direction(slug):
                listed.setdefault(card["url_id"], card)
        if not listed:
            raise RuntimeError(
                "avito: no vacancies on any listed direction page (page layout changed?)"
            )
        seen: dict[str, int] = {}
        for card in listed.values():
            seen[card["section"]] = seen.get(card["section"], 0) + 1
        sections = self._params.get("sections") or {}  # direction slug -> section name
        mapped = {sections[s] for s in self._params.get("directions") or [] if s in sections}
        for section in seen:
            if section in mapped and section not in counts:
                raise RuntimeError(
                    f"avito: section {section!r} has listed vacancies but no count "
                    "on the main page (page layout changed?)"
                )
        for section, total in counts.items():
            if section not in mapped and section not in seen:
                continue  # a section of a direction that is intentionally not configured
            found = seen.get(section, 0)
            # tolerate one vacancy published between the requests (not for a total of 1)
            if found < (total - 1 if total >= 2 else total):
                raise RuntimeError(
                    f"avito: section {section!r}: {found} vacancies listed, "
                    f"the main page reports {total} (tolerance 1)"
                )
        if len(listed) >= 3 and not any(c["format"] for c in listed.values()):
            raise RuntimeError(
                f"avito: no card has a format label ({len(listed)} cards); "
                "the page layout probably changed"
            )
        postings: dict[str, Posting] = {}
        for card in listed.values():
            if card["intern"] or card["direction"] in keep:
                for posting in await self._detail(card):
                    previous = postings.get(posting.external_id)
                    if previous is None or (
                        posting.employment is Employment.INTERNSHIP
                        and previous.employment is not Employment.INTERNSHIP
                    ):
                        postings[posting.external_id] = posting
        return list(postings.values())
