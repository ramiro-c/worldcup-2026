"""Persistence + reconstruction layer — thin functions over AsyncSession.

Each function is pure (takes a session, does its job). Callers own commit().
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import (
    Group,
    HistoricalGroup,
    HistoricalMatch,
    HistoricalScorer,
    HistoricalTournament,
    Match,
    SyncLog,
    Team,
    TeamGroup,
    Tournament,
    TvBroadcaster,
    Venue,
)
from providers.aliases import resolve_team_name


# ---------------------------------------------------------------------------
# Freshness / sync
# ---------------------------------------------------------------------------


async def is_fresh(session: AsyncSession, provider: str, entity: str, ttl_seconds: int) -> bool:
    row = await session.scalar(
        select(SyncLog).where(SyncLog.provider == provider, SyncLog.entity_type == entity)
    )
    if row is None or row.status != "ok" or row.last_sync is None:
        return False
    return (datetime.utcnow() - row.last_sync) < timedelta(seconds=ttl_seconds)


async def touch_sync(
    session: AsyncSession,
    provider: str,
    entity: str,
    records_count: int,
    status: str = "ok",
    error: str | None = None,
) -> None:
    row = await session.scalar(
        select(SyncLog).where(SyncLog.provider == provider, SyncLog.entity_type == entity)
    )
    if row is None:
        row = SyncLog(provider=provider, entity_type=entity)
        session.add(row)
    row.last_sync = datetime.utcnow()
    row.records_count = records_count
    row.status = status
    row.error_message = error
    await session.flush()


# ---------------------------------------------------------------------------
# Get-or-create helpers
# ---------------------------------------------------------------------------


async def get_or_create_current_tournament(session: AsyncSession) -> Tournament:
    row = await session.scalar(select(Tournament).where(Tournament.year == 2026))
    if row is None:
        row = Tournament(name="Copa Mundial de la FIFA 2026", year=2026)
        session.add(row)
        await session.flush()
    return row


async def get_or_create_team(
    session: AsyncSession, code: str, name: str | None = None, **extra: Any
) -> Team | None:
    if not code:
        return None
    code = code.upper()
    row = await session.scalar(select(Team).where(Team.code == code))
    if row is None:
        row = Team(code=code, name=name or code)
        for k, v in extra.items():
            if v is not None and hasattr(row, k):
                setattr(row, k, v)
        session.add(row)
        await session.flush()
    else:
        if name and name != code:
            row.name = name
        for k, v in extra.items():
            if v is not None and hasattr(row, k):
                setattr(row, k, v)
        await session.flush()
    return row


async def get_or_create_group(session: AsyncSession, name: str) -> Group:
    tournament = await get_or_create_current_tournament(session)
    row = await session.scalar(
        select(Group).where(Group.tournament_id == tournament.id, Group.name == name)
    )
    if row is None:
        row = Group(tournament_id=tournament.id, name=name)
        session.add(row)
        await session.flush()
    return row


async def get_or_create_venue(
    session: AsyncSession,
    slug: str,
    name: str | None = None,
    city: str | None = None,
    **extra: Any,
) -> Venue | None:
    if not slug:
        return None
    row = await session.scalar(select(Venue).where(Venue.slug == slug))
    if row is None:
        row = Venue(slug=slug, name=name or slug)
        if city:
            row.city = city
        for k, v in extra.items():
            if v is not None and hasattr(row, k):
                setattr(row, k, v)
        session.add(row)
        await session.flush()
    else:
        if name:
            row.name = name
        if city:
            row.city = city
        for k, v in extra.items():
            if v is not None and hasattr(row, k):
                setattr(row, k, v)
        await session.flush()
    return row


# ---------------------------------------------------------------------------
# Persist (upsert / idempotent)
# ---------------------------------------------------------------------------


async def persist_groups(session: AsyncSession, groups_raw: list[dict]) -> None:
    for g in groups_raw:
        group_name = g["group"]
        group = await get_or_create_group(session, group_name)
        for idx, code in enumerate(g.get("teams", [])):
            team = await get_or_create_team(session, code)
            if team is None:
                continue
            tg = await session.scalar(
                select(TeamGroup).where(TeamGroup.team_id == team.id, TeamGroup.group_id == group.id)
            )
            if tg is None:
                tg = TeamGroup(team_id=team.id, group_id=group.id, position=idx)
                session.add(tg)
            else:
                tg.position = idx
    await session.flush()


async def persist_teams(session: AsyncSession, teams_raw: list[dict]) -> None:
    for t in teams_raw:
        code = t.get("code", "")
        team = await get_or_create_team(
            session,
            code,
            name=t.get("name"),
            flag=t.get("flag"),
            rank=t.get("rank"),
            confederation=t.get("confederation"),
            slug=t.get("slug"),
        )
        if team is None:
            continue
        group_name = t.get("group")
        if group_name:
            group = await get_or_create_group(session, group_name)
            tg = await session.scalar(
                select(TeamGroup).where(TeamGroup.team_id == team.id, TeamGroup.group_id == group.id)
            )
            if tg is None:
                # position = order within group (not easily known here; default 0)
                tg = TeamGroup(team_id=team.id, group_id=group.id, position=0)
                session.add(tg)
    await session.flush()


async def persist_venues(session: AsyncSession, venues_raw: list[dict]) -> None:
    for v in venues_raw:
        await get_or_create_venue(
            session,
            slug=v.get("id", ""),
            name=v.get("name"),
            city=v.get("city"),
            country=v.get("country"),
            capacity=v.get("capacity"),
        )


async def persist_matches(session: AsyncSession, matches_raw: list[dict]) -> None:
    current = await get_or_create_current_tournament(session)
    for m in matches_raw:
        slug = m.get("slug", "")
        if not slug:
            continue
        home_code = m.get("home")
        away_code = m.get("away")
        home_team = await get_or_create_team(session, home_code, name=m.get("home_name")) if home_code else None
        away_team = await get_or_create_team(session, away_code, name=m.get("away_name")) if away_code else None
        venue_slug = m.get("venue")
        venue = await get_or_create_venue(
            session,
            slug=venue_slug,
            name=m.get("venue_name"),
            city=m.get("venue_city"),
        ) if venue_slug else None

        row = await session.scalar(select(Match).where(Match.slug == slug))
        if row is None:
            row = Match(slug=slug, tournament_id=current.id)
            session.add(row)
        row.match_num = m.get("num")
        row.datetime_utc = m.get("datetime_utc")
        row.date = m.get("date")
        row.time_utc = m.get("time_utc")
        row.status = m.get("status")
        row.home_score = m.get("score_home")
        row.away_score = m.get("score_away")
        row.phase = m.get("phase")
        row.group_name = m.get("group")
        row.round_name = None
        row.home_team_id = home_team.id if home_team else None
        row.away_team_id = away_team.id if away_team else None
        row.venue_id = venue.id if venue else None
    await session.flush()


async def persist_tv(session: AsyncSession, tv_raw: list[dict]) -> None:
    await session.execute(delete(TvBroadcaster))
    for country in tv_raw:
        code = country.get("code", "")
        name = country.get("name", "")
        for ch in country.get("channels", []):
            row = TvBroadcaster(
                country_code=code,
                country_name=name,
                channel_name=ch.get("name", ""),
                channel_type=ch.get("type"),
                channel_note=ch.get("note"),
            )
            session.add(row)
    await session.flush()


async def persist_historical(session: AsyncSession, year: int, parsed: dict) -> None:
    ht = await session.scalar(select(HistoricalTournament).where(HistoricalTournament.year == year))
    if ht is None:
        ht = HistoricalTournament(year=year)
        session.add(ht)
        await session.flush()
    ht.host = parsed.get("host")
    ht.name = parsed.get("name")
    await session.flush()

    # delete existing groups + matches (idempotent re-seed)
    existing_groups = (await session.scalars(
        select(HistoricalGroup).where(HistoricalGroup.tournament_id == ht.id)
    )).all()
    for hg in existing_groups:
        await session.delete(hg)

    existing_matches = (await session.scalars(
        select(HistoricalMatch).where(HistoricalMatch.tournament_id == ht.id)
    )).all()
    for hm in existing_matches:
        scorers = (await session.scalars(
            select(HistoricalScorer).where(HistoricalScorer.match_id == hm.id)
        )).all()
        for s in scorers:
            await session.delete(s)
        await session.delete(hm)
    await session.flush()

    # insert groups
    for idx, grp in enumerate(parsed.get("groups", [])):
        hg = HistoricalGroup(
            tournament_id=ht.id,
            name=grp["name"],
            teams=json.dumps(grp.get("teams", [])),
            order_index=idx,
        )
        session.add(hg)
    await session.flush()

    # insert matches + scorers
    for order_idx, match in enumerate(parsed.get("matches", [])):
        t1 = match.get("team1", {})
        t2 = match.get("team2", {})
        t1_name = t1.get("name", "")
        t2_name = t2.get("name", "")
        hm = HistoricalMatch(
            tournament_id=ht.id,
            year=year,
            order_index=order_idx,
            stage=match.get("stage"),
            group_name=match.get("group_name"),
            team1_name=t1_name,
            team2_name=t2_name,
            team1_canonical=resolve_team_name(t1_name).lower(),
            team2_canonical=resolve_team_name(t2_name).lower(),
            team1_is_winner=t1.get("is_winner", False),
            team2_is_winner=t2.get("is_winner", False),
            score=match.get("score"),
            ht_score=match.get("ht_score"),
            has_extra_time=match.get("has_extra_time", False),
            penalty_score=match.get("penalty_score"),
            date=match.get("date"),
            time=match.get("time"),
            venue=match.get("venue"),
        )
        session.add(hm)
        await session.flush()

        for scorer in match.get("scorers", []):
            hs = HistoricalScorer(
                match_id=hm.id,
                player_name=scorer.get("player", ""),
                minute=scorer.get("minute"),
                penalty=scorer.get("penalty", False),
                team_name=scorer.get("team"),
            )
            session.add(hs)
    await session.flush()


# ---------------------------------------------------------------------------
# Read / reconstruct (return exact external shapes)
# ---------------------------------------------------------------------------


async def read_groups(session: AsyncSession) -> list[dict]:
    groups = (await session.scalars(select(Group).order_by(Group.name))).all()
    result = []
    for g in groups:
        tg_rows = (await session.scalars(
            select(TeamGroup).where(TeamGroup.group_id == g.id).order_by(TeamGroup.position)
        )).all()
        team_codes = []
        for tg in tg_rows:
            team = await session.get(Team, tg.team_id)
            if team:
                team_codes.append(team.code.upper())
        result.append({"group": g.name, "teams": team_codes})
    return result


async def read_teams(session: AsyncSession) -> list[dict]:
    teams = (await session.scalars(select(Team))).all()
    result = []
    for team in teams:
        tg = await session.scalar(select(TeamGroup).where(TeamGroup.team_id == team.id))
        group_name = None
        if tg:
            grp = await session.get(Group, tg.group_id)
            if grp:
                group_name = grp.name
        result.append({
            "code": team.code,
            "name": team.name,
            "group": group_name,
            "flag": team.flag,
            "rank": team.rank,
            "confederation": team.confederation,
            "slug": team.slug,
        })
    return result


async def read_venues(session: AsyncSession) -> list[dict]:
    venues = (await session.scalars(select(Venue))).all()
    return [
        {
            "id": v.slug,
            "name": v.name,
            "city": v.city,
            "country": v.country,
            "capacity": v.capacity,
        }
        for v in venues
    ]


def _match_row_to_dict(row: Match, home_team: Team | None, away_team: Team | None, venue: Venue | None) -> dict:
    d: dict[str, Any] = {
        "num": row.match_num,
        "date": row.date,
        "time_utc": row.time_utc,
        "home": home_team.code if home_team else None,
        "away": away_team.code if away_team else None,
        "group": row.group_name,
        "venue": venue.slug if venue else None,
        "phase": row.phase,
        "slug": row.slug,
        "datetime_utc": row.datetime_utc,
        "score_home": row.home_score,
        "score_away": row.away_score,
        "status": row.status,
        "home_name": home_team.name if home_team else None,
        "away_name": away_team.name if away_team else None,
        "venue_name": venue.name if venue else None,
        "venue_city": venue.city if venue else None,
    }
    return d


async def read_matches(session: AsyncSession) -> list[dict]:
    rows = (await session.scalars(select(Match).order_by(Match.match_num))).all()
    result = []
    for row in rows:
        home_team = await session.get(Team, row.home_team_id) if row.home_team_id else None
        away_team = await session.get(Team, row.away_team_id) if row.away_team_id else None
        venue = await session.get(Venue, row.venue_id) if row.venue_id else None
        result.append(_match_row_to_dict(row, home_team, away_team, venue))
    return result


async def read_match(session: AsyncSession, match_id: str) -> dict | None:
    row = await session.scalar(select(Match).where(Match.slug == match_id))
    if row is None:
        # try numeric
        try:
            num = int(match_id)
            row = await session.scalar(select(Match).where(Match.match_num == num))
        except (ValueError, TypeError):
            pass
    if row is None:
        return None
    home_team = await session.get(Team, row.home_team_id) if row.home_team_id else None
    away_team = await session.get(Team, row.away_team_id) if row.away_team_id else None
    venue = await session.get(Venue, row.venue_id) if row.venue_id else None
    return _match_row_to_dict(row, home_team, away_team, venue)


async def read_tv(session: AsyncSession) -> list[dict]:
    rows = (await session.scalars(select(TvBroadcaster).order_by(TvBroadcaster.id))).all()
    return [
        {
            "id": f"{r.country_code}-{r.channel_name.lower().replace(' ', '-')}",
            "name": r.channel_name,
            "country": r.country_name,
        }
        for r in rows
    ]


def _hist_row_to_match(row: HistoricalMatch, scorers: list[HistoricalScorer]) -> dict:
    return {
        "date": row.date,
        "time": row.time,
        "team1": {"name": row.team1_name, "is_winner": row.team1_is_winner},
        "team2": {"name": row.team2_name, "is_winner": row.team2_is_winner},
        "score": row.score,
        "ht_score": row.ht_score,
        "has_extra_time": row.has_extra_time,
        "penalty_score": row.penalty_score,
        "venue": row.venue,
        "scorers": [
            {
                "player": s.player_name,
                "minute": s.minute,
                "penalty": s.penalty,
                "team": s.team_name,
            }
            for s in scorers
        ],
        "stage": row.stage,
        "group_name": row.group_name,
    }


async def read_historical_tournament(session: AsyncSession, year: int) -> dict | None:
    ht = await session.scalar(select(HistoricalTournament).where(HistoricalTournament.year == year))
    if ht is None:
        return None

    groups = (await session.scalars(
        select(HistoricalGroup)
        .where(HistoricalGroup.tournament_id == ht.id)
        .order_by(HistoricalGroup.order_index)
    )).all()

    matches_rows = (await session.scalars(
        select(HistoricalMatch)
        .where(HistoricalMatch.tournament_id == ht.id)
        .order_by(HistoricalMatch.order_index)
    )).all()

    matches = []
    for hm in matches_rows:
        scorers = (await session.scalars(
            select(HistoricalScorer).where(HistoricalScorer.match_id == hm.id).order_by(HistoricalScorer.id)
        )).all()
        matches.append(_hist_row_to_match(hm, list(scorers)))

    return {
        "year": ht.year,
        "host": ht.host,
        "name": ht.name,
        "groups": [{"name": g.name, "teams": json.loads(g.teams or "[]")} for g in groups],
        "matches": matches,
    }


async def read_historical_tournaments_summary(session: AsyncSession) -> list[dict]:
    rows = (await session.scalars(
        select(HistoricalTournament).order_by(HistoricalTournament.year)
    )).all()
    return [{"year": r.year, "name": r.name, "host": r.host} for r in rows]


async def read_head_to_head(session: AsyncSession, t1_canonical: str, t2_canonical: str) -> list[dict]:
    rows = (await session.scalars(
        select(HistoricalMatch)
        .where(
            (
                (HistoricalMatch.team1_canonical == t1_canonical) &
                (HistoricalMatch.team2_canonical == t2_canonical)
            ) | (
                (HistoricalMatch.team1_canonical == t2_canonical) &
                (HistoricalMatch.team2_canonical == t1_canonical)
            )
        )
        .order_by(HistoricalMatch.year, HistoricalMatch.order_index)
    )).all()

    result = []
    for hm in rows:
        scorers = (await session.scalars(
            select(HistoricalScorer).where(HistoricalScorer.match_id == hm.id).order_by(HistoricalScorer.id)
        )).all()
        result.append(_hist_row_to_match(hm, list(scorers)))
    return result


async def read_team_matches(session: AsyncSession, team_canonical: str) -> list[dict]:
    rows = (await session.scalars(
        select(HistoricalMatch)
        .where(
            (HistoricalMatch.team1_canonical == team_canonical) |
            (HistoricalMatch.team2_canonical == team_canonical)
        )
        .order_by(HistoricalMatch.year, HistoricalMatch.order_index)
    )).all()

    # cache tournament names by id to avoid N+1
    tournament_cache: dict[int, HistoricalTournament] = {}

    result = []
    for hm in rows:
        scorers = (await session.scalars(
            select(HistoricalScorer).where(HistoricalScorer.match_id == hm.id).order_by(HistoricalScorer.id)
        )).all()
        match_dict = _hist_row_to_match(hm, list(scorers))
        if hm.tournament_id not in tournament_cache:
            ht = await session.get(HistoricalTournament, hm.tournament_id)
            if ht:
                tournament_cache[hm.tournament_id] = ht
        ht = tournament_cache.get(hm.tournament_id)
        match_dict["tournament_year"] = hm.year
        match_dict["tournament_name"] = ht.name if ht else None
        result.append(match_dict)
    return result
