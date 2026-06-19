# DB Local — SQLite como Fuente de Verdad

## Motivación

Hoy la API es un proxy stateless: cada request dispara HTTP calls a APIs externas (wheniskickoff, openfootball, statsbomb) con un cache en memoria que se pierde al reiniciar. Esto limita:

- **Queries complejas** — no podés cruzar datos de múltiples fuentes (ej: "mostrame todos los partidos de Argentina en mundiales anteriores contra equipos europeos")
- **Datos propios** — no hay lugar para stats, notas, análisis tácticos que quieras agregar
- **Performance** — cada reinicio del servidor refetcha todo
- **Offline** — sin API externa no hay app

## Arquitectura

```
api/
├── routers/      → endpoints (se mantienen igual)
├── providers/    → misma interfaz, pero leen de DB primero
├── db/           → NUEVO: modelos, engine, sync engine
│   ├── models.py
│   ├── engine.py
│   └── sync.py
└── main.py
```

Los providers mantienen su interfaz actual (`ITournamentDataProvider`, `IHistoricalDataProvider`, etc.). Internamente:

1. **Sirven de DB** si hay datos frescos
2. **Hacen fetch a la API externa** si los datos están vencidos o no existen
3. **Guardan en DB** lo que fetchan
4. **Devuelven el resultado**

Esto es transparente para routers y frontend — no cambia ni un endpoint.

## Modelo de Datos

### Core (torneo actual)

```sql
-- Torneos (ej: "Copa Mundial de la FIFA 2026")
tournaments:
  id          integer PRIMARY KEY
  name        text NOT NULL
  year        integer NOT NULL
  host        text
  start_date  date
  end_date    date
  created_at  datetime DEFAULT now
  updated_at  datetime DEFAULT now

-- Grupos del torneo actual
groups:
  id            integer PRIMARY KEY
  tournament_id integer REFERENCES tournaments(id)
  name          text NOT NULL  -- "Group A", "Group B", etc.
  created_at    datetime DEFAULT now

-- Equipos (reutilizado para histórico)
teams:
  id          integer PRIMARY KEY
  name        text NOT NULL UNIQUE
  code        text NOT NULL UNIQUE  -- FIFA 3-letter code (ARG, BRA, etc.)
  crest_url   text
  created_at  datetime DEFAULT now
  updated_at  datetime DEFAULT now

-- Relación equipos-grupos (cambio de grupo poco común pero flexible)
team_groups:
  team_id   integer REFERENCES teams(id)
  group_id  integer REFERENCES groups(id)
  PRIMARY KEY (team_id, group_id)

-- Sedes
venues:
  id          integer PRIMARY KEY
  name        text NOT NULL
  city        text NOT NULL
  country     text NOT NULL
  capacity    integer
  latitude    real
  longitude   real
  region      text  -- Western, Central, Eastern
  created_at  datetime DEFAULT now
  updated_at  datetime DEFAULT now

-- Partidos del torneo actual
matches:
  id            integer PRIMARY KEY
  tournament_id integer REFERENCES tournaments(id)
  slug          text UNIQUE  -- "argentina-vs-france"
  match_num     integer
  home_team_id  integer REFERENCES teams(id)
  away_team_id  integer REFERENCES teams(id)
  venue_id      integer REFERENCES venues(id)
  datetime_utc  datetime
  status        text DEFAULT 'scheduled'  -- scheduled, live, finished
  home_score    integer
  away_score    integer
  phase         text  -- group, round_of_32, round_of_16, quarter, semi, final
  group_name    text  -- grupo si aplica
  round_name    text  -- nombre de ronda si aplica
  created_at    datetime DEFAULT now
  updated_at    datetime DEFAULT now

-- Canales de TV
tv_channels:
  id          integer PRIMARY KEY
  match_id    integer REFERENCES matches(id)
  country     text NOT NULL
  channel     text NOT NULL
  created_at  datetime DEFAULT now
```

### Histórico (mundiales anteriores)

