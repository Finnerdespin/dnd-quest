"""Rooktest voor de engine en alle API-routes.

Draai met:  python3 smoke_test.py
Gebruikt een tijdelijke database, dus je eigen spellen blijven ongemoeid.
"""

from __future__ import annotations

import io
import os
import shutil
import tempfile
import uuid

ROOT = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
ADV_DIR = os.path.join(TMP, "adventures")
os.makedirs(ADV_DIR)
shutil.copy(os.path.join(ROOT, "adventures", "demo.yml"), ADV_DIR)
os.environ["DND_DB"] = os.path.join(TMP, "smoke.sql")
os.environ["DND_ADVENTURES"] = ADV_DIR
os.environ["DND_UPLOADS"] = os.path.join(TMP, "uploads")

import app as application  # noqa: E402  (moet na de omgevingsvariabelen)

client = application.app.test_client()
failures = []


def check(condition, message):
    if not condition:
        failures.append(message)
        print("FAIL:", message)


def get(path):
    response = client.get(path)
    check(response.status_code == 200, f"GET {path} gaf {response.status_code}: {response.data[:200]}")
    return response.get_json()


def post(path, payload=None):
    response = client.post(path, json=payload or {})
    if response.status_code not in (200, 201):
        raise AssertionError(f"POST {path} gaf {response.status_code}: {response.data[:500]}")
    return response.get_json()


def choose(game_id, index):
    return post(f"/api/game/{game_id}/action", {"choice": index})


def roll(game_id):
    return post(f"/api/game/{game_id}/roll")


def attack(game_id, target=0):
    return post(f"/api/game/{game_id}/attack", {"target": target})


def use(game_id, item):
    return post(f"/api/game/{game_id}/item/use", {"item": item})


# ---------------------------------------------------------------- basis
health = get("/api/health")
check(health["ok"] is True, "health.ok is niet True")

adventures = get("/api/adventures")["adventures"]
check(any(a["id"] == "demo" for a in adventures), "demo-avontuur niet gevonden")
demo = next(a for a in adventures if a["id"] == "demo")
check(demo["scene_count"] >= 10, "demo heeft te weinig scènes")
check(len(demo["classes"]) == 3, "demo heeft niet 3 klassen")

# ------------------------------------------------------- gesimuleerde runs
def do_check(game_id, data, index):
    data = choose(game_id, index)
    if data["scene"].get("pending"):
        data = roll(game_id)
    return data


