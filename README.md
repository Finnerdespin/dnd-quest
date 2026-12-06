# Grensland — een DnD-avontuur in één YAML-bestand

Grensland is een kleine, lokale webapp die een `.yml`-bestand inleest en daar een
compleet DnD-achtig avontuur mee speelt. Personages, regels, klassen, rassen,
voorwerpen, vijanden en alle scènes staan in dat ene bestand. De app voert het
verhaal uit met dobbelsteenworpen (d20), statistieken, gevechten, buit en
winkels, en bewaart je spel in een lokale SQLite-database met de extensie
`.sql`.

Er is niets nodig behalve Python: geen Node, geen build-stap, geen internet.

## Snel starten

```bash
cd dnd-quest
./start.sh
```

Open daarna <http://127.0.0.1:5057>.

Er is geen build- of compileerstap: de app is pure Python. Handmatig
installeren en starten kan zo:

```bash
# installeren (eenmalig)
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt

# starten
python3 app.py
```

`start.sh` gebruikt de systeem-Python als Flask en PyYAML al aanwezig zijn.
Anders maakt het script automatisch een virtuele omgeving in `.venv` en
installeert `requirements.txt`. Handmatig kan ook:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

Poort en host zijn instelbaar:

```bash
PORT=8080 HOST=0.0.0.0 python3 app.py
```

Standaard luistert de app op `0.0.0.0`, zodat spelers op hetzelfde netwerk
kunnen meedoen. Gebruik `HOST=127.0.0.1` als je alleen lokaal wilt spelen.
De app heeft geen wachtwoorden of accounts: zet hem niet openbaar op internet.

## Supabase / Postgres

Standaard gebruikt de app lokale SQLite (`data/dnd.sql`). Zet `DATABASE_URL`
op een Postgres-URL om op Supabase te draaien; de tabellen worden bij het
starten automatisch aangemaakt (`schema_postgres.sql`).

```bash
cp .env.example .env      # vul je eigen Supabase-URL in
./start.sh                # laadt .env automatisch
# of:
DATABASE_URL='postgresql://...' python3 app.py
```

Een Supabase-URL ziet er zo uit (session pooler, poort 5432):

```
postgresql://postgres.<project-ref>:<wachtwoord>@aws-1-eu-west-1.pooler.supabase.com:5432/postgres?sslmode=require
```

Let op:

- Gebruik de **pooler-host** (`aws-<n>-<regio>.pooler.supabase.com`). De directe
  host `db.<ref>.supabase.co` is bij nieuwe projecten IPv6-only en daardoor
  vanaf veel machines onbereikbaar.
- Poort `5432` is de session pooler, `6543` de transaction pooler. Op `6543`
  zet de app automatisch prepared statements uit.
- `DATABASE_URL` wordt alleen gebruikt als `DND_DB` niet is gezet; de tests
  forceren `DND_DB` en blijven dus op SQLite.

## Wat zit erin?

| Bestand | Functie |
| --- | --- |
| `app.py` | Flask-routes en JSON-API |
| `engine.py` | Spelengine: YAML laden/valideren, personage, checks, gevecht, effecten |
| `multiplayer.py` | Kamers, deelnemers, chat, intenties en DM-besturing |
| `db.py` | Databasekoppeling: SQLite standaard, Postgres via `DATABASE_URL` |
| `schema.sql` | SQLite-tabellen `games`, `log`, `uploads`, `rooms`, `players`, `chat`, `intents` |
| `schema_postgres.sql` | Zelfde tabellen voor Postgres/Supabase |
| `data/dnd.sql` | De lokale SQLite-database (wordt automatisch aangemaakt) |
| `adventures/*.yml` | Avonturen; elk bestand is één avontuur |
| `uploads/` | Geüploade afbeeldingen |
| `static/assets/` | Meegeleverde scène-illustraties (SVG) |
| `templates/index.html`, `static/css`, `static/js` | De interface |
| `smoke_test.py` | Automatische test: 30 playthroughs + uploads/foutpaden |
| `multiplayer_test.py` | Automatische test: kamers, chat, intenties, DM-acties en toegang |

Het meegeleverde avontuur heet **De Schaduw over Molenvliet**: 18 scènes, drie
klassen, vier rassen, elf voorwerpen en drie vijanden.

## Spelen

1. Kies op de startpagina een avontuur.
2. Vul een naam in, kies een klasse en een ras.
3. Je eigenschappen worden gerold met 4d6 (hoogste drie); het hoogste resultaat
   gaat naar de primaire eigenschap van je klasse.
4. Kies opties, rol d20-controles, vecht, koop en gebruik voorwerpen.
5. Je spel wordt na elke actie opgeslagen. Onder **Doorgaan** pak je het weer op.

