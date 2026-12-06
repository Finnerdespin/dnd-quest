"""Flask-site voor YAML-gedreven DnD-avonturen.

Start met:  python3 app.py   (of ./start.sh)
"""

from __future__ import annotations

import json
import os
import uuid

from flask import Flask, jsonify, render_template, request, send_from_directory
from werkzeug.exceptions import NotFound

import db
import engine
import multiplayer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MAX_ASSET_BYTES = 8 * 1024 * 1024
ASSET_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
MAGIC_PREFIXES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024
app.teardown_appcontext(db.close_db)
app.register_blueprint(multiplayer.bp)
db.init_db()
os.makedirs(engine.UPLOADS_DIR, exist_ok=True)


# --------------------------------------------------------------------------
# Foutafhandeling
# --------------------------------------------------------------------------

@app.errorhandler(engine.EngineError)
def handle_engine_error(exc):
    return jsonify({"error": str(exc)}), 400


@app.errorhandler(multiplayer.RoomError)
def handle_room_error(exc):
    return jsonify({"error": exc.message}), exc.status


@app.errorhandler(404)
def handle_not_found(_exc):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Niet gevonden."}), 404
    return "Niet gevonden.", 404


@app.errorhandler(413)
def handle_too_large(_exc):
    return jsonify({"error": "Het bestand is te groot."}), 413


@app.errorhandler(500)
def handle_server_error(_exc):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Er ging iets mis op de server."}), 500
    return "Er ging iets mis.", 500


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return response


# --------------------------------------------------------------------------
# Hulpjes
# --------------------------------------------------------------------------

def load_state(game_id: str):
    conn = db.get_db()
    row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
    if row is None:
        raise NotFound("Spel niet gevonden.")
    adv = engine.load_adventure(row["adventure_id"])
    state = json.loads(row["state_json"])
    return row, adv, state


def persist(game_id: str, adv: dict, state: dict) -> None:
    conn = db.get_db()
    conn.execute(
        "UPDATE games SET state_json = ?, status = ?, adventure_title = ?, updated_at = ? WHERE id = ?",
        (
            json.dumps(state, ensure_ascii=False),
            state.get("status", "active"),
            (adv.get("meta") or {}).get("title", "Avontuur"),
            engine.utcnow(),
            game_id,
        ),
    )
    conn.commit()


def game_payload(game_id: str, adv: dict, state: dict, last_roll=None) -> dict:
    payload = engine.serialize(db.get_db(), game_id, adv, state)
    if last_roll:
        payload["last_roll"] = last_roll
    return payload


def run_action(game_id: str, handler):
    _row, adv, state = load_state(game_id)
    result = handler(db.get_db(), game_id, adv, state)
    persist(game_id, adv, state)
    last_roll = result if isinstance(result, dict) and result.get("kind") else None
    return jsonify(game_payload(game_id, adv, state, last_roll=last_roll))


def payload_json() -> dict:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise engine.EngineError("Ongeldig verzoek.")
    return payload


def as_int(value, label: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise engine.EngineError(f"Ongeldige {label}.")


def as_text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise engine.EngineError(f"Ongeldige {label}.")
    return value.strip()


# --------------------------------------------------------------------------
# Pagina en avonturen
# --------------------------------------------------------------------------

@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/health")
def health():
    return jsonify({
        "ok": True,
        "database": db.describe_backend(),
        "adventures": len(engine.list_adventures()),
    })


@app.get("/api/adventures")
def adventures():
    return jsonify({"adventures": engine.list_adventures()})


@app.post("/api/adventures")
def upload_adventure():
    conn = db.get_db()
    if multiplayer.token_role(conn) == "player":
        raise multiplayer.RoomError("Alleen de DM kan avonturen uploaden.", 403)
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        raise engine.EngineError("Kies een .yml-bestand.")
    if not upload.filename.lower().endswith((".yml", ".yaml")):
        raise engine.EngineError("Alleen .yml- of .yaml-bestanden zijn toegestaan.")
    adv = engine.install_adventure(upload.read(), upload.filename)
    return jsonify({"adventure": engine.adventure_summary(adv)}), 201


# --------------------------------------------------------------------------
# Spellen
# --------------------------------------------------------------------------

@app.get("/api/games")
def games():
    rows = db.get_db().execute(
        "SELECT id, adventure_id, adventure_title, player_name, status, created_at, updated_at "
        "FROM games WHERE id NOT IN (SELECT game_id FROM players WHERE game_id IS NOT NULL) "
        "ORDER BY updated_at DESC LIMIT 40"
    ).fetchall()
    return jsonify({"games": [dict(row) for row in rows]})


@app.post("/api/game")
def create_game():
    payload = payload_json()
    adv = engine.load_adventure(as_text(payload.get("adventure"), "avontuur"))
    state = engine.new_game(
        adv,
        str(payload.get("name") or ""),
        as_text(payload.get("class") or payload.get("class_id"), "klasse"),
        str(payload.get("race") or payload.get("race_id") or ""),
    )
    game_id = uuid.uuid4().hex[:12]
    conn = db.get_db()
    now = engine.utcnow()
    conn.execute(
        "INSERT INTO games (id, adventure_id, adventure_title, player_name, status, state_json, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            game_id,
            adv["_id"],
            (adv.get("meta") or {}).get("title", "Avontuur"),
            state["player"]["name"],
            "active",
            json.dumps(state, ensure_ascii=False),
            now,
            now,
        ),
    )
    engine.enter_scene(conn, game_id, adv, state, (adv.get("meta") or {}).get("start_scene"))
    persist(game_id, adv, state)
    return jsonify(game_payload(game_id, adv, state)), 201