```sql
-- Torneos históricos
historical_tournaments:
  id          integer PRIMARY KEY
  year        integer NOT NULL
  host        text NOT NULL
  winner      text
  runner_up   text
  created_at  datetime DEFAULT now

-- Grupos históricos
historical_groups:
  id            integer PRIMARY KEY
  tournament_id integer REFERENCES historical_tournaments(id)
  name          text NOT NULL

-- Partidos históricos
historical_matches:
  id              integer PRIMARY KEY
  tournament_id   integer REFERENCES historical_tournaments(id)
  group_id        integer REFERENCES historical_groups(id)
  round           text  -- group, round_of_16, quarter, semi, final, etc.
  team1_id        integer REFERENCES teams(id)
  team2_id        integer REFERENCES teams(id)
  team1_score     integer
  team2_score     integer
  date            date
  venue           text
  created_at      datetime DEFAULT now

-- Goleadores históricos
historical_scorers:
  id              integer PRIMARY KEY
  tournament_id   integer REFERENCES historical_tournaments(id)
  team_id         integer REFERENCES teams(id)
  player_name     text NOT NULL
  goals           integer NOT NULL
  created_at      datetime DEFAULT now
```

### Enriquecido (datos propios del usuario)

```sql
-- Stats calculadas por equipo
team_stats:
  id          integer PRIMARY KEY
  team_id     integer REFERENCES teams(id) UNIQUE
  tournament_id integer REFERENCES tournaments(id)
  matches_played  integer DEFAULT 0
  wins            integer DEFAULT 0
  draws           integer DEFAULT 0
  losses          integer DEFAULT 0
  goals_for       integer DEFAULT 0
  goals_against   integer DEFAULT 0
  updated_at      datetime DEFAULT now

-- Notas del usuario (polimórfico)
user_notes:
  id          integer PRIMARY KEY
  entity_type text NOT NULL  -- 'match', 'team', 'venue', 'tournament'
  entity_id   integer NOT NULL
  content     text NOT NULL
  created_at  datetime DEFAULT now
  updated_at  datetime DEFAULT now

-- Análisis táctico (notas estructuradas por partido)
tactical_analysis:
  id          integer PRIMARY KEY
  match_id    integer REFERENCES matches(id)
  team_id     integer REFERENCES teams(id)
  title       text NOT NULL
  content     text
  tags        text  -- JSON array: ["presion", "transiciones", etc.]
  created_at  datetime DEFAULT now
  updated_at  datetime DEFAULT now
```

### Sync (control de sincronización)

```sql
sync_log:
  id            integer PRIMARY KEY
  provider      text NOT NULL  -- 'wheniskickoff', 'openfootball', 'statsbomb'
  entity_type   text NOT NULL  -- 'matches', 'teams', 'venues', etc.
  last_sync     datetime
  records_count integer
  status        text DEFAULT 'ok'  -- ok, error, running
  error_message text
  created_at    datetime DEFAULT now
  updated_at    datetime DEFAULT now
```

## Estrategia de Sync

### Híbrida: polling + timestamp

| Data | Frecuencia | Estrategia |
|------|-----------|------------|
| Grupos, equipos, sedes | Al arrancar + manual | Timestamp, TTL 300s |
| Partidos (en vivo) | Cada 60s | Polling con backoff |
| Histórico (openfootball) | Una vez (data estática) | Seed inicial |
| Eventos (statsbomb) | Una vez (data estática) | Seed inicial |
| TV | Al arrancar + manual | Timestamp, TTL 3600s |

### Flujo de sync

```
Request llega al provider
  → ¿Hay datos frescos en DB? (según TTL)
    → Sí: devolvé de DB
    → No: fetch a API externa
      → ¿OK? guardá en DB, actualizá sync_log, devolvé datos nuevos
      → ¿Error? devolvé datos viejos de DB (stale-while-revalidate)
```

## Plan de Implementación

### Fase 1: DB + Seed + Providers

1. Agregar dependencias: `sqlalchemy`, `aiosqlite`
2. Crear `api/db/engine.py` — conexión SQLite, creación de tablas
3. Crear `api/db/models.py` — modelos SQLAlchemy
4. Refactorizar providers para usar DB con fallback a HTTP
5. Seed inicial al arrancar (si DB vacía, fetch + persist)
6. Verificar que todos los endpoints siguen funcionando

### Fase 2: Sync Automática

1. Background task con `asyncio` para sync periódica
2. Manejo de partidos en vivo (polling cada 60s)
3. Sync manual via endpoint `/admin/sync`
4. CLI tool para forzar sync

### Fase 3: Enriquecimiento

1. Endpoints CRUD para notas del usuario
2. Endpoints CRUD para análisis táctico
3. Team stats calculadas sobre datos en DB
4. Queries cross-dominio (ej: "historial vs rendimiento actual")
