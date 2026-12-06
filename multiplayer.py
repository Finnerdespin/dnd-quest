"""Multiplayer voor Grensland.

Een kamer heeft één DM en meerdere spelers. Iedere speler heeft een eigen
spelstaat (scène, HP, gevecht, inventaris). Spelers sturen alleen chat en
vrije intenties; de DM bepaalt welke scène volgt, welke controle er gerold
wordt en hoe een gevecht afloopt.

Deelnemers bewijzen hun identiteit met een token in de header
``X-Room-Token``. De DM-token hoort bij de kamer, elke speler krijgt een
eigen token. Tokens worden nooit aan andere deelnemers getoond.
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request

import db
import engine

bp = Blueprint("multiplayer", __name__)

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
MAX_PLAYERS = 10
ONLINE_SECONDS = 25
MAX_MESSAGE = 500


class RoomError(Exception):
    """Fout in de multiplayer-laag, met HTTP-status."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


# --------------------------------------------------------------------------
# Hulpjes
# --------------------------------------------------------------------------

def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_online(last_seen: str | None) -> bool:
    if not last_seen:
        return False
    try:
        seen = datetime.fromisoformat(last_seen)
    except ValueError:
        return False
    if seen.tzinfo is None:
        seen = seen.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - seen).total_seconds() <= ONLINE_SECONDS


def payload_json() -> dict:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise RoomError("Ongeldig verzoek.")
    return payload


def text_field(payload: dict, key: str, label: str, max_len: int = 200, required: bool = True) -> str:
    value = payload.get(key)
    if not isinstance(value, str):
        if required:
            raise RoomError(f"Ongeldige {label}.")
        return ""
    value = value.strip()
    if required and not value:
        raise RoomError(f"Ongeldige {label}.")
    return value[:max_len]


def int_field(payload: dict, key: str, label: str, default=None):
    value = payload.get(key, default)
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise RoomError(f"Ongeldige {label}.")


def new_token() -> str:
    return secrets.token_urlsafe(24)


def new_code(conn) -> str:
    for _attempt in range(40):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        if conn.execute("SELECT 1 FROM rooms WHERE code = ?", (code,)).fetchone() is None:
            return code
    raise RoomError("Kon geen unieke code maken. Probeer opnieuw.", 500)


def persist_game(conn, game_id: str, adv: dict, state: dict) -> None:
    conn.execute(
        "UPDATE games SET state_json = ?, status = ?, adventure_title = ?, updated_at = ? WHERE id = ?",
        (
            json.dumps(state, ensure_ascii=False),
            state.get("status", "active"),
            (adv.get("meta") or {}).get("title", "Avontuur"),
            utcnow(),
            game_id,
        ),
    )


def load_game(conn, game_id: str):
    row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
    if row is None:
        raise RoomError("Spel niet gevonden.", 404)
    adv = engine.load_adventure(row["adventure_id"])
    state = json.loads(row["state_json"])
    return row, adv, state


def participant_from_token():
    token = (request.headers.get("X-Room-Token") or "").strip()
    if not token:
        raise RoomError("Geen kamertoken. Open de sessie opnieuw.", 401)
    conn = db.get_db()
    row = conn.execute(
        "SELECT p.*, r.code AS room_code, r.adventure_id, r.title AS room_title, "
        "r.status AS room_status, r.characters AS room_characters, r.dm_token "
        "FROM players p JOIN rooms r ON r.id = p.room_id WHERE p.token = ?",
        (token,),
    ).fetchone()
    if row is None:
        raise RoomError("Deze sessie is verlopen of verwijderd.", 401)
    conn.execute("UPDATE players SET last_seen = ? WHERE id = ?", (utcnow(), row["id"]))
    conn.commit()
    return row


def room_for(participant):
    conn = db.get_db()
    room = conn.execute("SELECT * FROM rooms WHERE id = ?", (participant["room_id"],)).fetchone()
    if room is None:
        raise RoomError("Kamer niet gevonden.", 404)
    return room


def require_dm(participant):
    if participant["role"] != "dm":
        raise RoomError("Alleen de DM kan dit doen.", 403)
    return room_for(participant)


def require_player(participant):
    if participant["role"] != "player":
        raise RoomError("Alleen spelers kunnen dit doen.", 403)
    if not participant["game_id"]:
        raise RoomError("Je personage is nog niet gemaakt.")
    return participant


