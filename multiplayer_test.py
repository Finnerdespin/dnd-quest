"""Test voor de multiplayer-laag (kamers, chat, intenties en DM-besturing).

Draai met:  python3 multiplayer_test.py
Gebruikt een tijdelijke database en een kopie van het demo-avontuur, dus je
eigen spellen en kamers blijven ongemoeid.
"""

from __future__ import annotations

import os
import shutil
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
ADV_DIR = os.path.join(TMP, "adventures")
os.makedirs(ADV_DIR)
shutil.copy(os.path.join(ROOT, "adventures", "demo.yml"), ADV_DIR)
os.environ["DND_DB"] = os.path.join(TMP, "multiplayer.sql")
os.environ["DND_ADVENTURES"] = ADV_DIR
os.environ["DND_UPLOADS"] = os.path.join(TMP, "uploads")

import app as application  # noqa: E402  (na de omgevingsvariabelen)

client = application.app.test_client()
failures = []


def check(condition, message):
    if not condition:
        failures.append(message)
        print("FAIL:", message)


def request(method, path, payload=None, token=None, files=None):
    headers = {}
    if token:
        headers["X-Room-Token"] = token
    if files is not None:
        return client.open(path, method=method, data=files, headers=headers)
    return client.open(path, method=method, json=payload, headers=headers)


def ok(method, path, payload=None, token=None):
    response = request(method, path, payload, token)
    if response.status_code not in (200, 201):
        raise AssertionError(f"{method} {path} gaf {response.status_code}: {response.data[:400]}")
    return response.get_json()


def status(method, path, payload=None, token=None, files=None):
    return request(method, path, payload, token, files).status_code


def join(code, name, klass="krijger", race="mens"):
    return ok("POST", "/api/rooms/join", {"code": code, "name": name, "class": klass, "race": race})


# ------------------------------------------------------------- kamer maken
room_data = ok("POST", "/api/rooms", {
    "adventure": "demo",
    "title": "Testgroep",
    "dm_name": "Meester",
    "characters": "players",
})
room = room_data["room"]
dm_token = room_data["token"]
code = room["code"]
check(room["status"] == "lobby", "nieuwe kamer staat niet in de lobby")
check(room["characters"] == "players", "personage-instelling niet overgenomen")
check(len(code) == 6, f"kamercode heeft onverwachte lengte: {code}")
check(isinstance(dm_token, str) and len(dm_token) > 20, "DM-token ontbreekt")

lookup = ok("GET", f"/api/rooms/{code}")
check(lookup["room"]["code"] == code, "kamer niet terug te vinden met de code")
check(status("GET", "/api/rooms/XXXXXX") == 404, "onbekende code geeft geen 404")

# ------------------------------------------------------------ speler joinen
first = join(code, "Arwen")
player_token = first["token"]
player_id = first["player"]["id"]
player_game = first["player"]
check(player_game["ready"] is True, "speler kreeg geen personage")
check(status("POST", "/api/rooms/join", {"code": code, "name": "Arwen", "class": "krijger"}) == 409,
      "dubbele naam wordt niet geweigerd")
check(status("POST", "/api/rooms/join", {"code": code, "name": "Fout", "class": "bestaatniet"}) == 400,
      "onbekende klasse wordt niet geweigerd")

# Speler ziet alleen het eigen spel en de lobbystatus.
player_state = ok("GET", "/api/room", token=player_token)
check(player_state["me"]["role"] == "player", "spelerrol niet herkend")
check(player_state["game"] is not None, "speler heeft geen eigen spel")
check(player_state["game"]["scene"]["id"] == "dorp", "speler start niet in de beginscène")
check(player_state["room"]["status"] == "lobby", "speler ziet niet dat de sessie nog wacht")
check(status("GET", "/api/room") == 401, "zonder token geeft geen 401")
check(status("GET", "/api/room", token="nep-token") == 401, "onbekend token geeft geen 401")

# Spelers mogen niets van de DM doen.
check(status("POST", "/api/room/start", {}, token=player_token) == 403, "speler kan de sessie starten")
check(status("POST", f"/api/room/player/{player_id}/scene", {"scene": "markt"}, token=player_token) == 403,
      "speler kan de scène van zichzelf zetten")
