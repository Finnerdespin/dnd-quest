/* Grensland — samen spelen (multiplayer).
 *
 * Los van app.js: dit bestand beheert de kamer, chat, intenties en het
 * DM-paneel. De DM bepaalt alles; spelers sturen alleen tekst en chat.
 */
(() => {
  'use strict';

  const STAT_LABELS = {
    STR: 'Kracht', DEX: 'Behendigheid', CON: 'Constitutie',
    INT: 'Intelligentie', WIS: 'Wijsheid', CHA: 'Charisma',
  };
  const STATUS_LABELS = { active: 'bezig', won: 'gewonnen', dead: 'gevallen' };
  const INTENT_LABELS = { open: 'wacht op DM', handled: 'behandeld', dismissed: 'genegeerd' };

  const MP = {
    token: null,
    role: null,
    code: null,
    room: null,
    me: null,
    players: [],
    chat: [],
    lastChatId: 0,
    game: null,
    intents: [],
    openIntents: [],
    catalog: null,
    selectedPlayerId: null,
    detail: null,
    detailKey: '',
    detailRollSeq: 0,
    lastRollSeq: 0,
    firstState: true,
    playerKey: '',
    joinRoom: null,
    joinClass: null,
    joinRace: null,
    pollTimer: null,
    closed: true,
    loading: false,
  };

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const esc = (value) => String(value == null ? '' : value).replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[char]));
  const fmtBonus = (value) => (Number(value) >= 0 ? `+${value}` : String(value));
  const pct = (value, max) => Math.max(0, Math.min(100, (Number(value) / Math.max(1, Number(max))) * 100));
  const plural = (count, one, many) => `${count} ${count === 1 ? one : many}`;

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

  let toastTimer = null;
  function toast(message, kind = 'error') {
    const element = $('#toast');
    if (!element) return;
    element.textContent = message;
    element.className = `toast is-${kind}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => element.classList.add('hidden'), 3800);
  }

  // ------------------------------------------------------------------- API
  async function api(path, options = {}) {
    const opts = { ...options };
    opts.headers = { ...(options.headers || {}) };
    if (MP.token) opts.headers['X-Room-Token'] = MP.token;
    if (opts.body && !(opts.body instanceof FormData)) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(opts.body);
    }
    const response = await fetch(path, opts);
    let data = null;
    try { data = await response.json(); } catch (_error) { /* leeg */ }
    if (!response.ok) {
      const error = new Error((data && data.error) || `Er ging iets mis (${response.status}).`);
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function plainApi(path, options = {}) {
    const saved = MP.token;
    MP.token = null;
    return api(path, options).finally(() => { MP.token = saved; });
  }

  function tokenKey(code) { return `grensland.room.${code}`; }

  function saveToken(code, token) {
    try { localStorage.setItem(tokenKey(code), token); } catch (_error) { /* privémodus */ }
  }

  function readToken(code) {
    try { return localStorage.getItem(tokenKey(code)); } catch (_error) { return null; }
  }

  function removeToken(code) {
    try { localStorage.removeItem(tokenKey(code)); } catch (_error) { /* stil */ }
  }

  function rememberRoom(code) {
    try { localStorage.setItem('grensland.lastRoom', code); } catch (_error) { /* stil */ }
  }

  function forgetRoom(code) {
    try {
      if (!code || localStorage.getItem('grensland.lastRoom') === code) {
        localStorage.removeItem('grensland.lastRoom');
      }
    } catch (_error) { /* stil */ }
  }

  function renderResumeButton() {
    const button = $('#mp-resume-open');
    if (!button) return;
    let code = null;
    try { code = localStorage.getItem('grensland.lastRoom'); } catch (_error) { code = null; }
    const token = code ? readToken(code) : null;
    if (code && token) {
      button.textContent = `Terug naar kamer ${code}`;
      button.classList.remove('hidden');
      button.dataset.code = code;
    } else {
      button.classList.add('hidden');
      delete button.dataset.code;
    }
  }

  // --------------------------------------------------------------- overlay
  function showView(name) {
    ['create', 'join', 'room'].forEach((view) => {
      const element = $(`#mp-view-${view}`);
      if (element) element.classList.toggle('hidden', view !== name);
    });
  }

  function openOverlay(view) {
    MP.closed = false;
    const overlay = $('#mp-overlay');
    overlay.classList.remove('hidden');
    document.body.classList.add('modal-open');
    showView(view);
    if (view === 'create') loadCreateAdventures();
    if (view === 'join') {
      setTimeout(() => { const input = $('#mp-join-code'); if (input && !input.value) input.focus(); }, 60);
    }
  }

  function closeOverlay({ clearHash = true } = {}) {
    MP.closed = true;
    stopPolling();
    $('#mp-overlay').classList.add('hidden');
    document.body.classList.remove('modal-open');
    if (clearHash && location.hash.startsWith('#kamer=')) {
      history.replaceState(null, '', location.pathname);
    }
  }

  function setTopTitle(text) {
    $('#mp-top-title').textContent = text || 'Samen spelen';
  }

  // ------------------------------------------------------------- DM: create
  async function loadCreateAdventures() {
    const select = $('#mp-create-adventure');
    if (!select) return;
    try {
      const data = await plainApi('/api/adventures');
      const adventures = (data.adventures || []).filter((adv) => !adv.error);
      select.innerHTML = adventures.map((adv) => `<option value="${esc(adv.id)}">${esc(adv.title)} — ${adv.scene_count} scènes</option>`).join('')
        || '<option value="">Geen avonturen gevonden</option>';
    } catch (error) {
      select.innerHTML = `<option value="">${esc(error.message)}</option>`;
    }
  }

  async function submitCreate(event) {
    event.preventDefault();
    const select = $('#mp-create-adventure');
    const fileInput = $('#mp-create-file');
    const titleInput = $('#mp-create-title');
    const dmInput = $('#mp-create-dm');
    const charactersInput = $('#mp-create-characters');
    let adventureId = select.value;

    try {
      if (fileInput.files && fileInput.files.length) {
        const body = new FormData();
        body.append('file', fileInput.files[0]);
        const uploaded = await plainApi('/api/adventures', { method: 'POST', body });
        adventureId = uploaded.adventure.id;
        toast(`Avontuur geüpload: ${uploaded.adventure.title}`, 'success');
      }
      if (!adventureId) throw new Error('Kies eerst een avontuur.');
      const data = await plainApi('/api/rooms', {
        method: 'POST',
        body: {
          adventure: adventureId,
          title: titleInput.value.trim(),
          dm_name: dmInput.value.trim() || 'DM',
          characters: charactersInput.value,
        },
      });
      saveToken(data.room.code, data.token);
      enterRoom({ code: data.room.code, token: data.token, role: 'dm' });
    } catch (error) {
      toast(error.message);
    }
  }

  // --------------------------------------------------------------- Speler join
  async function checkJoinCode() {
    const input = $('#mp-join-code');
    if (!input) return;
    const code = input.value.trim().toUpperCase();
    input.value = code;
    const info = $('#mp-join-info');
    const character = $('#mp-join-character');
    MP.joinRoom = null;
    if (code.length < 4) {
      info.innerHTML = '';
      character.innerHTML = '';
      return;
    }
    try {
      const data = await plainApi(`/api/rooms/${encodeURIComponent(code)}`);
      MP.joinRoom = data.room;
      renderJoinInfo();
    } catch (error) {
      info.innerHTML = `<p class="mp-error">${esc(error.message)}</p>`;
      character.innerHTML = '';
    }
  }

  function renderJoinInfo() {
    const room = MP.joinRoom;
    const info = $('#mp-join-info');
    const character = $('#mp-join-character');
    if (!room) { info.innerHTML = ''; character.innerHTML = ''; return; }
    const status = room.status === 'playing' ? 'bezig' : room.status === 'ended' ? 'afgelopen' : 'wacht in de lobby';
    info.innerHTML = `<div class="mp-room-info-card">
      <strong>${esc(room.title)}</strong>
      <span>${esc(room.adventure.title)} · ${plural(room.players || 0, 'speler', 'spelers')} · ${esc(status)}</span>
    </div>`;
    if (room.status === 'ended') {
      character.innerHTML = '<p class="mp-error">Deze sessie is al afgelopen.</p>';
      return;
    }
    if (room.characters === 'dm') {
      character.innerHTML = '<p class="hint">De DM maakt jouw personage. Je komt binnen in de wachtruimte.</p>';
      return;
    }
    const classes = room.adventure.classes || [];
    const races = room.adventure.races || [];
    if (!classes.some((item) => item.id === MP.joinClass)) MP.joinClass = classes[0] ? classes[0].id : null;
    if (!races.some((item) => item.id === MP.joinRace)) MP.joinRace = races[0] ? races[0].id : null;
    character.innerHTML = `<div class="field-row">
      <label class="field" for="mp-join-class"><span>Klasse</span>
        <select id="mp-join-class">${classes.map((item) => `<option value="${esc(item.id)}" ${item.id === MP.joinClass ? 'selected' : ''}>${esc(item.name)} · d${esc(item.hit_die)}</option>`).join('')}</select>
      </label>
      <label class="field" for="mp-join-race"><span>Ras</span>
        <select id="mp-join-race">${races.map((item) => `<option value="${esc(item.id)}" ${item.id === MP.joinRace ? 'selected' : ''}>${esc(item.name)}</option>`).join('')}</select>
      </label>
    </div>
    <p class="hint">Je eigenschappen worden bij binnenkomst met 4d6 gerold.</p>`;
  }

  async function submitJoin(event) {
    event.preventDefault();
    const code = $('#mp-join-code').value.trim().toUpperCase();
    const name = $('#mp-join-name').value.trim();
    if (!code || !name) { toast('Vul een code en je naam in.'); return; }
    if (!MP.joinRoom) await checkJoinCode();
    if (!MP.joinRoom) return;
    const classSelect = $('#mp-join-class');
    const raceSelect = $('#mp-join-race');
    try {
      const data = await plainApi('/api/rooms/join', {
        method: 'POST',
        body: {
          code,
          name,
          class: classSelect ? classSelect.value : '',
          race: raceSelect ? raceSelect.value : '',
        },
      });
      saveToken(code, data.token);
      enterRoom({ code, token: data.token, role: 'player' });
    } catch (error) {
      toast(error.message);
    }
  }

  // ---------------------------------------------------------------- Kamer
  function enterRoom({ code, token, role }) {
    MP.token = token;
    MP.code = code.toUpperCase();
    MP.role = role || null;
    MP.room = null;
    MP.me = null;
    MP.players = [];
    MP.chat = [];
    MP.lastChatId = 0;
    MP.game = null;
    MP.intents = [];
    MP.openIntents = [];
    MP.catalog = null;
    MP.selectedPlayerId = null;
    MP.detail = null;
    MP.detailKey = '';
    MP.detailRollSeq = 0;
    MP.lastRollSeq = 0;
    MP.firstState = true;
    MP.playerKey = '';
    saveToken(MP.code, token);
    rememberRoom(MP.code);
    renderResumeButton();
    setTopTitle('Kamer');
    $('#mp-chat-list').innerHTML = '';
    $('#mp-side').innerHTML = '';
    $('#mp-main').innerHTML = '<p class="muted">Kamer laden…</p>';
    $('#mp-chat-count').textContent = '';
    openOverlay('room');
    history.replaceState(null, '', `#kamer=${MP.code}`);
    startPolling();
  }

  function stopPolling() {
    clearTimeout(MP.pollTimer);
    MP.pollTimer = null;
  }

  function startPolling() {
    stopPolling();
    pollOnce();
  }

  function schedulePoll(delay = 2500) {
    if (MP.closed) return;
    clearTimeout(MP.pollTimer);
    MP.pollTimer = setTimeout(pollOnce, delay);
  }

  async function pollOnce() {
    if (MP.closed || !MP.token) return;
    try {
      const data = await api(`/api/room?chat=${MP.lastChatId}`);
      handleRoomState(data);
      schedulePoll(2500);
    } catch (error) {
      if (error.status === 401 || error.status === 404) {
        toast(error.message);
        removeToken(MP.code || '');
        forgetRoom(MP.code || '');
        renderResumeButton();
        closeOverlay();
        openOverlay('join');
        const input = $('#mp-join-code');
        if (input && MP.code) input.value = MP.code;
      } else {
        schedulePoll(5000);
      }
    }
  }

  function handleRoomState(data) {
    MP.room = data.room;
    MP.me = data.me;
    MP.role = data.me.role;
    MP.players = data.players || [];
    setTopTitle(`${data.room.title} · ${data.room.code}`);

    if (data.chat && data.chat.length) appendChat(data.chat);
    if (MP.role === 'player') {
      MP.intents = data.intents || [];
      const previous = MP.game;
      MP.game = data.game;
      if (data.game && data.game.last_roll) {
        const seq = data.game.last_roll.seq || 0;
        if (MP.firstState || !previous) {
          MP.lastRollSeq = seq;
        } else if (seq > MP.lastRollSeq) {
          MP.lastRollSeq = seq;
          showDice(data.game.last_roll);
        }
      }
      const key = playerRenderKey(data);
      if (key !== MP.playerKey) {
        MP.playerKey = key;
        renderPlayerSide();
        renderPlayerMain();
      }
    } else {
      MP.openIntents = data.open_intents || [];
      MP.catalog = data.catalog || null;
      if (!MP.selectedPlayerId) {
        const firstReady = MP.players.find((player) => player.ready) || MP.players[0];
        if (firstReady) MP.selectedPlayerId = firstReady.id;
      }
      renderDmSide();
      refreshDetail();
      if (!MP.selectedPlayerId) renderDmMain();
    }
    MP.firstState = false;
  }

  // ------------------------------------------------------------------ chat
  function appendChat(messages) {
    const list = $('#mp-chat-list');
    let added = false;
    messages.forEach((message) => {
      if (MP.chat.some((row) => row.id === message.id)) return;
      MP.chat.push(message);
      MP.lastChatId = Math.max(MP.lastChatId, message.id);
      list.insertAdjacentHTML('beforeend', chatEntry(message));
      added = true;
    });
    if (added) {
      list.scrollTop = list.scrollHeight;
      const count = $('#mp-chat-count');
      if (count) count.textContent = `${MP.chat.length} berichten`;
    }
  }

  function chatEntry(message) {
    const role = message.role === 'dm' ? 'dm' : message.role === 'system' ? 'system' : 'player';
    const label = role === 'dm' ? 'DM' : role === 'system' ? '' : message.author;
    return `<div class="chat-entry is-${role}">
      <span class="chat-meta">${label ? `<strong>${esc(label)}</strong>` : ''}<span>${formatTime(message.created_at)}</span></span>
      <p>${esc(message.message)}</p>
    </div>`;
  }

  async function sendChat(event) {
    event.preventDefault();
    const input = $('#mp-chat-input');
    const message = input.value.trim();
    if (!message) return;
    input.value = '';
    try {
      const data = await api('/api/room/chat', { method: 'POST', body: { message } });
      appendChat([data.chat]);
    } catch (error) {
      toast(error.message);
    }
  }

  // ---------------------------------------------------------- speler: scherm
  function playerRenderKey(data) {
    const game = data.game;
    return JSON.stringify({
      room: [data.room.status, data.room.title, data.room.players],
      party: MP.players.map((player) => [player.id, player.name, player.online, player.ready, player.class_name]),
      game: game ? [
        game.game.status, game.game.turn, game.scene.id, game.player.hp, game.player.max_hp,
        game.player.xp, game.player.gold, game.player.level,
        (game.log || []).length,
        game.scene.pending ? [game.scene.pending.label, game.scene.pending.dc] : null,
        game.scene.combat ? [game.scene.combat.round, game.scene.combat.enemies.map((enemy) => [enemy.hp, enemy.alive])] : null,
        (game.scene.choices || []).map((choice) => [choice.index, choice.available]),
        (game.scene.shop || []).map((item) => [item.id, item.affordable]),
        (game.player.inventory || []).map((item) => [item.id, item.qty, item.equipped]),
      ] : null,
      intents: (data.intents || []).map((intent) => [intent.id, intent.status]),
    });
  }

  function renderPlayerSide() {
    const side = $('#mp-side');
    const game = MP.game;
    const room = MP.room;
    const party = MP.players.map((player) => `<li class="mp-party-row">
      <span class="online-dot${player.online ? ' is-on' : ''}"></span>
      <span>${esc(player.name)}</span>
      <small>${player.ready ? esc(player.class_name || '') : 'wacht'}</small>
    </li>`).join('');

    const roomBox = `<section class="mp-room-box">
      <span class="kicker">Kamercode</span>
      <div class="mp-code"><strong>${esc(room.code)}</strong><button type="button" class="mini-btn" data-mp-copy>Kopieer link</button></div>
      <p class="hint">${room.status === 'lobby' ? 'Wacht tot de DM de sessie start.' : room.status === 'ended' ? 'De sessie is afgelopen.' : 'Sessie is bezig.'}</p>
      <button type="button" class="btn btn-ghost btn-small" data-mp-leave>Kamer verlaten</button>
    </section>`;

    let sheet = '<p class="muted">Je personage wordt geladen…</p>';
    if (game) {
      const player = game.player;
      sheet = `<header class="mp-sheet-head">
        <div class="portrait" aria-hidden="true">${esc((player.name || '?').charAt(0).toUpperCase())}</div>
        <div><h2>${esc(player.name)}</h2><p>${esc(player.class_name)}${player.race_name ? ` · ${esc(player.race_name)}` : ''}</p></div>
        <span class="level-pill">niveau ${player.level}</span>
      </header>
      <div class="vitals">
        <div class="vital"><div class="vital-label"><span>HP</span><strong>${player.hp} / ${player.max_hp}</strong></div>
          <div class="bar bar-hp"><span style="width:${pct(player.hp, player.max_hp)}%"></span></div></div>
        <div class="vital"><div class="vital-label"><span>XP</span><strong>${player.xp_next ? `${player.xp} / ${player.xp_next}` : player.xp}</strong></div>
          <div class="bar bar-xp"><span style="width:${player.xp_progress || 0}%"></span></div></div>
      </div>
      <div class="quick-stats"><div><span>AC</span><strong>${player.ac}</strong></div>
        <div><span>Aanval</span><strong>${fmtBonus(player.attack_bonus)}</strong></div>
        <div><span>Goud</span><strong>${player.gold}</strong></div></div>
      <div class="stat-grid">${Object.entries(player.stats || {}).map(([stat, value]) => `<div class="stat${player.primary === stat ? ' is-primary' : ''}">
        <span class="stat-key">${esc(stat)}</span><span class="stat-value">${esc(value)}</span><span class="stat-mod">${fmtBonus(player.mods[stat])}</span></div>`).join('')}</div>
      <section class="mp-inventory"><header><h3>Inventaris</h3><span>${(player.inventory || []).length}</span></header>
        <ul>${(player.inventory || []).map((item) => `<li><span>${esc(item.name)}${item.qty > 1 ? ` ×${item.qty}` : ''}</span>${item.equipped ? '<em>uitgerust</em>' : ''}</li>`).join('') || '<li class="muted">Niets.</li>'}</ul>
        <p class="hint">De DM beheert je voorwerpen.</p>
      </section>`;
    }

    side.innerHTML = `${roomBox}<section class="mp-sheet">${sheet}</section>
      <section class="mp-party"><header><h3>Groep</h3></header><ul>${party || '<li class="muted">Nog niemand.</li>'}</ul></section>`;
  }

  function sceneBanner(scene) {
    if (scene.image) {
      return `<div class="scene-banner" style="background-image:linear-gradient(180deg,rgba(8,12,10,.15),rgba(8,12,10,.82)),url('${esc(scene.image)}')">
        <div class="scene-banner-text"><span class="kicker">Locatie</span><h1>${esc(scene.title)}</h1></div></div>`;
    }
    return `<div class="scene-banner is-plain"><div class="scene-banner-text"><span class="kicker">Locatie</span><h1>${esc(scene.title)}</h1></div></div>`;
  }

  function combatReadOnly(scene, player) {
    const combat = scene.combat;
    const alive = combat.enemies.filter((enemy) => enemy.alive).length;
    return `<section class="combat-panel">
      <header class="combat-head">
        <div><span class="kicker">Gevecht · ronde ${combat.round}</span><h3>${alive} ${alive === 1 ? 'vijand' : 'vijanden'} tegenover je</h3></div>
        <div class="combat-meta"><span>AC ${player.ac}</span><span>aanval ${fmtBonus(player.attack_bonus)}</span></div>
      </header>
      <div class="enemy-grid">${combat.enemies.map((enemy) => `<article class="enemy${enemy.alive ? '' : ' is-dead'}">
        <div class="enemy-top"><h4>${esc(enemy.name)}</h4><span>AC ${enemy.ac}</span></div>
        <div class="bar bar-enemy"><span style="width:${pct(enemy.hp, enemy.max_hp)}%"></span></div>
        <div class="enemy-foot"><span>${enemy.hp} / ${enemy.max_hp} HP</span>${enemy.alive ? '' : '<span class="dead-tag">verslagen</span>'}</div>
      </article>`).join('')}</div>
      <p class="hint">De DM rolt jouw aanvallen en de aanvallen van de vijanden.</p>
    </section>`;
  }

  function pendingReadOnly(scene) {
    const check = scene.pending;
    return `<section class="check-panel">
      <span class="kicker">Controle</span>
      <div class="d20-glyph" aria-hidden="true"><span>d20</span></div>
      <h3>${esc(check.label)}</h3>
      <p class="check-formula">d20 ${fmtBonus(check.bonus)} tegen DC ${check.dc} · ${esc(check.stat_label)}</p>
      <p class="hint">De DM rolt deze controle voor je.</p>
    </section>`;
  }

  function shopReadOnly(scene, player) {
    if (!scene.shop || !scene.shop.length) return '';
    return `<section class="shop"><header class="shop-head">
      <div><span class="kicker">Koopwaar</span><h3>Markt</h3></div><span class="gold-badge">${player.gold} goud</span>
    </header><div class="shop-grid">${scene.shop.map((item) => `<article class="shop-item">
      <div class="shop-top"><h4>${esc(item.name)}</h4><span class="price">${item.price} goud</span></div>
      <p>${esc(item.description)}</p>
      <p class="hint">Vraag de DM om dit te kopen.</p>
    </article>`).join('')}</div></section>`;
  }

  function endingCard(scene, status) {
    const ending = scene.ending || { type: status === 'won' ? 'victory' : 'defeat', title: status === 'won' ? 'Overwinning' : 'Einde' };
    const victory = ending.type === 'victory';
    return `<section class="ending-card ${victory ? 'is-victory' : 'is-defeat'}">
      <span class="ending-kicker">${victory ? 'Overwinning' : 'Einde'}</span>
      <h2>${esc(ending.title || (victory ? 'Gewonnen' : 'Verslagen'))}</h2>
      <p>${victory ? 'Je verhaal is volbracht. De DM kan de sessie afronden of je verder laten spelen.' : 'Dit avontuur eindigde hier. De DM kan je opnieuw op pad sturen.'}</p>
    </section>`;
  }

  function renderPlayerMain() {
    if (MP.role !== 'player') return;
    const main = $('#mp-main');
    const scrollTop = main.scrollTop;
    const oldInput = $('#mp-intent-input');
    const keepInput = oldInput ? {
      value: oldInput.value,
      focused: document.activeElement === oldInput,
      start: oldInput.selectionStart,
      end: oldInput.selectionEnd,
    } : null;
    const room = MP.room;
    const game = MP.game;
    const notices = [];
    if (room.status === 'lobby') {
      notices.push('<div class="mp-banner is-info"><strong>Wacht op de DM</strong><span>De sessie is nog niet gestart. Je kunt al wel chatten.</span></div>');
    } else if (room.status === 'ended') {
      notices.push('<div class="mp-banner is-warn"><strong>De sessie is afgelopen</strong><span>Je kunt de chat nog lezen.</span></div>');
    }
    if (!game) {
      main.innerHTML = `${notices.join('')}<div class="mp-banner is-info"><strong>Je personage wordt gemaakt</strong><span>De DM deelt jouw held uit. Dit scherm werkt vanzelf bij.</span></div>`;
      main.scrollTop = scrollTop;
      return;
    }

    const scene = game.scene;
    const status = game.game.status;
    const isEnding = Boolean(scene.ending) || status !== 'active';
    let extra = '';
    if (isEnding) extra = endingCard(scene, status);
    else if (scene.combat) extra = combatReadOnly(scene, game.player);
    else if (scene.pending) extra = pendingReadOnly(scene);
    else {
      const choices = (scene.choices || []).filter((choice) => choice.available);
      extra = shopReadOnly(scene, game.player) + (choices.length ? `<section class="mp-suggestions">
        <span class="kicker">Mogelijke acties</span>
        <p class="hint">Klik om de tekst in je actieveld te zetten. De DM beslist wat er echt gebeurt.</p>
        <div class="mp-suggestion-grid">${choices.map((choice) => `<button type="button" class="mp-suggestion" data-mp-suggest="${esc(choice.text)}">
          <span>${esc(choice.text)}</span>${choice.check ? `<small>d20 · ${esc(choice.check.stat)} · DC ${choice.check.dc}</small>` : ''}
        </button>`).join('')}</div>
      </section>` : '');
    }

    const intents = (MP.intents || []).map((intent) => `<li class="mp-intent is-${esc(intent.status)}">
      <p>${esc(intent.message)}</p><span>${esc(INTENT_LABELS[intent.status] || intent.status)}</span></li>`).join('');

    main.innerHTML = `${notices.join('')}<div class="mp-room-head">
      <div><span class="kicker">${esc(room.adventure.title)}</span><h2>${esc(room.title)}</h2></div>
      <div class="mp-room-head-meta"><span class="mp-code-pill">code ${esc(room.code)}</span><span class="status status-${esc(status)}">${esc(room.status === 'lobby' ? 'in de lobby' : room.status === 'ended' ? 'afgelopen' : (STATUS_LABELS[status] || status))}</span></div>
    </div>
    <article class="scene-card${isEnding ? ' is-ending' : ''}">
      ${sceneBanner(scene)}
      <div class="scene-content"><div class="scene-text">${formatText(scene.text)}</div>${extra}</div>
    </article>
    <section class="mp-intent-section">
      <header><h3>Wat wil je doen?</h3><span class="hint">De DM leest dit en beslist.</span></header>
      <form id="mp-intent-form" class="mp-intent-form">
        <input id="mp-intent-input" maxlength="500" placeholder="Bijv. Ik open voorzichtig de deur en luister…" autocomplete="off" ${room.status === 'ended' ? 'disabled' : ''}>
        <button class="btn btn-primary" type="submit" ${room.status === 'ended' ? 'disabled' : ''}>Stuur naar de DM</button>
      </form>
      ${intents ? `<ul class="mp-intent-list">${intents}</ul>` : ''}
    </section>`;
    main.scrollTop = scrollTop;
    if (keepInput && (keepInput.value || keepInput.focused)) {
      const input = $('#mp-intent-input');
      if (input) {
        input.value = keepInput.value;
        if (keepInput.focused) {
          input.focus({ preventScroll: true });
          try {
            input.setSelectionRange(keepInput.start, keepInput.end);
          } catch (_error) { /* sommige inputs ondersteunen dit niet */ }
        }
      }
    }
  }

  async function sendIntent(event) {
    event.preventDefault();
    const input = $('#mp-intent-input');
    const message = input.value.trim();
    if (!message) return;
    try {
      const data = await api('/api/room/intent', { method: 'POST', body: { message } });
      input.value = '';
      MP.intents.unshift(data.intent);
      renderPlayerMain();
    } catch (error) {
      toast(error.message);
    }
  }

  // ------------------------------------------------------------- DM: scherm
  function renderDmSide() {
    const side = $('#mp-side');
    const room = MP.room;
    const players = MP.players.map((player) => {
      const selected = MP.selectedPlayerId === player.id ? ' is-selected' : '';
      const ready = player.ready;
      const badges = [];
      if (!ready) badges.push('<span class="mini-badge">geen personage</span>');
      if (player.in_combat) badges.push('<span class="mini-badge is-danger">gevecht</span>');
      if (player.has_pending) badges.push('<span class="mini-badge is-check">controle</span>');
      if (player.open_intents) badges.push(`<span class="mini-badge is-intent">${player.open_intents} actie${player.open_intents === 1 ? '' : 's'}</span>`);
      return `<button type="button" class="mp-player${selected}${ready ? '' : ' is-empty'}" data-mp-select-player="${esc(player.id)}">
        <span class="mp-player-top"><span class="online-dot${player.online ? ' is-on' : ''}"></span><strong>${esc(player.name)}</strong>
          <small>${ready ? `niveau ${player.level} · ${esc(player.class_name || '')}` : 'wacht'}</small></span>
        ${ready ? `<span class="mp-player-meta"><span>${esc(player.scene_title || '')}</span><span>${player.hp}/${player.max_hp} HP</span><span>${player.gold} goud</span></span>
          <span class="bar bar-hp"><span style="width:${pct(player.hp, player.max_hp)}%"></span></span>` : '<span class="mp-player-meta">Maak een personage voor deze speler.</span>'}
        <span class="mp-player-badges">${badges.join('')}</span>
      </button>`;
    }).join('') || '<p class="muted">Nog geen spelers. Deel de code.</p>';

    side.innerHTML = `<section class="mp-room-box">
      <span class="kicker">Kamercode</span>
      <div class="mp-code"><strong>${esc(room.code)}</strong><button type="button" class="mini-btn" data-mp-copy>Kopieer link</button></div>
      <p class="hint">${plural(room.players || 0, 'speler', 'spelers')} · ${MP.players.filter((player) => player.online).length} online · personages: ${room.characters === 'dm' ? 'DM maakt ze' : 'spelers maken ze'}</p>
      <div class="mp-room-actions">
        ${room.status !== 'playing' ? '<button type="button" class="btn btn-primary btn-small" data-mp-start>Sessie starten</button>' : '<button type="button" class="btn btn-small" data-mp-end>Sessie beëindigen</button>'}
        <button type="button" class="btn btn-ghost btn-small" data-mp-delete-room>Kamer sluiten</button>
      </div>
    </section>
    <section class="mp-player-list"><header><h3>Spelers</h3><span class="muted">${MP.players.length}</span></header>${players}</section>`;
  }

  async function refreshDetail() {
    if (MP.role !== 'dm' || !MP.selectedPlayerId || MP.closed) return;
    try {
      const data = await api(`/api/room/player/${encodeURIComponent(MP.selectedPlayerId)}`);
      MP.detail = data;
      const game = data.game;
      const key = game ? JSON.stringify([
        game.game.turn, game.game.status, game.scene.id, game.player.hp, game.player.gold,
        (game.log || []).length, game.scene.combat ? game.scene.combat.round : 0,
        game.scene.combat ? game.scene.combat.enemies.map((enemy) => enemy.hp) : null,
        game.scene.pending ? game.scene.pending.label : null,
        (data.intents || []).map((intent) => `${intent.id}:${intent.status}`),
      ]) : 'empty';
      const active = document.activeElement;
      const typing = active && active.closest && active.closest('#mp-main') && ['INPUT', 'SELECT', 'TEXTAREA'].includes(active.tagName);
      if (key !== MP.detailKey && !typing) {
        MP.detailKey = key;
        renderDmMain();
      }
      if (game && game.last_roll) {
        const seq = game.last_roll.seq || 0;
        if (seq > MP.detailRollSeq) {
          const first = MP.detailRollSeq === 0;
          MP.detailRollSeq = seq;
          if (!first) showDice(game.last_roll);
        }
      }
    } catch (error) {
      if (error.status === 404) {
        MP.selectedPlayerId = null;
        MP.detail = null;
        renderDmMain();
      }
    }
  }

  function sceneOptions(selected, includeEmpty = false) {
    const scenes = (MP.catalog && MP.catalog.scenes) || [];
    const options = scenes.map((scene) => `<option value="${esc(scene.id)}" ${scene.id === selected ? 'selected' : ''}>${esc(scene.title)}${scene.has_combat ? ' ⚔' : ''}${scene.ending ? ' ✦' : ''}</option>`);
    if (includeEmpty) options.unshift('<option value="">— blijf in dezelfde scène —</option>');
    return options.join('');
  }

  function itemOptions(selected) {
    return ((MP.catalog && MP.catalog.items) || []).map((item) => `<option value="${esc(item.id)}" ${item.id === selected ? 'selected' : ''}>${esc(item.name)}${item.type === 'consumable' ? ' (drankje)' : ''}</option>`).join('');
  }

  function statOptions(selected) {
    return Object.entries(STAT_LABELS).map(([id, label]) => `<option value="${id}" ${id === selected ? 'selected' : ''}>${label}</option>`).join('');
  }

  function renderDmMain() {
    if (MP.role !== 'dm') return;
    const main = $('#mp-main');
    if (!MP.selectedPlayerId || !MP.detail) {
      main.innerHTML = `<div class="mp-welcome">
        <span class="kicker">Jij bent de DM</span>
        <h2>Deel de code <strong>${esc(MP.room.code)}</strong></h2>
        <p class="muted">Spelers komen binnen via de code of de kopieerlink. Kies links een speler om diens scène, controles en gevecht te besturen.</p>
        <ol class="mp-steps">
          <li>Deel de code met je spelers.</li>
          <li>Start de sessie als iedereen binnen is.</li>
          <li>Lees de acties van je spelers en bepaal wat er gebeurt.</li>
        </ol>
      </div>`;
      return;
    }

    const data = MP.detail;
    const player = data.player;
    const game = data.game;
    const intents = data.intents || [];
    const openIntents = intents.filter((intent) => intent.status === 'open');

    const header = `<div class="mp-dm-head">
      <div><span class="kicker">Geselecteerde speler</span><h2>${esc(player.name)}</h2>
        <p class="muted">${player.ready ? `${esc(player.class_name || '')}${player.race_name ? ` · ${esc(player.race_name)}` : ''} · niveau ${player.level}` : 'Nog geen personage'}</p></div>
      <div class="mp-dm-vitals">${player.ready ? `<span>HP <strong>${player.hp}/${player.max_hp}</strong></span><span>AC <strong>${player.ac || '—'}</strong></span><span>Goud <strong>${player.gold}</strong></span><span class="status status-${esc(player.status)}">${esc(STATUS_LABELS[player.status] || player.status)}</span>` : ''}</div>
    </div>`;

    if (!player.ready) {
      main.innerHTML = `${header}
        <section class="mp-card"><header><h3>Personage maken</h3></header>
          <p class="hint">Deze speler wacht op een held. Kies een klasse en ras; de eigenschappen worden gerold.</p>
          <form id="mp-create-player-form" class="mp-form">
            <div class="field-row">
              <label class="field"><span>Naam</span><input id="mp-cp-name" maxlength="40" value="${esc(player.name)}"></label>
              <label class="field"><span>Klasse</span><select id="mp-cp-class">${((MP.catalog && MP.catalog.classes) || []).map((cls) => `<option value="${esc(cls.id)}">${esc(cls.name)} · d${esc(cls.hit_die)}</option>`).join('')}</select></label>
              <label class="field"><span>Ras</span><select id="mp-cp-race">${((MP.catalog && MP.catalog.races) || []).map((race) => `<option value="${esc(race.id)}">${esc(race.name)}</option>`).join('')}</select></label>
            </div>
            <button class="btn btn-primary" type="submit">Personage maken</button>
          </form>
        </section>`;
      return;
    }

    const scene = game.scene;
    const isEnding = Boolean(scene.ending) || game.game.status !== 'active';
    const inventory = (game.player.inventory || []).map((item) => `<li class="mp-inv-row">
      <span>${esc(item.name)}${item.qty > 1 ? ` ×${item.qty}` : ''}${item.equipped ? ' <em>(uitgerust)</em>' : ''}</span>
      <span class="mp-inv-actions">
        ${item.usable ? `<button type="button" class="mini-btn" data-mp-use="${esc(item.id)}">Gebruik</button>` : ''}
        ${item.equippable && !item.equipped ? `<button type="button" class="mini-btn" data-mp-equip="${esc(item.id)}">Uitrusten</button>` : ''}
      </span></li>`).join('') || '<li class="muted">Geen voorwerpen.</li>';

    const shop = (scene.shop || []).map((item) => `<li class="mp-inv-row"><span>${esc(item.name)} <em>${item.price} goud</em></span>
      <button type="button" class="mini-btn" data-mp-buy="${esc(item.id)}" ${item.affordable ? '' : 'disabled'}>Kopen</button></li>`).join('');

    const choices = (scene.choices || []).map((choice) => `<li class="mp-choice-row${choice.available ? '' : ' is-locked'}">
      <span><strong>${String(choice.index + 1).padStart(2, '0')}</strong> ${esc(choice.text)}${choice.check ? ` <em>d20 · ${esc(choice.check.stat)} · DC ${choice.check.dc}</em>` : ''}${choice.available ? '' : ` <small>${esc(choice.reason || 'niet beschikbaar')}</small>`}</span>
      <button type="button" class="mini-btn" data-mp-choice="${choice.index}" ${choice.available ? '' : 'disabled'}>Voer uit</button></li>`).join('') || '<li class="muted">Deze scène heeft geen keuzes; gebruik de scènekiezer.</li>';

    const intentList = openIntents.map((intent) => `<li class="mp-intent is-open">
      <p>${esc(intent.message)}</p>
      <span class="mp-intent-actions">
        <button type="button" class="mini-btn" data-mp-intent-handle="${intent.id}">Behandeld</button>
        <button type="button" class="mini-btn" data-mp-intent-dismiss="${intent.id}">Negeren</button>
      </span></li>`).join('') || '<li class="muted">Geen openstaande acties.</li>';

    const pending = scene.pending ? `<div class="mp-pending">
      <strong>${esc(scene.pending.label)}</strong>
      <span>d20 ${fmtBonus(scene.pending.bonus)} tegen DC ${scene.pending.dc} · ${esc(scene.pending.stat_label)}</span>
      <div class="mp-button-row">
        <button type="button" class="btn btn-primary btn-small" data-mp-roll>Rol d20</button>
        <button type="button" class="btn btn-small" data-mp-force-success>Forceer succes</button>
        <button type="button" class="btn btn-small" data-mp-force-fail>Forceer mislukking</button>
      </div>
    </div>` : '';

    const combat = scene.combat ? `<section class="mp-card"><header><h3>Gevecht · ronde ${scene.combat.round}</h3></header>
      <div class="enemy-grid">${scene.combat.enemies.map((enemy, index) => `<article class="enemy${enemy.alive ? '' : ' is-dead'}">
        <div class="enemy-top"><h4>${esc(enemy.name)}</h4><span>AC ${enemy.ac}</span></div>
        <div class="bar bar-enemy"><span style="width:${pct(enemy.hp, enemy.max_hp)}%"></span></div>
        <div class="enemy-foot"><span>${enemy.hp} / ${enemy.max_hp} HP</span>
          ${enemy.alive ? `<button type="button" class="btn btn-danger btn-small" data-mp-attack="${index}">Aanvallen</button>` : '<span class="dead-tag">verslagen</span>'}</div>
      </article>`).join('')}</div>
      <div class="mp-button-row">
        ${scene.combat.can_flee ? '<button type="button" class="btn btn-ghost btn-small" data-mp-flee>Vluchten</button>' : ''}
        <button type="button" class="btn btn-small" data-mp-victory>Victory</button>
        <button type="button" class="btn btn-small" data-mp-defeat>Defeat</button>
      </div></section>` : `<section class="mp-card"><header><h3>Gevecht</h3></header>
        <p class="hint">${player.scene_has_combat ? 'Deze scène heeft een gevecht. Start het wanneer je wil.' : 'Deze scène heeft geen gevecht.'}</p>
        ${player.scene_has_combat ? '<button type="button" class="btn btn-small" data-mp-combat-start>Gevecht starten</button>' : ''}
      </section>`;

    main.innerHTML = `${header}
      <div class="mp-dm-status">
        <span class="mp-code-pill">scène: ${esc(scene.title)}</span>
        <span class="hint">${isEnding ? 'Dit is een eindscène.' : 'Actief.'}</span>
        <span class="mp-button-row">
          <button type="button" class="btn btn-small" data-mp-victory>Verklaar overwinning</button>
          <button type="button" class="btn btn-small" data-mp-defeat>Verklaar nederlaag</button>
          <button type="button" class="btn btn-ghost btn-small" data-mp-remove-player>Speler verwijderen</button>
        </span>
      </div>

      <section class="mp-card"><header><h3>Acties van ${esc(player.name)}</h3><span class="muted">${openIntents.length} open</span></header>
        <ul class="mp-intent-list">${intentList}</ul></section>

      <section class="mp-card"><header><h3>Scène</h3></header>
        <form id="mp-scene-form" class="mp-form-inline">
          <label class="field"><span>Ga naar scène</span><select id="mp-scene-select">${sceneOptions(scene.id)}</select></label>
          <button class="btn btn-primary btn-small" type="submit">Verplaats</button>
        </form>
        <div class="mp-scene-preview">
          ${sceneBanner(scene)}
          <details><summary>Scènetekst tonen</summary><div class="scene-text">${formatText(scene.text)}</div></details>
        </div>
        <ul class="mp-choice-list">${choices}</ul>
      </section>

      <section class="mp-card"><header><h3>Controle</h3></header>
        ${pending || `<form id="mp-check-form" class="mp-form">
          <div class="field-row">
            <label class="field"><span>Eigenschap</span><select id="mp-check-stat">${statOptions('WIS')}</select></label>
            <label class="field"><span>DC</span><input id="mp-check-dc" type="number" min="1" max="40" value="12"></label>
          </div>
          <div class="field-row">
            <label class="field"><span>Bij succes naar</span><select id="mp-check-success">${sceneOptions('', true)}</select></label>
            <label class="field"><span>Bij mislukking naar</span><select id="mp-check-fail">${sceneOptions('', true)}</select></label>
          </div>
          <label class="field"><span>Label (optioneel)</span><input id="mp-check-label" maxlength="120" placeholder="Bijv. De deur forceren (Kracht, DC 12)"></label>
          <button class="btn btn-primary btn-small" type="submit">Controle klaarzetten</button>
        </form>`}
      </section>

      ${combat}

      <section class="mp-card"><header><h3>Effecten</h3></header>
        <form id="mp-effect-form" class="mp-form">
          <div class="field-row">
            <label class="field"><span>HP</span><input id="mp-fx-hp" type="number" value="0"></label>
            <label class="field"><span>Goud</span><input id="mp-fx-gold" type="number" value="0"></label>
            <label class="field"><span>XP</span><input id="mp-fx-xp" type="number" value="0"></label>
          </div>
          <div class="field-row">
            <label class="field"><span>Voorwerp geven</span><select id="mp-fx-item">${itemOptions('')}</select></label>
            <label class="field"><span>Aantal</span><input id="mp-fx-qty" type="number" min="1" value="1"></label>
          </div>
          <div class="field-row">
            <label class="field"><span>Voorwerp afnemen</span><select id="mp-fx-remove">${itemOptions('')}</select></label>
            <label class="field"><span>Flag</span><input id="mp-fx-flag" maxlength="60" placeholder="optioneel"></label>
          </div>
          <button class="btn btn-primary btn-small" type="submit">Pas toe</button>
        </form>
        <form id="mp-note-form" class="mp-form-inline">
          <label class="field"><span>Verhaalregel naar de speler</span><input id="mp-note-input" maxlength="500" placeholder="Bijv. De deur zwaait kreunend open."></label>
          <button class="btn btn-small" type="submit">Stuur</button>
        </form>
      </section>

      <section class="mp-card"><header><h3>Inventaris en markt</h3></header>
        <div class="mp-two-col">
          <ul class="mp-inv-list">${inventory}</ul>
          <ul class="mp-inv-list">${shop || '<li class="muted">Geen koopwaar in deze scène.</li>'}</ul>
        </div>
      </section>`;
  }

  // ------------------------------------------------------------- DM-acties
  async function dmAction(suffix, body = {}, options = {}) {
    if (!MP.selectedPlayerId) return;
    try {
      const data = await api(`/api/room/player/${encodeURIComponent(MP.selectedPlayerId)}${suffix}`, {
        method: options.method || 'POST',
        body: options.method === 'DELETE' ? undefined : body,
      });
      if (data.last_roll) showDice(data.last_roll);
      if (data.deleted) {
        MP.selectedPlayerId = null;
        MP.detail = null;
        MP.detailKey = '';
      } else {
        await refreshDetail();
      }
      await pollOnce();
    } catch (error) {
      toast(error.message);
    }
  }

  async function submitScene(event) {
    event.preventDefault();
    const scene = $('#mp-scene-select').value;
    if (scene) await dmAction('/scene', { scene });
  }

  async function submitCheck(event) {
    event.preventDefault();
    await dmAction('/check', {
      stat: $('#mp-check-stat').value,
      dc: Number($('#mp-check-dc').value),
      label: $('#mp-check-label').value.trim(),
      success_to: $('#mp-check-success').value || null,
      fail_to: $('#mp-check-fail').value || null,
    });
  }

  async function submitEffect(event) {
    event.preventDefault();
    const effects = [];
    const hp = Number($('#mp-fx-hp').value) || 0;
    const gold = Number($('#mp-fx-gold').value) || 0;
    const xp = Number($('#mp-fx-xp').value) || 0;
    const item = $('#mp-fx-item').value;
    const qty = Math.max(1, Number($('#mp-fx-qty').value) || 1);
    const removeItem = $('#mp-fx-remove').value;
    const flag = $('#mp-fx-flag').value.trim();
    if (hp) effects.push({ type: 'hp', amount: hp });
    if (gold) effects.push({ type: 'gold', amount: gold });
    if (xp) effects.push({ type: 'xp', amount: xp });
    if (item) effects.push({ type: 'item', item, qty });
    if (removeItem) effects.push({ type: 'remove_item', item: removeItem, qty });
    if (flag) effects.push({ type: 'flag', flag });
    if (!effects.length) { toast('Vul minstens één effect in.'); return; }
    await dmAction('/effect', { effects });
  }

  async function submitNote(event) {
    event.preventDefault();
    const input = $('#mp-note-input');
    const message = input.value.trim();
    if (!message) return;
    input.value = '';
    await dmAction('/note', { message });
  }

  async function submitCreatePlayer(event) {
    event.preventDefault();
    await dmAction('/create', {
      name: $('#mp-cp-name').value.trim(),
      class: $('#mp-cp-class').value,
      race: $('#mp-cp-race').value,
    });
    await pollOnce();
  }

  // --------------------------------------------------------------- copy/link
  async function copyJoinLink() {
    const link = `${location.origin}/#kamer=${MP.code}`;
    try {
      await navigator.clipboard.writeText(link);
      toast('Link gekopieerd.', 'success');
    } catch (_error) {
      const area = document.createElement('textarea');
      area.value = link;
      document.body.appendChild(area);
      area.select();
      try { document.execCommand('copy'); toast('Link gekopieerd.', 'success'); }
      catch (error) { toast(`Deel deze link: ${link}`); }
      area.remove();
    }
  }

  // ---------------------------------------------------------------- dice
  function showDice(roll) {
    const overlay = $('#dice-overlay');
    if (!overlay) return;
    let verdict = roll.success ? 'Geslaagd' : 'Mislukt';
    if (roll.kind === 'attack') verdict = roll.success ? (roll.critical ? 'Kritieke treffer!' : 'Raak!') : 'Mis!';
    if (roll.kind === 'flee') verdict = roll.success ? 'Ontsnapt!' : 'Vluchten mislukt';
    const targetLabel = roll.kind === 'attack' ? 'AC' : 'DC';
    const forced = Boolean(roll.forced);
    const diceText = forced ? 'DM-besluit' : ((roll.dice || []).join(' + ') || '—');
    overlay.innerHTML = `<div class="dice-card ${roll.success ? 'is-success' : 'is-fail'}">
      <span class="dice-kicker">${esc(roll.label || 'Dobbelworp')}</span>
      <div class="dice-ring"><span class="dice-number">${esc(diceText)}</span></div>
      <p class="dice-formula">${forced ? 'De DM beslist' : `d20 ${fmtBonus(roll.bonus)} = <strong>${roll.total}</strong>`}${roll.dc != null ? ` <span>tegen ${targetLabel} ${roll.dc}</span>` : ''}</p>
      <span class="dice-verdict">${esc(verdict)}</span>
    </div>`;
    overlay.classList.remove('hidden');
    void overlay.offsetWidth;
    overlay.classList.add('is-visible');
    clearTimeout(showDice.timer);
    showDice.timer = setTimeout(() => {
      overlay.classList.remove('is-visible');
      setTimeout(() => overlay.classList.add('hidden'), 220);
    }, 3600);
  }

  // ------------------------------------------------------------- events
  document.addEventListener('click', async (event) => {
    const select = event.target.closest('[data-mp-select-player]');
    if (select) {
      MP.selectedPlayerId = select.dataset.mpSelectPlayer;
      MP.detail = null;
      MP.detailKey = '';
      MP.detailRollSeq = 0;
      renderDmSide();
      $('#mp-main').innerHTML = '<p class="muted">Speler laden…</p>';
      await refreshDetail();
      return;
    }

    const suggest = event.target.closest('[data-mp-suggest]');
    if (suggest) {
      const input = $('#mp-intent-input');
      if (input) { input.value = suggest.dataset.mpSuggest; input.focus(); }
      return;
    }

    if (event.target.closest('[data-mp-copy]')) { copyJoinLink(); return; }

    const handlers = [
      ['[data-mp-roll]', () => dmAction('/roll')],
      ['[data-mp-force-success]', () => dmAction('/force', { success: true })],
      ['[data-mp-force-fail]', () => dmAction('/force', { success: false })],
      ['[data-mp-combat-start]', () => dmAction('/combat/start', {})],
      ['[data-mp-flee]', () => dmAction('/combat/flee', {})],
      ['[data-mp-victory]', () => dmAction('/combat/victory', {})],
      ['[data-mp-defeat]', () => dmAction('/combat/defeat', {})],
    ];
    for (const [selector, handler] of handlers) {
      const button = event.target.closest(selector);
      if (button) { event.preventDefault(); await handler(); return; }
    }

    const attack = event.target.closest('[data-mp-attack]');
    if (attack) { await dmAction('/combat/attack', { target: Number(attack.dataset.mpAttack) }); return; }

    const choice = event.target.closest('[data-mp-choice]');
    if (choice) { await dmAction('/choice', { choice: Number(choice.dataset.mpChoice) }); return; }

    const use = event.target.closest('[data-mp-use]');
    if (use) { await dmAction('/use', { item: use.dataset.mpUse }); return; }

    const equip = event.target.closest('[data-mp-equip]');
    if (equip) { await dmAction('/equip', { item: equip.dataset.mpEquip }); return; }

    const buy = event.target.closest('[data-mp-buy]');
    if (buy) { await dmAction('/buy', { item: buy.dataset.mpBuy }); return; }

    const handle = event.target.closest('[data-mp-intent-handle]');
    if (handle) {
      try {
        await api(`/api/room/intent/${handle.dataset.mpIntentHandle}`, { method: 'POST', body: { action: 'handled' } });
        await refreshDetail();
        await pollOnce();
      } catch (error) { toast(error.message); }
      return;
    }
    const dismiss = event.target.closest('[data-mp-intent-dismiss]');
    if (dismiss) {
      try {
        await api(`/api/room/intent/${dismiss.dataset.mpIntentDismiss}`, { method: 'POST', body: { action: 'dismissed' } });
        await refreshDetail();
        await pollOnce();
      } catch (error) { toast(error.message); }
      return;
    }

    if (event.target.closest('[data-mp-start]')) {
      try { await api('/api/room/start', { method: 'POST', body: {} }); await pollOnce(); }
      catch (error) { toast(error.message); }
      return;
    }
    if (event.target.closest('[data-mp-end]')) {
      if (!confirm('De sessie beëindigen? Spelers kunnen daarna niet meer verder spelen.')) return;
      try { await api('/api/room/end', { method: 'POST', body: {} }); await pollOnce(); }
      catch (error) { toast(error.message); }
      return;
    }
    if (event.target.closest('[data-mp-delete-room]')) {
      if (!confirm('De kamer en alle spellen verwijderen? Dit kan niet ongedaan worden gemaakt.')) return;
      try {
        await api('/api/room', { method: 'DELETE' });
        removeToken(MP.code);
        forgetRoom(MP.code);
        closeOverlay();
        toast('Kamer gesloten.', 'success');
        setTimeout(() => location.reload(), 300);
      } catch (error) { toast(error.message); }
      return;
    }
    if (event.target.closest('[data-mp-leave]')) {
      if (!confirm('De kamer verlaten? Je personage wordt verwijderd.')) return;
      try {
        await api('/api/room/leave', { method: 'POST', body: {} });
      } catch (_error) { /* toch lokaal opruimen */ }
      removeToken(MP.code);
      forgetRoom(MP.code);
      renderResumeButton();
      closeOverlay();
      toast('Je hebt de kamer verlaten.', 'success');
      return;
    }
    if (event.target.closest('[data-mp-remove-player]')) {
      if (!MP.selectedPlayerId) return;
      if (!confirm('Deze speler uit de kamer verwijderen?')) return;
      await dmAction('', {}, { method: 'DELETE' });
    }
  });

  document.addEventListener('submit', (event) => {
    const form = event.target;
    if (form.id === 'mp-create-form') { event.preventDefault(); submitCreate(event); }
    else if (form.id === 'mp-join-form') { event.preventDefault(); submitJoin(event); }
    else if (form.id === 'mp-chat-form') { event.preventDefault(); sendChat(event); }
    else if (form.id === 'mp-intent-form') { event.preventDefault(); sendIntent(event); }
    else if (form.id === 'mp-scene-form') { event.preventDefault(); submitScene(event); }
    else if (form.id === 'mp-check-form') { event.preventDefault(); submitCheck(event); }
    else if (form.id === 'mp-effect-form') { event.preventDefault(); submitEffect(event); }
    else if (form.id === 'mp-note-form') { event.preventDefault(); submitNote(event); }
    else if (form.id === 'mp-create-player-form') { event.preventDefault(); submitCreatePlayer(event); }
  });

  function bindStatic() {
    const create = $('#mp-create-open');
    if (create) create.addEventListener('click', () => openOverlay('create'));
    const join = $('#mp-join-open');
    if (join) join.addEventListener('click', () => {
      MP.joinRoom = null;
      $('#mp-join-info').innerHTML = '';
      $('#mp-join-character').innerHTML = '';
      openOverlay('join');
    });
    const close = $('#mp-close');
    if (close) close.addEventListener('click', () => closeOverlay());
    const resume = $('#mp-resume-open');
    if (resume) resume.addEventListener('click', () => {
      const code = resume.dataset.code;
      const token = code ? readToken(code) : null;
      if (code && token) enterRoom({ code, token, role: null });
      else { forgetRoom(code); renderResumeButton(); }
    });
    const code = $('#mp-join-code');
    if (code) {
      code.addEventListener('blur', checkJoinCode);
      code.addEventListener('change', checkJoinCode);
      code.addEventListener('input', () => { if (code.value.trim().length >= 4) checkJoinCode(); });
    }
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !MP.closed) closeOverlay();
    });
  }

  // ------------------------------------------------------------------- boot
  async function boot() {
    bindStatic();
    renderResumeButton();
    const match = location.hash.match(/^#kamer=([A-Za-z0-9]+)$/);
    if (!match) return;
    const code = match[1].toUpperCase();
    MP.code = code;
    const token = readToken(code);
    if (token) {
      MP.token = token;
      enterRoom({ code, token, role: null });
      return;
    }
    openOverlay('join');
    $('#mp-join-code').value = code;
    await checkJoinCode();
  }

  boot();
})();
