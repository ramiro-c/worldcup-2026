from typing import Callable, Awaitable
import httpx
from providers.interfaces import ITournamentDataProvider
from db.engine import get_session
from db.repositories import (
    is_fresh,
    touch_sync,
    persist_groups,
    persist_teams,
    persist_venues,
    persist_matches,
    persist_tv,
    read_groups,
    read_teams,
    read_venues,
    read_matches,
    read_match,
    read_tv,
)

BASE_URL = "https://wheniskickoff.com/data/v1"


class WheniskickoffProvider(ITournamentDataProvider):
    async def _http(self, endpoint: str) -> list | dict | None:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(f"{BASE_URL}/{endpoint}")
                resp.raise_for_status()
                return resp.json()["data"]
        except Exception:
            return None

    async def _serve(
        self,
        entity: str,
        ttl: int,
        endpoint: str,
        persist_fn: Callable,
        read_fn: Callable,
    ):
        async with get_session() as s:
            if await is_fresh(s, "wheniskickoff", entity, ttl):
                return await read_fn(s)
        data = await self._http(endpoint)
        async with get_session() as s:
            if data is not None:
                await persist_fn(s, data)
                await touch_sync(s, "wheniskickoff", entity, len(data))
                await s.commit()
            return await read_fn(s)

    async def get_groups(self) -> list[dict]:
        return await self._serve("groups", 300, "groups.json", persist_groups, read_groups)

    async def get_teams(self) -> list[dict]:
        return await self._serve("teams", 300, "teams.json", persist_teams, read_teams)

    async def get_venues(self) -> list[dict]:
        return await self._serve("venues", 300, "venues.json", persist_venues, read_venues)

    async def get_matches(self) -> list[dict]:
        return await self._serve("matches", 60, "matches.json", persist_matches, read_matches)

    async def get_match(self, match_id: str) -> dict | None:
        if not match_id or not match_id.strip():
            return None
        await self.get_matches()
        async with get_session() as s:
            return await read_match(s, match_id)

    async def get_tv(self) -> list[dict]:
        return await self._serve("tv", 3600, "tv.json", persist_tv, read_tv)
