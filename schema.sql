-- Schema voor de lokale SQLite-database (data/dnd.sql).
-- Spellen worden als JSON-state opgeslagen; het logboek staat los
-- zodat de UI snel de laatste gebeurtenissen kan tonen.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS games (
    id              TEXT PRIMARY KEY,
    adventure_id    TEXT NOT NULL,
    adventure_title TEXT NOT NULL,
    player_name     TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'active',
    state_json      TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id     TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'info',
    message     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_log_game ON log(game_id, id);

CREATE TABLE IF NOT EXISTS uploads (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    filename      TEXT NOT NULL UNIQUE,
    original_name TEXT NOT NULL,
    mime          TEXT NOT NULL,
    size          INTEGER NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_games_updated ON games(updated_at);

-- ==========================================================================
-- Multiplayer: een kamer is een sessie met één DM en meerdere spelers.
-- Elke speler heeft een eigen game (eigen scène, HP, gevecht, inventaris).
-- ==========================================================================

CREATE TABLE IF NOT EXISTS rooms (
    id              TEXT PRIMARY KEY,
    code            TEXT NOT NULL UNIQUE,
    dm_token        TEXT NOT NULL UNIQUE,
    adventure_id    TEXT NOT NULL,
    title           TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'lobby',   -- lobby | playing | ended
    characters      TEXT NOT NULL DEFAULT 'players', -- players | dm
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS players (
    id            TEXT PRIMARY KEY,
    room_id       TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    token         TEXT NOT NULL UNIQUE,
    game_id       TEXT UNIQUE REFERENCES games(id) ON DELETE CASCADE,
    name          TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'player',  -- dm | player
    created_at    TEXT NOT NULL,
    last_seen     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_players_room ON players(room_id);

CREATE TABLE IF NOT EXISTS chat (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id     TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    author      TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT 'player',   -- dm | player | system
    message     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chat_room ON chat(room_id, id);

CREATE TABLE IF NOT EXISTS intents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id     TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    player_id   TEXT NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    message     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open',     -- open | handled | dismissed
    created_at  TEXT NOT NULL,
    handled_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_intents_room ON intents(room_id, status, id);
