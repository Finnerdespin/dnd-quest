"""Spelengine voor YAML-gedreven DnD-avonturen.

De engine kent geen database-schema voor het spel zelf: alle spelinhoud
(klassen, items, vijanden, scènes) komt uit één .yml-bestand. De huidige
spelstaat wordt als JSON in SQLite bewaard en het logboek staat in de
tabel `log`.
"""

from __future__ import annotations

import os
import random
import re
import unicodedata
from datetime import datetime, timezone

import yaml

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ADVENTURES_DIR = os.environ.get("DND_ADVENTURES") or os.path.join(BASE_DIR, "adventures")
UPLOADS_DIR = os.environ.get("DND_UPLOADS") or os.path.join(BASE_DIR, "uploads")
STATIC_ASSETS_DIR = os.path.join(BASE_DIR, "static", "assets")

STATS = ["STR", "DEX", "CON", "INT", "WIS", "CHA"]
STAT_LABELS = {
    "STR": "Kracht",
    "DEX": "Behendigheid",
    "CON": "Constitutie",
    "INT": "Intelligentie",
    "WIS": "Wijsheid",
    "CHA": "Charisma",
}

EFFECT_TYPES = {
    "gold", "hp", "max_hp", "xp", "item", "add_item", "remove_item",
    "flag", "stat", "heal_full", "log",
}


class EngineError(Exception):
    """Fout die netjes als 400 aan de client getoond kan worden."""


# --------------------------------------------------------------------------
# Hulpjes: tijd, wiskunde, dobbelstenen
# --------------------------------------------------------------------------

def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def modifier(value) -> int:
    return (int(value) - 10) // 2


def fmt_mod(value: int) -> str:
    return f"+{value}" if value >= 0 else str(value)


DICE_RE = re.compile(r"^(\d*)d(\d+)([+-]\d+)?$", re.IGNORECASE)


def roll(spec):
    """Waardeer '2d6+3' of een kaal getal. Geeft (totaal, worpen, bonus)."""
    if isinstance(spec, int):
        return spec, [], 0
    text = str(spec).strip().lower().replace(" ", "")
    match = DICE_RE.match(text)
    if not match:
        raise EngineError(f"Ongeldige dobbelsteennotatie: {spec!r}")
    count = int(match.group(1) or 1)
    sides = int(match.group(2))
    bonus = int(match.group(3) or 0)
    if not (1 <= count <= 100 and 2 <= sides <= 1000):
        raise EngineError(f"Dobbelsteen buiten bereik: {spec!r}")
    throws = [random.randint(1, sides) for _ in range(count)]
    return sum(throws) + bonus, throws, bonus


def roll_value(spec) -> int:
    return roll(spec)[0]


def roll_d20() -> int:
    return random.randint(1, 20)


def roll_stats(primary: str) -> dict:
    """Rol 4d6 (hoogste 3) en wijs het hoogste aan de primaire stat toe."""
    values = []
    for _ in range(6):
        dice = sorted((random.randint(1, 6) for _ in range(4)), reverse=True)
        values.append(sum(dice[:3]))
    values.sort(reverse=True)
    order = [primary]
    if primary != "CON":
        order.append("CON")
    for stat in STATS:
        if stat not in order:
            order.append(stat)
    return {stat: values[index] for index, stat in enumerate(order)}


def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value))
    value = value.encode("ascii", "ignore").decode("ascii").lower()
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value[:60] or "avontuur"


# --------------------------------------------------------------------------
# Avonturen inlezen en valideren
# --------------------------------------------------------------------------

def _scene_ok(scenes: dict, target, where: str, errors: list) -> None:
    if target and target not in scenes:
        errors.append(f"{where}: onbekende scène '{target}'.")


def _item_ok(items: dict, item_id, where: str, errors: list) -> None:
    if item_id and item_id not in items:
        errors.append(f"{where}: onbekend item '{item_id}'.")


def _validate_effects(effects, where, items, errors):
    if effects is None:
        return
    if not isinstance(effects, list):
        errors.append(f"{where}: 'effects' moet een lijst zijn.")
        return
    for effect in effects:
        if not isinstance(effect, dict):
            errors.append(f"{where}: elk effect moet een mapping zijn.")
            continue
        kind = effect.get("type")
        if kind not in EFFECT_TYPES:
            errors.append(f"{where}: onbekend effecttype '{kind}'.")
        if kind in ("item", "add_item", "remove_item"):
            _item_ok(items, effect.get("item") or effect.get("id"), where, errors)
        if kind == "stat" and effect.get("stat") not in STATS:
            errors.append(f"{where}: onbekende stat '{effect.get('stat')}'.")