@app.get("/api/game/<game_id>")
def get_game(game_id):
    multiplayer.guard_game(game_id, write=False)
    _row, adv, state = load_state(game_id)
    return jsonify(game_payload(game_id, adv, state))


@app.delete("/api/game/<game_id>")
def delete_game(game_id):
    multiplayer.guard_game(game_id, write=True)
    conn = db.get_db()
    cursor = conn.execute("DELETE FROM games WHERE id = ?", (game_id,))
    conn.commit()
    if cursor.rowcount == 0:
        raise NotFound("Spel niet gevonden.")
    return jsonify({"deleted": game_id})


@app.post("/api/game/<game_id>/action")
def game_action(game_id):
    multiplayer.guard_game(game_id, write=True)
    payload = payload_json()
    index = as_int(payload.get("choice"), "keuze")

    def handler(conn, gid, adv, state):
        engine.choose(conn, gid, adv, state, index)

    return run_action(game_id, handler)


@app.post("/api/game/<game_id>/roll")
def game_roll(game_id):
    multiplayer.guard_game(game_id, write=True)
    return run_action(game_id, lambda conn, gid, adv, state: engine.roll_check(conn, gid, adv, state))


@app.post("/api/game/<game_id>/attack")
def game_attack(game_id):
    multiplayer.guard_game(game_id, write=True)
    payload = payload_json()
    target = as_int(payload.get("target"), "doelwit")
    return run_action(
        game_id,
        lambda conn, gid, adv, state: engine.player_attack(conn, gid, adv, state, target),
    )


@app.post("/api/game/<game_id>/flee")
def game_flee(game_id):
    multiplayer.guard_game(game_id, write=True)
    return run_action(game_id, lambda conn, gid, adv, state: engine.flee(conn, gid, adv, state))


@app.post("/api/game/<game_id>/item/use")
def game_use_item(game_id):
    multiplayer.guard_game(game_id, write=True)
    payload = payload_json()
    item_id = as_text(payload.get("item"), "voorwerp")

    def handler(conn, gid, adv, state):
        engine.use_item(conn, gid, adv, state, item_id)

    return run_action(game_id, handler)


@app.post("/api/game/<game_id>/item/equip")
def game_equip_item(game_id):
    multiplayer.guard_game(game_id, write=True)
    payload = payload_json()
    item_id = as_text(payload.get("item"), "voorwerp")

    def handler(conn, gid, adv, state):
        engine.equip_item(conn, gid, adv, state, item_id)

    return run_action(game_id, handler)


@app.post("/api/game/<game_id>/shop/buy")
def game_buy(game_id):
    multiplayer.guard_game(game_id, write=True)
    payload = payload_json()
    item_id = as_text(payload.get("item"), "voorwerp")

    def handler(conn, gid, adv, state):
        engine.buy_item(conn, gid, adv, state, item_id)

    return run_action(game_id, handler)


# --------------------------------------------------------------------------
# Assets
# --------------------------------------------------------------------------

def asset_row(row) -> dict:
    return {
        "id": row["id"],
        "filename": row["filename"],
        "original_name": row["original_name"],
        "mime": row["mime"],
        "size": row["size"],
        "url": f"/uploads/{row['filename']}",
        "created_at": row["created_at"],
    }


@app.get("/api/assets")
def assets():
    rows = db.get_db().execute("SELECT * FROM uploads ORDER BY id DESC").fetchall()
    return jsonify({"assets": [asset_row(row) for row in rows]})


@app.post("/api/assets")
def upload_asset():
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        raise engine.EngineError("Kies een afbeelding.")
    extension = os.path.splitext(upload.filename)[1].lower()
    if extension not in ASSET_TYPES:
        raise engine.EngineError("Gebruik PNG, JPG, GIF of WEBP.")
    data = upload.read()
    if not data:
        raise engine.EngineError("Het bestand is leeg.")
    if len(data) > MAX_ASSET_BYTES:
        raise engine.EngineError("De afbeelding is te groot (max. 8 MB).")

    prefixes = MAGIC_PREFIXES.get(extension, ())
    if prefixes and not any(data.startswith(prefix) for prefix in prefixes):
        raise engine.EngineError("Het bestand lijkt geen geldige afbeelding te zijn.")
    if extension == ".webp" and not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        raise engine.EngineError("Het bestand lijkt geen geldige WEBP-afbeelding te zijn.")

    filename = uuid.uuid4().hex[:16] + extension
    with open(os.path.join(engine.UPLOADS_DIR, filename), "wb") as handle:
        handle.write(data)

    conn = db.get_db()
    conn.execute(
        "INSERT INTO uploads (filename, original_name, mime, size, created_at) VALUES (?, ?, ?, ?, ?)",
        (filename, upload.filename[:200], ASSET_TYPES[extension], len(data), engine.utcnow()),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM uploads WHERE filename = ?", (filename,)).fetchone()
    return jsonify({"asset": asset_row(row)}), 201


@app.delete("/api/assets/<int:asset_id>")
def delete_asset(asset_id):
    conn = db.get_db()
    row = conn.execute("SELECT * FROM uploads WHERE id = ?", (asset_id,)).fetchone()
    if row is None:
        raise NotFound("Asset niet gevonden.")
    conn.execute("DELETE FROM uploads WHERE id = ?", (asset_id,))
    conn.commit()
    path = os.path.join(engine.UPLOADS_DIR, os.path.basename(row["filename"]))
    try:
        os.remove(path)
    except OSError:
        pass
    return jsonify({"deleted": asset_id})


@app.get("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(engine.UPLOADS_DIR, filename, max_age=3600)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5057"))
    app.run(host=os.environ.get("HOST", "0.0.0.0"), port=port, debug=os.environ.get("DND_DEBUG") == "1")