## Samen spelen (multiplayer)

Eén iemand is de DM, de rest zijn spelers. Iedere speler heeft een eigen
personage, scène, HP, inventaris en gevecht; de DM bestuurt ze één voor één.
Spelers typen vrij wat ze willen doen en de DM beslist wat er gebeurt.

### DM

1. Start de app met `./start.sh` en open het adres dat in de terminal staat.
   Op een netwerk staat er ook een `http://<lokaal-ip>:5057`-adres.
2. Kies op de startpagina **Ik ben de DM — start een sessie**.
3. Kies een bestaand avontuur of upload een eigen `.yml`. Alleen de DM mag
   uploaden en de sessie starten.
4. Kies wie de personages maakt: de spelers zelf of de DM.
5. Deel de kamercode (bijv. `ABC123`) of de knop **Kopieer link**.
6. Klik op **Sessie starten** als iedereen binnen is.
7. Kies links een speler. Daarna kun je:
   - de speler naar een andere scène sturen of een keuze voor hem uitvoeren;
   - een controle klaarzetten (eigenschap, DC, succes- en faalscène) en zelf
     rollen of het resultaat forceren;
   - een gevecht starten (een gevechtsscène start automatisch), aanvallen,
     vluchten, of **Victory** / **Defeat** verklaren;
   - HP, goud, XP, voorwerpen, status en flags aanpassen;
   - een verhaalregel of notitie naar de speler sturen;
   - de acties van de speler afvinken of negeren.
8. De chat rechts is voor iedereen. De DM ziet daarnaast alle openstaande
   acties van de spelers.

### Spelers

1. Open hetzelfde adres (of de gedeelde link) en kies **Ik heb een code — sluit aan**.
2. Vul de kamercode en je naam in.
3. Als de DM de personages niet zelf maakt, kies je een klasse en ras. Je
   eigenschappen worden met 4d6 gerold.
4. Je ziet je eigen personage, scène en gevecht. Je kunt voorstellen doen via
   **Wat wil je doen?** en chatten. De mechanics (rollen, scènes, gevecht,
   beloningen) blijven bij de DM.

### Verbinding en tokens

- De app pollt elke 2,5 seconde; er is geen WebSocket nodig.
- Bij het maken of joinen krijgt elke deelnemer een eigen token. De browser
  bewaart dat in `localStorage` onder `grensland.room.<CODE>` en stuurt het mee
  als `X-Room-Token`. Deel je token niet: hij is je toegang tot de kamer.
- De URL `/#kamer=ABC123` opent de kamer opnieuw. Op de startpagina verschijnt
  **Terug naar kamer** zolang je token bewaard is.
- De DM kan de kamer sluiten; dan verdwijnen ook alle spellen en chat van die
  kamer.
- Alle deelnemers moeten dezelfde server kunnen bereiken. Bij problemen op
  een LAN: sta poort `5057` toe in de firewall en controleer of je op hetzelfde
  netwerk zit. Werkt `http://<ip>:5057` niet, gebruik dan tijdelijk
  `HOST=0.0.0.0 PORT=5057 python3 app.py`.

## Een eigen avontuur maken

Zet een `.yml` in `adventures/` of upload hem via **Avonturen** in de app. De
app valideert het bestand en weigert het bij fouten. Een minimaal avontuur:

```yaml
meta:
  id: mijn-avontuur          # optioneel; de bestandsnaam is het id
  title: "Mijn Avontuur"
  subtitle: "Een korte tocht"
  author: "Jij"
  description: "Wat er op het spel staat."
  start_scene: start

rules:
  proficiency_bonus: 2
  xp_thresholds: [0, 80, 200, 400, 700]

classes:
  held:
    name: Held
    description: "Dapper en recht vooruit."
    hit_die: 10
    primary: STR
    proficiencies: [STR, CON]
    starting_gold: 20
    starting_items: [zwaard, leren_jas]

races:
  mens:
    name: Mens
    description: "Veelzijdig."
    bonus: {STR: 1, DEX: 1, CON: 1, INT: 1, WIS: 1, CHA: 1}

items:
  zwaard:
    name: Zwaard
    type: weapon
    damage: 1d6
    attack_bonus: 1
    stat: STR
    price: 10
    description: "Een degelijk wapen."
  leren_jas:
    name: Leren jas
    type: armor
    ac_bonus: 2
    price: 15
    description: "Soepel leer."
  drank:
    name: Genezende drank
    type: consumable
    heal: 2d4+2
    price: 20
    description: "Herstelt HP."

enemies:
  rat:
    name: Reuzerat
    hp: 6
    ac: 12
    attack_bonus: 2
    damage: 1d4
    xp: 25
    loot:
      - {item: zwaard, chance: 0.2}
      - {gold: 1d6, chance: 0.8}

scenes:
  start:
    title: "De poort"
    image: dorp.svg
    text: |
      De mist hangt laag. Voor je ligt een smalle weg het donker in.

      {name}, dit is je kans.
    choices:
      - text: "Volg de weg."
        to: grot
      - text: "Til de zware steen weg."
        check: {stat: STR, dc: 13, success_to: grot, fail_to: start}
      - text: "Koop een drank."
        to: start
        requires:
          gold: 20
          reason: "Je hebt 20 goud nodig."
        effects:
          - {type: gold, amount: -20}
          - {type: item, item: drank}
          - {type: xp, amount: 10}

  grot:
    title: "In de grot"
    text: "Iets beweegt in de schaduw."
    combat:
      enemies: [rat]
      victory_to: start
      defeat_to: start
      flee_to: start
      xp: 10
      rewards:
        gold: 1d6
        items: [drank]
```