def validate_adventure(data) -> tuple[list, list]:
    """Controleer structuur en verwijzingen. Geeft (fouten, waarschuwingen)."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(data, dict):
        return ["Het YAML-bestand moet een mapping met 'meta' en 'scenes' bevatten."], []

    meta = data.get("meta")
    if not isinstance(meta, dict):
        errors.append("'meta' ontbreekt of is geen mapping.")
        meta = {}
    if not meta.get("title"):
        errors.append("'meta.title' ontbreekt.")

    scenes = data.get("scenes")
    if not isinstance(scenes, dict) or not scenes:
        errors.append("'scenes' ontbreekt of is leeg.")
        scenes = {}

    start_scene = meta.get("start_scene") or data.get("start_scene")
    if not start_scene:
        errors.append("'meta.start_scene' ontbreekt.")
    elif start_scene not in scenes:
        errors.append(f"Startscène '{start_scene}' bestaat niet.")

    items = data.get("items") or {}
    enemies = data.get("enemies") or {}
    if not isinstance(items, dict):
        errors.append("'items' moet een mapping zijn.")
        items = {}
    if not isinstance(enemies, dict):
        errors.append("'enemies' moet een mapping zijn.")
        enemies = {}

    classes = data.get("classes") or {}
    if not isinstance(classes, dict) or not classes:
        errors.append("'classes' ontbreekt of is leeg; je hebt minstens één klasse nodig.")
        classes = {}
    for class_id, cls in classes.items():
        where = f"klasse '{class_id}'"
        if not isinstance(cls, dict):
            errors.append(f"{where}: moet een mapping zijn.")
            continue
        if not cls.get("name"):
            errors.append(f"{where}: 'name' ontbreekt.")
        if cls.get("primary") not in STATS:
            errors.append(f"{where}: 'primary' moet een van {', '.join(STATS)} zijn.")
        if not isinstance(cls.get("hit_die"), int):
            errors.append(f"{where}: 'hit_die' moet een getal zijn.")
        for item_id in cls.get("starting_items") or []:
            _item_ok(items, item_id, where, errors)

    races = data.get("races") or {}
    if races and not isinstance(races, dict):
        errors.append("'races' moet een mapping zijn.")
        races = {}
    for race_id, race in races.items():
        if not isinstance(race, dict):
            errors.append(f"ras '{race_id}': moet een mapping zijn.")
            continue
        for stat in (race.get("bonus") or {}):
            if stat not in STATS:
                errors.append(f"ras '{race_id}': onbekende stat '{stat}' in bonus.")

    for scene_id, scene in scenes.items():
        where = f"scène '{scene_id}'"
        if not isinstance(scene, dict):
            errors.append(f"{where}: moet een mapping zijn.")
            continue
        if not scene.get("text"):
            warnings.append(f"{where}: heeft geen tekst.")
        if scene.get("image") and not isinstance(scene["image"], str):
            errors.append(f"{where}: 'image' moet een bestandsnaam zijn.")

        for index, choice in enumerate(scene.get("choices") or []):
            choice_where = f"{where}, keuze {index + 1}"
            if not isinstance(choice, dict):
                errors.append(f"{choice_where}: moet een mapping zijn.")
                continue
            if not choice.get("text"):
                errors.append(f"{choice_where}: 'text' ontbreekt.")
            if choice.get("to"):
                _scene_ok(scenes, choice["to"], choice_where, errors)
            requires = choice.get("requires") or {}
            if not isinstance(requires, dict):
                errors.append(f"{choice_where}: 'requires' moet een mapping zijn.")
            elif requires.get("item"):
                _item_ok(items, requires["item"], choice_where, errors)
            _validate_effects(choice.get("effects"), choice_where, items, errors)

            check = choice.get("check")
            if check is not None:
                if not isinstance(check, dict):
                    errors.append(f"{choice_where}: 'check' moet een mapping zijn.")
                else:
                    if check.get("stat") not in STATS:
                        errors.append(f"{choice_where}: 'check.stat' is ongeldig.")
                    if not isinstance(check.get("dc"), int):
                        errors.append(f"{choice_where}: 'check.dc' moet een getal zijn.")
                    for key in ("success_to", "fail_to"):
                        _scene_ok(scenes, check.get(key), f"{choice_where} ({key})", errors)
                    _validate_effects(check.get("success_effects"), choice_where + " (succes)", items, errors)
                    _validate_effects(check.get("fail_effects"), choice_where + " (falen)", items, errors)

        for item_id in scene.get("shop") or []:
            _item_ok(items, item_id, f"{where} (winkel)", errors)

        combat = scene.get("combat")
        if combat is not None:
            if not isinstance(combat, dict):
                errors.append(f"{where}: 'combat' moet een mapping zijn.")
            else:
                entries = combat.get("enemies")
                if not entries and combat.get("enemy"):
                    entries = [combat["enemy"]]
                if not entries:
                    errors.append(f"{where}: gevecht heeft geen 'enemy' of 'enemies'.")
                for entry in entries or []:
                    enemy_id = entry if isinstance(entry, str) else (entry or {}).get("id")
                    if enemy_id not in enemies:
                        errors.append(f"{where}: onbekende vijand '{enemy_id}'.")
                for key in ("victory_to", "defeat_to", "flee_to"):
                    _scene_ok(scenes, combat.get(key), f"{where} ({key})", errors)
                rewards = combat.get("rewards") or {}
                for item_id in rewards.get("items") or []:
                    _item_ok(items, item_id, f"{where} (beloning)", errors)

        ending = scene.get("ending")
        if ending is not None and not isinstance(ending, dict):
            errors.append(f"{where}: 'ending' moet een mapping zijn.")

    for enemy_id, enemy in enemies.items():
        if not isinstance(enemy, dict):
            errors.append(f"vijand '{enemy_id}': moet een mapping zijn.")
            continue
        for loot in enemy.get("loot") or []:
            _item_ok(items, (loot or {}).get("item"), f"vijand '{enemy_id}' (loot)", errors)

    rules = data.get("rules") or {}
    thresholds = rules.get("xp_thresholds")
    if thresholds is not None:
        if not isinstance(thresholds, list) or not thresholds or thresholds[0] != 0:
            errors.append("'rules.xp_thresholds' moet een lijst met 0 als eerste waarde zijn.")
        elif any(not isinstance(value, int) for value in thresholds):
            errors.append("'rules.xp_thresholds' moet alleen getallen bevatten.")

    return errors, warnings


def _adventure_path(adventure_id: str) -> str:
    safe = os.path.basename((adventure_id or "").strip())
    if not safe or safe in (".", ".."):
        raise EngineError("Ongeldig avontuur-id.")
    candidates = [safe]
    if not safe.lower().endswith((".yml", ".yaml")):
        candidates = [safe + ".yml", safe + ".yaml"]
    for candidate in candidates:
        path = os.path.join(ADVENTURES_DIR, candidate)
        if os.path.isfile(path):
            return path
    raise EngineError("Avontuur niet gevonden.")


def load_adventure(adventure_id: str) -> dict:
    path = _adventure_path(adventure_id)
    with open(path, encoding="utf-8") as handle:
        try:
            data = yaml.safe_load(handle)
        except yaml.YAMLError as exc:
            raise EngineError(f"YAML-fout in {os.path.basename(path)}: {exc}") from exc
    errors, _warnings = validate_adventure(data)
    if errors:
        raise EngineError("Ongeldig avontuur: " + " | ".join(errors[:8]))
    data["_id"] = os.path.splitext(os.path.basename(path))[0]
    data["_file"] = os.path.basename(path)
    return data


def list_adventures() -> list[dict]:
    results = []
    if not os.path.isdir(ADVENTURES_DIR):
        return results
    for filename in sorted(os.listdir(ADVENTURES_DIR)):
        if not filename.lower().endswith((".yml", ".yaml")):
            continue
        try:
            adv = load_adventure(filename)
            results.append(adventure_summary(adv))
        except EngineError as exc:
            results.append({
                "id": os.path.splitext(filename)[0],
                "file": filename,
                "title": filename,
                "error": str(exc),
            })
    return results


def adventure_summary(adv: dict) -> dict:
    meta = adv.get("meta") or {}
    classes = adv.get("classes") or {}
    races = adv.get("races") or {}
    return {
        "id": adv.get("_id"),
        "file": adv.get("_file"),
        "title": meta.get("title", "Naamloos avontuur"),
        "subtitle": meta.get("subtitle", ""),
        "author": meta.get("author", ""),
        "description": meta.get("description", ""),
        "start_scene": meta.get("start_scene"),
        "scene_count": len(adv.get("scenes") or {}),
        "classes": [
            {
                "id": class_id,
                "name": cls.get("name", class_id),
                "description": cls.get("description", ""),
                "hit_die": cls.get("hit_die", 8),
                "primary": cls.get("primary", "STR"),
            }
            for class_id, cls in classes.items()
        ],
        "races": [
            {
                "id": race_id,
                "name": race.get("name", race_id),
                "description": race.get("description", ""),
                "bonus": race.get("bonus") or {},
            }
            for race_id, race in races.items()
        ],
    }


def install_adventure(raw: bytes, original_name: str) -> dict:
    """Valideer een geüpload .yml-bestand en zet het in de adventures-map."""
    if not raw:
        raise EngineError("Het geüploade bestand is leeg.")
    if len(raw) > 1_500_000:
        raise EngineError("Het YAML-bestand is te groot (max. 1,5 MB).")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise EngineError("Het bestand is geen geldige UTF-8-tekst.") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise EngineError(f"YAML-fout: {exc}") from exc

    errors, _warnings = validate_adventure(data)
    if errors:
        raise EngineError("Avontuur afgekeurd: " + " | ".join(errors[:8]))

    base = data.get("meta", {}).get("id") or os.path.splitext(original_name)[0] or "avontuur"
    stem = slugify(base)
    os.makedirs(ADVENTURES_DIR, exist_ok=True)
    path = os.path.join(ADVENTURES_DIR, stem + ".yml")
    counter = 2
    while os.path.exists(path):
        path = os.path.join(ADVENTURES_DIR, f"{stem}-{counter}.yml")
        counter += 1
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return load_adventure(os.path.basename(path))


# --------------------------------------------------------------------------
# Spelstaat en personage
# --------------------------------------------------------------------------

def add_item(inventory: list, item_id: str, qty: int = 1) -> None:
    qty = int(qty)
    if qty <= 0:
        return
    for entry in inventory:
        if entry["id"] == item_id:
            entry["qty"] += qty
            return
    inventory.append({"id": item_id, "qty": qty})


def remove_item(inventory: list, item_id: str, qty: int = 1) -> bool:
    for entry in list(inventory):
        if entry["id"] == item_id:
            entry["qty"] -= int(qty)
            if entry["qty"] <= 0:
                inventory.remove(entry)
            return True
    return False


def item_qty(inventory: list, item_id: str) -> int:
    for entry in inventory:
        if entry["id"] == item_id:
            return entry["qty"]
    return 0


def item_name(adv: dict, item_id: str) -> str:
    return (adv.get("items") or {}).get(item_id, {}).get("name", item_id)


def new_game(adv: dict, name: str, class_id: str, race_id: str) -> dict:
    classes = adv.get("classes") or {}
    races = adv.get("races") or {}
    if class_id not in classes:
        raise EngineError("Onbekende klasse.")
    if races and race_id not in races:
        raise EngineError("Onbekend ras.")

    cls = classes[class_id]
    race = races.get(race_id, {})
    name = (name or "").strip()[:40] or "Avonturier"

    stats = roll_stats(cls.get("primary", "STR"))
    for stat, bonus in (race.get("bonus") or {}).items():
        if stat in stats:
            stats[stat] = max(1, min(20, stats[stat] + int(bonus)))

    hit_die = int(cls.get("hit_die", 8))
    max_hp = max(1, hit_die + modifier(stats["CON"]))
    inventory: list = []
    for item_id in cls.get("starting_items") or []:
        add_item(inventory, item_id, 1)

    player = {
        "name": name,
        "class": class_id,
        "race": race_id or None,
        "stats": stats,
        "level": 1,
        "xp": 0,
        "hp": max_hp,
        "max_hp": max_hp,
        "gold": int(cls.get("starting_gold", 0)),
        "inventory": inventory,
        "weapon": None,
        "armor": None,
        "flags": {},
        "hit_die": hit_die,
    }

    items = adv.get("items") or {}
    for entry in inventory:
        definition = items.get(entry["id"], {})
        if definition.get("type") == "weapon" and not player["weapon"]:
            player["weapon"] = entry["id"]
        if definition.get("type") == "armor" and not player["armor"]:
            player["armor"] = entry["id"]

    return {
        "scene": None,
        "status": "active",
        "turn": 0,
        "player": player,
        "combat": None,
        "pending": None,
        "cleared": [],
    }


def prof_bonus(adv: dict) -> int:
    return int((adv.get("rules") or {}).get("proficiency_bonus", 2))


def player_ac(adv: dict, player: dict) -> int:
    dex = modifier(player["stats"].get("DEX", 10))
    armor = (adv.get("items") or {}).get(player.get("armor") or "", {})
    if armor:
        dex = min(dex, int(armor.get("max_dex", 99)))
        return 10 + dex + int(armor.get("ac_bonus", 0))
    return 10 + dex


def attack_profile(adv: dict, player: dict) -> dict:
    cls = (adv.get("classes") or {}).get(player.get("class"), {})
    items = adv.get("items") or {}
    weapon_id = player.get("weapon")
    weapon = items.get(weapon_id or "", {})
    if weapon.get("type") != "weapon":
        weapon = {}
        weapon_id = None
        for entry in player["inventory"]:
            candidate = items.get(entry["id"], {})
            if candidate.get("type") == "weapon":
                weapon = candidate
                weapon_id = entry["id"]
                break

    primary = cls.get("primary", "STR")
    if weapon:
        stat = weapon.get("stat") or primary
        if weapon.get("finesse"):
            if modifier(player["stats"].get("DEX", 10)) >= modifier(player["stats"].get(stat, 10)):
                stat = "DEX"
        weapon_bonus = int(weapon.get("attack_bonus", 0))
        damage = weapon.get("damage", "1d2")
    else:
        stat = primary
        weapon_bonus = 0
        damage = "1d2"

    proficiencies = cls.get("proficiencies") or [primary]
    stat_mod = modifier(player["stats"].get(stat, 10))
    bonus = stat_mod + (prof_bonus(adv) if stat in proficiencies else 0) + weapon_bonus
    return {
        "weapon_id": weapon_id,
        "weapon_name": weapon.get("name", "Blote vuisten"),
        "stat": stat,
        "mod": stat_mod,
        "bonus": bonus,
        "damage": damage,
        "damage_bonus": stat_mod,
    }


def xp_thresholds(adv: dict) -> list[int]:
    thresholds = (adv.get("rules") or {}).get("xp_thresholds")
    return thresholds or [0, 100, 300, 600, 1000]


def award_xp(db, game_id: str, adv: dict, player: dict, amount: int) -> None:
    amount = int(amount)
    if amount <= 0:
        return
    player["xp"] = player["xp"] + amount
    log(db, game_id, f"+{amount} XP.", "xp")
    thresholds = xp_thresholds(adv)
    while player["level"] < len(thresholds) and player["xp"] >= thresholds[player["level"]]:
        player["level"] += 1
        gain = max(1, player["hit_die"] // 2 + 1 + modifier(player["stats"].get("CON", 10)))
        player["max_hp"] += gain
        player["hp"] += gain
        log(db, game_id, f"Niveau {player['level']} bereikt! +{gain} max. HP.", "level")


# --------------------------------------------------------------------------
# Logboek
# --------------------------------------------------------------------------

def log(db, game_id: str, message: str, kind: str = "info") -> None:
    db.execute(
        "INSERT INTO log (game_id, created_at, kind, message) VALUES (?, ?, ?, ?)",
        (game_id, utcnow(), kind, str(message)[:2000]),
    )


def fetch_log(db, game_id: str, limit: int = 80) -> list[dict]:
    rows = db.execute(
        "SELECT created_at, kind, message FROM log WHERE game_id = ? ORDER BY id DESC LIMIT ?",
        (game_id, limit),
    ).fetchall()
    return [dict(row) for row in reversed(rows)]


# --------------------------------------------------------------------------
# Scènes, eisen en effecten
# --------------------------------------------------------------------------

def render_text(text, adv: dict, player: dict) -> str:
    if not text:
        return ""
    cls = (adv.get("classes") or {}).get(player.get("class"), {})
    race = (adv.get("races") or {}).get(player.get("race") or "", {})
    values = {
        "name": player["name"],
        "gold": player["gold"],
        "hp": player["hp"],
        "max_hp": player["max_hp"],
        "level": player["level"],
        "class": cls.get("name", player.get("class", "")),
        "race": race.get("name", ""),
    }
    result = str(text)
    for key, value in values.items():
        result = result.replace("{" + key + "}", str(value))
    return result


def check_requirements(adv: dict, player: dict, requires) -> tuple[bool, str]:
    if not requires:
        return True, ""
    reason = requires.get("reason")
    if requires.get("gold") is not None and player["gold"] < int(requires["gold"]):
        return False, reason or f"Je hebt {requires['gold']} goudstukken nodig."
    if requires.get("level") and player["level"] < int(requires["level"]):
        return False, reason or f"Je hebt niveau {requires['level']} nodig."
    if requires.get("item") and item_qty(player["inventory"], requires["item"]) <= 0:
        return False, reason or f"Je hebt {item_name(adv, requires['item'])} nodig."
    if requires.get("flag") and not player["flags"].get(requires["flag"]):
        return False, reason or "Je mist nog een aanwijzing."
    if requires.get("not_flag") and player["flags"].get(requires["not_flag"]):
        return False, reason or "Dat heb je al gedaan."
    stat_requirements = requires.get("stat")
    if isinstance(stat_requirements, dict):
        for stat, minimum in stat_requirements.items():
            if player["stats"].get(stat, 0) < int(minimum):
                return False, reason or f"Je {STAT_LABELS.get(stat, stat)} is te laag."
    return True, ""


def check_death(db, game_id: str, state: dict) -> None:
    if state["player"]["hp"] <= 0 and state["status"] == "active":
        state["status"] = "dead"
        state["combat"] = None
        state["pending"] = None
        log(db, game_id, "Je zakt in elkaar. Het avontuur eindigt hier.", "danger")


def apply_effects(db, game_id: str, adv: dict, state: dict, effects) -> None:
    player = state["player"]
    items = adv.get("items") or {}
    for effect in effects or []:
        kind = effect.get("type")
        if kind == "gold":
            amount = int(effect.get("amount", 0))
            player["gold"] = max(0, player["gold"] + amount)
            if amount:
                log(db, game_id, f"{'+' if amount > 0 else ''}{amount} goudstukken.", "loot" if amount > 0 else "info")
        elif kind == "hp":
            amount = int(effect.get("amount", 0))
            before = player["hp"]
            player["hp"] = max(0, min(player["max_hp"], player["hp"] + amount))
            difference = player["hp"] - before
            if difference > 0:
                log(db, game_id, f"Je herstelt {difference} HP ({player['hp']}/{player['max_hp']}).", "heal")
            elif difference < 0:
                log(db, game_id, f"Je verliest {-difference} HP ({player['hp']}/{player['max_hp']}).", "danger")
        elif kind == "max_hp":
            amount = int(effect.get("amount", 0))
            player["max_hp"] = max(1, player["max_hp"] + amount)
            player["hp"] = min(player["hp"], player["max_hp"])
            log(db, game_id, f"Maximale HP {'+' if amount >= 0 else ''}{amount}.", "heal")
        elif kind == "xp":
            award_xp(db, game_id, adv, player, int(effect.get("amount", 0)))
        elif kind in ("item", "add_item"):
            item_id = effect.get("item") or effect.get("id")
            qty = int(effect.get("qty", 1))
            add_item(player["inventory"], item_id, qty)
            log(db, game_id, f"Ontvangen: {item_name(adv, item_id)}" + (f" ×{qty}" if qty > 1 else "") + ".", "loot")
        elif kind == "remove_item":
            item_id = effect.get("item") or effect.get("id")
            qty = int(effect.get("qty", 1))
            remove_item(player["inventory"], item_id, qty)
            log(db, game_id, f"Kwijtgeraakt: {item_name(adv, item_id)} ×{qty}.", "info")
        elif kind == "flag":
            flag = effect.get("flag")
            if flag:
                player["flags"][flag] = effect.get("value", True)
                if effect.get("message"):
                    log(db, game_id, render_text(effect["message"], adv, player), "story")
        elif kind == "stat":
            stat = effect.get("stat")
            if stat in STATS:
                amount = int(effect.get("amount", 0))
                player["stats"][stat] = max(1, min(30, player["stats"].get(stat, 10) + amount))
                log(db, game_id, f"{STAT_LABELS.get(stat, stat)} {'+' if amount >= 0 else ''}{amount}.", "level")
        elif kind == "heal_full":
            player["hp"] = player["max_hp"]
            log(db, game_id, "Je bent volledig hersteld.", "heal")
        elif kind == "log":
            log(db, game_id, render_text(effect.get("message", ""), adv, player), effect.get("kind", "story"))
    check_death(db, game_id, state)


def enter_scene(db, game_id: str, adv: dict, state: dict, scene_id: str, _depth: int = 0) -> None:
    scenes = adv.get("scenes") or {}
    if scene_id not in scenes:
        raise EngineError(f"Scène '{scene_id}' bestaat niet.")
    previous = state.get("scene")
    scene = scenes[scene_id]
    state["scene"] = scene_id
    state["pending"] = None
    state["turn"] = int(state.get("turn", 0)) + 1

    ending = scene.get("ending")
    if ending:
        state["status"] = "won" if ending.get("type") == "victory" else "dead"
    else:
        state["status"] = "active"

    if scene_id != previous:
        log(db, game_id, scene.get("title") or scene_id, "scene")

    # Een gevechtsscène die al gewonnen is, niet opnieuw als leeg speelveld
    # tonen: stuur door naar de echte vervolgscène. Zo blijft een dood spoor
    # uit als een keuze terugleidt naar een verslagen vijand.
    if scene.get("combat") and scene_id in state.get("cleared", []):
        target = (scene.get("combat") or {}).get("victory_to")
        if target and target != scene_id and target in scenes and _depth < 5:
            enter_scene(db, game_id, adv, state, target, _depth=_depth + 1)
            return

    if scene.get("combat") and scene_id not in state.get("cleared", []) and not state.get("combat"):
        start_combat(db, game_id, adv, state, scene_id)


# --------------------------------------------------------------------------
# Gevecht
# --------------------------------------------------------------------------

def _combat_entries(combat: dict) -> list:
    entries = combat.get("enemies")
    if not entries and combat.get("enemy"):
        entries = [combat["enemy"]]
    return entries or []


def start_combat(db, game_id: str, adv: dict, state: dict, scene_id: str) -> None:
    config = (adv["scenes"][scene_id].get("combat") or {})
    enemies = []
    for entry in _combat_entries(config):
        if isinstance(entry, str):
            enemy_id, count = entry, 1
        else:
            enemy_id, count = (entry or {}).get("id"), int((entry or {}).get("count", 1))
        template = (adv.get("enemies") or {}).get(enemy_id)
        if not template:
            raise EngineError(f"Vijand '{enemy_id}' bestaat niet.")
        base_name = template.get("name", enemy_id)
        for index in range(max(1, count)):
            name = base_name if count == 1 else f"{base_name} {index + 1}"
            enemies.append({
                "name": name,
                "hp": int(template.get("hp", 1)),
                "max_hp": int(template.get("hp", 1)),
                "ac": int(template.get("ac", 10)),
                "attack_bonus": int(template.get("attack_bonus", 0)),
                "damage": template.get("damage", "1d4"),
                "xp": int(template.get("xp", 0)),
                "loot": template.get("loot") or [],
                "alive": True,
            })
    if not enemies:
        raise EngineError("Dit gevecht heeft geen vijanden.")
    state["combat"] = {
        "scene": scene_id,
        "round": 1,
        "enemies": enemies,
        "flee_to": config.get("flee_to"),
        "flee_dc": int(config.get("flee_dc", 12)),
        "victory_to": config.get("victory_to"),
        "defeat_to": config.get("defeat_to"),
        "rewards": config.get("rewards") or {},
        "xp": int(config.get("xp", 0)),
    }
    log(db, game_id, "⚔ Gevecht: " + ", ".join(enemy["name"] for enemy in enemies) + ".", "combat")


def _grant_loot(db, game_id: str, adv: dict, state: dict, combat: dict) -> None:
    player = state["player"]
    total_xp = int(combat.get("xp", 0))
    for enemy in combat["enemies"]:
        total_xp += int(enemy.get("xp", 0))
        for loot in enemy.get("loot") or []:
            chance = float(loot.get("chance", 1))
            if random.random() > chance:
                continue
            if loot.get("item"):
                qty = int(loot.get("qty", 1))
                add_item(player["inventory"], loot["item"], qty)
                log(db, game_id, f"Buit: {item_name(adv, loot['item'])} ×{qty}.", "loot")
            if loot.get("gold"):
                amount = abs(roll_value(loot["gold"]))
                player["gold"] += amount
                log(db, game_id, f"Buit: {amount} goudstukken.", "loot")

    rewards = combat.get("rewards") or {}
    if rewards.get("gold"):
        amount = abs(roll_value(rewards["gold"]))
        player["gold"] += amount
        log(db, game_id, f"Beloning: {amount} goudstukken.", "loot")
    for item_id in rewards.get("items") or []:
        add_item(player["inventory"], item_id, 1)
        log(db, game_id, f"Beloning: {item_name(adv, item_id)}.", "loot")
    if total_xp:
        award_xp(db, game_id, adv, player, total_xp)


def _victory(db, game_id: str, adv: dict, state: dict) -> None:
    combat = state.get("combat") or {}
    scene_id = combat.get("scene")
    _grant_loot(db, game_id, adv, state, combat)
    if scene_id and scene_id not in state.setdefault("cleared", []):
        state["cleared"].append(scene_id)
    state["combat"] = None
    state["pending"] = None
    log(db, game_id, "✦ Het gevecht is gewonnen.", "victory")
    target = combat.get("victory_to")
    if target:
        enter_scene(db, game_id, adv, state, target)


def _defeat(db, game_id: str, adv: dict, state: dict) -> None:
    combat = state.get("combat") or {}
    state["player"]["hp"] = 0
    state["combat"] = None
    state["pending"] = None
    state["status"] = "dead"
    log(db, game_id, "💀 Je valt bewusteloos neer. Het avontuur eindigt hier.", "danger")
    target = combat.get("defeat_to")
    if target and target in (adv.get("scenes") or {}):
        state["scene"] = target
        log(db, game_id, (adv["scenes"][target].get("title") or target), "scene")
        ending = adv["scenes"][target].get("ending") or {}
        if ending.get("type") == "victory":
            state["status"] = "won"


def _enemies_attack(db, game_id: str, adv: dict, state: dict) -> None:
    combat = state.get("combat")
    if not combat:
        return
    player = state["player"]
    ac = player_ac(adv, player)
    for enemy in combat["enemies"]:
        if not enemy.get("alive", True):
            continue
        d20 = roll_d20()
        total = d20 + int(enemy.get("attack_bonus", 0))
        hit = d20 == 20 or (d20 != 1 and total >= ac)
        if hit:
            damage = max(1, roll_value(enemy.get("damage", "1d4")))
            player["hp"] = max(0, player["hp"] - damage)
            log(
                db, game_id,
                f"🩸 {enemy['name']} raakt je ({d20}{fmt_mod(int(enemy.get('attack_bonus', 0)))} = {total} vs AC {ac}) "
                f"voor {damage} schade. HP {player['hp']}/{player['max_hp']}.",
                "danger",
            )
        else:
            log(db, game_id, f"{enemy['name']} mist je ({d20}{fmt_mod(int(enemy.get('attack_bonus', 0)))} = {total} vs AC {ac}).", "combat")
        if player["hp"] <= 0:
            break
    if player["hp"] <= 0:
        _defeat(db, game_id, adv, state)


def player_attack(db, game_id: str, adv: dict, state: dict, target_index: int) -> dict:
    combat = state.get("combat")
    if not combat:
        raise EngineError("Je bent niet in gevecht.")
    try:
        target_index = int(target_index)
    except (TypeError, ValueError):
        raise EngineError("Ongeldig doelwit.")
    if target_index < 0 or target_index >= len(combat["enemies"]):
        raise EngineError("Ongeldig doelwit.")
    enemy = combat["enemies"][target_index]
    if not enemy.get("alive", True):
        raise EngineError("Dat doelwit is al verslagen.")

    profile = attack_profile(adv, state["player"])
    d20 = roll_d20()
    critical = d20 == 20
    fumble = d20 == 1
    total = d20 + profile["bonus"]
    hit = critical or (not fumble and total >= enemy["ac"])
    result = {
        "kind": "attack",
        "dice": [d20],
        "bonus": profile["bonus"],
        "total": total,
        "dc": enemy["ac"],
        "success": hit,
        "critical": critical,
        "label": f"Aanval op {enemy['name']}",
    }

    if hit:
        damage, _throws, _bonus = roll(profile["damage"])
        if critical:
            damage += roll(profile["damage"])[0]
        damage = max(1, damage + profile["damage_bonus"])
        enemy["hp"] = max(0, enemy["hp"] - damage)
        log(
            db, game_id,
            f"🎲 Aanval {d20}{fmt_mod(profile['bonus'])} = {total} vs AC {enemy['ac']} — "
            f"{'kritiek! ' if critical else ''}raak voor {damage} schade "
            f"({enemy['name']}: {enemy['hp']}/{enemy['max_hp']} HP).",
            "victory" if critical else "combat",
        )
        result["damage"] = damage
        if enemy["hp"] <= 0:
            enemy["alive"] = False
            log(db, game_id, f"☠ {enemy['name']} is verslagen.", "victory")
    else:
        log(
            db, game_id,
            f"🎲 Aanval {d20}{fmt_mod(profile['bonus'])} = {total} vs AC {enemy['ac']} — mis.",
            "combat",
        )

    if all(not enemy.get("alive", True) for enemy in combat["enemies"]):
        _victory(db, game_id, adv, state)
    else:
        _enemies_attack(db, game_id, adv, state)
    combat_after = state.get("combat")
    if combat_after:
        combat_after["round"] = int(combat_after.get("round", 1)) + 1
    _record_roll(state, result)
    return result


def flee(db, game_id: str, adv: dict, state: dict) -> dict:
    combat = state.get("combat")
    if not combat:
        raise EngineError("Je bent niet in gevecht.")
    profile = attack_profile(adv, state["player"])
    dex_mod = modifier(state["player"]["stats"].get("DEX", 10))
    cls = (adv.get("classes") or {}).get(state["player"].get("class"), {})
    bonus = dex_mod + (prof_bonus(adv) if "DEX" in (cls.get("proficiencies") or []) else 0)
    d20 = roll_d20()
    total = d20 + bonus
    success = d20 == 20 or (d20 != 1 and total >= combat.get("flee_dc", 12))
    result = {
        "kind": "flee",
        "dice": [d20],
        "bonus": bonus,
        "total": total,
        "dc": combat.get("flee_dc", 12),
        "success": success,
        "label": "Vluchten",
    }
    if success:
        target = combat.get("flee_to")
        state["combat"] = None
        state["pending"] = None
        log(db, game_id, f"🎲 Vluchten: {d20}{fmt_mod(bonus)} = {total} vs DC {result['dc']} — je weet te ontsnappen.", "scroll")
        if target:
            enter_scene(db, game_id, adv, state, target)
    else:
        log(db, game_id, f"🎲 Vluchten: {d20}{fmt_mod(bonus)} = {total} vs DC {result['dc']} — mislukt!", "danger")
        _enemies_attack(db, game_id, adv, state)
    _record_roll(state, result)
    return result


# --------------------------------------------------------------------------
# Speleracties
# --------------------------------------------------------------------------

def choose(db, game_id: str, adv: dict, state: dict, index: int) -> None:
    if state.get("status") != "active":
        raise EngineError("Dit avontuur is al afgelopen.")
    if state.get("combat"):
        raise EngineError("Je bent in gevecht; versla je vijanden eerst.")
    if state.get("pending"):
        raise EngineError("Dobbel eerst de openstaande controle.")
    scene = (adv.get("scenes") or {}).get(state["scene"], {})
    choices = scene.get("choices") or []
    try:
        index = int(index)
    except (TypeError, ValueError):
        raise EngineError("Ongeldige keuze.")
    if index < 0 or index >= len(choices):
        raise EngineError("Ongeldige keuze.")
    choice = choices[index]

    available, reason = check_requirements(adv, state["player"], choice.get("requires"))
    if not available:
        raise EngineError(reason or "Deze keuze is niet beschikbaar.")

    check = choice.get("check")
    if check:
        dc = int(check["dc"])
        stat = check["stat"]
        label = check.get("label") or f"{STAT_LABELS[stat]}-controle (DC {dc})"
        state["pending"] = {
            "stat": stat,
            "dc": dc,
            "label": label,
            "success_to": check.get("success_to"),
            "fail_to": check.get("fail_to"),
            "success_effects": check.get("success_effects") or [],
            "fail_effects": check.get("fail_effects") or [],
        }
        log(db, game_id, f"🎲 {label} — dobbel om te zien hoe het afloopt.", "check")
        return

    apply_effects(db, game_id, adv, state, choice.get("effects"))
    if state.get("status") != "active":
        return
    target = choice.get("to")
    if target:
        enter_scene(db, game_id, adv, state, target)
    else:
        state["turn"] = int(state.get("turn", 0)) + 1


def roll_check(db, game_id: str, adv: dict, state: dict) -> dict:
    pending = state.get("pending")
    if not pending:
        raise EngineError("Er staat geen controle open.")
    player = state["player"]
    cls = (adv.get("classes") or {}).get(player.get("class"), {})
    stat = pending["stat"]
    bonus = modifier(player["stats"].get(stat, 10))
    if stat in (cls.get("proficiencies") or []):
        bonus += prof_bonus(adv)
    d20 = roll_d20()
    total = d20 + bonus
    success = d20 == 20 or (d20 != 1 and total >= pending["dc"])
    result = {
        "kind": "check",
        "dice": [d20],
        "bonus": bonus,
        "total": total,
        "dc": pending["dc"],
        "success": success,
        "label": pending["label"],
    }
    log(
        db, game_id,
        f"🎲 {pending['label']}: {d20}{fmt_mod(bonus)} = {total} vs DC {pending['dc']} — "
        f"{'geslaagd' if success else 'mislukt'}.",
        "victory" if success else "danger",
    )
    state["pending"] = None
    apply_effects(db, game_id, adv, state, pending.get("success_effects") if success else pending.get("fail_effects"))
    if state.get("status") == "active":
        target = pending.get("success_to") if success else pending.get("fail_to")
        if target:
            enter_scene(db, game_id, adv, state, target)
        else:
            state["turn"] = int(state.get("turn", 0)) + 1
    _record_roll(state, result)
    return result


def use_item(db, game_id: str, adv: dict, state: dict, item_id: str) -> None:
    if state.get("status") != "active":
        raise EngineError("Dit avontuur is al afgelopen.")
    definition = (adv.get("items") or {}).get(item_id)
    if not definition:
        raise EngineError("Onbekend voorwerp.")
    if item_qty(state["player"]["inventory"], item_id) <= 0:
        raise EngineError("Je bezit dit voorwerp niet.")
    if definition.get("type") != "consumable":
        raise EngineError("Dit voorwerp kun je niet gebruiken.")
    if not definition.get("heal"):
        raise EngineError("Dit voorwerp heeft geen effect.")

    heal = max(1, roll_value(definition["heal"]))
    player = state["player"]
    before = player["hp"]
    player["hp"] = min(player["max_hp"], player["hp"] + heal)
    remove_item(player["inventory"], item_id, 1)
    log(
        db, game_id,
        f"Je gebruikt {definition.get('name', item_id)} en herstelt {player['hp'] - before} HP "
        f"({player['hp']}/{player['max_hp']}).",
        "heal",
    )
    if state.get("combat"):
        _enemies_attack(db, game_id, adv, state)


def equip_item(db, game_id: str, adv: dict, state: dict, item_id: str) -> None:
    definition = (adv.get("items") or {}).get(item_id)
    if not definition:
        raise EngineError("Onbekend voorwerp.")
    if item_qty(state["player"]["inventory"], item_id) <= 0:
        raise EngineError("Je bezit dit voorwerp niet.")
    kind = definition.get("type")
    if kind == "weapon":
        state["player"]["weapon"] = item_id
    elif kind == "armor":
        state["player"]["armor"] = item_id
    else:
        raise EngineError("Dit voorwerp kun je niet uitrusten.")
    log(db, game_id, f"Uitgerust: {definition.get('name', item_id)}.", "info")


def buy_item(db, game_id: str, adv: dict, state: dict, item_id: str) -> None:
    scene = (adv.get("scenes") or {}).get(state["scene"], {})
    if item_id not in (scene.get("shop") or []):
        raise EngineError("Dit voorwerp is hier niet te koop.")
    definition = (adv.get("items") or {}).get(item_id)
    if not definition:
        raise EngineError("Onbekend voorwerp.")
    price = int(definition.get("price", 0))
    player = state["player"]
    if player["gold"] < price:
        raise EngineError("Je hebt niet genoeg goudstukken.")
    player["gold"] -= price
    add_item(player["inventory"], item_id, 1)
    log(db, game_id, f"Je koopt {definition.get('name', item_id)} voor {price} goudstukken.", "loot")


# --------------------------------------------------------------------------
# DM-besturing (multiplayer)
#
# De DM beslist welke scène een speler ziet, welke controle er gerold wordt
# en hoe een gevecht afloopt. Deze functies doen exact hetzelfde als de
# speleracties hierboven, maar zonder de aanname dat de speler zelf klikt.
# --------------------------------------------------------------------------

def _record_roll(state: dict, result: dict) -> None:
    """Bewaar de laatste worp in de spelstaat zodat elke client hem ziet."""
    state["roll_seq"] = int(state.get("roll_seq", 0)) + 1
    payload = dict(result)
    payload["seq"] = state["roll_seq"]
    payload["at"] = utcnow()
    state["last_roll"] = payload


def _scene_exists(adv: dict, scene_id: str) -> bool:
    return bool(scene_id) and scene_id in (adv.get("scenes") or {})


def dm_enter_scene(db, game_id: str, adv: dict, state: dict, scene_id: str) -> None:
    if not _scene_exists(adv, scene_id):
        raise EngineError(f"Scène '{scene_id}' bestaat niet.")
    state["combat"] = None
    state["pending"] = None
    state["status"] = "active"
    # Een door de DM gekozen gevechtsscène begint opnieuw, ook als hij eerder
    # gewonnen is. Zo kan de DM een scène bewust herhalen.
    if scene_id in state.get("cleared", []):
        state["cleared"].remove(scene_id)
    log(db, game_id, f"De DM neemt je mee naar: {(adv['scenes'][scene_id].get('title') or scene_id)}.", "story")
    enter_scene(db, game_id, adv, state, scene_id)


def dm_choose(db, game_id: str, adv: dict, state: dict, index: int) -> None:
    if state.get("status") != "active":
        state["status"] = "active"
    choose(db, game_id, adv, state, index)


def dm_set_check(db, game_id: str, adv: dict, state: dict, config: dict) -> None:
    if state.get("combat"):
        raise EngineError("Er is nog een gevecht bezig.")
    stat = str(config.get("stat") or "").upper()
    if stat not in STATS:
        raise EngineError("Onbekende eigenschap.")
    try:
        dc = int(config.get("dc"))
    except (TypeError, ValueError):
        raise EngineError("Ongeldige DC.")
    if dc < 1 or dc > 40:
        raise EngineError("De DC moet tussen 1 en 40 liggen.")
    success_to = config.get("success_to") or None
    fail_to = config.get("fail_to") or None
    for target in (success_to, fail_to):
        if target and not _scene_exists(adv, target):
            raise EngineError(f"Scène '{target}' bestaat niet.")
    label = str(config.get("label") or "").strip()[:120] or f"{STAT_LABELS[stat]}-controle (DC {dc})"
    state["pending"] = {
        "stat": stat,
        "dc": dc,
        "label": label,
        "success_to": success_to,
        "fail_to": fail_to,
        "success_effects": config.get("success_effects") or [],
        "fail_effects": config.get("fail_effects") or [],
    }
    state["status"] = "active"
    log(db, game_id, f"🎲 {label} — de DM zet een controle klaar.", "check")


def dm_force_check(db, game_id: str, adv: dict, state: dict, success: bool) -> dict:
    pending = state.get("pending")
    if not pending:
        raise EngineError("Er staat geen controle open.")
    success = bool(success)
    result = {
        "kind": "check",
        "dice": [],
        "bonus": 0,
        "total": pending["dc"] if success else max(0, pending["dc"] - 1),
        "dc": pending["dc"],
        "success": success,
        "forced": True,
        "label": pending["label"],
    }
    log(
        db, game_id,
        f"🎲 {pending['label']}: de DM beslist — {'geslaagd' if success else 'mislukt'}.",
        "victory" if success else "danger",
    )
    state["pending"] = None
    apply_effects(db, game_id, adv, state, pending.get("success_effects") if success else pending.get("fail_effects"))
    if state.get("status") == "active":
        target = pending.get("success_to") if success else pending.get("fail_to")
        if target:
            enter_scene(db, game_id, adv, state, target)
        else:
            state["turn"] = int(state.get("turn", 0)) + 1
    _record_roll(state, result)
    return result


def dm_start_combat(db, game_id: str, adv: dict, state: dict, scene_id: str | None = None) -> None:
    if state.get("combat"):
        raise EngineError("Er is nog een gevecht bezig.")
    scene_id = scene_id or state.get("scene")
    scene = (adv.get("scenes") or {}).get(scene_id) or {}
    if not scene.get("combat"):
        raise EngineError("Deze scène heeft geen gevecht.")
    state["status"] = "active"
    state["pending"] = None
    state["combat"] = None
    if scene_id in state.get("cleared", []):
        state["cleared"].remove(scene_id)
    if state.get("scene") != scene_id:
        state["scene"] = scene_id
        log(db, game_id, scene.get("title") or scene_id, "scene")
    start_combat(db, game_id, adv, state, scene_id)


def dm_victory(db, game_id: str, adv: dict, state: dict) -> None:
    if state.get("combat"):
        _victory(db, game_id, adv, state)
        return
    state["status"] = "won"
    state["pending"] = None
    log(db, game_id, "✦ De DM verklaart het avontuur gewonnen.", "victory")


def dm_defeat(db, game_id: str, adv: dict, state: dict) -> None:
    if state.get("combat"):
        _defeat(db, game_id, adv, state)
        return
    state["player"]["hp"] = 0
    state["status"] = "dead"
    state["pending"] = None
    log(db, game_id, "💀 De DM verklaart het avontuur verloren.", "danger")


def dm_apply_effects(db, game_id: str, adv: dict, state: dict, effects) -> None:
    if not isinstance(effects, list):
        raise EngineError("Ongeldige effecten.")
    apply_effects(db, game_id, adv, state, effects)


def dm_set_status(db, game_id: str, adv: dict, state: dict, status: str) -> None:
    if status not in ("active", "won", "dead"):
        raise EngineError("Onbekende status.")
    if status == "dead":
        state["player"]["hp"] = 0
    state["status"] = status
    if status != "active":
        state["combat"] = None
        state["pending"] = None
    log(
        db, game_id,
        {"active": "De DM zet het avontuur weer op actief.",
         "won": "✦ De DM verklaart het avontuur gewonnen.",
         "dead": "💀 De DM verklaart het avontuur verloren."}[status],
        {"active": "story", "won": "victory", "dead": "danger"}[status],
    )


def dm_item(db, game_id: str, adv: dict, state: dict, item_id: str, qty: int = 1, remove: bool = False) -> None:
    if item_id not in (adv.get("items") or {}):
        raise EngineError("Onbekend voorwerp.")
    qty = max(1, int(qty))
    if remove:
        remove_item(state["player"]["inventory"], item_id, qty)
        log(db, game_id, f"De DM neemt weg: {item_name(adv, item_id)} ×{qty}.", "info")
    else:
        add_item(state["player"]["inventory"], item_id, qty)
        log(db, game_id, f"De DM geeft: {item_name(adv, item_id)} ×{qty}.", "loot")


def dm_note(db, game_id: str, adv: dict, state: dict, message: str) -> None:
    message = (message or "").strip()
    if not message:
        raise EngineError("Lege notitie.")
    log(db, game_id, render_text(message, adv, state["player"]), "story")


# --------------------------------------------------------------------------
# Serialisatie voor de frontend
# --------------------------------------------------------------------------

def resolve_asset(filename: str) -> str | None:
    if not filename:
        return None
    name = os.path.basename(filename)
    if os.path.isfile(os.path.join(UPLOADS_DIR, name)):
        return f"/uploads/{name}"
    if os.path.isfile(os.path.join(STATIC_ASSETS_DIR, name)):
        return f"/static/assets/{name}"
    return None


def serialize(db, game_id: str, adv: dict, state: dict) -> dict:
    meta = adv.get("meta") or {}
    scenes = adv.get("scenes") or {}
    items = adv.get("items") or {}
    player = state["player"]
    scene = scenes.get(state.get("scene")) or {}
    profile = attack_profile(adv, player)
    ac = player_ac(adv, player)
    cls = (adv.get("classes") or {}).get(player.get("class"), {})

    inventory = []
    for entry in player["inventory"]:
        definition = items.get(entry["id"], {})
        inventory.append({
            "id": entry["id"],
            "name": definition.get("name", entry["id"]),
            "type": definition.get("type", "misc"),
            "qty": entry["qty"],
            "description": definition.get("description", ""),
            "price": definition.get("price", 0),
            "equipped": entry["id"] in (player.get("weapon"), player.get("armor")),
            "usable": definition.get("type") == "consumable" and bool(definition.get("heal")),
            "equippable": definition.get("type") in ("weapon", "armor"),
        })
    inventory.sort(key=lambda row: (not row["equipped"], row["type"] != "weapon", row["name"].lower()))

    thresholds = xp_thresholds(adv)
    level = player["level"]
    xp_floor = thresholds[level - 1] if level - 1 < len(thresholds) else thresholds[-1]
    xp_next = thresholds[level] if level < len(thresholds) else None
    if xp_next and xp_next > xp_floor:
        xp_progress = max(0, min(100, round((player["xp"] - xp_floor) * 100 / (xp_next - xp_floor))))
    else:
        xp_progress = 100

    choices = []
    for index, choice in enumerate(scene.get("choices") or []):
        available, reason = check_requirements(adv, player, choice.get("requires"))
        row = {
            "index": index,
            "text": render_text(choice.get("text", ""), adv, player),
            "available": available,
            "reason": reason,
        }
        if choice.get("check"):
            check = choice["check"]
            row["check"] = {
                "stat": check["stat"],
                "dc": check["dc"],
                "label": check.get("label") or f"{STAT_LABELS.get(check['stat'], check['stat'])} DC {check['dc']}",
            }
        choices.append(row)

    shop = []
    for item_id in scene.get("shop") or []:
        definition = items.get(item_id, {})
        price = int(definition.get("price", 0))
        shop.append({
            "id": item_id,
            "name": definition.get("name", item_id),
            "description": definition.get("description", ""),
            "price": price,
            "type": definition.get("type", "misc"),
            "affordable": player["gold"] >= price,
            "owned": item_qty(player["inventory"], item_id),
        })

    combat = None
    if state.get("combat"):
        source = state["combat"]
        combat = {
            "round": source.get("round", 1),
            "enemies": [
                {
                    "name": enemy["name"],
                    "hp": enemy["hp"],
                    "max_hp": enemy["max_hp"],
                    "ac": enemy["ac"],
                    "alive": enemy.get("alive", True),
                }
                for enemy in source["enemies"]
            ],
            "can_flee": bool(source.get("flee_to")),
            "flee_dc": source.get("flee_dc", 12),
        }

    pending = None
    if state.get("pending"):
        source = state["pending"]
        cls = (adv.get("classes") or {}).get(player.get("class"), {})
        bonus = modifier(player["stats"].get(source["stat"], 10))
        if source["stat"] in (cls.get("proficiencies") or []):
            bonus += prof_bonus(adv)
        pending = {
            "stat": source["stat"],
            "stat_label": STAT_LABELS.get(source["stat"], source["stat"]),
            "dc": source["dc"],
            "label": source["label"],
            "bonus": bonus,
        }

    ending = scene.get("ending") or {}
    scene_out = {
        "id": state.get("scene"),
        "title": scene.get("title") or state.get("scene"),
        "text": render_text(scene.get("text", ""), adv, player),
        "image": resolve_asset(scene.get("image") or ""),
        "choices": choices,
        "shop": shop,
        "pending": pending,
        "combat": combat,
        "ending": {
            "type": ending.get("type"),
            "title": ending.get("title") or ("Overwinning" if ending.get("type") == "victory" else "Einde"),
        } if ending else None,
    }

    return {
        "game": {
            "id": game_id,
            "status": state.get("status", "active"),
            "turn": state.get("turn", 0),
            "adventure_id": adv.get("_id"),
            "adventure_title": meta.get("title", "Avontuur"),
        },
        "adventure": {
            "id": adv.get("_id"),
            "title": meta.get("title", "Avontuur"),
            "subtitle": meta.get("subtitle", ""),
            "author": meta.get("author", ""),
        },
        "player": {
            "name": player["name"],
            "class_id": player.get("class"),
            "class_name": cls.get("name", player.get("class", "")),
            "primary": cls.get("primary", "STR"),
            "race_id": player.get("race"),
            "race_name": (adv.get("races") or {}).get(player.get("race") or "", {}).get("name", ""),
            "level": level,
            "xp": player["xp"],
            "xp_next": xp_next,
            "xp_progress": xp_progress,
            "hp": player["hp"],
            "max_hp": player["max_hp"],
            "ac": ac,
            "gold": player["gold"],
            "stats": player["stats"],
            "mods": {stat: modifier(player["stats"].get(stat, 10)) for stat in STATS},
            "attack_bonus": profile["bonus"],
            "attack_stat": profile["stat"],
            "weapon": profile["weapon_name"],
            "damage": profile["damage"],
            "armor": (items.get(player.get("armor") or "") or {}).get("name", "—"),
            "inventory": inventory,
        },
        "scene": scene_out,
        "log": fetch_log(db, game_id),
        "last_roll": state.get("last_roll"),
    }