def player_in_room(conn, room_id: str, player_id: str):
    row = conn.execute(
        "SELECT * FROM players WHERE id = ? AND room_id = ? AND role = 'player'",
        (player_id, room_id),
    ).fetchone()
    if row is None:
        raise RoomError("Speler niet gevonden.", 404)
    return row


def room_public(room, adv: dict, player_count: int | None = None) -> dict:
    summary = engine.adventure_summary(adv)
    return {
        "code": room["code"],
        "title": room["title"],
        "status": room["status"],
        "characters": room["characters"],
        "players": player_count,
        "adventure": {
            "id": summary["id"],
            "title": summary["title"],
            "subtitle": summary["subtitle"],
            "classes": summary["classes"],
            "races": summary["races"],
        },
    }


def catalog(adv: dict) -> dict:
    scenes = []
    for scene_id, scene in (adv.get("scenes") or {}).items():
        ending = scene.get("ending") or {}
        scenes.append({
            "id": scene_id,
            "title": scene.get("title") or scene_id,
            "has_combat": bool(scene.get("combat")),
            "ending": ending.get("type") or None,
            "choices": [
                {"index": index, "text": choice.get("text", "")}
                for index, choice in enumerate(scene.get("choices") or [])
            ],
            "shop": list(scene.get("shop") or []),
        })
    summary = engine.adventure_summary(adv)
    return {
        "scenes": scenes,
        "items": [
            {
                "id": item_id,
                "name": item.get("name", item_id),
                "type": item.get("type", "misc"),
                "price": int(item.get("price", 0)),
            }
            for item_id, item in (adv.get("items") or {}).items()
        ],
        "classes": summary["classes"],
        "races": summary["races"],
    }


