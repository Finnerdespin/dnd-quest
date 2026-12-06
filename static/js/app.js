/* Grensland — frontend voor de YAML-DnD-engine. */
(() => {
  'use strict';

  const STAT_LABELS = {
    STR: 'Kracht',
    DEX: 'Behendigheid',
    CON: 'Constitutie',
    INT: 'Intelligentie',
    WIS: 'Wijsheid',
    CHA: 'Charisma',
  };
  const STATUS_LABELS = { active: 'bezig', won: 'gewonnen', dead: 'gevallen' };
  const KIND_LABELS = {
    scene: 'scène', combat: 'gevecht', danger: 'gevaar', victory: 'overwinning',
    loot: 'buit', heal: 'herstel', level: 'niveau', xp: 'ervaring', check: 'controle',
    scroll: 'ontsnapping', story: 'verhaal', info: 'info',
  };

  const state = {
    adventures: [],
    games: [],
    selectedAdventure: null,
    setup: { classId: null, raceId: null },
    gameId: null,
    data: null,
    busy: false,
    lastScene: null,
    lastSetup: null,
  };

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const esc = (value) => String(value == null ? '' : value).replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[char]));

  const escAttr = esc;
  const fmtBonus = (value) => (Number(value) >= 0 ? `+${value}` : String(value));

  function formatText(text) {
    const blocks = String(text || '').trim().split(/\n{2,}/).filter(Boolean);
    if (!blocks.length) return '';
    return blocks.map((block) => `<p>${esc(block).replace(/\n/g, '<br>')}</p>`).join('');
  }

  function formatTime(iso) {
    if (!iso) return '';
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleTimeString('nl-NL', { hour: '2-digit', minute: '2-digit' });
  }

  function formatDate(iso) {
    if (!iso) return '';
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleString('nl-NL', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  }

  async function api(path, options = {}) {
    const opts = { ...options };
    opts.headers = { ...(options.headers || {}) };
    if (opts.body && !(opts.body instanceof FormData)) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(opts.body);
    }
    const response = await fetch(path, opts);
    let data = null;
    try { data = await response.json(); } catch (_error) { /* lege respons */ }
    if (!response.ok) {
      throw new Error((data && data.error) || `Er ging iets mis (${response.status}).`);
    }
    return data;
  }

  let toastTimer = null;
  function toast(message, kind = 'error') {
    const element = $('#toast');
    element.textContent = message;
    element.className = `toast is-${kind}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => element.classList.add('hidden'), 3800);
  }

  function setBusy(value) {
    state.busy = value;
    document.body.classList.toggle('is-busy', value);
    const start = $('#start-game');
    if (start) start.disabled = value || !state.selectedAdventure;
  }

  function showScreen(name) {
    $('#screen-home').classList.toggle('hidden', name !== 'home');
    $('#screen-game').classList.toggle('hidden', name !== 'game');
    window.scrollTo({ top: 0, behavior: 'auto' });
  }

  // ------------------------------------------------------------- startpagina
  async function loadHome() {
    try {
      const [advResponse, gameResponse] = await Promise.all([
        api('/api/adventures'),
        api('/api/games'),
      ]);
      state.adventures = advResponse.adventures || [];
      state.games = gameResponse.games || [];
      renderAdventureList();
      renderResumeList();
      const known = state.adventures.find((adv) => !adv.error && adv.id === state.selectedAdventure?.id);
      const preferred = known || state.adventures.find((adv) => !adv.error);
      if (preferred) {
        selectAdventure(preferred.id, { quiet: true });
      } else {
        renderSetupEmpty();
      }
    } catch (error) {
      toast(error.message);
    }
  }

  function renderAdventureList() {
    const list = $('#adventure-list');
    if (!state.adventures.length) {
      list.innerHTML = '<p class="muted">Nog geen avonturen gevonden. Zet een <code>.yml</code> in de map <code>adventures/</code> of upload er een.</p>';
      return;
    }
    list.innerHTML = state.adventures.map((adv) => {
      if (adv.error) {
        return `<article class="adventure-card is-error">
          <span class="adventure-top"><span class="adventure-title">${esc(adv.title || adv.file)}</span><span class="badge-error">fout</span></span>
          <span class="adventure-sub">${esc(adv.error)}</span>
        </article>`;
      }
      const active = state.selectedAdventure && state.selectedAdventure.id === adv.id ? ' is-active' : '';
      const classes = (adv.classes || []).length;
      const races = (adv.races || []).length;
      return `<button type="button" class="adventure-card${active}" data-adventure="${escAttr(adv.id)}">
        <span class="adventure-top">
          <span class="adventure-title">${esc(adv.title)}</span>
          <span class="adventure-scenes">${adv.scene_count} scènes</span>
        </span>
        <span class="adventure-sub">${esc(adv.subtitle || adv.description)}</span>
        <span class="adventure-meta">${classes} ${classes === 1 ? 'klasse' : 'klassen'} · ${races} ${races === 1 ? 'ras' : 'rassen'}${adv.author ? ` · ${esc(adv.author)}` : ''}</span>
      </button>`;
    }).join('');
  }

  function selectAdventure(id, options = {}) {
    const adv = state.adventures.find((item) => item.id === id && !item.error);
    if (!adv) return;
    state.selectedAdventure = adv;
    const classIds = (adv.classes || []).map((item) => item.id);
    const raceIds = (adv.races || []).map((item) => item.id);
    if (!classIds.includes(state.setup.classId)) state.setup.classId = classIds[0] || null;
    if (!raceIds.includes(state.setup.raceId)) state.setup.raceId = raceIds[0] || null;
    $('#setup-adventure').textContent = adv.title;
    renderClassPicker();
    renderRacePicker();
    renderAdventureList();
    $('#setup-hint').textContent = 'Je eigenschappen worden bij de start met 4d6 gerold (hoogste 3). Het hoogste resultaat gaat naar je primaire eigenschap.';
    const start = $('#start-game');
    start.disabled = !adv || !state.setup.classId;
    if (!options.quiet) {
      $('#setup-panel').classList.remove('is-flash');
      void $('#setup-panel').offsetWidth;
      $('#setup-panel').classList.add('is-flash');
    }
  }

  function renderSetupEmpty() {
    $('#setup-adventure').textContent = 'geen avontuur';
    $('#class-picker').innerHTML = '<p class="muted">Upload eerst een avontuur.</p>';
    $('#race-picker').innerHTML = '';
    const start = $('#start-game');
    start.disabled = true;
  }

  function renderClassPicker() {
    const adv = state.selectedAdventure;
    const container = $('#class-picker');
    if (!adv) { container.innerHTML = ''; return; }
    container.innerHTML = (adv.classes || []).map((cls) => {
      const active = state.setup.classId === cls.id ? ' is-active' : '';
      return `<button type="button" class="pick-card${active}" role="radio" aria-checked="${active ? 'true' : 'false'}" data-class="${escAttr(cls.id)}">
        <span class="pick-head"><span class="pick-name">${esc(cls.name)}</span><span class="pick-die">d${esc(cls.hit_die)}</span></span>
        <span class="pick-desc">${esc(cls.description)}</span>
        <span class="pick-meta">primair: ${esc(STAT_LABELS[cls.primary] || cls.primary)}</span>
      </button>`;
    }).join('') || '<p class="muted">Geen klassen gedefinieerd.</p>';
  }

  function bonusLabel(bonus) {
    const entries = Object.entries(bonus || {});
    if (!entries.length) return 'geen bonus';
    if (entries.length === 6 && entries.every(([, value]) => value === 1)) return 'overal +1';
    return entries.map(([stat, value]) => `+${value} ${stat}`).join(' · ');
  }

  function renderRacePicker() {
    const adv = state.selectedAdventure;
    const container = $('#race-picker');
    if (!adv) { container.innerHTML = ''; return; }
    container.innerHTML = (adv.races || []).map((race) => {
      const active = state.setup.raceId === race.id ? ' is-active' : '';
      return `<button type="button" class="chip${active}" role="radio" aria-checked="${active ? 'true' : 'false'}" data-race="${escAttr(race.id)}" title="${escAttr(race.description || '')}">
        <span>${esc(race.name)}</span><small>${esc(bonusLabel(race.bonus))}</small>
      </button>`;
    }).join('') || '<p class="muted">Geen rassen gedefinieerd; je speelt zonder rasbonus.</p>';
  }

  function renderResumeList() {
    const list = $('#resume-list');
    if (!state.games.length) {
      list.innerHTML = '<p class="muted">Nog geen opgeslagen spellen. Begin hierboven een nieuw avontuur.</p>';
      return;
    }
    list.innerHTML = state.games.map((game) => {
      const status = game.status || 'active';
      return `<article class="resume-card">
        <button type="button" class="resume-main" data-open-game="${escAttr(game.id)}">
          <span class="resume-top"><strong>${esc(game.player_name)}</strong><span class="status status-${escAttr(status)}">${STATUS_LABELS[status] || status}</span></span>
          <span class="resume-title">${esc(game.adventure_title)}</span>
          <span class="resume-date">${formatDate(game.updated_at)}</span>
        </button>
        <button type="button" class="icon-btn danger" data-delete-game="${escAttr(game.id)}" title="Spel verwijderen" aria-label="Spel verwijderen">×</button>
      </article>`;
    }).join('');
  }

  async function refreshGames() {
    try {
      const response = await api('/api/games');
      state.games = response.games || [];
      renderResumeList();
    } catch (_error) { /* stil */ }
  }

  async function createGame(config) {
    if (!config || !config.adventureId || !config.classId) {
      toast('Kies eerst een avontuur en een klasse.');
      return;
    }
    const name = (config.name || '').trim() || 'Avonturier';
    setBusy(true);
    try {
      const data = await api('/api/game', {
        method: 'POST',
        body: {
          adventure: config.adventureId,
          name,
          class: config.classId,
          race: config.raceId,
        },
      });
      state.lastSetup = { ...config, name };
      enterGameView(data);
      refreshGames();
    } catch (error) {
      toast(error.message);
    } finally {
      setBusy(false);
    }
  }

  function startFromSetup() {
    const adv = state.selectedAdventure;
    if (!adv) { toast('Kies eerst een avontuur.'); return; }
    createGame({
      adventureId: adv.id,
      name: $('#player-name').value,
      classId: state.setup.classId,
      raceId: state.setup.raceId,
    });
  }

  function replayGame() {
    const setup = state.lastSetup;
    if (!setup) { showHome(); return; }
    const adv = state.adventures.find((item) => item.id === setup.adventure && !item.error);
    if (!adv) { showHome(); return; }
    const classId = (adv.classes || []).some((item) => item.id === setup.classId) ? setup.classId : (adv.classes[0] || {}).id;
    const raceId = (adv.races || []).some((item) => item.id === setup.raceId) ? setup.raceId : (adv.races[0] || {}).id;
    selectAdventure(adv.id, { quiet: true });
    $('#player-name').value = setup.name || '';
    createGame({ adventureId: adv.id, name: setup.name, classId, raceId });
  }

  async function openGame(id) {
    if (!id) return;
    try {
      const data = await api(`/api/game/${encodeURIComponent(id)}`);
      state.lastSetup = {
        adventureId: data.game.adventure_id,
        classId: data.player.class_id,
        raceId: data.player.race_id,
        name: data.player.name,
      };
      enterGameView(data);
    } catch (error) {
      toast(error.message);
      showHome(false);
    }
  }

  function enterGameView(data) {
    state.gameId = data.game.id;
    state.lastScene = null;
    showScreen('game');
    document.title = `${data.adventure.title} — Grensland`;
    if (history.replaceState) history.replaceState(null, '', `#spel=${data.game.id}`);
    renderGame(data);
  }

  function showHome(reload = true) {
    state.gameId = null;
    state.data = null;
    state.lastScene = null;
    showScreen('home');
    document.title = 'Grensland — speel je YAML-avontuur';
    if (history.replaceState) history.replaceState(null, '', location.pathname);
    if (reload) loadHome();
  }

  // ---------------------------------------------------------------- spelscherm
  function renderGame(data) {
    state.data = data;
    state.gameId = data.game.id;
    const status = data.game.status;
    $('#game-adventure').textContent = data.adventure.title;
    $('#game-turn').textContent = `beurt ${data.game.turn} · ${STATUS_LABELS[status] || status}`;
    renderSheet(data);
    renderStage(data);
    renderJournal(data);
    if (data.last_roll) showDice(data.last_roll);
    if (state.lastScene !== data.scene.id) {
      state.lastScene = data.scene.id;
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  }

  function renderSheet(data) {
    const player = data.player;
    const hpPercent = Math.max(0, Math.min(100, (player.hp / Math.max(1, player.max_hp)) * 100));
    const xpPercent = Math.max(0, Math.min(100, player.xp_progress || 0));
    const initial = (player.name || '?').trim().charAt(0).toUpperCase();
    const inventory = (player.inventory || []).map((item) => {
      const buttons = [];
      if (item.usable) buttons.push(`<button type="button" class="mini-btn" data-use="${escAttr(item.id)}">Gebruik</button>`);
      if (item.equippable && !item.equipped) buttons.push(`<button type="button" class="mini-btn" data-equip="${escAttr(item.id)}">Uitrusten</button>`);
      return `<li class="inv-row">
        <div class="inv-main">
          <span class="inv-name">${esc(item.name)}${item.qty > 1 ? ` <em>×${item.qty}</em>` : ''}</span>
          ${item.equipped ? '<span class="inv-tag">uitgerust</span>' : ''}
        </div>
        ${buttons.length ? `<div class="inv-actions">${buttons.join('')}</div>` : ''}
        ${item.description ? `<p class="inv-desc">${esc(item.description)}</p>` : ''}
      </li>`;
    }).join('');

    const stats = Object.entries(player.stats || {}).map(([stat, value]) => {
      const primary = player.primary === stat ? ' is-primary' : '';
      return `<div class="stat${primary}" title="${esc(STAT_LABELS[stat] || stat)}">
        <span class="stat-key">${esc(stat)}</span>
        <span class="stat-value">${esc(value)}</span>
        <span class="stat-mod">${fmtBonus(player.mods[stat])}</span>
      </div>`;
    }).join('');

    $('#sheet').innerHTML = `
      <header class="sheet-head">
        <div class="portrait" aria-hidden="true">${esc(initial)}</div>
        <div class="sheet-identity">
          <h2>${esc(player.name)}</h2>
          <p>${esc(player.class_name)}${player.race_name ? ` · ${esc(player.race_name)}` : ''}</p>
          <span class="level-pill">niveau ${player.level}</span>
        </div>
      </header>

      <div class="vitals">
        <div class="vital">
          <div class="vital-label"><span>HP</span><strong>${player.hp} / ${player.max_hp}</strong></div>
          <div class="bar bar-hp"><span style="width:${hpPercent}%"></span></div>
        </div>
        <div class="vital">
          <div class="vital-label"><span>XP</span><strong>${player.xp_next ? `${player.xp} / ${player.xp_next}` : player.xp}</strong></div>
          <div class="bar bar-xp"><span style="width:${xpPercent}%"></span></div>
        </div>
        <div class="quick-stats">
          <div><span>AC</span><strong>${player.ac}</strong></div>
          <div><span>Aanval</span><strong>${fmtBonus(player.attack_bonus)}</strong></div>
          <div><span>Schade</span><strong>${esc(player.damage)}</strong></div>
          <div><span>Goud</span><strong>${player.gold}</strong></div>
        </div>
      </div>

      <div class="stat-grid">${stats}</div>

      <div class="equipment">
        <span><em>Wapen</em>${esc(player.weapon)}</span>
        <span><em>Bepantsering</em>${esc(player.armor)}</span>
      </div>

      <section class="inventory">
        <header><h3>Inventaris</h3><span>${(player.inventory || []).length}</span></header>
        <ul>${inventory || '<li class="muted">Je draagt niets.</li>'}</ul>
      </section>`;
  }

  function sceneBanner(scene) {
    if (scene.image) {
      return `<div class="scene-banner" style="background-image:linear-gradient(180deg,rgba(8,12,10,.15),rgba(8,12,10,.82)),url('${escAttr(scene.image)}')">
        <div class="scene-banner-text"><span class="kicker">Locatie</span><h1>${esc(scene.title)}</h1></div>
      </div>`;
    }
    return `<div class="scene-banner is-plain">
      <div class="scene-banner-text"><span class="kicker">Locatie</span><h1>${esc(scene.title)}</h1></div>
    </div>`;
  }

  function choicesBlock(scene) {
    const choices = scene.choices || [];
    if (!choices.length) {
      return `<div class="choices-empty"><p>Hier valt niets meer te kiezen.</p><button type="button" class="btn" data-goto-home>Terug naar de avonturen</button></div>`;
    }
    return `<div class="choices">${choices.map((choice) => {
      const locked = !choice.available;
      return `<button type="button" class="choice${locked ? ' is-locked' : ''}" data-choice="${choice.index}" ${locked ? 'disabled' : ''}>
        <span class="choice-num" aria-hidden="true">${String(choice.index + 1).padStart(2, '0')}</span>
        <span class="choice-body">
          <span class="choice-text">${esc(choice.text)}</span>
          ${choice.check ? `<span class="choice-badge">d20 · ${esc(choice.check.stat)} · DC ${choice.check.dc}</span>` : ''}
          ${locked && choice.reason ? `<span class="choice-reason">${esc(choice.reason)}</span>` : ''}
        </span>
        <span class="choice-arrow" aria-hidden="true">→</span>
      </button>`;
    }).join('')}</div>`;
  }

  function shopBlock(scene, player) {
    if (!scene.shop || !scene.shop.length) return '';
    return `<section class="shop">
      <header class="shop-head">
        <div><span class="kicker">Koopwaar</span><h3>Markt</h3></div>
        <span class="gold-badge">${player.gold} goud</span>
      </header>
      <div class="shop-grid">${scene.shop.map((item) => `<article class="shop-item">
        <div class="shop-top"><h4>${esc(item.name)}</h4><span class="price">${item.price} goud</span></div>
        <p>${esc(item.description)}</p>
        <div class="shop-foot">
          <span class="owned">${item.owned ? `in bezit: ${item.owned}` : 'nog niet in bezit'}</span>
          <button type="button" class="btn btn-small" data-buy="${escAttr(item.id)}" ${item.affordable ? '' : 'disabled'}>Kopen</button>
        </div>
      </article>`).join('')}</div>
    </section>`;
  }

  function checkBlock(scene) {
    const check = scene.pending;
    if (!check) return '';
    return `<section class="check-panel">
      <span class="kicker">Controle</span>
      <div class="d20-glyph" aria-hidden="true"><span>d20</span></div>
      <h3>${esc(check.label)}</h3>
      <p class="check-formula">d20 ${fmtBonus(check.bonus)} tegen DC ${check.dc} · ${esc(check.stat_label)}</p>
      <button type="button" class="btn btn-primary" data-roll>Dobbel de d20</button>
    </section>`;
  }

  function combatBlock(scene, player) {
    const combat = scene.combat;
    if (!combat) return '';
    const alive = combat.enemies.filter((enemy) => enemy.alive).length;
    return `<section class="combat-panel">
      <header class="combat-head">
        <div><span class="kicker">Gevecht · ronde ${combat.round}</span><h3>${alive} ${alive === 1 ? 'vijand' : 'vijanden'} tegenover je</h3></div>
        <div class="combat-meta"><span>AC ${player.ac}</span><span>aanval ${fmtBonus(player.attack_bonus)}</span></div>
      </header>
      <div class="enemy-grid">${combat.enemies.map((enemy, index) => {
        const percent = Math.max(0, Math.min(100, (enemy.hp / Math.max(1, enemy.max_hp)) * 100));
        return `<article class="enemy${enemy.alive ? '' : ' is-dead'}">
          <div class="enemy-top"><h4>${esc(enemy.name)}</h4><span>AC ${enemy.ac}</span></div>
          <div class="bar bar-enemy"><span style="width:${percent}%"></span></div>
          <div class="enemy-foot">
            <span>${enemy.hp} / ${enemy.max_hp} HP</span>
            ${enemy.alive ? `<button type="button" class="btn btn-danger btn-small" data-attack="${index}">Aanvallen</button>` : '<span class="dead-tag">verslagen</span>'}
          </div>
        </article>`;
      }).join('')}</div>
      <div class="combat-actions">
        ${combat.can_flee ? `<button type="button" class="btn btn-ghost" data-flee>Vluchten <small>DEX · DC ${combat.flee_dc}</small></button>` : ''}
        <p class="hint">Drankjes en wapens staan links in je inventaris. Een drankje gebruiken kost een ronde.</p>
      </div>
    </section>`;
  }

  function endingBlock(scene, status) {
    const ending = scene.ending || {
      type: status === 'won' ? 'victory' : 'defeat',
      title: status === 'won' ? 'Overwinning' : 'Einde',
    };
    const victory = ending.type === 'victory';
    return `<section class="ending-card ${victory ? 'is-victory' : 'is-defeat'}">
      <span class="ending-kicker">${victory ? 'Overwinning' : 'Einde'}</span>
      <h2>${esc(ending.title || (victory ? 'Gewonnen' : 'Verslagen'))}</h2>
      <p>${victory
        ? 'Je verhaal is volbracht. Het dorp zal je nog lang herinneren — of je nu terugkeert of verder trekt.'
        : 'De schaduw was sterker deze keer. Maar elk einde is ook een begin: rol een nieuwe held en probeer het opnieuw.'}</p>
      <div class="ending-actions">
        <button type="button" class="btn btn-primary" data-replay>Opnieuw spelen</button>
        <button type="button" class="btn" data-goto-home>Ander avontuur</button>
      </div>
    </section>`;
  }

  function renderStage(data) {
    const scene = data.scene;
    const status = data.game.status;
    const isEnding = Boolean(scene.ending) || status !== 'active';
    let extra = '';
    if (isEnding) {
      extra = endingBlock(scene, status);
    } else if (scene.combat) {
      extra = combatBlock(scene, data.player);
    } else if (scene.pending) {
      extra = checkBlock(scene);
    } else {
      extra = shopBlock(scene, data.player) + choicesBlock(scene);
    }
    $('#stage').innerHTML = `<article class="scene-card${isEnding ? ' is-ending' : ''}">
      ${sceneBanner(scene)}
      <div class="scene-content">
        <div class="scene-text">${formatText(scene.text)}</div>
        ${extra}
      </div>
    </article>`;
  }

  function renderJournal(data) {
    const journal = $('#journal');
    const entries = data.log || [];
    if (!entries.length) {
      journal.innerHTML = '<p class="muted">Het verhaal begint…</p>';
      return;
    }
    journal.innerHTML = entries.map((entry) => {
      const kind = String(entry.kind || 'info').replace(/[^a-z-]/g, '') || 'info';
      return `<article class="log-entry kind-${kind}">
        <span class="log-time">${formatTime(entry.created_at)}</span>
        <span class="log-dot" aria-hidden="true"></span>
        <p><span class="log-kind">${esc(KIND_LABELS[kind] || '')}</span>${esc(entry.message)}</p>
      </article>`;
    }).join('');
    journal.scrollTop = journal.scrollHeight;
  }

  async function act(path, payload = {}) {
    if (state.busy || !state.gameId) return;
    setBusy(true);
    try {
      const data = await api(`/api/game/${state.gameId}${path}`, { method: 'POST', body: payload });
      renderGame(data);
    } catch (error) {
      toast(error.message);
    } finally {
      setBusy(false);
    }
  }

  // --------------------------------------------------------------- dobbelen
  function showDice(roll) {
    const overlay = $('#dice-overlay');
    let verdict = roll.success ? 'Geslaagd' : 'Mislukt';
    if (roll.kind === 'attack') verdict = roll.success ? (roll.critical ? 'Kritieke treffer!' : 'Raak!') : 'Mis!';
    if (roll.kind === 'flee') verdict = roll.success ? 'Ontsnapt!' : 'Vluchten mislukt';
    const targetLabel = roll.kind === 'attack' ? 'AC' : 'DC';
    overlay.innerHTML = `<div class="dice-card ${roll.success ? 'is-success' : 'is-fail'}">
      <span class="dice-kicker">${esc(roll.label || 'Dobbelworp')}</span>
      <div class="dice-ring"><span class="dice-number">${esc((roll.dice || []).join(' + '))}</span></div>
      <p class="dice-formula">d20 ${fmtBonus(roll.bonus)} = <strong>${roll.total}</strong>${roll.dc != null ? ` <span>tegen ${targetLabel} ${roll.dc}</span>` : ''}</p>
      <span class="dice-verdict">${esc(verdict)}</span>
    </div>`;
    overlay.classList.remove('hidden');
    void overlay.offsetWidth;
    overlay.classList.add('is-visible');
    clearTimeout(showDice.timer);
    clearTimeout(hideDice.timer);
    showDice.timer = setTimeout(hideDice, 3000);
  }

  function hideDice() {
    const overlay = $('#dice-overlay');
    overlay.classList.remove('is-visible');
    clearTimeout(hideDice.timer);
    hideDice.timer = setTimeout(() => overlay.classList.add('hidden'), 220);
  }

  // ------------------------------------------------------------------ modals
  function openModal(name) {
    const modal = $('#modal');
    modal.classList.remove('hidden');
    document.body.classList.add('modal-open');
    const title = $('#modal-title');
    const body = $('#modal-body');
    body.innerHTML = '<p class="muted">Laden…</p>';
    if (name === 'assets') {
      title.textContent = 'Assets';
      renderAssetsModal();
    } else if (name === 'adventures') {
      title.textContent = 'Avonturen';
      renderAdventuresModal();
    } else {
      title.textContent = 'Zo werkt het';
      body.innerHTML = helpTemplate();
    }
  }

  function closeModal() {
    $('#modal').classList.add('hidden');
    document.body.classList.remove('modal-open');
  }

  async function renderAssetsModal() {
    if ($('#modal').classList.contains('hidden')) return;
    const body = $('#modal-body');
    try {
      const data = await api('/api/assets');
      const assets = data.assets || [];
      body.innerHTML = `<form id="asset-form" class="upload-form">
        <label class="dropzone" for="asset-input">
          <span class="dropzone-title">Afbeelding uploaden</span>
          <span class="dropzone-sub">PNG, JPG, GIF of WEBP · max. 8 MB</span>
          <input type="file" id="asset-input" name="file" accept="image/png,image/jpeg,image/gif,image/webp" required>
        </label>
        <button type="submit" class="btn btn-primary">Uploaden</button>
      </form>
      <p class="hint">Gebruik de bestandsnaam in je YAML, bijvoorbeeld <code>image: ${assets[0] ? esc(assets[0].filename) : 'mijn-scene.png'}</code>. De site zoekt eerst in <code>uploads/</code>, daarna in <code>static/assets/</code>.</p>
      <div class="asset-grid">${assets.length ? assets.map((asset) => `<figure class="asset-card">
        <img src="${escAttr(asset.url)}" alt="${escAttr(asset.original_name)}" loading="lazy">
        <figcaption>
          <span class="asset-name" title="${escAttr(asset.filename)}">${esc(asset.filename)}</span>
          <span class="asset-actions">
            <button type="button" class="mini-btn" data-copy="${escAttr(asset.filename)}">Kopieer naam</button>
            <button type="button" class="icon-btn danger" data-delete-asset="${asset.id}" aria-label="Verwijderen">×</button>
          </span>
        </figcaption>
      </figure>`).join('') : '<p class="muted">Nog geen uploads. Voeg een afbeelding toe om je avontuur op te leuken.</p>'}
      </div>`;
    } catch (error) {
      body.innerHTML = `<p class="muted">${esc(error.message)}</p>`;
    }
  }

  async function renderAdventuresModal() {
    if ($('#modal').classList.contains('hidden')) return;
    const body = $('#modal-body');
    body.innerHTML = `<form id="adventure-form" class="upload-form">
      <label class="dropzone" for="adventure-input">
        <span class="dropzone-title">Avontuur uploaden</span>
        <span class="dropzone-sub">Eén .yml-bestand met meta, klassen, items, vijanden en scènes</span>
        <input type="file" id="adventure-input" name="file" accept=".yml,.yaml" required>
      </label>
      <button type="submit" class="btn btn-primary">Toevoegen</button>
    </form>
    <div class="adventure-admin-list">${state.adventures.map((adv) => `<article class="admin-adventure${adv.error ? ' is-error' : ''}">
      <div>
        <strong>${esc(adv.title || adv.file)}</strong>
        <span>${esc(adv.file || '')}${adv.error ? '' : ` · ${adv.scene_count} scènes · ${(adv.classes || []).length} klassen`}</span>
        ${adv.error ? `<em>${esc(adv.error)}</em>` : ''}
      </div>
      ${adv.error ? '<span class="badge-error">fout</span>' : '<span class="badge-ok">geladen</span>'}
    </article>`).join('')}</div>
    <p class="hint">De site leest elk <code>.yml</code>-bestand in de map <code>adventures/</code>. Uploads worden eerst gevalideerd en daarna toegevoegd.</p>`;
  }

  function helpTemplate() {
    return `<div class="help-copy">
      <p>Grensland leest een avontuur uit één YAML-bestand. Daarin staan de regels, klassen, rassen, voorwerpen, vijanden en alle scènes. De site voert het uit en bewaart je spel in een lokale SQLite-database (<code>data/dnd.sql</code>).</p>
      <h3>Een scène</h3>
      <pre><code>scenes:
  dorp:
    title: "Molenvliet"
    image: dorp.svg
    text: |
      De mist hangt laag boven het plein.
    choices:
      - text: "Ga naar de markt."
        to: markt
      - text: "Til de steen weg."
        check: {stat: STR, dc: 13, success_to: grot, fail_to: dorp}</code></pre>
      <h3>Wat kan erin?</h3>
      <ul>
        <li><strong>choices</strong> — navigatie, eisen (<code>gold</code>, <code>item</code>, <code>flag</code>, <code>level</code>) en effecten.</li>
        <li><strong>check</strong> — een d20-controle met <code>success_to</code> en <code>fail_to</code>.</li>
        <li><strong>combat</strong> — vijanden uit <code>enemies</code>, met <code>victory_to</code>, <code>defeat_to</code> en <code>flee_to</code>.</li>
        <li><strong>shop</strong> — een lijst met item-id's die je met goud kunt kopen.</li>
        <li><strong>ending</strong> — <code>type: victory</code> of <code>defeat</code> sluit het avontuur af.</li>
      </ul>
      <p class="hint">Upload je eigen <code>.yml</code> via <strong>Avonturen</strong>, of zet het bestand in <code>adventures/</code>. Afbeeldingen gaan via <strong>Assets</strong>.</p>
    </div>`;
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast('Bestandsnaam gekopieerd.', 'success');
    } catch (_error) {
      const area = document.createElement('textarea');
      area.value = text;
      document.body.appendChild(area);
      area.select();
      try { document.execCommand('copy'); toast('Bestandsnaam gekopieerd.', 'success'); }
      catch (error) { toast('Kopiëren lukte niet.'); }
      area.remove();
    }
  }

  async function deleteAsset(id) {
    if (!confirm('Deze afbeelding verwijderen?')) return;
    try {
      await api(`/api/assets/${id}`, { method: 'DELETE' });
      toast('Afbeelding verwijderd.', 'success');
      renderAssetsModal();
    } catch (error) { toast(error.message); }
  }

  async function deleteGame(id) {
    if (!confirm('Dit spel en het bijbehorende journaal verwijderen?')) return;
    try {
      await api(`/api/game/${encodeURIComponent(id)}`, { method: 'DELETE' });
      toast('Spel verwijderd.', 'success');
      await refreshGames();
    } catch (error) { toast(error.message); }
  }

  // ------------------------------------------------------------- formulieren
  document.addEventListener('submit', async (event) => {
    const form = event.target;
    if (form.id === 'asset-form') {
      event.preventDefault();
      const input = $('#asset-input');
      if (!input || !input.files || !input.files.length) { toast('Kies eerst een afbeelding.'); return; }
      const body = new FormData();
      body.append('file', input.files[0]);
      try {
        const data = await api('/api/assets', { method: 'POST', body });
        toast(`Geüpload: ${data.asset.filename}`, 'success');
        await renderAssetsModal();
      } catch (error) { toast(error.message); }
    }
    if (form.id === 'adventure-form') {
      event.preventDefault();
      const input = $('#adventure-input');
      if (!input || !input.files || !input.files.length) { toast('Kies eerst een .yml-bestand.'); return; }
      const body = new FormData();
      body.append('file', input.files[0]);
      try {
        const data = await api('/api/adventures', { method: 'POST', body });
        toast(`Avontuur toegevoegd: ${data.adventure.title}`, 'success');
        await loadHome();
        selectAdventure(data.adventure.id);
        closeModal();
        showScreen('home');
      } catch (error) { toast(error.message); }
    }
  });

  // ------------------------------------------------------------- klikgedrag
  document.addEventListener('click', (event) => {
    const target = event.target.closest([
      '[data-modal]', '[data-close-modal]', '[data-adventure]', '[data-class]', '[data-race]',
      '[data-choice]', '[data-roll]', '[data-attack]', '[data-flee]', '[data-use]', '[data-equip]',
      '[data-buy]', '[data-replay]', '[data-goto-home]', '[data-copy]', '[data-delete-asset]',
      '[data-open-game]', '[data-delete-game]',
    ].join(','));
    if (!target) return;

    if (target.dataset.modal) { openModal(target.dataset.modal); return; }
    if (target.hasAttribute('data-close-modal')) { closeModal(); return; }

    if (target.dataset.adventure) { selectAdventure(target.dataset.adventure); return; }

    if (target.dataset.class) {
      state.setup.classId = target.dataset.class;
      renderClassPicker();
      return;
    }
    if (target.dataset.race) {
      state.setup.raceId = target.dataset.race;
      renderRacePicker();
      return;
    }

    if (target.dataset.choice !== undefined) {
      act('/action', { choice: Number(target.dataset.choice) });
      return;
    }
    if (target.hasAttribute('data-roll')) { act('/roll'); return; }
    if (target.dataset.attack !== undefined) {
      act('/attack', { target: Number(target.dataset.attack) });
      return;
    }
    if (target.hasAttribute('data-flee')) { act('/flee'); return; }
    if (target.dataset.use) { act('/item/use', { item: target.dataset.use }); return; }
    if (target.dataset.equip) { act('/item/equip', { item: target.dataset.equip }); return; }
    if (target.dataset.buy) { act('/shop/buy', { item: target.dataset.buy }); return; }

    if (target.hasAttribute('data-replay')) { replayGame(); return; }
    if (target.hasAttribute('data-goto-home')) { showHome(); return; }

    if (target.dataset.copy) { copyText(target.dataset.copy); return; }
    if (target.dataset.deleteAsset) { deleteAsset(target.dataset.deleteAsset); return; }
    if (target.dataset.openGame) { openGame(target.dataset.openGame); return; }
    if (target.dataset.deleteGame) { deleteGame(target.dataset.deleteGame); }
  });

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      if (!$('#modal').classList.contains('hidden')) closeModal();
      else hideDice();
    }
    if (event.key === 'Enter' && document.activeElement && document.activeElement.id === 'player-name') {
      event.preventDefault();
      startFromSetup();
    }
  });

  $('#start-game').addEventListener('click', startFromSetup);
  $('#back-home').addEventListener('click', () => showHome());
  $('#brand').addEventListener('click', (event) => { event.preventDefault(); showHome(); });
  $('#open-assets-game').addEventListener('click', () => openModal('assets'));
  $('#dice-overlay').addEventListener('click', hideDice);

  // ------------------------------------------------------------------- boot
  async function boot() {
    const hash = location.hash.match(/^#spel=([a-zA-Z0-9_-]+)$/);
    await loadHome();
    if (hash && hash[1]) {
      await openGame(hash[1]);
    }
  }

  boot();
})();