### Schema in het kort

- **`meta`** — `title` (verplicht), `start_scene` (verplicht), plus `id`,
  `subtitle`, `author`, `description`.
- **`rules`** — `proficiency_bonus` (standaard 2) en `xp_thresholds`, een lijst
  die met `0` begint.
- **`classes`** — minstens één. Velden: `name`, `description`, `hit_die`,
  `primary` (STR/DEX/CON/INT/WIS/CHA), `proficiencies`, `starting_gold`,
  `starting_items`.
- **`races`** — optioneel. Velden: `name`, `description`, `bonus` (per
  eigenschap een getal).
- **`items`** — `name`, `type`, `price`, `description`. Per type:
  - `weapon`: `damage` (bijv. `1d6+1`), `attack_bonus`, `stat`, `finesse`
  - `armor`: `ac_bonus`, optioneel `max_dex`
  - `consumable`: `heal` (dobbelsteennotatie)
  - `gear` / `treasure`: alleen `price` en tekst
- **`enemies`** — `name`, `hp`, `ac`, `attack_bonus`, `damage`, `xp`, `loot`
  (lijst met `{item, chance}` of `{gold: "1d6", chance}`).
- **`scenes`** — per scène:
  - `title`, `image` (bestandsnaam in `static/assets/` of `uploads/`), `text`
  - `choices`: lijst met `text`, en één van `to` of `check`
    - `check`: `stat`, `dc`, `label`, `success_to`, `fail_to`,
      `success_effects`, `fail_effects`
    - `requires`: `gold`, `level`, `item`, `flag`, `not_flag`, `stat`, `reason`
    - `effects`: lijst effecten (zie hieronder)
  - `shop`: lijst item-id's die te koop zijn
  - `combat`: `enemy` of `enemies` (id's of `{id, count}`), `victory_to`,
    `defeat_to`, `flee_to`, `flee_dc`, `xp`, `rewards` (`gold`, `items`)
  - `ending`: `{type: victory}` of `{type: defeat}`, optioneel `title`

### Effecten

```yaml
effects:
  - {type: gold, amount: 25}          # goud erbij/eraf
  - {type: hp, amount: -3}            # HP erbij/eraf (begrensd)
  - {type: max_hp, amount: 5}         # maximale HP aanpassen
  - {type: xp, amount: 40}            # ervaring, kan niveauverhoging geven
  - {type: item, item: drank, qty: 2} # voorwerp erbij
  - {type: remove_item, item: drank}  # voorwerp kwijt
  - {type: flag, flag: mijn_open, message: "De steen rolt weg."}
  - {type: stat, stat: STR, amount: 1}
  - {type: heal_full}
  - {type: log, message: "Je hoort iets.", kind: danger}
```

### Placeholders in tekst

In scèneteksten, logberichten en `flag`-berichten kun je `{name}`, `{gold}`,
`{hp}`, `{max_hp}`, `{level}`, `{class}` en `{race}` gebruiken.

## Uploads

- **Avonturen** — één `.yml`/`.yaml`, max. 1,5 MB, eerst gevalideerd.
- **Assets** — PNG, JPG, GIF of WEBP, max. 8 MB, met magic-byte-controle.
  Gebruik de bestandsnaam daarna in `image:`; de app zoekt eerst in `uploads/`
  en dan in `static/assets/`.

## Database

De database staat in `data/dnd.sql` en is geldige SQLite (alleen de extensie
wijkt af). Tabellen:

- `games` — id, avontuur, spelernaam, status, volledige spelstate (JSON)
- `log` — journaalregels per spel
- `uploads` — metadata van geüploade afbeeldingen
- `rooms` — kamercode, DM-token, avontuur, titel, status en personage-instelling
- `players` — deelnemers met eigen token, rol (`dm`/`player`) en game-id
- `chat` — berichten per kamer
- `intents` — vrije acties van spelers met status `open`, `handled` of `dismissed`

Een spel dat aan een speler hangt, verschijnt niet in de solo-lijst en is via
de solo-API alleen leesbaar met het juiste token. Alleen de DM mag het spel van
een speler via de solo-API aanpassen.

Verwijder het bestand om helemaal opnieuw te beginnen; het wordt bij de start
opnieuw aangemaakt. Met `DND_DB=/pad/naar/ander.sql` kies je een ander bestand.

## Testen

```bash
python3 smoke_test.py
python3 multiplayer_test.py
```

`smoke_test.py` gebruikt een tijdelijke database en tijdelijke mappen, speelt 30
willekeurige playthroughs (alle klassen en rassen) en test uploads en
foutpaden. Verwacht einde: `Mislukt: 0`.

`multiplayer_test.py` test met een tijdelijke database het hele multiplayerpad:
kamer maken, joinen, chat, intenties, scènekeuzes, checks forceren en rollen,
gevecht, effecten, status, personages door de DM, opruimen en alle
toegangsweigeringen. Verwacht einde: `Multiplayer-test geslaagd.`

## API (kort)

| Methode | Pad | Functie |
| --- | --- | --- |
| GET | `/api/health` | status, databasepad, aantal avonturen |
| GET/POST | `/api/adventures` | lijst / avontuur uploaden |
| GET/POST | `/api/games` / `/api/game` | spellenlijst / nieuw spel |
| GET/DELETE | `/api/game/<id>` | spel ophalen / verwijderen |
| POST | `/api/game/<id>/action` | keuze (`{"choice": 0}`) |
| POST | `/api/game/<id>/roll` | openstaande d20-controle rollen |
| POST | `/api/game/<id>/attack` | aanvallen (`{"target": 0}`) |
| POST | `/api/game/<id>/flee` | vluchten |
| POST | `/api/game/<id>/item/use` | voorwerp gebruiken |
| POST | `/api/game/<id>/item/equip` | voorwerp uitrusten |
| POST | `/api/game/<id>/shop/buy` | voorwerp kopen |
| GET/POST/DELETE | `/api/assets` | assets beheren |
| GET | `/api/rooms/<code>` | kamerinformatie zonder token (join-scherm) |
| POST | `/api/rooms` | kamer maken; geeft DM-token terug |
| POST | `/api/rooms/join` | kamer joinen; geeft spelertoken terug |
| GET | `/api/room` | kamerstatus, spelers, chat en eigen spel |
| POST | `/api/room/start` / `end` | sessie starten / beëindigen (DM) |
| POST/DELETE | `/api/room/leave` / `/api/room` | kamer verlaten / sluiten |
| POST | `/api/room/chat` | chatbericht sturen |
| POST | `/api/room/intent` | vrije actie naar de DM sturen |
| POST | `/api/room/intent/<id>` | actie afvinken of negeren (DM) |
| GET | `/api/room/player/<id>` | spelersdetail met catalogus (DM) |
| POST | `/api/room/player/<id>/scene` | speler naar een scène sturen (DM) |
| POST | `/api/room/player/<id>/choice` | een keuze voor de speler uitvoeren (DM) |
| POST | `/api/room/player/<id>/check` | controle klaarzetten (DM) |
| POST | `/api/room/player/<id>/roll` / `force` | rollen / uitkomst forceren (DM) |
| POST | `/api/room/player/<id>/combat/...` | start, attack, flee, victory, defeat (DM) |
| POST | `/api/room/player/<id>/effect` / `status` / `item` / `note` | effecten, status, voorwerpen en notities (DM) |
| POST/DELETE | `/api/room/player/<id>/create` / `/api/room/player/<id>` | personage maken / speler verwijderen (DM) |

Alle `/api/room*`-routes verwachten de header `X-Room-Token` met het token van
de deelnemer. Alleen de DM-routes accepteren een DM-token; spelers krijgen
`403`.

## Opmerkingen

- Alles draait lokaal; er is geen account, tracking of externe dienst.
- De app is bedoeld voor één groep per keer op een vertrouwd netwerk, niet voor
  publiek gebruik. Er is geen wachtwoord op de server zelf.
- Voeg je een avontuur toe of pas je een `.yml` aan, begin dan een nieuw spel of
  een nieuwe kamer: de engine leest het bestand bij de start opnieuw in.
- Spelers die de pagina sluiten, kunnen met dezelfde link en hun bewaarde token
  terugkeren. Verlaat een speler de kamer via de knop, dan wordt zijn personage
  verwijderd.