def chat_rows(conn, room_id: str, since_id: int = 0, limit: int = 200) -> list[dict]:
    if since_id:
        rows = conn.execute(
            "SELECT id, author, role, message, created_at FROM chat "
            "WHERE room_id = ? AND id > ? ORDER BY id ASC LIMIT ?",
            (room_id, since_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]
    rows = conn.execute(
        "SELECT id, author, role, message, created_at FROM chat "
        "WHERE room_id = ? ORDER BY id DESC LIMIT ?",
        (room_id, limit),
    ).fetchall()
    return [dict(row) for row in reversed(rows)]


def system_chat(conn, room_id: str, message: str) -> None:
    conn.execute(
        "INSERT INTO chat (room_id, author, role, message, created_at) VALUES (?, ?, 'system', ?, ?)",
        (room_id, "Systeem", message[:MAX_MESSAGE], utcnow()),
    )


def intent_rows(conn, where: str, params: tuple, limit: int = 40) -> list[dict]:
    rows = conn.execute(
        "SELECT i.*, p.name AS player_name FROM intents i JOIN players p ON p.id = i.player_id "
        f"WHERE {where} ORDER BY i.id DESC LIMIT ?",
        (*params, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def player_summary(conn, adv: dict, row, open_intents: int = 0) -> dict:
    summary = {
        "id": row["id"],
        "name": row["name"],
        "online": is_online(row["last_seen"]),
        "ready": bool(row["game_id"]),
        "open_intents": open_intents,
    }
    if not row["game_id"]:
        return summary
    game = conn.execute("SELECT * FROM games WHERE id = ?", (row["game_id"],)).fetchone()
    if game is None:
        return summary
    try:
        state = json.loads(game["state_json"])
    except ValueError:
        return summary
    player = state.get("player") or {}
    scene = (adv.get("scenes") or {}).get(state.get("scene")) or {}
    cls = (adv.get("classes") or {}).get(player.get("class"), {})
    summary.update({
        "game_id": row["game_id"],
        "class_id": player.get("class"),
        "class_name": cls.get("name", player.get("class", "")),
        "race_id": player.get("race"),
        "race_name": (adv.get("races") or {}).get(player.get("race") or "", {}).get("name", ""),
        "level": player.get("level", 1),
        "hp": player.get("hp", 0),
        "max_hp": player.get("max_hp", 0),
        "ac": engine.player_ac(adv, player),
        "attack_bonus": engine.attack_profile(adv, player)["bonus"],
        "gold": player.get("gold", 0),
        "status": state.get("status", "active"),
        "scene_id": state.get("scene"),
        "scene_title": scene.get("title") or state.get("scene"),
        "scene_has_combat": bool(scene.get("combat")),
        "in_combat": bool(state.get("combat")),
        "has_pending": bool(state.get("pending")),
        "turn": state.get("turn", 0),
    })
    return summary


def open_intent_count(conn, player_id: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM intents WHERE player_id = ? AND status = 'open'",
        (player_id,),
    ).fetchone()
    return int(row["n"]) if row else 0


def room_state_payload(participant, chat_since: int = 0, include_all_players: bool = False) -> dict:
    conn = db.get_db()
    room = room_for(participant)
    adv = engine.load_adventure(room["adventure_id"])
    player_rows = conn.execute(
        "SELECT * FROM players WHERE room_id = ? AND role = 'player' ORDER BY created_at ASC",
        (room["id"],),
    ).fetchall()
    players = [
        player_summary(conn, adv, row, open_intent_count(conn, row["id"]))
        for row in player_rows
    ]
    out = {
        "room": room_public(room, adv, len(players)),
        "me": {
            "id": participant["id"],
            "name": participant["name"],
            "role": participant["role"],
        },
        "players": players,
        "chat": chat_rows(conn, room["id"], chat_since),
        "server_time": utcnow(),
    }
    if participant["role"] == "player":
        out["intents"] = intent_rows(conn, "i.player_id = ?", (participant["id"],), limit=20)
        out["game"] = None
        if participant["game_id"]:
            _row, _adv, state = load_game(conn, participant["game_id"])
            out["game"] = engine.serialize(conn, participant["game_id"], _adv, state)
    else:
        out["open_intents"] = intent_rows(conn, "i.room_id = ? AND i.status = 'open'", (room["id"],), limit=60)
        out["catalog"] = catalog(adv)
        out["counts"] = {
            "players": len(players),
            "online": sum(1 for player in players if player["online"]),
            "open_intents": sum(1 for player in players if player["open_intents"]),
        }
    return out


def create_player_game(conn, room, adv: dict, name: str, class_id: str, race_id: str) -> str:
    state = engine.new_game(adv, name, class_id, race_id)
    game_id = uuid.uuid4().hex[:12]
    now = utcnow()
    conn.execute(
        "INSERT INTO games (id, adventure_id, adventure_title, player_name, status, state_json, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            game_id,
            room["adventure_id"],
            (adv.get("meta") or {}).get("title", "Avontuur"),
            state["player"]["name"],
            "active",
            json.dumps(state, ensure_ascii=False),
            now,
            now,
        ),
    )
    start_scene = (adv.get("meta") or {}).get("start_scene")
    engine.enter_scene(conn, game_id, adv, state, start_scene)
    persist_game(conn, game_id, adv, state)
    return game_id


# --------------------------------------------------------------------------
# Kamers
# --------------------------------------------------------------------------

@bp.get("/api/rooms/<code>")
def room_by_code(code: str):
    conn = db.get_db()
    room = conn.execute("SELECT * FROM rooms WHERE code = ?", (code.strip().upper(),)).fetchone()
    if room is None:
        raise RoomError("Geen kamer met deze code.", 404)
    adv = engine.load_adventure(room["adventure_id"])
    count = conn.execute(
        "SELECT COUNT(*) AS n FROM players WHERE room_id = ? AND role = 'player'",
        (room["id"],),
    ).fetchone()["n"]
    return jsonify({"room": room_public(room, adv, int(count))})


@bp.post("/api/rooms")
def create_room():
    body = payload_json()
    adventure_id = text_field(body, "adventure", "avontuur")
    adv = engine.load_adventure(adventure_id)
    title = text_field(body, "title", "titel", max_len=80, required=False)
    title = title or (adv.get("meta") or {}).get("title", "Avontuur")
    characters = text_field(body, "characters", "personages", max_len=10, required=False) or "players"
    if characters not in ("players", "dm"):
        raise RoomError("Onbekende personage-instelling.")
    dm_name = text_field(body, "dm_name", "DM-naam", max_len=40, required=False) or "DM"

    conn = db.get_db()
    room_id = uuid.uuid4().hex[:12]
    code = new_code(conn)
    dm_token = new_token()
    now = utcnow()
    conn.execute(
        "INSERT INTO rooms (id, code, dm_token, adventure_id, title, status, characters, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, 'lobby', ?, ?, ?)",
        (room_id, code, dm_token, adv["_id"], title[:80], characters, now, now),
    )
    conn.execute(
        "INSERT INTO players (id, room_id, token, game_id, name, role, created_at, last_seen) "
        "VALUES (?, ?, ?, NULL, ?, 'dm', ?, ?)",
        (uuid.uuid4().hex[:12], room_id, dm_token, dm_name[:40], now, now),
    )
    system_chat(conn, room_id, f"Kamer {code} is aangemaakt. Deel de code met je spelers.")
    conn.commit()
    room = conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
    return jsonify({"room": room_public(room, adv, 0), "token": dm_token}), 201


@bp.post("/api/rooms/join")
def join_room():
    body = payload_json()
    code = text_field(body, "code", "code", max_len=12).upper()
    name = text_field(body, "name", "naam", max_len=40)
    conn = db.get_db()
    room = conn.execute("SELECT * FROM rooms WHERE code = ?", (code,)).fetchone()
    if room is None:
        raise RoomError("Geen kamer met deze code.", 404)
    if room["status"] == "ended":
        raise RoomError("Deze sessie is al afgelopen.")
    adv = engine.load_adventure(room["adventure_id"])
    count = conn.execute(
        "SELECT COUNT(*) AS n FROM players WHERE room_id = ? AND role = 'player'",
        (room["id"],),
    ).fetchone()["n"]
    if int(count) >= MAX_PLAYERS:
        raise RoomError("Deze kamer is vol.")
    duplicate = conn.execute(
        "SELECT 1 FROM players WHERE room_id = ? AND role = 'player' AND lower(name) = lower(?)",
        (room["id"], name),
    ).fetchone()
    if duplicate:
        raise RoomError("Die naam is al in gebruik in deze kamer.", 409)

    game_id = None
    if room["characters"] == "players":
        class_id = text_field(body, "class", "klasse", max_len=60)
        race_id = text_field(body, "race", "ras", max_len=60, required=False)
        try:
            game_id = create_player_game(conn, room, adv, name, class_id, race_id)
        except engine.EngineError as exc:
            raise RoomError(str(exc))

    player_id = uuid.uuid4().hex[:12]
    token = new_token()
    now = utcnow()
    conn.execute(
        "INSERT INTO players (id, room_id, token, game_id, name, role, created_at, last_seen) "
        "VALUES (?, ?, ?, ?, ?, 'player', ?, ?)",
        (player_id, room["id"], token, game_id, name, now, now),
    )
    system_chat(conn, room["id"], f"{name} sluit aan.")
    conn.execute("UPDATE rooms SET updated_at = ? WHERE id = ?", (now, room["id"]))
    conn.commit()
    return jsonify({
        "room": room_public(room, adv, int(count) + 1),
        "token": token,
        "player": {"id": player_id, "name": name, "ready": bool(game_id)},
    }), 201


@bp.get("/api/room")
def get_room():
    participant = participant_from_token()
    since = int_field(request.args.to_dict(), "chat", "chat-id", default=0) or 0
    return jsonify(room_state_payload(participant, chat_since=since))


@bp.post("/api/room/start")
def start_room():
    participant = participant_from_token()
    room = require_dm(participant)
    conn = db.get_db()
    conn.execute("UPDATE rooms SET status = 'playing', updated_at = ? WHERE id = ?", (utcnow(), room["id"]))
    system_chat(conn, room["id"], "De sessie is gestart. Veel plezier!")
    conn.commit()
    return jsonify({"room": {"code": room["code"], "status": "playing"}})


@bp.post("/api/room/end")
def end_room():
    participant = participant_from_token()
    room = require_dm(participant)
    conn = db.get_db()
    conn.execute("UPDATE rooms SET status = 'ended', updated_at = ? WHERE id = ?", (utcnow(), room["id"]))
    system_chat(conn, room["id"], "De DM heeft de sessie beëindigd.")
    conn.commit()
    return jsonify({"room": {"code": room["code"], "status": "ended"}})


@bp.post("/api/room/leave")
def leave_room():
    participant = participant_from_token()
    conn = db.get_db()
    if participant["role"] == "dm":
        # De DM verlaat alleen het scherm; de kamer blijft bestaan zodat hij
        # later met dezelfde token kan terugkeren.
        return jsonify({"left": True, "dm": True})
    game_id = participant["game_id"]
    conn.execute("DELETE FROM players WHERE id = ?", (participant["id"],))
    if game_id:
        conn.execute("DELETE FROM games WHERE id = ?", (game_id,))
    system_chat(conn, participant["room_id"], f"{participant['name']} verliet de sessie.")
    conn.commit()
    return jsonify({"left": True})


@bp.delete("/api/room")
def delete_room():
    participant = participant_from_token()
    room = require_dm(participant)
    conn = db.get_db()
    game_ids = [
        row["game_id"] for row in conn.execute(
            "SELECT game_id FROM players WHERE room_id = ? AND game_id IS NOT NULL", (room["id"],)
        ).fetchall()
    ]
    conn.execute("DELETE FROM rooms WHERE id = ?", (room["id"],))
    for game_id in game_ids:
        conn.execute("DELETE FROM games WHERE id = ?", (game_id,))
    conn.commit()
    return jsonify({"deleted": room["code"]})


# --------------------------------------------------------------------------
# Chat en intenties
# --------------------------------------------------------------------------

@bp.post("/api/room/chat")
def send_chat():
    participant = participant_from_token()
    body = payload_json()
    message = text_field(body, "message", "bericht", max_len=MAX_MESSAGE)
    conn = db.get_db()
    cursor = conn.execute(
        "INSERT INTO chat (room_id, author, role, message, created_at) VALUES (?, ?, ?, ?, ?)",
        (participant["room_id"], participant["name"], participant["role"], message, utcnow()),
    )
    conn.commit()
    row = conn.execute("SELECT id, author, role, message, created_at FROM chat WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return jsonify({"chat": dict(row)}), 201


@bp.post("/api/room/intent")
def send_intent():
    participant = participant_from_token()
    require_player(participant)
    room = room_for(participant)
    if room["status"] == "ended":
        raise RoomError("De sessie is al afgelopen.")
    body = payload_json()
    message = text_field(body, "message", "actie", max_len=MAX_MESSAGE)
    conn = db.get_db()
    open_count = open_intent_count(conn, participant["id"])
    if open_count >= 8:
        raise RoomError("Je hebt al veel openstaande acties. Wacht even op de DM.")
    cursor = conn.execute(
        "INSERT INTO intents (room_id, player_id, message, status, created_at) VALUES (?, ?, ?, 'open', ?)",
        (participant["room_id"], participant["id"], message, utcnow()),
    )
    conn.commit()
    row = conn.execute(
        "SELECT i.*, p.name AS player_name FROM intents i JOIN players p ON p.id = i.player_id WHERE i.id = ?",
        (cursor.lastrowid,),
    ).fetchone()
    return jsonify({"intent": dict(row)}), 201


@bp.post("/api/room/intent/<int:intent_id>")
def handle_intent(intent_id: int):
    participant = participant_from_token()
    room = require_dm(participant)
    body = payload_json()
    action = text_field(body, "action", "actie", max_len=10)
    if action not in ("handled", "dismissed", "open"):
        raise RoomError("Onbekende actie.")
    conn = db.get_db()
    row = conn.execute(
        "SELECT * FROM intents WHERE id = ? AND room_id = ?", (intent_id, room["id"])
    ).fetchone()
    if row is None:
        raise RoomError("Actie niet gevonden.", 404)
    conn.execute(
        "UPDATE intents SET status = ?, handled_at = ? WHERE id = ?",
        (action, utcnow() if action != "open" else None, intent_id),
    )
    conn.commit()
    return jsonify({"intent": {"id": intent_id, "status": action}})


# --------------------------------------------------------------------------
# DM-besturing per speler
# --------------------------------------------------------------------------

def dm_player_context(player_id: str):
    participant = participant_from_token()
    room = require_dm(participant)
    conn = db.get_db()
    player = player_in_room(conn, room["id"], player_id)
    return participant, room, conn, player


@bp.get("/api/room/player/<player_id>")
def dm_player_detail(player_id: str):
    _participant, _room, conn, player = dm_player_context(player_id)
    if not player["game_id"]:
        return jsonify({
            "player": player_summary(conn, engine.load_adventure(_room["adventure_id"]), player),
            "game": None,
            "intents": intent_rows(conn, "i.player_id = ?", (player["id"],), limit=20),
        })
    row, adv, state = load_game(conn, player["game_id"])
    return jsonify({
        "player": player_summary(conn, adv, player, open_intent_count(conn, player["id"])),
        "game": engine.serialize(conn, player["game_id"], adv, state),
        "intents": intent_rows(conn, "i.player_id = ?", (player["id"],), limit=20),
        "catalog": catalog(adv),
    })


def update_player_game(player_id: str, handler):
    _participant, _room, conn, player = dm_player_context(player_id)
    if not player["game_id"]:
        raise RoomError("Dit personage is nog niet gemaakt.")
    _row, adv, state = load_game(conn, player["game_id"])
    result = handler(conn, player["game_id"], adv, state)
    persist_game(conn, player["game_id"], adv, state)
    conn.commit()
    last_roll = result if isinstance(result, dict) and result.get("kind") else None
    payload = engine.serialize(conn, player["game_id"], adv, state)
    if last_roll:
        payload["last_roll"] = last_roll
    return jsonify({
        "player": player_summary(conn, adv, player, open_intent_count(conn, player["id"])),
        "game": payload,
        "last_roll": last_roll,
    })


@bp.post("/api/room/player/<player_id>/create")
def dm_create_player(player_id: str):
    _participant, room, conn, player = dm_player_context(player_id)
    if room["characters"] != "dm":
        raise RoomError("Spelers maken in deze kamer zelf een personage.")
    if player["game_id"]:
        raise RoomError("Dit personage bestaat al.")
    body = payload_json()
    name = text_field(body, "name", "naam", max_len=40, required=False) or player["name"]
    class_id = text_field(body, "class", "klasse", max_len=60)
    race_id = text_field(body, "race", "ras", max_len=60, required=False)
    adv = engine.load_adventure(room["adventure_id"])
    try:
        game_id = create_player_game(conn, room, adv, name, class_id, race_id)
    except engine.EngineError as exc:
        raise RoomError(str(exc))
    conn.execute("UPDATE players SET game_id = ? WHERE id = ?", (game_id, player["id"]))
    system_chat(conn, room["id"], f"De DM maakte een personage voor {name}.")
    conn.commit()
    return jsonify({"player": {"id": player["id"], "name": name, "game_id": game_id}}), 201


@bp.delete("/api/room/player/<player_id>")
def dm_remove_player(player_id: str):
    _participant, room, conn, player = dm_player_context(player_id)
    game_id = player["game_id"]
    conn.execute("DELETE FROM players WHERE id = ?", (player["id"],))
    if game_id:
        conn.execute("DELETE FROM games WHERE id = ?", (game_id,))
    system_chat(conn, room["id"], f"{player['name']} is door de DM verwijderd.")
    conn.commit()
    return jsonify({"deleted": player["id"]})


@bp.post("/api/room/player/<player_id>/scene")
def dm_scene(player_id: str):
    body = payload_json()
    scene_id = text_field(body, "scene", "scène", max_len=80)
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.dm_enter_scene(conn, gid, adv, state, scene_id),
    )


@bp.post("/api/room/player/<player_id>/choice")
def dm_choice(player_id: str):
    body = payload_json()
    index = int_field(body, "choice", "keuze")
    if index is None:
        raise RoomError("Ongeldige keuze.")
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.dm_choose(conn, gid, adv, state, index),
    )


@bp.post("/api/room/player/<player_id>/check")
def dm_check(player_id: str):
    body = payload_json()
    config = {
        "stat": body.get("stat"),
        "dc": body.get("dc"),
        "label": body.get("label"),
        "success_to": body.get("success_to"),
        "fail_to": body.get("fail_to"),
    }
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.dm_set_check(conn, gid, adv, state, config),
    )