check(status("GET", f"/api/room/player/{player_id}", token=player_token) == 403,
      "speler kan het DM-spelerdetail openen")

# Speler kan geen avontuur uploaden, de DM zonder token wel (solo-gedrag blijft).
upload = (b"naam: test\ntitel: Test\n", "test.yml")
check(status("POST", "/api/adventures", token=player_token, files={"file": upload}) == 403,
      "speler kan een avontuur uploaden")

# -------------------------------------------------------------- chat
chat_one = ok("POST", "/api/room/chat", {"message": "Hallo allemaal"}, token=player_token)["chat"]
check(chat_one["author"] == "Arwen" and chat_one["role"] == "player", "chatbericht van speler klopt niet")
chat_two = ok("POST", "/api/room/chat", {"message": "Welkom, Arwen"}, token=dm_token)["chat"]
check(chat_two["role"] == "dm", "chatbericht van DM heeft niet de DM-rol")
check(status("POST", "/api/room/chat", {"message": "   "}, token=player_token) == 400,
      "leeg chatbericht wordt niet geweigerd")
chat_feed = ok("GET", "/api/room", token=dm_token)["chat"]
check(any(row["id"] == chat_one["id"] for row in chat_feed), "chatbericht ontbreekt in de feed")
newer = ok("GET", f"/api/room?chat={chat_one['id']}", token=dm_token)["chat"]
check(all(row["id"] > chat_one["id"] for row in newer), "chatfilter levert oudere berichten")

# -------------------------------------------------------------- intenties
intent = ok("POST", "/api/room/intent", {"message": "Ik loop naar de markt"}, token=player_token)["intent"]
check(intent["status"] == "open", "intentie staat niet open")
check(status("POST", "/api/room/intent", {"message": "x"}, token=dm_token) == 403,
      "DM kan een spelerintentie versturen")
dm_state = ok("GET", "/api/room", token=dm_token)
check(dm_state["me"]["role"] == "dm", "DM-rol niet herkend")
check(any(row["id"] == intent["id"] for row in dm_state["open_intents"]),
      "DM ziet de open intentie niet")
check(dm_state["catalog"] and len(dm_state["catalog"]["scenes"]) >= 10, "DM-catalogus ontbreekt")
check(ok("POST", f"/api/room/intent/{intent['id']}", {"action": "handled"}, token=dm_token)["intent"]["status"] == "handled",
      "intentie kon niet op behandeld worden gezet")

# ------------------------------------------------------------- spel starten
check(status("POST", "/api/room/start", {}, token=dm_token) == 200, "DM kan de sessie niet starten")
check(ok("GET", "/api/room", token=player_token)["room"]["status"] == "playing",
      "speler ziet de gestarte sessie niet")

# ------------------------------------------------------------ DM-scènesturing
detail = ok("GET", f"/api/room/player/{player_id}", token=dm_token)
check(detail["game"]["scene"]["id"] == "dorp", "DM ziet niet de scène van de speler")
check(len(detail["catalog"]["items"]) >= 5, "voorwerpen-catalogus ontbreekt")

moved = ok("POST", f"/api/room/player/{player_id}/scene", {"scene": "markt"}, token=dm_token)
check(moved["game"]["scene"]["id"] == "markt", "DM kon de speler niet naar de markt sturen")
check(moved["player"]["scene_id"] == "markt", "speleroverzicht is niet bijgewerkt")
check(status("POST", f"/api/room/player/{player_id}/scene", {"scene": "bestaatniet"}, token=dm_token) == 400,
      "onbekende scène wordt niet geweigerd")

# Keuze door de DM: optie 1 brengt de speler terug naar het dorpsplein.
choice = ok("POST", f"/api/room/player/{player_id}/choice", {"choice": 1}, token=dm_token)
check(choice["game"]["scene"]["id"] == "dorp", "DM-keuze veranderde de scène niet")