def heal_if_needed(game_id, data):
    if data["game"]["status"] != "active":
        return data
    healthy = data["player"]["hp"] > max(5, data["player"]["max_hp"] // 3)
    has_potion = any(i["id"] == "genezende_drank" and i["qty"] > 0 for i in data["player"]["inventory"])
    if not healthy and has_potion:
        data = use(game_id, "genezende_drank")
    return data


results = []
for run in range(30):
    class_id = ["krijger", "schurk", "magier"][run % 3]
    race_id = ["mens", "elf", "dwerg", "halfling"][run % 4]
    data = post("/api/game", {
        "adventure": "demo",
        "name": f"Tester {run}",
        "class": class_id,
        "race": race_id,
    })
    game_id = data["game"]["id"]
    check(data["scene"]["id"] == "dorp", f"run {run}: verkeerde startscène")
    check(data["player"]["hp"] > 0, f"run {run}: geen HP")

    data = choose(game_id, 0)          # burgemeester
    check(data["scene"]["id"] == "burgemeester", f"run {run}: burgemeester niet bereikt")
    data = choose(game_id, 0)          # opdracht aannemen
    check(data["player"]["gold"] >= 30, f"run {run}: voorschot niet ontvangen")

    data = choose(game_id, 1)          # markt
    check(data["scene"]["id"] == "markt", f"run {run}: markt niet bereikt")
    data = post(f"/api/game/{game_id}/shop/buy", {"item": "genezende_drank"})
    check(any(i["id"] == "genezende_drank" for i in data["player"]["inventory"]), f"run {run}: drank niet gekocht")

    data = choose(game_id, 1)          # terug naar dorp
    data = choose(game_id, 3)          # het woud in
    check(data["scene"]["id"] == "bos", f"run {run}: bos niet bereikt, kreeg {data['scene']['id']}")

    # Blijf sporen lezen tot het lukt (of tot de held valt).
    for _ in range(40):
        if data["game"]["status"] != "active" or data["scene"]["id"] != "bos":
            break
        data = do_check(game_id, data, 1)
        data = heal_if_needed(game_id, data)
        if data["scene"]["id"] == "verdwaald":
            data = choose(game_id, 0)
    if data["game"]["status"] == "active" and data["scene"]["id"] == "sporen":
        data = choose(game_id, 0)
    check(
        data["game"]["status"] != "active" or data["scene"]["id"] == "mijn_ingang",
        f"run {run}: mijningang niet bereikt, kreeg {data['scene']['id']}",
    )

    # Steen tillen tot het lukt.
    for _ in range(40):
        if data["game"]["status"] != "active" or data["scene"]["id"] != "mijn_ingang":
            break
        data = do_check(game_id, data, 0)
        data = heal_if_needed(game_id, data)
    if data["game"]["status"] == "active" and data["scene"]["id"] == "mijn_gang":
        data = choose(game_id, 1)      # de geur volgen naar de tempel
    check(
        data["game"]["status"] != "active" or data["scene"]["id"] == "tempel",
        f"run {run}: tempel niet bereikt, kreeg {data['scene']['id']}",
    )

    attacks = 0
    while data["game"]["status"] == "active" and data["scene"].get("combat") and attacks < 120:
        player = data["player"]
        if player["hp"] <= max(4, player["max_hp"] // 3):
            potions = [i for i in player["inventory"] if i["id"] == "genezende_drank" and i["qty"] > 0]
            if potions:
                data = use(game_id, "genezende_drank")
                continue
        targets = [i for i, enemy in enumerate(data["scene"]["combat"]["enemies"]) if enemy["alive"]]
        if not targets:
            break
        data = attack(game_id, targets[0])
        attacks += 1

    if data["game"]["status"] == "active" and data["scene"]["id"] == "kinderen":
        data = choose(game_id, 0)      # kinderen naar buiten
    results.append((class_id, data["game"]["status"], data["scene"]["id"], attacks))
    check(data["game"]["status"] in ("active", "won", "dead"), f"run {run}: rare status")
    check(attacks < 120, f"run {run}: gevecht eindigde niet")

    # Spel moet opnieuw op te halen zijn.
    again = get(f"/api/game/{game_id}")
    check(again["game"]["id"] == game_id, f"run {run}: spel niet persistent")
    check(len(again["log"]) > 0, f"run {run}: leeg logboek")

print("run-uitkomsten:", results)
print("overwinningen:", sum(1 for row in results if row[1] == "won"), "/", len(results))

# --------------------------- herintrede in een al verslagen gevechtsscène
with application.app.app_context():
    conn = application.db.get_db()
    adv = application.engine.load_adventure("demo")
    state = application.engine.new_game(adv, "Regressie", "krijger", "mens")
    gid = "regressie-" + uuid.uuid4().hex[:8]
    now = application.engine.utcnow()
    conn.execute(
        "INSERT INTO games (id, adventure_id, adventure_title, player_name, status, state_json, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (gid, "demo", adv["meta"]["title"], state["player"]["name"], "active", "{}", now, now),
    )
    conn.commit()
    application.engine.enter_scene(conn, gid, adv, state, "dorp")
    state["cleared"] = ["wolf"]
    application.engine.enter_scene(conn, gid, adv, state, "wolf")
    check(state["scene"] == "wolf_win", f"herintrede wolf gaf '{state['scene']}' i.p.v. 'wolf_win'")
    check(state.get("status") == "active", "herintrede wolf gaf een verkeerde status")
    check(not state.get("combat"), "herintrede wolf startte opnieuw een gevecht")

# --------------------------------------------------------------- uploads
png = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)

response = client.post(
    "/api/assets",
    data={"file": (io.BytesIO(png), "test.png")},
    content_type="multipart/form-data",
)
check(response.status_code == 201, f"asset-upload gaf {response.status_code}: {response.data[:300]}")
asset = response.get_json()["asset"]
check(asset["url"].startswith("/uploads/"), "asset-url klopt niet")
served = client.get(asset["url"])
check(served.status_code == 200 and served.data == png, "asset niet correct geserveerd")

assets = get("/api/assets")["assets"]
check(any(a["id"] == asset["id"] for a in assets), "asset niet in lijst")
check(client.delete(f"/api/assets/{asset['id']}").status_code == 200, "asset verwijderen mislukt")

with open("adventures/demo.yml", "rb") as handle:
    demo_bytes = handle.read()
response = client.post(
    "/api/adventures",
    data={"file": (io.BytesIO(demo_bytes), "mijn-kopie.yml")},
    content_type="multipart/form-data",
)
check(response.status_code == 201, f"avontuur-upload gaf {response.status_code}: {response.data[:500]}")
uploaded = response.get_json()["adventure"]
check(uploaded["title"] == "De Schaduw over Molenvliet", "geüpload avontuur heeft verkeerde titel")

bad = b"meta:\n  title: Kapot\nscenes: {}\n"
response = client.post(
    "/api/adventures",
    data={"file": (io.BytesIO(bad), "kapot.yml")},
    content_type="multipart/form-data",
)
check(response.status_code == 400, "ongeldig avontuur werd niet geweigerd")

# ------------------------------------------------------------ foutpaden
check(client.get("/api/game/bestaatniet").status_code == 404, "onbekend spel geeft geen 404")
check(client.post("/api/game", json={}).status_code == 400, "leeg spelverzoek geeft geen 400")
check(client.post("/api/game/zelfde/action", json={"choice": -1}).status_code == 404, "negatieve keuze op onbekend spel")

print("\nMislukt:", len(failures))
for failure in failures:
    print(" -", failure)
raise SystemExit(1 if failures else 0)