@bp.post("/api/room/player/<player_id>/roll")
def dm_roll(player_id: str):
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.roll_check(conn, gid, adv, state),
    )


@bp.post("/api/room/player/<player_id>/force")
def dm_force(player_id: str):
    body = payload_json()
    success = bool(body.get("success"))
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.dm_force_check(conn, gid, adv, state, success),
    )


@bp.post("/api/room/player/<player_id>/combat/start")
def dm_combat_start(player_id: str):
    body = payload_json()
    scene_id = body.get("scene") or None
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.dm_start_combat(conn, gid, adv, state, scene_id),
    )


@bp.post("/api/room/player/<player_id>/combat/attack")
def dm_combat_attack(player_id: str):
    body = payload_json()
    target = int_field(body, "target", "doelwit")
    if target is None:
        raise RoomError("Ongeldig doelwit.")
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.player_attack(conn, gid, adv, state, target),
    )


@bp.post("/api/room/player/<player_id>/combat/flee")
def dm_combat_flee(player_id: str):
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.flee(conn, gid, adv, state),
    )


@bp.post("/api/room/player/<player_id>/combat/victory")
def dm_combat_victory(player_id: str):
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.dm_victory(conn, gid, adv, state),
    )


@bp.post("/api/room/player/<player_id>/combat/defeat")
def dm_combat_defeat(player_id: str):
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.dm_defeat(conn, gid, adv, state),
    )