# Controle klaarzetten en forceren.
check_ = ok("POST", f"/api/room/player/{player_id}/check", {
    "stat": "WIS", "dc": 13, "label": "Luisteren", "success_to": "gerucht", "fail_to": "verdwaald",
}, token=dm_token)
check(check_["game"]["scene"]["pending"] is not None, "controle staat niet klaar")
check(status("POST", f"/api/room/player/{player_id}/check", {"stat": "XX", "dc": 10}, token=dm_token) == 400,
      "onbekende eigenschap wordt niet geweigerd")
check(status("POST", f"/api/room/player/{player_id}/check", {"stat": "WIS", "dc": 99}, token=dm_token) == 400,
      "DC buiten bereik wordt niet geweigerd")
forced = ok("POST", f"/api/room/player/{player_id}/force", {"success": True}, token=dm_token)
check(forced["last_roll"]["forced"] is True, "geforceerde controle mist de forced-vlag")
check(forced["last_roll"]["success"] is True, "geforceerde controle is niet geslaagd")
check(forced["game"]["scene"]["id"] == "gerucht", "succes leidde niet naar de succes-scène")
check(forced["game"]["scene"]["pending"] is None, "controle bleef hangen")

# Echte worp op een nieuwe controle (de uitkomst mag willekeurig zijn).
ok("POST", f"/api/room/player/{player_id}/check", {
    "stat": "DEX", "dc": 10, "label": "Balans", "success_to": "markt", "fail_to": "dorp",
}, token=dm_token)
rolled = ok("POST", f"/api/room/player/{player_id}/roll", token=dm_token)
roll_payload = rolled.get("last_roll") or {}
check(roll_payload.get("kind") == "check", "worp heeft geen check-resultaat")
check(isinstance(roll_payload.get("total"), int), "worp mist een totaal")
check(rolled["game"]["scene"]["pending"] is None, "worp liet de controle openstaan")

# --------------------------------------------------------------- gevecht
# Een gevechtsscène start het gevecht meteen bij binnenkomst.
combat = ok("POST", f"/api/room/player/{player_id}/scene", {"scene": "wolf"}, token=dm_token)
check(combat["game"]["scene"]["combat"] is not None, "gevecht startte niet bij de gevechtsscène")
check(len(combat["game"]["scene"]["combat"]["enemies"]) >= 1, "gevecht heeft geen vijanden")
check(status("POST", f"/api/room/player/{player_id}/combat/start", {}, token=dm_token) == 400,
      "dubbel gevecht starten wordt niet geweigerd")

attack = ok("POST", f"/api/room/player/{player_id}/combat/attack", {"target": 0}, token=dm_token)
check(attack.get("last_roll", {}).get("kind") == "attack", "aanval mist een worp")
combat_after = attack["game"]["scene"]["combat"]
check(combat_after is None or combat_after["round"] >= 1, "gevechtsronde ontbreekt")

# De DM mag een speler ook midden in een gevecht ergens anders neerzetten.
pulled = ok("POST", f"/api/room/player/{player_id}/scene", {"scene": "dorp"}, token=dm_token)
check(pulled["game"]["scene"]["id"] == "dorp", "DM kon de speler niet uit het gevecht halen")
check(pulled["game"]["scene"]["combat"] is None, "gevecht bleef staan na een scènewissel")
ok("POST", f"/api/room/player/{player_id}/scene", {"scene": "wolf"}, token=dm_token)

victory = ok("POST", f"/api/room/player/{player_id}/combat/victory", {}, token=dm_token)
check(victory["player"]["status"] in ("active", "won"), "victory gaf een onverwachte status")
check(victory["game"]["scene"]["combat"] is None, "gevecht bleef na victory staan")

# ---------------------------------------------------- effecten en status
before = ok("GET", f"/api/room/player/{player_id}", token=dm_token)["game"]["player"]
effects = ok("POST", f"/api/room/player/{player_id}/effect", {
    "effects": [
        {"type": "hp", "amount": -2},
        {"type": "gold", "amount": 25},
        {"type": "xp", "amount": 10},
        {"type": "item", "item": "toorts", "qty": 2},
        {"type": "flag", "flag": "heeft_toorts", "message": "De toorts is aangestoken."},
    ],
}, token=dm_token)
check(effects["game"]["player"]["gold"] == before["gold"] + 25, "goud-effect niet toegepast")
check(any(item["id"] == "toorts" and item["qty"] == 2 for item in effects["game"]["player"]["inventory"]),
      "voorwerp-effect niet toegepast")
