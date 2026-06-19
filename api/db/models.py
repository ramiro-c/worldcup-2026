"""Modelos SQLAlchemy — esquema de db-local-design.md.

Desviaciones vs el doc (documentadas en api/docs/db-local-design.md y en el plan):
- venues.slug: id externo ("metlife"); lat/long/region nullable (las computa el router).
- matches.date / matches.time_utc: el payload externo los trae separados.
- tv_broadcasters: el endpoint /tv es lista plana por país, no por partido.
- historical_matches / historical_scorers: columnas extra para reconstrucción lossless.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from db.engine import Base


# ---------------------------------------------------------------------------
# Core (torneo actual)
# ---------------------------------------------------------------------------
class Tournament(Base):
    __tablename__ = "tournaments"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    host: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[str | None] = mapped_column(Text)
    end_date: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Group(Base):
    __tablename__ = "groups"
    __table_args__ = (UniqueConstraint("tournament_id", "name", name="uq_group"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int | None] = mapped_column(ForeignKey("tournaments.id"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    flag: Mapped[str | None] = mapped_column(Text)
    rank: Mapped[int | None] = mapped_column(Integer)
    confederation: Mapped[str | None] = mapped_column(Text)
    slug: Mapped[str | None] = mapped_column(Text)
    crest_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class TeamGroup(Base):
    __tablename__ = "team_groups"
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, default=0)


class Venue(Base):
    __tablename__ = "venues"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    city: Mapped[str | None] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(Text)
    capacity: Mapped[int | None] = mapped_column(Integer)
    latitude: Mapped[float | None] = mapped_column()
    longitude: Mapped[float | None] = mapped_column()
    region: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int | None] = mapped_column(ForeignKey("tournaments.id"))
    slug: Mapped[str] = mapped_column(Text, unique=True)
    match_num: Mapped[int | None] = mapped_column(Integer)
    home_team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    away_team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    venue_id: Mapped[int | None] = mapped_column(ForeignKey("venues.id"))
    datetime_utc: Mapped[str | None] = mapped_column(Text)
    date: Mapped[str | None] = mapped_column(Text)
    time_utc: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text, default="scheduled")
    home_score: Mapped[int | None] = mapped_column(Integer)
    away_score: Mapped[int | None] = mapped_column(Integer)
    phase: Mapped[str | None] = mapped_column(Text)
    group_name: Mapped[str | None] = mapped_column(Text)
    round_name: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class TvBroadcaster(Base):
    __tablename__ = "tv_broadcasters"
    __table_args__ = (
        UniqueConstraint("country_code", "channel_name", name="uq_tv"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    country_code: Mapped[str | None] = mapped_column(Text)
    country_name: Mapped[str] = mapped_column(Text, nullable=False)
    channel_name: Mapped[str] = mapped_column(Text, nullable=False)
    channel_type: Mapped[str | None] = mapped_column(Text)
    channel_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# ---------------------------------------------------------------------------
# Histórico (mundiales anteriores)
# ---------------------------------------------------------------------------
class HistoricalTournament(Base):
    __tablename__ = "historical_tournaments"
    id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    host: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    winner: Mapped[str | None] = mapped_column(Text)
    runner_up: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class HistoricalGroup(Base):
    __tablename__ = "historical_groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(
        ForeignKey("historical_tournaments.id")
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    teams: Mapped[str | None] = mapped_column(Text)  # JSON array de nombres
    order_index: Mapped[int] = mapped_column(Integer, default=0)


class HistoricalMatch(Base):
    __tablename__ = "historical_matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(
        ForeignKey("historical_tournaments.id")
    )
    year: Mapped[int] = mapped_column(Integer)  # denormalizado para queries/orden
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    stage: Mapped[str | None] = mapped_column(Text)
    group_name: Mapped[str | None] = mapped_column(Text)
    team1_name: Mapped[str | None] = mapped_column(Text)
    team2_name: Mapped[str | None] = mapped_column(Text)
    team1_canonical: Mapped[str | None] = mapped_column(Text, index=True)
    team2_canonical: Mapped[str | None] = mapped_column(Text, index=True)
    team1_is_winner: Mapped[bool] = mapped_column(Boolean, default=False)
    team2_is_winner: Mapped[bool] = mapped_column(Boolean, default=False)
    score: Mapped[str | None] = mapped_column(Text)
    ht_score: Mapped[str | None] = mapped_column(Text)
    has_extra_time: Mapped[bool] = mapped_column(Boolean, default=False)
    penalty_score: Mapped[str | None] = mapped_column(Text)
    date: Mapped[str | None] = mapped_column(Text)
    time: Mapped[str | None] = mapped_column(Text)
    venue: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class HistoricalScorer(Base):
    __tablename__ = "historical_scorers"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("historical_matches.id"))
    player_name: Mapped[str] = mapped_column(Text, nullable=False)
    minute: Mapped[int | None] = mapped_column(Integer)
    penalty: Mapped[bool] = mapped_column(Boolean, default=False)
    team_name: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------------------
# Enriquecido (definidos para create_all; sin uso en Fase 1)
# ---------------------------------------------------------------------------
class TeamStats(Base):
    __tablename__ = "team_stats"
    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), unique=True)
    tournament_id: Mapped[int | None] = mapped_column(ForeignKey("tournaments.id"))
    matches_played: Mapped[int] = mapped_column(Integer, default=0)
    wins: Mapped[int] = mapped_column(Integer, default=0)
    draws: Mapped[int] = mapped_column(Integer, default=0)
    losses: Mapped[int] = mapped_column(Integer, default=0)
    goals_for: Mapped[int] = mapped_column(Integer, default=0)
    goals_against: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class UserNote(Base):
    __tablename__ = "user_notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class TacticalAnalysis(Base):
    __tablename__ = "tactical_analysis"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id"))
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    title: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[str | None] = mapped_column(Text)  # JSON array
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


# ---------------------------------------------------------------------------
# Sync (control de sincronización)
# ---------------------------------------------------------------------------
class SyncLog(Base):
    __tablename__ = "sync_log"
    __table_args__ = (
        UniqueConstraint("provider", "entity_type", name="uq_sync"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    last_sync: Mapped[datetime | None] = mapped_column(DateTime)
    records_count: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, default="ok")
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