@bp.post("/api/room/player/<player_id>/effect")
def dm_effect(player_id: str):
    body = payload_json()
    effects = body.get("effects")
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.dm_apply_effects(conn, gid, adv, state, effects),
    )


@bp.post("/api/room/player/<player_id>/status")
def dm_status(player_id: str):
    body = payload_json()
    status = text_field(body, "status", "status", max_len=10)
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.dm_set_status(conn, gid, adv, state, status),
    )


@bp.post("/api/room/player/<player_id>/item")
def dm_item(player_id: str):
    body = payload_json()
    item_id = text_field(body, "item", "voorwerp", max_len=80)
    qty = int_field(body, "qty", "aantal", default=1) or 1
    remove = bool(body.get("remove"))
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.dm_item(conn, gid, adv, state, item_id, qty, remove),
    )


@bp.post("/api/room/player/<player_id>/equip")
def dm_equip(player_id: str):
    body = payload_json()
    item_id = text_field(body, "item", "voorwerp", max_len=80)
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.equip_item(conn, gid, adv, state, item_id),
    )


@bp.post("/api/room/player/<player_id>/use")
def dm_use(player_id: str):
    body = payload_json()
    item_id = text_field(body, "item", "voorwerp", max_len=80)
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.use_item(conn, gid, adv, state, item_id),
    )