check(any("toorts is aangestoken" in entry["message"] for entry in effects["game"]["log"]),
      "flag-effect met verhaalregel niet toegepast")

noted = ok("POST", f"/api/room/player/{player_id}/note", {"message": "De toorts flakkert."}, token=dm_token)
check(any(entry["message"].startswith("De toorts") for entry in noted["game"]["log"]),
      "DM-notitie staat niet in het journaal")

check(status("POST", f"/api/room/player/{player_id}/item", {"item": "bestaatniet"}, token=dm_token) == 400,
      "onbekend voorwerp wordt niet geweigerd")
with_item = ok("POST", f"/api/room/player/{player_id}/item", {"item": "dolk", "qty": 1}, token=dm_token)
check(any(item["id"] == "dolk" for item in with_item["game"]["player"]["inventory"]),
      "DM kon geen voorwerp geven")
without_item = ok("POST", f"/api/room/player/{player_id}/item", {"item": "dolk", "qty": 1, "remove": True}, token=dm_token)
check(not any(item["id"] == "dolk" for item in without_item["game"]["player"]["inventory"]),
      "DM kon geen voorwerp afnemen")

won = ok("POST", f"/api/room/player/{player_id}/status", {"status": "won"}, token=dm_token)
check(won["game"]["game"]["status"] == "won", "status won niet gezet")
check(status("POST", f"/api/room/player/{player_id}/status", {"status": "onzin"}, token=dm_token) == 400,
      "onbekende status wordt niet geweigerd")
back = ok("POST", f"/api/room/player/{player_id}/status", {"status": "active"}, token=dm_token)
check(back["game"]["game"]["status"] == "active", "status kon niet terug naar actief")

# ------------------------------------------------- solo-API bescherming
game_id = detail["game"]["game"]["id"]
check(status("GET", f"/api/game/{game_id}") == 403, "solo-API lekt een multiplayer-spel")
check(status("GET", f"/api/game/{game_id}", token=player_token) == 200,
      "speler kan zijn eigen spel niet via de solo-API lezen")
check(status("POST", f"/api/game/{game_id}/roll", token=player_token) == 403,
      "speler kan via de solo-API rollen")
check(status("POST", f"/api/game/{game_id}/roll", token=dm_token) != 403,
      "DM wordt door de solo-API geweigerd")
check(all(row["id"] != game_id for row in ok("GET", "/api/games")["games"]),
      "multiplayer-spel staat in de solo-lijst")

# ----------------------------------------------- personages door de DM
dm_room2_data = ok("POST", "/api/rooms", {
    "adventure": "demo", "title": "DM-groep", "characters": "dm",
})
dm2_token = dm_room2_data["token"]
late2 = join(dm_room2_data["room"]["code"], "Boromir")
created = ok("POST", f"/api/room/player/{late2['player']['id']}/create", {
    "name": "Boromir", "class": "krijger", "race": "dwerg",
}, token=dm2_token)
check(created["player"]["game_id"], "DM kon geen personage maken")
late_state = ok("GET", "/api/room", token=late2["token"])
check(late_state["game"] is not None, "speler ziet het door de DM gemaakte personage niet")
check(late_state["game"]["player"]["name"] == "Boromir", "personage heeft de verkeerde naam")

# ------------------------------------------------------------- opruimen
check(ok("DELETE", f"/api/room/player/{player_id}", token=dm_token)["deleted"] == player_id,
      "DM kon speler niet verwijderen")
check(ok("DELETE", "/api/room", token=dm_token)["deleted"] == code, "DM kon kamer niet verwijderen")
check(status("GET", "/api/rooms/" + code) == 404, "verwijderde kamer is nog op te vragen")
check(status("GET", "/api/room", token=player_token) == 401, "token van verwijderde speler werkt nog")

ok("DELETE", f"/api/room/player/{late2['player']['id']}", token=dm2_token)
ok("DELETE", "/api/room", token=dm2_token)

print()
if failures:
    print(f"Mislukt: {len(failures)}")
    raise SystemExit(1)
print("Multiplayer-test geslaagd.")