@bp.post("/api/room/player/<player_id>/buy")
def dm_buy(player_id: str):
    body = payload_json()
    item_id = text_field(body, "item", "voorwerp", max_len=80)
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.buy_item(conn, gid, adv, state, item_id),
    )


@bp.post("/api/room/player/<player_id>/note")
def dm_note(player_id: str):
    body = payload_json()
    message = text_field(body, "message", "notitie", max_len=MAX_MESSAGE)
    return update_player_game(
        player_id,
        lambda conn, gid, adv, state: engine.dm_note(conn, gid, adv, state, message),
    )


# --------------------------------------------------------------------------
# Bescherming van multiplayer-spellen tegen de solo-API
# --------------------------------------------------------------------------

def game_owner(conn, game_id: str):
    return conn.execute(
        "SELECT p.*, r.dm_token FROM players p JOIN rooms r ON r.id = p.room_id WHERE p.game_id = ?",
        (game_id,),
    ).fetchone()


def token_role(conn) -> str | None:
    token = (request.headers.get("X-Room-Token") or "").strip()
    if not token:
        return None
    row = conn.execute("SELECT role FROM players WHERE token = ?", (token,)).fetchone()
    return row["role"] if row else None


def guard_game(game_id: str, write: bool = False) -> None:
    """Solo-spellen blijven open; multiplayer-spellen alleen via de juiste token."""
    conn = db.get_db()
    owner = game_owner(conn, game_id)
    if owner is None:
        return
    token = (request.headers.get("X-Room-Token") or "").strip()
    if write:
        if token != owner["dm_token"]:
            raise RoomError("Alleen de DM kan het spel van een speler aanpassen.", 403)
    elif token not in (owner["dm_token"], owner["token"]):
        raise RoomError("Geen toegang tot dit spel.", 403)
