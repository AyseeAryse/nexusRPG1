/* ============================================================
   NEXUS RPG — Client Application v3 (all fixes)
   ============================================================ */

// ---- Toast Notification System ----
function showToast(message, type = 'error', duration = 4000) {
    let container = document.getElementById('toast-container');
    if (!container) {
        container = document.createElement('div');
        container.id = 'toast-container';
        container.style.cssText = 'position:fixed;top:16px;right:16px;z-index:9999;display:flex;flex-direction:column;gap:8px;max-width:400px;';
        document.body.appendChild(container);
        // Add animation
        const style = document.createElement('style');
        style.textContent = '@keyframes slideIn{from{transform:translateX(100%);opacity:0}to{transform:translateX(0);opacity:1}}';
        document.head.appendChild(style);
    }
    const toast = document.createElement('div');
    const colors = { error: '#ff4444', success: '#44ff44', info: '#44aaff', warning: '#ffaa00' };
    const icons = { error: '❌', success: '✅', info: 'ℹ️', warning: '⚠️' };
    toast.style.cssText = `padding:12px 16px;border-radius:8px;color:#fff;font-size:14px;background:${colors[type]||colors.info}33;border:1px solid ${colors[type]||colors.info};backdrop-filter:blur(10px);animation:slideIn 0.3s ease;cursor:pointer;`;
    toast.textContent = `${icons[type]||''} ${message}`;
    toast.onclick = () => toast.remove();
    container.appendChild(toast);
    setTimeout(() => { if (toast.parentNode) toast.remove(); }, duration);
}

// ---- Safe API fetch wrapper ----
async function apiFetch(url, options = {}) {
    try {
        const resp = await fetch(url, options);
        if (!resp.ok) {
            const data = await resp.json().catch(() => ({ error: `HTTP ${resp.status}` }));
            showToast(data.error || `Ошибка ${resp.status}: ${url}`, 'error');
            return { _error: true, ...data };
        }
        return await resp.json();
    } catch (err) {
        showToast(`Сервер недоступен: ${err.message}`, 'error');
        return { _error: true, error: err.message };
    }
}

// ---- State ----
let gameState = null;
let selectedPreset = null;
let startEpisode = null;
let isSending = false;
let worldPanelRevision = 0;
let creationMode = null;
let creationData = null;
let customChar = { origin: null, formative: null, specialization: null, attributes: {}, skills: {} };

// ---- Skill/Attr names ----
const SKILL_NAMES = {
    hacking: 'Хакинг', piloting: 'Пилотирование', negotiation: 'Переговоры',
    combat: 'Бой', stealth: 'Скрытность', technology: 'Технологии',
    medicine: 'Медицина', engineering: 'Инженерия', education: 'Образование',
    criminal: 'Криминал', law: 'Право', biology: 'Биология',
    survival: 'Выживание', diplomacy: 'Дипломатия', bureaucracy: 'Бюрократия',
};
const ATTR_LABELS = {
    strength:'СИЛ', dexterity:'ЛОВ', intelligence:'ИНТ', charisma:'ХАР',
    endurance:'ВЫН', willpower:'ВОЛ', reflexes:'РЕФ', tech_empathy:'ТЕХ'
};

function attrLabel(key) { return ATTR_LABELS[key] || key; }
function skillLabel(key) { return SKILL_NAMES[key] || key; }

// ---- Screen Management ----
function showScreen(id) {
    document.querySelectorAll('.screen').forEach(s => s.classList.remove('active'));
    const screen = document.getElementById('screen-' + id);
    if (screen) {
        screen.classList.add('active');
        if (id === 'menu') { drawer(false); closeSidePanel(); checkAIStatus(); }
        if (id === 'mvp-start') document.getElementById('mvp-role-home')?.focus();
        if (id === 'heir-start') document.getElementById('heir-player-name')?.focus();
        if (id === 'ghetto-start') document.getElementById('ghetto-player-name')?.focus();
        if (id === 'char-create') initCharCreation();
        if (id === 'game') { closeSidePanel(); document.getElementById('today').scrollTop=0; }
    }
}

function beginNewGame(episode = null) {
    const mode = document.getElementById('season-mode').value;
    startEpisode = episode?.startsWith('corridor/') ? episode.replace('corridor/',mode + '/') : episode;
    const roles = { home:'Житель', city:'Служащий', tech:'Техник' };
    const role = /^(?:corridor|mvp)\/(home|city|tech)$/.exec(episode || '')?.[1];
    setText('creation-intro', episode === 'academic_clerk' ? 'Академический мыс · выбери прошлое секретаря' : episode === 'academic_authorship' ? 'Академический мыс · выбери прошлое стажёра' : role ? 'Нью-Токио · ' + roles[role] : episode ? 'Критическая партия · назначение в Нью-Токио' : 'Выберите способ создания персонажа');
    setText('creation-back', startEpisode?.startsWith('mvp/') ? '← К РОЛЯМ' : '← МЕНЮ');
    showScreen('char-create');
}

async function startGhettoChild() {
    const name = document.getElementById('ghetto-player-name').value.trim();
    if (!name) return;
    startEpisode = null;
    await startCharacterSession(name, {name, age:12, origin:'ORIGIN_EARTH_GHETTO_CHILD', specialization:''});
}

async function startHeir() {
    const name = document.getElementById('heir-player-name').value.trim();
    if (!name) return;
    startEpisode = 'heir_freight';
    await startCharacterSession(name, {name, age:27, origin:'ORIGIN_EARTH_CORP_HEIR', specialization:''});
}

// ---- Boot Sequence ----
async function bootSequence() {
    const status = document.getElementById('boot-status');
    const bar = document.getElementById('boot-progress-bar');
    const actions = document.getElementById('boot-actions');
    const errDiv = document.getElementById('boot-error');

    const lines = [
        { text: '[SYS] Загрузка ядра NEXUS v3.87...', delay: 300 },
        { text: '[SYS] Инициализация баз данных...', delay: 400 },
        { text: '[KB]  Загрузка игровых файлов...', delay: 500 },
        { text: '[AI]  Подключение к AI-бэкенду...', delay: 600 },
    ];

    let progress = 0;
    for (const line of lines) {
        await sleep(line.delay);
        addBootLine(status, line.text);
        progress += 20;
        bar.style.width = progress + '%';
    }

    try {
        await fetch('/api/models/auto', {method:'POST'}).catch(() => {});
        const resp = await fetch('/api/status');
        const data = await resp.json();
        if (!resp.ok || !data.ai) throw new Error(data.error || 'Нет ответа игры');
        addBootLine(status, `[KB]  Загружено файлов: ${data.game_files}`, 'ok');
        progress += 15; bar.style.width = progress + '%';
        await sleep(300);

        if (data.ai.status === 'ok') {
            addBootLine(status, `[AI]  Подключено: ${data.ai.backend} (${data.ai.models?.length || 0} моделей)`, 'ok');
            progress = 100;
        } else {
            addBootLine(status, `[AI]  ⚠ AI не подключен: ${data.ai.hint || data.ai.status}`, 'warn');
            addBootLine(status, '[AI]  Плейтест, «Учебный старт», «Жизнь района» и «Критическая партия» доступны без модели. Для свободной игры откройте настройки.', 'warn');
            progress = 90;
        }
        bar.style.width = progress + '%';
        if (data.saves > 0) addBootLine(status, `[SAV] Найдено сохранений: ${data.saves}`, 'ok');
    } catch (e) {
        addBootLine(status, `[ERR] ${e.message}`, 'error');
        errDiv.textContent = 'Не удалось подключиться к серверу.';
        errDiv.classList.remove('hidden');
    }

    await sleep(500);
    addBootLine(status, '[SYS] Система готова.', 'ok');
    bar.style.width = '100%';
    actions.classList.remove('hidden');
}

function addBootLine(container, text, cls) {
    const div = document.createElement('div');
    div.className = 'boot-line ' + (cls || '');
    div.textContent = text;
    container.appendChild(div);
    container.scrollTop = container.scrollHeight;
}

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

// ---- AI Status ----
async function checkAIStatus() {
    const el = document.getElementById('menu-ai-status');
    try {
        const resp = await fetch('/api/status');
        const data = await resp.json();
        if (data.ai.status === 'ok') {
            el.textContent = `AI: ✓ ${data.ai.backend} (${data.ai.current_model || data.ai.models?.[0] || '?'})`;
            el.className = 'ai-status connected';
        } else {
            el.textContent = 'Без модели доступны плейтест, «Учебный старт», «Жизнь района» и «Критическая партия».';
            el.className = 'ai-status offline';
        }
    } catch {
        el.textContent = 'AI: ✗ сервер недоступен';
        el.className = 'ai-status error';
    }
}

// ============================================================
// SETTINGS — with auto model scanning
// ============================================================

document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('input[name="backend"]').forEach(r => {
        r.addEventListener('change', () => {
            document.getElementById('ollama-settings').classList.toggle('hidden', r.value !== 'ollama');
            document.getElementById('lmstudio-settings').classList.toggle('hidden', r.value !== 'lmstudio');
            const cloudEl = document.getElementById('cloud-settings');
            if (cloudEl) cloudEl.classList.toggle('hidden', r.value !== 'cloud_api');
            if (r.value !== 'cloud_api') refreshModels(r.value);
        });
    });
});

function onCloudProviderChange() {
    const sel = document.getElementById('inp-cloud-provider');
    const urlInput = document.getElementById('inp-cloud-url');
    if (sel.value === 'custom') {
        urlInput.classList.remove('hidden');
        urlInput.value = '';
    } else {
        urlInput.classList.add('hidden');
        urlInput.value = sel.value;
    }
}

async function refreshModels(backend) {
    const selectId = backend === 'ollama' ? 'inp-ollama-model' : 'inp-lmstudio-model';
    const select = document.getElementById(selectId);
    if (!select) return;
    select.innerHTML = '<option value="">⏳ Сканирование...</option>';

    try {
        const urlInput = backend === 'ollama' ? 'inp-ollama-url' : 'inp-lmstudio-url';
        const url = document.getElementById(urlInput)?.value || '';
        const resp = await fetch('/api/models?' + new URLSearchParams({backend,url}));
        const data = await resp.json();
        select.innerHTML = '';
        if (data.models && data.models.length > 0) {
            data.models.forEach(m => {
                const opt = document.createElement('option');
                opt.value = m; opt.textContent = m;
                if (m === data.current) opt.selected = true;
                select.appendChild(opt);
            });
        } else {
            select.innerHTML = '<option value="">— модели не найдены —</option>';
        }
    } catch {
        select.innerHTML = '<option value="">— ошибка подключения —</option>';
    }
}

async function saveSettings() {
    const backend = document.querySelector('input[name="backend"]:checked').value;
    let model = '';
    if (backend === 'ollama') model = document.getElementById('inp-ollama-model')?.value || '';
    else if (backend === 'lmstudio') model = document.getElementById('inp-lmstudio-model')?.value || '';
    else if (backend === 'cloud_api') model = document.getElementById('inp-cloud-model')?.value || 'gpt-4o-mini';

    const cloudUrl = document.getElementById('inp-cloud-provider')?.value === 'custom'
        ? document.getElementById('inp-cloud-url')?.value
        : document.getElementById('inp-cloud-provider')?.value;

    const payload = {
        backend,
        ollama_url: document.getElementById('inp-ollama-url').value,
        lmstudio_url: document.getElementById('inp-lmstudio-url').value,
        cloud_url: cloudUrl || '',
        cloud_key: document.getElementById('inp-cloud-key')?.value || '',
        model,
        temperature: parseFloat(document.getElementById('inp-temperature').value),
        max_tokens: parseInt(document.getElementById('inp-max-tokens').value),
    };

    const statusEl = document.getElementById('settings-status');
    try {
        const resp = await fetch('/api/settings', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload)
        });
        if (!resp.ok) throw new Error((await resp.json()).error || 'Не удалось сохранить');
        statusEl.textContent = '✓ Настройки сохранены';
        statusEl.className = 'status-message ok';
    } catch (e) {
        statusEl.textContent = `✗ ${e.message}`;
        statusEl.className = 'status-message error';
    }
}

async function testConnection() {
    const statusEl = document.getElementById('settings-status');
    statusEl.textContent = 'Проверка...';
    await saveSettings();
    try {
        const resp = await fetch('/api/status');
        const data = await resp.json();
        if (data.ai.status === 'ok') {
            statusEl.textContent = `✓ Подключено! Модели: ${data.ai.models?.join(', ')}`;
            statusEl.className = 'status-message ok';
            const backend = document.querySelector('input[name="backend"]:checked').value;
            refreshModels(backend);
        } else {
            statusEl.textContent = `✗ ${data.ai.hint || 'Не удалось подключиться'}`;
            statusEl.className = 'status-message error';
        }
    } catch (e) {
        statusEl.textContent = `✗ ${e.message}`;
        statusEl.className = 'status-message error';
    }
}

async function loadSettings() {
    try {
        const resp = await fetch('/api/settings');
        const data = await resp.json();
        const backend = data.backend || 'ollama';
        
        // Set radio button
        const radio = document.getElementById(`radio-${backend === 'cloud_api' ? 'cloud' : backend}`);
        if (radio) radio.checked = true;
        
        // Show/hide panels
        document.getElementById('ollama-settings').classList.toggle('hidden', backend !== 'ollama');
        document.getElementById('lmstudio-settings').classList.toggle('hidden', backend !== 'lmstudio');
        const cloudEl = document.getElementById('cloud-settings');
        if (cloudEl) cloudEl.classList.toggle('hidden', backend !== 'cloud_api');
        
        document.getElementById('inp-ollama-url').value = data.ollama_url || '';
        document.getElementById('inp-lmstudio-url').value = data.lmstudio_url || '';
        document.getElementById('inp-temperature').value = data.temperature || 0.8;
        document.getElementById('temp-val').textContent = data.temperature || 0.8;
        document.getElementById('inp-max-tokens').value = data.max_tokens || 6048;
        
        // Cloud API settings
        if (data.cloud_url) {
            const provider = document.getElementById('inp-cloud-provider');
            const urlInput = document.getElementById('inp-cloud-url');
            if (provider) {
                const match = [...provider.options].find(o => o.value === data.cloud_url);
                if (match) { provider.value = data.cloud_url; }
                else { provider.value = 'custom'; if (urlInput) { urlInput.classList.remove('hidden'); urlInput.value = data.cloud_url; } }
            }
        }
        if (data.cloud_model) {
            const cm = document.getElementById('inp-cloud-model');
            if (cm) cm.value = data.cloud_model;
        }
        
        if (backend !== 'cloud_api') refreshModels(backend);
    } catch {}
}

// ============================================================
// CHARACTER CREATION
// ============================================================

async function initCharCreation() {
    creationMode = null;
    customChar = { origin: null, formative: null, specialization: null, attributes: {}, skills: {} };
    selectedPreset = null;
    goCreationStep(0);
    if (!creationData) {
        try {
            const resp = await fetch('/api/creation-data');
            creationData = await resp.json();
        } catch (e) { console.error('Failed to load creation data:', e); }
    }
}

function setCreationMode(mode) {
    creationMode = mode;
    if (mode === 'preset') { goCreationStep('1a'); loadPresets(); }
    else { goCreationStep(1); }
}

function goCreationStep(step) {
    document.querySelectorAll('.creation-step').forEach(s => s.classList.remove('active'));
    const target = document.getElementById('cstep-' + step);
    if (target) target.classList.add('active');

    const stepNum = typeof step === 'number' ? step : (step === '1a' ? 1 : 0);
    document.querySelectorAll('.step-dot').forEach(d => {
        d.classList.toggle('active', parseInt(d.dataset.step) <= stepNum);
    });

    const names = {
        0: 'Режим создания',
        '1a': 'Готовый пресет',
        1: 'Имя, возраст и предыстория',
        2: 'Происхождение',
        3: 'Годы становления',
        4: 'Специализация',
        5: 'Распределение очков',
    };
    document.getElementById('creation-step-name').textContent = names[step] || '';

    if (step === 2 && creationData) renderOrigins();
    if (step === 3 && creationData) renderFormativeYears();
    if (step === 4 && creationData) renderSpecializations();
    if (step === 5 && creationData) renderPointAllocation();
    if (creationData && [2,3,4].includes(step)) {
        const list = target.querySelector('.option-list');
        let search = target.querySelector('.life-search');
        if (!search) {
            search = document.createElement('input');
            search.type = 'search';
            search.className = 'life-search';
            search.setAttribute('aria-label', 'Поиск по биографии и навыкам');
            list.before(search);
        }
        search.value = '';
        const cards = [...list.querySelectorAll('.option-card')];
        search.placeholder = 'Поиск по названию и навыкам · вариантов ' + cards.length;
        search.oninput = () => {
            const q = search.value.toLowerCase().trim();
            let header;
            for (const el of list.children) {
                if (el.classList.contains('option-group-header')) {
                    header = el;
                    header.hidden = true;
                } else {
                    el.hidden = !el.textContent.toLowerCase().includes(q) && !header?.textContent.toLowerCase().includes(q);
                    if (!el.hidden && header) header.hidden = false;
                }
            }
        };
    }
}

// ---- Presets ----
async function loadPresets() {
    const grid = document.getElementById('preset-grid');
    try {
        const resp = await fetch('/api/presets');
        const presets = await resp.json();
        grid.innerHTML = '';
        presets.forEach(p => {
            const card = document.createElement('div');
            card.className = 'preset-card';
            const attrs = p.final_stats?.attributes || {};
            const creds = p.final_stats?.starting_resources?.credits || 0;
            let statsHtml = '';
            for (const [k, v] of Object.entries(attrs)) {
                statsHtml += `<div class="preset-stat-item"><span>${attrLabel(k)}</span><span class="val">${v}</span></div>`;
            }
            card.innerHTML = `
                <div class="preset-name">${p.name}</div>
                <div class="preset-desc">${p.description || ''}</div>
                <div class="preset-stats">${statsHtml}</div>
                <div class="preset-diff">₡${formatNum(creds)}</div>
            `;
            card.onclick = () => {
                selectedPreset = p;
                document.querySelectorAll('.preset-card').forEach(c => c.classList.remove('selected'));
                card.classList.add('selected');
                document.getElementById('char-name-section-preset').classList.remove('hidden');
            };
            grid.appendChild(card);
        });
    } catch { grid.innerHTML = '<div class="empty-state">Ошибка загрузки</div>'; }
}

async function startGamePreset() {
    if (!selectedPreset) return alert('Выберите пресет!');
    const name = document.getElementById('inp-char-name-preset').value.trim();
    if (!name) return alert('Введите имя!');
    await startCharacterSession(name, { preset_id: selectedPreset.id });
}

async function startCharacterSession(name, profile) {
    showLoading(true);
    try {
        const created = await apiFetch('/api/character/create', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(profile)
        });
        if (created.error) return;
        const data = await apiFetch('/api/game/start', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ name, episode: startEpisode })
        });
        if (data.error) return;
        gameState = data.game_state;
        updateGameUI(gameState);
        clearNarrative();
        closeSidePanel();
        if (data.narrative) addNarrativeMessage(data.narrative, 'gm');
        if (data.warning) addErrorMessage(data.warning);
        showScreen('game');
    } finally {
        showLoading(false);
    }
}

// ---- Custom Creation Steps ----
function renderOrigins() {
    const list = document.getElementById('origins-list');
    list.innerHTML = '';
    const origins = (creationData.origins || []).filter(o => !o.start_hook || !startEpisode);
    // Group by region
    const groups = {};
    origins.forEach(o => {
        const g = o.group || 'Другое';
        if (!groups[g]) groups[g] = [];
        groups[g].push(o);
    });
    for (const [groupName, items] of Object.entries(groups)) {
        const groupHeader = document.createElement('div');
        groupHeader.className = 'option-group-header';
        groupHeader.textContent = groupName;
        list.appendChild(groupHeader);
        items.forEach(o => {
            const item = document.createElement('div');
            item.className = 'option-card' + (customChar.origin === o.id ? ' selected' : '');
            let modsHtml = renderModBadges(o.attr_mods, o.skill_mods);
            const rarity = o.rarity ? `<span class="rarity-badge rarity-${o.rarity}">${o.rarity}</span>` : '';
            const credits = o.credits ? `<span class="credits-badge">₡${formatNum(o.credits)}</span>` : '';
            item.innerHTML = `
                <div class="option-header">
                    <div class="option-name">${o.name}</div>
                    <div class="option-tags">${rarity}${credits}</div>
                </div>
                <div class="option-desc">${o.description || ''}</div>
                ${modsHtml}
            `;
            item.onclick = () => {
                if (o.start_hook === 'ghetto/child') {
                    const name = document.getElementById('inp-char-name').value.trim();
                    if (name) document.getElementById('ghetto-player-name').value = name;
                    showScreen('ghetto-start');
                    return;
                }
                if (customChar.origin !== o.id) {
                    customChar.formative = null;
                    document.getElementById('btn-fy-next').disabled = true;
                }
                customChar.origin = o.id;
                list.querySelectorAll('.option-card').forEach(c => c.classList.remove('selected'));
                item.classList.add('selected');
                document.getElementById('btn-origin-next').disabled = false;
            };
            list.appendChild(item);
        });
    }
}

function renderFormativeYears() {
    const list = document.getElementById('formative-list');
    list.innerHTML = '';
    const years = creationData.formative_years || [];
    const originId = customChar.origin || '';
    
    // Origin → excluded formative year groups
    // Elite/Corp origins can't have criminal street backgrounds
    // Street/refugee origins can't have elite corporate backgrounds
    const ORIGIN_EXCLUSIONS = {
        // Элита и корпорации — нет криминала
        'ORIGIN_EARTH_ELITE':      ['Криминальные'],
        'ORIGIN_EARTH_CORP_HEIR':  ['Криминальные'],
        'ORIGIN_EARTH_DIPLOMAT':   ['Криминальные'],
        'ORIGIN_UNIQUE_MAGNATE':   ['Криминальные'],
        // Трущобы, беженцы — нет элитного корпоратива
        'ORIGIN_EARTH_SLUMS':      ['Корпоративные'],
        'ORIGIN_EARTH_REFUGEE':    ['Корпоративные'],
        'ORIGIN_MARS_TUNNELER':    ['Корпоративные'],
        // Повстанцы — нет корпоратива
        'ORIGIN_MARS_REBEL':       ['Корпоративные'],
        // Контрабандисты — нет корпоратива
        'ORIGIN_BELT_SMUGGLER':    ['Корпоративные'],
    };
    
    // Also exclude specific formative events by logic
    const ORIGIN_EXCLUDE_SPECIFIC = {
        'ORIGIN_EARTH_ELITE':     ['FY_STREET_LIFE','FY_SLUMS_GANGWAR','FY_SMUGGLING_RUNS','FY_UNDERGROUND_FIGHTS','FY_PIRATE_CAPTIVE'],
        'ORIGIN_EARTH_CORP_HEIR': ['FY_STREET_LIFE','FY_SLUMS_GANGWAR','FY_SMUGGLING_RUNS','FY_UNDERGROUND_FIGHTS','FY_PIRATE_CAPTIVE'],
        'ORIGIN_UNIQUE_MAGNATE':  ['FY_STREET_LIFE','FY_SLUMS_GANGWAR','FY_UNDERGROUND_FIGHTS'],
        'ORIGIN_EARTH_DIPLOMAT':  ['FY_STREET_LIFE','FY_SLUMS_GANGWAR','FY_UNDERGROUND_FIGHTS','FY_SMUGGLING_RUNS'],
        'ORIGIN_EARTH_SLUMS':     ['FY_FAMILY_BUSINESS','FY_CORP_INTERNSHIP','FY_DIPLOMATIC_MISSION','FY_ELITE_BOARDING_SCHOOL'],
        'ORIGIN_EARTH_REFUGEE':   ['FY_FAMILY_BUSINESS','FY_CORP_INTERNSHIP','FY_DIPLOMATIC_MISSION','FY_SPORTS_ACHIEVEMENTS','FY_ELITE_BOARDING_SCHOOL'],
        'ORIGIN_MARS_TUNNELER':   ['FY_FAMILY_BUSINESS','FY_CORP_INTERNSHIP','FY_DIPLOMATIC_MISSION','FY_ELITE_BOARDING_SCHOOL'],
        'ORIGIN_BELT_MINER':      ['FY_FAMILY_BUSINESS','FY_DIPLOMATIC_MISSION','FY_ELITE_BOARDING_SCHOOL'],
        'ORIGIN_UNIQUE_AI_CHILD': ['FY_LOVE_TRIANGLE','FY_FAMILY_BUSINESS','FY_ELITE_BOARDING_SCHOOL','FY_MEDIA_SENSATION'],
    };
    
    const excludedGroups = ORIGIN_EXCLUSIONS[originId] || [];
    const excludedIds = ORIGIN_EXCLUDE_SPECIFIC[originId] || [];
    
    const groups = {};
    const compatible = [];
    const incompatible = [];
    
    years.forEach(fy => {
        const isExcluded = excludedGroups.includes(fy.group) || excludedIds.includes(fy.id);
        if (isExcluded) incompatible.push(fy);
        else compatible.push(fy);
    });
    
    // Group compatible first
    compatible.forEach(fy => {
        const g = fy.group || 'Другое';
        if (!groups[g]) groups[g] = [];
        groups[g].push({...fy, excluded: false});
    });
    // Then incompatible
    if (incompatible.length > 0) {
        groups['⛔ Недоступно для вашего происхождения'] = incompatible.map(fy => ({...fy, excluded: true}));
    }
    
    for (const [groupName, items] of Object.entries(groups)) {
        const groupHeader = document.createElement('div');
        groupHeader.className = 'option-group-header' + (groupName.includes('⛔') ? ' excluded-group' : '');
        groupHeader.textContent = groupName;
        list.appendChild(groupHeader);
        items.forEach(fy => {
            const item = document.createElement('div');
            const isExcluded = fy.excluded;
            item.className = 'option-card' + (customChar.formative === fy.id ? ' selected' : '') + (isExcluded ? ' excluded' : '');
            let modsHtml = renderModBadges(fy.attr_mods, fy.skill_mods);
            item.innerHTML = `
                <div class="option-name">${fy.name}${isExcluded ? ' 🚫' : ''}</div>
                <div class="option-desc">${fy.description || ''}</div>
                ${modsHtml}
            `;
            if (!isExcluded) {
                item.onclick = () => {
                    customChar.formative = fy.id;
                    list.querySelectorAll('.option-card').forEach(c => c.classList.remove('selected'));
                    item.classList.add('selected');
                    document.getElementById('btn-fy-next').disabled = false;
                };
            }
            list.appendChild(item);
        });
    }
}

function renderSpecializations() {
    const list = document.getElementById('spec-list');
    list.innerHTML = '';
    const specs = creationData.specializations || [];
    const groups = {};
    specs.forEach(sp => {
        const g = sp.group || 'Другое';
        if (!groups[g]) groups[g] = [];
        groups[g].push(sp);
    });
    for (const [groupName, items] of Object.entries(groups)) {
        const groupHeader = document.createElement('div');
        groupHeader.className = 'option-group-header';
        groupHeader.textContent = groupName;
        list.appendChild(groupHeader);
        items.forEach(sp => {
            const item = document.createElement('div');
            item.className = 'option-card' + (customChar.specialization === sp.id ? ' selected' : '');
            let modsHtml = renderModBadges({}, sp.skill_mods);
            const equip = (sp.equipment || []).join(', ');
            item.innerHTML = `
                <div class="option-name">${sp.name}</div>
                <div class="option-desc">${sp.description || ''}</div>
                ${modsHtml}
                ${equip ? `<div class="option-equip">🔧 ${equip}</div>` : ''}
            `;
            item.onclick = () => {
                customChar.specialization = sp.id;
                list.querySelectorAll('.option-card').forEach(c => c.classList.remove('selected'));
                item.classList.add('selected');
                document.getElementById('btn-spec-next').disabled = false;
            };
            list.appendChild(item);
        });
    }
}

function renderModBadges(attrMods, skillMods) {
    let badges = '';
    for (const [k, v] of Object.entries(attrMods || {})) {
        const cls = v > 0 ? 'positive' : (v < 0 ? 'negative' : 'neutral');
        badges += `<span class="mod-badge ${cls}">${attrLabel(k)} ${v > 0 ? '+' : ''}${v}</span>`;
    }
    for (const [k, v] of Object.entries(skillMods || {})) {
        const cls = v > 0 ? 'positive' : 'negative';
        badges += `<span class="mod-badge ${cls}">${skillLabel(k)} ${v > 0 ? '+' : ''}${v}</span>`;
    }
    return badges ? `<div class="option-mods">${badges}</div>` : '';
}

function truncate(str, len) {
    if (!str) return '';
    return str.length > len ? str.slice(0, len) + '...' : str;
}

// Point allocation
function renderPointAllocation() {
    const budget = creationData.point_budget;
    if (Object.keys(customChar.attributes).length === 0) {
        creationData.attributes.forEach(a => { customChar.attributes[a.id] = budget.attr_base; });
    }
    if (Object.keys(customChar.skills).length === 0) {
        creationData.skills.forEach(s => { customChar.skills[s] = 0; });
    }
    renderAttrSliders();
    renderSkillSliders();
    renderCharSummary();
}

function renderAttrSliders() {
    const budget = creationData.point_budget;
    const container = document.getElementById('attr-sliders');
    container.innerHTML = '';
    const total = Object.values(customChar.attributes).reduce((a, b) => a + b, 0);
    document.getElementById('attr-points-left').textContent = `(осталось: ${budget.attributes - total})`;

    creationData.attributes.forEach(a => {
        const val = customChar.attributes[a.id] || budget.attr_base;
        const div = document.createElement('div');
        div.className = 'slider-row';
        div.innerHTML = `
            <span class="slider-label">${a.abbr}</span>
            <button class="btn-inc" onclick="changeAttr('${a.id}',-1)">−</button>
            <span class="slider-val" id="av-${a.id}">${val}</span>
            <button class="btn-inc" onclick="changeAttr('${a.id}',1)">+</button>
            <span class="slider-desc">${a.name}</span>
        `;
        container.appendChild(div);
    });
}

function changeAttr(id, delta) {
    const budget = creationData.point_budget;
    const cur = customChar.attributes[id] || budget.attr_base;
    const newVal = cur + delta;
    if (newVal < budget.attr_min || newVal > budget.attr_max) return;
    const total = Object.values(customChar.attributes).reduce((a, b) => a + b, 0);
    if (delta > 0 && total >= budget.attributes) return;
    customChar.attributes[id] = newVal;
    document.getElementById('av-' + id).textContent = newVal;
    document.getElementById('attr-points-left').textContent = `(осталось: ${budget.attributes - Object.values(customChar.attributes).reduce((a, b) => a + b, 0)})`;
    renderCharSummary();
}

function renderSkillSliders() {
    const budget = creationData.point_budget;
    const container = document.getElementById('skill-sliders');
    container.innerHTML = '';
    const total = Object.values(customChar.skills).reduce((a, b) => a + b, 0);
    document.getElementById('skill-points-left').textContent = `(осталось: ${budget.skills - total})`;

    creationData.skills.forEach(s => {
        const val = customChar.skills[s] || 0;
        const name = creationData.skill_names[s] || s;
        const div = document.createElement('div');
        div.className = 'slider-row';
        div.innerHTML = `
            <span class="slider-label-wide">${name}</span>
            <button class="btn-inc" onclick="changeSkill('${s}',-1)">−</button>
            <span class="slider-val" id="sv-${s}">${val}</span>
            <button class="btn-inc" onclick="changeSkill('${s}',1)">+</button>
        `;
        container.appendChild(div);
    });
}

function changeSkill(id, delta) {
    const budget = creationData.point_budget;
    const cur = customChar.skills[id] || 0;
    const newVal = cur + delta;
    if (newVal < budget.skill_min || newVal > budget.skill_max) return;
    const total = Object.values(customChar.skills).reduce((a, b) => a + b, 0);
    if (delta > 0 && total >= budget.skills) return;
    customChar.skills[id] = newVal;
    document.getElementById('sv-' + id).textContent = newVal;
    document.getElementById('skill-points-left').textContent = `(осталось: ${budget.skills - Object.values(customChar.skills).reduce((a, b) => a + b, 0)})`;
}

function renderCharSummary() {
    const el = document.getElementById('char-summary');
    const name = document.getElementById('inp-char-name')?.value || '?';
    const age = document.getElementById('inp-age')?.value || 30;
    const originData = creationData.origins.find(o => o.id === customChar.origin);
    const fyData = creationData.formative_years.find(f => f.id === customChar.formative);
    const specData = creationData.specializations.find(s => s.id === customChar.specialization);

    el.innerHTML = `
        <div class="panel-section-title">СВОДКА</div>
        <div class="summary-line"><b>Имя:</b> ${name} | <b>Возраст:</b> ${age}</div>
        <div class="summary-line"><b>Происхождение:</b> ${originData?.name || '—'}</div>
        <div class="summary-line"><b>Становление:</b> ${fyData?.name || '—'}</div>
        <div class="summary-line"><b>Специализация:</b> ${specData?.name || '—'}</div>
    `;
}

function updateAge(val) {
    document.getElementById('age-val').textContent = val;
    const v = parseInt(val);
    let cat = 'Взрослый (26-45)';
    if (v <= 25) cat = 'Молодой (16-25)';
    else if (v <= 45) cat = 'Взрослый (26-45)';
    else if (v <= 65) cat = 'Зрелый (46-65)';
    else cat = 'Пожилой (66-80)';
    document.getElementById('age-category').textContent = cat;
}

async function startGameCustom() {
    const name = document.getElementById('inp-char-name').value.trim();
    if (!name) return alert('Введите имя!');
    if (!customChar.origin) return alert('Выберите происхождение!');
    if (!customChar.specialization) return alert('Выберите специализацию!');

    await startCharacterSession(name, {
        preset_id: 'custom', name,
        age: parseInt(document.getElementById('inp-age').value) || 30,
        origin: customChar.origin,
        formative_years: customChar.formative || '',
        specialization: customChar.specialization,
        backstory: document.getElementById('inp-backstory')?.value || '',
        attributes: customChar.attributes,
        skills: Object.fromEntries(Object.entries(customChar.skills).filter(([_, v]) => v > 0)),
    });
}

// ============================================================
// SAVES — FIXED: chat history restoration
// ============================================================

async function showSaves() {
    showScreen('saves');
    const list = document.getElementById('saves-list');
    try {
        let resp;
        // A pending status/world refresh may briefly hold the engine lock.
        // Retry only this idempotent read, never the save/load action.
        for (let attempt = 0; attempt < 5; attempt++) {
            resp = await fetch('/api/saves');
            if (resp.status !== 409 || attempt === 4) break;
            await sleep(80);
        }
        if (!resp.ok) throw new Error('Save catalog unavailable');
        const saves = await resp.json();
        if (saves.length === 0) { list.innerHTML = '<div class="empty-state">Нет сохранений</div>'; return; }
        list.innerHTML = '';
        saves.forEach(s => {
            const item = document.createElement('div');
            item.className = 'save-item';
            const loc = s.location || {};
            const gt = s.game_time || {};
            function field(parent, tag, cls, text) {
                const el = document.createElement(tag);
                el.className = cls;
                el.textContent = text;
                parent.appendChild(el);
                return el;
            }
            const info = field(item, 'div', 'save-info', '');
            const hero = `${s.character_name || '?'} — ${s.character_class || '?'}`;
            const named = s.slot_name && !/^save_.+_\d+$/.test(s.slot_name);
            field(info, 'div', 'save-name', named ? s.slot_name : hero);
            if (named) field(info, 'div', 'save-meta', hero);
            const date = `${gt.year || '?'}.${String(gt.month||0).padStart(2,'0')}.${String(gt.day||0).padStart(2,'0')}`;
            const where = [loc.planet, loc.country, loc.city].filter(Boolean).join(' › ') || '?';
            field(info, 'div', 'save-meta', `Ур.${s.level || 1} • ${where} • ${date} • ${formatDate(s.save_time)}`);
            const buttons = field(item, 'div', 'save-actions', '');
            const load = field(buttons, 'button', 'btn btn-sm btn-primary', 'ЗАГРУЗИТЬ');
            load.onclick = () => loadGame(s.slot_name);
            if (named) load.setAttribute('aria-label', 'Загрузить · ' + s.slot_name);
            const remove = field(buttons, 'button', 'btn btn-sm btn-danger', '✕');
            remove.onclick = () => deleteSave(s.slot_name);
            list.appendChild(item);
        });
    } catch { list.innerHTML = '<div class="empty-state">Ошибка</div>'; }
}

async function loadGame(slotName) {
    showLoading(true);
    try {
        const resp = await fetch('/api/load', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ slot_name: slotName })
        });
        const data = await resp.json();
        if (data.error) { alert(data.error); }
        else {
            gameState = data.game_state;
            updateGameUI(gameState);
            clearNarrative();
            closeSidePanel();

            // FIXED: Restore chat history, filtering out system prompts
            const history = data.conversation_history || [];
            if (history.length > 0) {
                let shownCount = 0;
                for (const msg of history) {
                    // Skip system/intro prompts (they start with "Начни игру!" or contain system instructions)
                    if (msg.role === 'user' && isSystemPrompt(msg.content)) continue;
                    if (msg.role === 'user') {
                        addNarrativeMessage(msg.content, 'player');
                        shownCount++;
                    } else if (msg.role === 'assistant') {
                        addNarrativeMessage(msg.content, 'gm');
                        shownCount++;
                    }
                }
                if (shownCount > 0) {
                    addSystemMessage('— История загружена. Продолжайте игру! —');
                } else {
                    addSystemMessage(`Игра загружена. Добро пожаловать, ${data.character_name || 'Путник'}!`);
                }
            } else {
                addSystemMessage(`Игра загружена. Добро пожаловать, ${data.character_name || 'Путник'}!`);
            }
            showScreen('game');
        }
    } catch (e) { alert('Ошибка: ' + e.message); }
    showLoading(false);
}

function isSystemPrompt(text) {
    if (!text) return false;
    return text.startsWith('Начни игру!') ||
           text.includes('ПЕРВАЯ сцена') ||
           text.includes('Дай 6 вариантов') ||
           text.length > 200;
}

async function quickSave() {
    try {
        const resp = await fetch('/api/save', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({})
        });
        const data = await resp.json();
        if (data.success) addSystemMessage('💾 Игра сохранена!');
    } catch (e) { addSystemMessage('⚠ Ошибка: ' + e.message); }
}

async function deleteSave(slotName) {
    if (!confirm('Удалить сохранение?')) return;
    await fetch('/api/save/delete', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ slot_name: slotName })
    });
    showSaves();
}

// ============================================================
// GAMEPLAY — FIXED: error handling, AI errors shown nicely
// ============================================================

async function sendAction(text = null, display = null) {
    if (isSending) return;
    const input = document.getElementById('player-input');
    const action = (text ?? input.value).trim();
    if (!action) return;

    document.querySelectorAll('.intent-option').forEach(button => button.remove());
    isSending = true;
    input.value = '';
    document.getElementById('btn-send').disabled = true;
    addNarrativeMessage(display ?? action.replace(/^(Орбита|Поставка|Ночлег) · /, '').replace(/ · №\d+$/, ''), 'player');
    const typingId = showTypingIndicator();
    const episode = gameState?.critical_shipment;
    const episodeStage = episode?.actions.length && (!episode.background || episode.actions.includes(action)) ? episode.stage : undefined;
    let streamedMessage = null;

    try {
        const resp = await fetch('/api/action/stream', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ action, episode_stage: episodeStage, corridor_revision: gameState?.corridor?.revision })
        });

        if (resp.ok && resp.headers.get('content-type')?.includes('text/event-stream')) {
            removeTypingIndicator(typingId);
            const msgEl = streamedMessage = createNarrativeElement('', 'gm');
            const reader = resp.body.getReader();
            const decoder = new TextDecoder();
            let fullText = '', buffer = '';
            let settled = false;

            while (true) {
                const { done, value } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split('\n');
                buffer = lines.pop();
                for (const line of lines) {
                    if (line.startsWith('data: ')) {
                        try {
                            const data = JSON.parse(line.substring(6));
                            if (data.type === 'token') {
                                fullText += data.data;
                                // During streaming, show raw text without choice buttons
                                msgEl.innerHTML = formatNarrativeRaw(fullText);
                                scrollNarrative();
                            } else if (data.type === 'dice') {
                                addDiceResult(data.data);
                            } else if (data.type === 'world_event') {
                                showWorldEvent(data.data);
                            } else if (data.type === 'mechanical') {
                                handleMechanicalResult(data.data);
                            } else if (data.type === 'subsystem') {
                                handleSubsystemResult(data.data);
                            } else if (data.type === 'done') {
                                settled = true;
                                // V7: done now contains rich data
                                const doneData = data.data;
                                if (doneData.game_state) {
                                    gameState = doneData.game_state;
                                    updateGameUI(gameState);
                                } else {
                                    // Legacy: done data IS the game state
                                    gameState = doneData;
                                    updateGameUI(gameState);
                                }
                                handlePostActionEvents(doneData);
                            } else if (data.type === 'error') {
                                settled = true;
                                fullText = '';
                                msgEl.remove();
                                input.value = action;
                                addErrorMessage(data.data.error);
                            }
                        } catch {}
                    }
                }
            }
            if (!settled) throw new Error('Поток завершился до подтверждения хода');
            // After stream complete — render with choice buttons
            if (msgEl.isConnected) {
                msgEl.innerHTML = formatNarrative(fullText);
                scrollNarrative();
            }
        } else {
            const data = await resp.json();
            removeTypingIndicator(typingId);
            if (data.dice_results) addDiceResult(data.dice_results);
            // Combat or subsystem JSON response (not streamed)
            const text = data.narrative || data.error || 'Неизвестная ошибка';
            if (data.error || text.match(/^\[ОШИБКА/)) {
                addErrorMessage(text);
            } else {
                const message = addNarrativeMessage(text, 'gm');
                if (data.proposals) offerIntent(message, data.proposals);
            }
            if (data.game_state) { gameState = data.game_state; updateGameUI(gameState); }
            handlePostActionEvents(data);
        }
    } catch {
        removeTypingIndicator(typingId);
        streamedMessage?.remove();
        addErrorMessage('Ответ оборвался. Проверь состояние игры перед повтором действия.');
        const current = await apiFetch('/api/state');
        if (current.phase) { gameState = current; updateGameUI(gameState); }
    } finally {
        // The stream has been consumed; /api/world must not compete with its game lock.
        const side = document.getElementById('side-panel');
        const worldVisible = !side.classList.contains('hidden') && side.dataset.current === 'world';
        if (worldVisible) await renderWorldPanel(document.getElementById('side-panel-content'), true);
        isSending = false;
        document.getElementById('btn-send').disabled = false;
        if (side.classList.contains('hidden') || (side.dataset.current !== 'world' &&
            (!(gameState?.mvp || gameState?.ghetto) || side.dataset.current !== 'map'))) input.focus();
    }
}

function openWork() {
    const panel = document.getElementById('city-panel');
    const life = panel.querySelector('.city-life');
    if (!life || panel.classList.contains('hidden')) return quickAction('Поискать работу или контракт');
    panel.open = true;
    life.open = true;
    life.scrollIntoView({block: 'start'});
}

function quickAction(action) {
    document.getElementById('player-input').value = action;
    sendAction();
}

// ═══════════════════════════════════════════════════
// V7: POST-ACTION EVENT HANDLERS
// ═══════════════════════════════════════════════════

function handlePostActionEvents(data) {
    if (!data) return;

    // Victory rewards
    if (data.victory_rewards) {
        const r = data.victory_rewards;
        showToast(`🏆 Победа! +${r.xp || 0} XP, +₡${(r.credits || 0).toLocaleString('ru-RU')}${r.flawless ? ' ⭐ БЕЗУПРЕЧНО!' : ''}`, 'success', 5000);
        if (r.level_up) {
            setTimeout(() => showLevelUpNotification(r.level_up), 1500);
        }
    }

    // Level up (from XP gain outside combat)
    if (data.level_up && !data.victory_rewards) {
        showLevelUpNotification(data.level_up);
    }

    // Defeat (fail-forward)
    if (data.defeat) {
        const d = data.defeat;
        showDefeatNotification(d);
    }

    // Reputation changes
    if (data.rep_changes) {
        showToast(`📊 Репутация: ${data.rep_changes}`, 'info', 3000);
    }

    // New quest
    if (data.new_quest) {
        showToast(`📋 Новый квест: ${data.new_quest.title || '???'}`, 'info', 4000);
    }

    // Chain offer
    if (data.chain_offer) {
        showToast(`🔗 Доступна сюжетная линия: «${data.chain_offer.name || '???'}»`, 'info', 5000);
    }

    // Property income
    if (data.property_income) {
        const pi = data.property_income;
        if (pi.total_income > 0) {
            showToast(`🏠 Доход с недвижимости: +₡${pi.total_income.toLocaleString('ru-RU')}`, 'success', 3000);
        }
    }

    // Combat state info
    if (data.combat_state) {
        const cs = data.combat_state;
        if (cs.status === 'active') {
            updateCombatUI(cs);
        }
    }
}

function showLevelUpNotification(levelUp) {
    const overlay = document.createElement('div');
    overlay.className = 'level-up-overlay';
    overlay.innerHTML = `
        <div class="level-up-popup">
            <div class="level-up-icon">⬆️</div>
            <div class="level-up-title">УРОВЕНЬ ${levelUp.new_level}!</div>
            <div class="level-up-details">
                +${levelUp.skill_points || 3} очков навыков
                ${levelUp.hp_gain ? `<br>+${levelUp.hp_gain} HP` : ''}
                ${levelUp.perk_available ? '<br>🌟 Доступен новый перк!' : ''}
            </div>
            <button class="btn btn-primary" onclick="this.closest('.level-up-overlay').remove()">ОТЛИЧНО!</button>
        </div>
    `;
    document.body.appendChild(overlay);
    setTimeout(() => overlay.classList.add('visible'), 50);
}

function showDefeatNotification(defeat) {
    const overlay = document.createElement('div');
    overlay.className = 'defeat-overlay';
    const changes = (defeat.changes || []).map(c => `<div class="defeat-change">• ${c}</div>`).join('');
    overlay.innerHTML = `
        <div class="defeat-popup">
            <div class="defeat-icon">⚠️</div>
            <div class="defeat-title">${(defeat.name || 'КРИТИЧЕСКОЕ СОСТОЯНИЕ').toUpperCase()}</div>
            <div class="defeat-desc">${defeat.description || 'Вы потеряли сознание...'}</div>
            <div class="defeat-changes">${changes}</div>
            <button class="btn btn-primary" onclick="this.closest('.defeat-overlay').remove()">ПРОДОЛЖИТЬ</button>
        </div>
    `;
    document.body.appendChild(overlay);
    setTimeout(() => overlay.classList.add('visible'), 50);
}

function updateCombatUI(combatState) {
    // Show combat info in narrative
    if (combatState.enemies && combatState.enemies.length > 0) {
        const enemies = combatState.enemies.map(e =>
            `${e.name}: ${e.hp}/${e.max_hp} HP`
        ).join(' | ');
        showToast(`⚔️ Бой: ${enemies}`, 'warning', 4000);
    }
}

function handleMechanicalResult(result) {
    if (!result) return;
    const t = result.type;
    if (t === 'buy' && result.success) {
        showToast(`🛒 ${result.message || `Куплено: ${result.bought}`}`, 'success', 3000);
    } else if (t === 'sell' && result.success) {
        showToast(`💰 ${result.message || `Продано за ₡${result.earned}`}`, 'success', 3000);
    } else if ((t === 'travel' || t === 'travel_planet') && result.success) {
        showToast(`📍 Перемещение: ${result.to || result.to_planet || '?'}`, 'info', 3000);
        if (result.encounter) {
            setTimeout(() => showToast(`⚠️ ${result.encounter.text || 'Встреча!'}`, 'warning', 4000), 1000);
        }
    } else if (result.error) {
        showToast(`❌ ${result.error}`, 'error', 4000);
    }
}

function handleSubsystemResult(result) {
    if (!result) return;
    const sys = result.system;
    if (sys === 'combat' && result.combat_started) {
        showToast('⚔️ Начинается бой!', 'warning', 3000);
    } else if (sys === 'hacking') {
        showToast(`🔓 Хакинг: ${result.narrative || 'Подключение...'}`, 'info', 4000);
    } else if (sys === 'crafting') {
        if (result.success) {
            showToast(`🔧 Создано: ${result.item_name || '???'}`, 'success', 3000);
        } else {
            showToast(`🔧 Крафт не удался: ${result.error || 'недостаточно материалов'}`, 'error', 3000);
        }
    } else if (sys === 'investigation') {
        showToast(`🔍 Расследование: ${result.narrative || 'Новые улики...'}`, 'info', 4000);
    }
}

// ============================================================
// UI UPDATES
// ============================================================

function updateGameUI(state) {
    if (!state) return;
    const c = state.character || {};
    const loc = state.location || {};

    setText('game-char-name', c.name || '—');
    setText('game-char-class', `${c.class || c.origin_name || '?'} Ур.${c.level || 1}`);
    const location = [loc.planet, loc.country, loc.city, loc.district, loc.place].filter(Boolean);
    setText('game-location', location.join(' › ') || '?');
    setText('game-time', state.time || '—');
    const localShiftBoard = document.getElementById('local-shift-board');
    if (localShiftBoard) {
        localShiftBoard.textContent = state.regional_notice?.text || '';
        localShiftBoard.classList.toggle('hidden', !state.regional_notice?.text);
    }


    const hpPct = c.hp_max ? (c.hp / c.hp_max * 100) : 100;
    const sanPct = c.sanity_max ? (c.sanity / c.sanity_max * 100) : 100;
    const xpPct = c.xp_next ? (c.xp / c.xp_next * 100) : 0;

    const hpBar = document.getElementById('hp-bar');
    const sanBar = document.getElementById('san-bar');
    const xpBar = document.getElementById('xp-bar');
    if (hpBar) hpBar.style.width = hpPct + '%';
    if (sanBar) sanBar.style.width = sanPct + '%';
    if (xpBar) xpBar.style.width = xpPct + '%';

    setText('hp-text', `${c.hp || 0}/${c.hp_max || 0}`);
    setText('san-text', `${c.sanity || 0}/${c.sanity_max || 0}`);
    setText('xp-text', `${c.xp || 0}/${c.xp_next || 1000}`);
    setText('credits-text', formatNum(c.credits || 0));
    renderShipmentPanel(state.critical_shipment);
    renderAcademic(state.academic_case);
    renderHeir(state.heir_freight);
    renderDistrict(state.corridor);
    renderOpening(state.citylife?.opening);
    renderCity(state.citylife);
    if (state.mvp || state.ghetto) document.getElementById('player-input').placeholder = state.ghetto ? 'Введи название хода…' : 'Своё действие…';
    document.getElementById('free-play-actions').classList.toggle('hidden', Boolean(state.mvp || state.ghetto) || Boolean(state.critical_shipment?.actions.length && !state.critical_shipment.background));
    renderDesk(state);
}

function renderOpening(offer) {
    const panel = document.getElementById('opening-offer');
    const actions = document.getElementById('opening-choices');
    actions.replaceChildren();
    panel.classList.toggle('hidden', !offer);
    if (!offer) return;
    setText('opening-title',offer.title);
    setText('opening-text',offer.text);
    for (const option of offer.actions) {
        const button = document.createElement('button');
        button.className = 'btn btn-sm';
        button.textContent = option.title + ' · ' + option.minutes + ' мин';
        button.onclick = () => sendAction(option.label, option.title);
        actions.appendChild(button);
    }
}

function renderAcademic(caseView) {
    const panel = document.getElementById('academic-panel');
    const choices = document.getElementById('academic-choices');
    panel.classList.toggle('hidden', !caseView);
    choices.replaceChildren();
    if (!caseView) return;
    setText('academic-title', caseView.title);
    let status = caseView.hearing_closed ? 'Слушание завершено.' : 'Слушание ещё не прошло.';
    if (caseView.role === 'trainee') {
        if (caseView.decision) {
            status = caseView.access === 'approved'
                ? 'Твоё авторство признано. Практика в обсерватории открыта.'
                : 'Улика не подана. Комиссия оставила прежнюю подпись; практика закрыта.';
            if (caseView.practical) status = 'Авторство признано · первая практика пройдена.';
            status += ` Решение подписал: ${caseView.decision.signed_by}.`;
        } else {
            status = `До слушания: ${caseView.minutes_left} мин. · ${caseView.submitted ? 'Улика в деле' : 'Улика не подана'}`;
        }
    }
    if (caseView.role === 'clerk') {
        const packet = {pending: 'Лаборатория отвечает', delivered: 'Выписка поступила, но ещё не зарегистрирована', registered: 'Выписка зарегистрирована', missing: 'Доказательства нет'};
        status = caseView.decision
            ? `Решение подписал ${caseView.decision.signed_by}. Допуск стажёра: ${caseView.decision.author ? 'открыт' : 'закрыт'}.`
            : `Секретарь · До слушания: ${caseView.minutes_left} мин. · ${packet[caseView.packet]}`;
    }
    if (caseView.role === 'trainee') {
        const roster = {scheduled: 'Запись на следующую смену откроется через 10 суток после слушания.', open: caseView.practical ? 'Запись на следующую смену открыта.' : 'Для записи нужна первая практика.', registered: 'Место в следующей смене закреплено.', closed: 'Запись на следующую смену закрыта.'};
        if (roster[caseView.roster]) status += ' ' + roster[caseView.roster];
        if (caseView.port_practicum) {
            const verified = caseView.port_practicum;
            status += ` Принята портовая практика: ${verified.port}. Ведомость подписал наставник; выплачено ${verified.paid} ₡.`;
        }
    }
    setText('academic-status', status);
    setText('academic-document', caseView.evidence || '');
    const look = document.createElement('button');
    look.type = 'button';
    look.className = 'btn btn-sm';
    look.textContent = 'Осмотреть доску слушаний';
    look.addEventListener('click', () => sendAction(look.textContent));
    choices.appendChild(look);
    caseView.actions.forEach(choice => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-sm';
        button.textContent = `${choice.label} · ${choice.minutes} мин`;
        button.addEventListener('click', () => sendAction(choice.action, choice.label));
        choices.appendChild(button);
    });
}

function renderHeir(freight) {
    const panel = document.getElementById('heir-panel');
    const choices = document.getElementById('heir-choices');
    panel.classList.toggle('hidden', !freight);
    choices.replaceChildren();
    if (!freight) return;
    setText('heir-title', freight.title);
    const balances = `Личные средства: ${freight.personal_cash} ₡ · Бюджет компании на рейс: ${freight.company_cash} ₡ · Мандат: ${freight.scope}.`;
    setText('heir-status', freight.order ? balances : balances + ` Бронь закрывается через ${freight.minutes_left} мин.`);
    const paidBy = {personal: 'из личных средств', company: 'из бюджета компании', regular: 'штатная приёмка без доплаты'};
    const arrived = freight.stage === 'arrived';
    const ship = arrived ? 'Рейс прибыл' : freight.stage === 'in_transit' ? 'В пути' : 'Рейс забронирован';
    const stock = freight.reserve_receipt;
    const reserveNote = stock ? ` Зачислено в лунный резерв: ${stock.units} на ${stock.day}-е сутки.`
        : !arrived ? '' : freight.reserve_status === 'pending' ? ' Зачисление в лунный резерв ещё не зарегистрировано.'
        : ' Дата зачисления в лунный резерв не подтверждена.';
    const receipt = freight.receipt;
    const paymentNote = receipt ? ` Проводка: ${receipt.amount} ₡ → TerraLogistics. Игровая минута: ${receipt.minute}.` : '';
    setText('heir-notice', freight.order
        ? `${ship}. Модулей в рейсе: ${freight.units}. ${arrived ? 'Прибытие' : 'Ожидаемое прибытие'}: ${freight.arrival_days}-е сутки от начала дела.${reserveNote} Оплата: ${paidBy[freight.order.source]}.${paymentNote}`
        : [freight.notice, freight.reserve_basis].filter(Boolean).join(' '));
    freight.actions.forEach(choice => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-sm';
        button.textContent = `${choice.label} · ${choice.minutes} мин`;
        button.addEventListener('click', () => sendAction(choice.action, choice.label));
        choices.appendChild(button);
    });
}

function renderShipmentPanel(episode) {
    const panel = document.getElementById('shipment-panel');
    const choices = document.getElementById('shipment-choices');
    const active = Boolean(episode?.actions.length && !episode.background);
    panel.classList.toggle('hidden', !episode);
    document.getElementById('free-play-actions').classList.toggle('hidden', active);
    document.getElementById('player-input').placeholder = active ? 'Номер действия или его текст' : 'Что ты делаешь? «Хочу…» покажет варианты';
    choices.replaceChildren();
    if (!episode) return;

    setText('shipment-title', episode.title);
    const role = { declined: 'Ты отказался от заказа.', unanswered: 'Смена провела приёмку сама.', helped: 'Ты участвовал в приёмке.' };
    const participation = role[episode.participation] || '';
    setText('shipment-status', `${episode.status} · ${episode.destination} · сутки ${episode.day}${episode.reserve == null ? '' : ' · запас ' + episode.reserve + ' ед.'} · принято ${episode.delivered} ед. ${participation}`.trim());
    episode.actions.forEach((label, index) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-sm';
        button.textContent = `${index + 1}. ${label}`;
        button.addEventListener('click', () => sendAction(label));
        choices.appendChild(button);
    });
}

function addNarrativeMessage(text, type) {
    const scroll = document.getElementById('narrative-scroll');
    const div = document.createElement('div');
    div.className = `msg msg-${type}`;
    if (type === 'gm') {
        div.innerHTML = formatNarrative(text);
    } else {
        div.textContent = type === 'player' ? `> ${text}` : text;
    }
    scroll.appendChild(div);
    scrollNarrative();
    return div;
}

function createNarrativeElement(text, type) {
    const scroll = document.getElementById('narrative-scroll');
    const div = document.createElement('div');
    div.className = `msg msg-${type}`;
    div.innerHTML = formatNarrative(text);
    scroll.appendChild(div);
    scrollNarrative();
    return div;
}

function addSystemMessage(text) {
    const scroll = document.getElementById('narrative-scroll');
    const div = document.createElement('div');
    div.className = 'msg msg-system';
    div.textContent = text;
    scroll.appendChild(div);
    scrollNarrative();
}

function addErrorMessage(text) {
    const scroll = document.getElementById('narrative-scroll');
    const div = document.createElement('div');
    div.className = 'msg msg-error';
    div.textContent = text;
    scroll.appendChild(div);
    scrollNarrative();
}

function addDiceResult(dice) {
    const scroll = document.getElementById('narrative-scroll');
    const div = document.createElement('div');
    div.className = 'msg msg-dice';
    const cls = dice.success ? 'dice-result-success' : 'dice-result-failure';
    const labels = {
        'critical_success': '💥 КРИТИЧЕСКИЙ УСПЕХ!', 'great_success': '✨ Отличный успех!',
        'success': '✓ Успех', 'failure': '✗ Провал',
        'bad_failure': '💀 Серьёзный провал', 'critical_failure': '☠ КРИТИЧЕСКИЙ ПРОВАЛ!',
    };
    const skillName = skillLabel(dice.skill || '?');
    const attrName = attrLabel(dice.attribute || '?');
    // Build modifiers line
    let mods = [];
    if (dice.psych_modifier) mods.push(`🧠 психика ${dice.psych_modifier > 0 ? '+' : ''}${dice.psych_modifier}`);
    if (dice.companion_bonus) mods.push(`👥 компаньон +${dice.companion_bonus}`);
    if (dice.implant_bonus) mods.push(`🔩 импланты +${dice.implant_bonus}`);
    if (dice.security_mod) mods.push(`🛡️ безопасность ${dice.security_mod > 0 ? '+' : ''}${dice.security_mod} DC`);
    const modsHtml = mods.length ? `<div class="dice-mods">${mods.join(' │ ')}</div>` : '';
    div.innerHTML = `
        <div class="dice-header">🎲 ${skillName} + ${attrName}</div>
        <div class="dice-formula">[${dice.rolls?.join(', ')}] = ${dice.roll_total || 0} + ${dice.bonus || 0} = <b>${dice.result || 0}</b> vs DC ${dice.difficulty || 10}</div>
        ${modsHtml}
        <div class="${cls}"><b>${labels[dice.quality] || dice.quality}</b> (${dice.margin >= 0 ? '+' : ''}${dice.margin || 0})</div>
    `;
    scroll.appendChild(div);
    scrollNarrative();
}

function formatNarrative(text) {
    if (!text) return '';

    // Split narrative from choices block
    let narrativePart = text;
    let choicesHtml = '';

    // Find the choices block (various formats the AI might use)
    const choicePatterns = [
        /\*?\*?Что будешь делать\??\*?\*?\s*\n/i,
        /\*?\*?Что (?:ты )?(?:будешь|хочешь) делать\??\*?\*?\s*\n/i,
        /\*?\*?Выбери действие:?\*?\*?\s*\n/i,
        /\*?\*?Доступные действия:?\*?\*?\s*\n/i,
    ];

    let choiceStart = -1;
    for (const pat of choicePatterns) {
        const m = text.search(pat);
        if (m !== -1) { choiceStart = m; break; }
    }

    if (choiceStart !== -1) {
        narrativePart = text.substring(0, choiceStart).trim();
        const choicesText = text.substring(choiceStart);

        // Parse numbered choices (1. ... 2. ... etc)
        const choiceLines = [];
        const lineRegex = /^\s*(\d+)\.\s*(.+)$/gm;
        let match;
        while ((match = lineRegex.exec(choicesText)) !== null) {
            choiceLines.push({ num: match[1], text: match[2].trim() });
        }

        if (choiceLines.length > 0) {
            choicesHtml = '<div class="choices-block"><div class="choices-title">Что будешь делать?</div><div class="choices-grid">';
            for (const ch of choiceLines) {
                const isCustom = ch.num === '7' || ch.text.toLowerCase().includes('свой вариант');
                if (isCustom) {
                    choicesHtml += `<div class="choice-btn choice-custom" onclick="choiceCustom()">
                        <span class="choice-num">✎</span>
                        <span class="choice-text">Свой вариант</span>
                    </div>`;
                } else {
                    const escaped = ch.text.replace(/"/g, '&quot;').replace(/'/g, '&#39;');
                    choicesHtml += `<div class="choice-btn" onclick="choiceSelect('${escaped}')">
                        <span class="choice-num">${ch.num}</span>
                        <span class="choice-text">${ch.text}</span>
                    </div>`;
                }
            }
            choicesHtml += '</div></div>';
        }
    }

    // Format the narrative part — clean markdown
    let html = narrativePart
        // Remove orphan markdown headers (just ## or ### with no text)
        .replace(/^#{1,4}\s*$/gm, '')
        // Remove [STATE] blocks and other AI artifacts
        .replace(/\[STATE\][\s\S]*?\[\/STATE\]/g, '')
        .replace(/\[SYSTEM\][\s\S]*?\[\/SYSTEM\]/g, '')
        // Markdown formatting
        .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
        .replace(/\*(.*?)\*/g, '<em>$1</em>')
        .replace(/^### (.+)$/gm, '<h4>$1</h4>')
        .replace(/^## (.+)$/gm, '<h3>$1</h3>')
        .replace(/^# (.+)$/gm, '<h3>$1</h3>')
        .replace(/\n\n/g, '</p><p>')
        .replace(/\n/g, '<br>')
        // Clean up empty paragraphs
        .replace(/<p>\s*<\/p>/g, '')
        .replace(/<br>\s*<br>\s*<br>/g, '<br><br>');

    html = '<p>' + html + '</p>';

    return html + choicesHtml;
}

function choiceSelect(text) {
    const input = document.getElementById('player-input');
    input.value = text;
    sendAction();
}

function choiceCustom() {
    const input = document.getElementById('player-input');
    input.focus();
    input.placeholder = 'Опиши своё действие...';
}

function formatNarrativeRaw(text) {
    if (!text) return '';
    return text
        .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
        .replace(/\*(.*?)\*/g, '<em>$1</em>')
        .replace(/^### (.+)$/gm, '<h4>$1</h4>')
        .replace(/^## (.+)$/gm, '<h3>$1</h3>')
        .replace(/\n/g, '<br>');
}

function clearNarrative() { document.getElementById('narrative-scroll').innerHTML = ''; }
function scrollNarrative() {
    const s = document.getElementById('narrative-scroll');
    s.scrollTop = s.scrollHeight;
}

function showTypingIndicator() {
    const scroll = document.getElementById('narrative-scroll');
    const id = 'typing-' + Date.now();
    const div = document.createElement('div');
    div.id = id;
    div.className = 'typing-indicator';
    div.innerHTML = '<div class="typing-dot"></div><div class="typing-dot"></div><div class="typing-dot"></div>';
    scroll.appendChild(div);
    scrollNarrative();
    return id;
}

function removeTypingIndicator(id) {
    const el = document.getElementById(id);
    if (el) el.remove();
}

// ---- Side Panels — FIXED: Russian skill names ----
function togglePanel(panel, destination = null) {
    drawer(false);
    if ((gameState?.mvp || gameState?.ghetto) && panel === 'shop') return;
    const sp = document.getElementById('side-panel');
    if (!sp.classList.contains('hidden') && sp.dataset.current === panel && !destination) { closeSidePanel(); return; }
    sp.classList.remove('hidden');
    worldPanelRevision++;
    sp.dataset.current = panel;
    desktopTab(panel);
    const title = document.getElementById('side-panel-title');
    const content = document.getElementById('side-panel-content');
    const panels = {
        character:     ['ПЕРСОНАЖ',       renderCharacterPanel],
        inventory:     ['ИНВЕНТАРЬ',      renderInventoryPanel],
        implants:      ['ИМПЛАНТЫ',       renderImplantPanel],
        quests:        [(gameState?.mvp || gameState?.ghetto) ? 'ЖУРНАЛ' : 'КВЕСТЫ', renderQuestsPanel],
        shop:          ['МАГАЗИН',        renderShopPanel],
        world:         ['НОВОСТИ МИРА',   renderWorldPanel],
        map:           ['КАРТА',          renderMapPanel],
        npcs:          ['NPC',            renderNPCPanel],
        crafting:      ['КРАФТИНГ',       renderCraftingPanel],
        companions:    ['КОМПАНЬОНЫ',     renderCompanionsPanel],
        ship:          ['КОРАБЛЬ',        renderShipPanel],
        property:      ['НЕДВИЖИМОСТЬ',   renderPropertyPanel],
        hacking:       ['ХАКИНГ',         renderHackingPanel],
        investigation: ['РАССЛЕДОВАНИЯ',  renderInvestigationPanel],
        factions:      ['ФРАКЦИИ',        renderFactionsPanel],
    };
    const p = panels[panel];
    if (p) {
        title.textContent = p[0];
        if (panel === 'world') renderWorldPanel(content);
        else p[1](content, destination);
    }
}

function closeSidePanel() {
    worldPanelRevision++;
    const panel = document.getElementById('side-panel');
    panel.classList.add('hidden');
    panel.dataset.current = '';
    desktopTab('scene');
}

function renderCharacterPanel(container) {
    if (!gameState) return;
    const c = gameState.character || {};
    let html = '';

    // Character info block
    html += '<div class="char-info-block">';
    if (c.formative_years_name) html += `<div class="char-info-row"><span class="char-info-label">Годы становления</span><span class="char-info-val">${c.formative_years_name}</span></div>`;
    if (c.origin_name) html += `<div class="char-info-row"><span class="char-info-label">Происхождение</span><span class="char-info-val">${c.origin_name}</span></div>`;
    if (c.specialization_name || c.class) html += `<div class="char-info-row"><span class="char-info-label">Специализация</span><span class="char-info-val">${c.specialization_name || c.class}</span></div>`;
    if (c.age) html += `<div class="char-info-row"><span class="char-info-label">Возраст</span><span class="char-info-val">${c.age}</span></div>`;
    html += `<div class="char-info-row"><span class="char-info-label">Уровень</span><span class="char-info-val">${c.level || 1}</span></div>`;
    html += '</div>';

    // Attributes
    html += '<div class="panel-section-title">АТРИБУТЫ</div><div class="attr-grid">';
    for (const [k, v] of Object.entries(c.attributes || {})) {
        html += `<div class="attr-item"><span class="attr-name">${attrLabel(k)}</span><span class="attr-val">${v}</span></div>`;
    }
    html += '</div>';

    // Skills — FIXED: Russian names
    html += '<div class="panel-section-title">НАВЫКИ</div><div class="skill-list">';
    for (const [k, v] of Object.entries(c.skills || {})) {
        if (v > 0) html += `<div class="skill-item"><span class="skill-name">${skillLabel(k)}</span><span class="skill-val">${v}</span></div>`;
    }
    html += '</div>';

    // Extras: psychology, skill points, perks
    html += renderCharacterPanelExtras();

    container.innerHTML = html;
    renderDesktopHero(container);
}

async function renderInventoryPanel(container) {
    try {
        const items = await (await fetch('/api/inventory')).json();
        if (gameState?.mvp || gameState?.ghetto) { renderDesktopInventory(container, items); return; }
        if (items.length === 0) { container.innerHTML = '<div class="empty-state">Пусто</div>'; return; }
        let html = '<div class="skill-list">';
        items.forEach((i, idx) => {
            html += `<div class="shop-item">
                <div class="shop-item-info">
                    <div class="shop-item-name rarity-${i.rarity || 'common'}">${i.name || '?'}</div>
                    <div class="shop-item-stats">${i.stats || ''} ${i.qty > 1 ? `×${i.qty}` : ''}</div>
                </div>
                <button class="btn-sell" onclick="sellItem(${idx})">Продать</button>
            </div>`;
        });
        container.innerHTML = html + '</div>';
    } catch { container.innerHTML = '<div class="empty-state">Ошибка</div>'; }
}

async function sellItem(index) {
    try {
        const resp = await fetch('/api/shop/sell', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ index })
        });
        const data = await resp.json();
        if (data.success) {
            addNarrativeMessage(`💰 ${data.message}`, 'system');
            // Refresh panels
            const content = document.getElementById('side-panel-content');
            renderInventoryPanel(content);
            if (gameState) { gameState.character.credits = data.credits; updateCreditsUI(data.credits); }
        } else {
            addNarrativeMessage(`⚠ ${data.error}`, 'system');
        }
    } catch { addNarrativeMessage('⚠ Ошибка продажи', 'system'); }
}

// ═══════════════════════════════════════════
// IMPLANT PANEL
// ═══════════════════════════════════════════
async function renderImplantPanel(container) {
    container.innerHTML = '<div class="empty-state">Загрузка...</div>';
    try {
        const data = await (await fetch('/api/implant/list')).json();
        const installed = data.installed || [];
        const available = data.available || [];
        const nearClinic = data.near_clinic;
        const fee = data.surgery_fee || 5000;
        const humanity = data.humanity || 100;
        const slots = data.max_implant_slots || 6;
        const usedSlots = data.used_slots || 0;

        let html = `<div class="implant-header">
            <div class="implant-humanity">🧠 Человечность: <b>${humanity}/100</b></div>
            <div class="implant-slots">🔩 Слоты: <b>${usedSlots}/${slots}</b></div>
            <div class="implant-clinic">${nearClinic
                ? '🏥 <span style="color:var(--green)">Клиника рядом</span> (₡' + fee.toLocaleString() + ')'
                : '⚠️ <span style="color:var(--gold)">Нет клиники</span> — самоустановка (DC+4)'}</div>
        </div>`;

        // Humanity bar
        const humColor = humanity > 60 ? 'var(--green)' : humanity > 30 ? 'var(--gold)' : 'var(--red)';
        html += `<div class="implant-bar"><div class="implant-bar-fill" style="width:${humanity}%;background:${humColor}"></div></div>`;

        // Installed
        html += '<div class="implant-section-title">✅ УСТАНОВЛЕНЫ</div>';
        if (installed.length === 0) {
            html += '<div class="empty-state" style="padding:8px">Нет установленных имплантов</div>';
        } else {
            installed.forEach(imp => {
                const bonuses = [];
                for (const [s, v] of Object.entries(imp.skill_bonuses || {})) {
                    bonuses.push(`${skillLabel(s)} +${v}`);
                }
                for (const [a, v] of Object.entries(imp.attr_bonuses || {})) {
                    bonuses.push(`${attrLabel(a)} ${v > 0 ? '+' : ''}${v}`);
                }
                html += `<div class="implant-card installed">
                    <div class="implant-info">
                        <div class="implant-name rarity-${imp.rarity || 'common'}">${imp.name}</div>
                        <div class="implant-stats">${imp.stats || ''}</div>
                        ${bonuses.length ? '<div class="implant-bonuses">' + bonuses.join(', ') + '</div>' : ''}
                    </div>
                    <button class="btn-remove-implant" onclick="removeImplant(${imp.inv_index})">✖ Удалить</button>
                </div>`;
            });
        }

        // Available for install
        html += '<div class="implant-section-title">📦 В ИНВЕНТАРЕ (можно установить)</div>';
        if (available.length === 0) {
            html += '<div class="empty-state" style="padding:8px">Нет имплантов в инвентаре. Купите в магазине.</div>';
        } else {
            available.forEach(imp => {
                const dc = imp.surgery_dc + (nearClinic ? 0 : 4);
                const humCost = imp.humanity_cost || 0;
                html += `<div class="implant-card available">
                    <div class="implant-info">
                        <div class="implant-name rarity-${imp.rarity || 'common'}">${imp.name}</div>
                        <div class="implant-stats">${imp.stats || ''}</div>
                        <div class="implant-meta">DC ${dc} │ 🧠 −${humCost} человечность${nearClinic ? ' │ ₡' + fee.toLocaleString() : ''}</div>
                    </div>
                    <button class="btn-install-implant" onclick="installImplant(${imp.inv_index})"
                        ${usedSlots >= slots ? 'disabled title="Нет свободных слотов"' : ''}>
                        🔩 Установить
                    </button>
                </div>`;
            });
        }

        container.innerHTML = html;
    } catch(e) {
        container.innerHTML = `<div class="empty-state">Ошибка: ${e.message}</div>`;
    }
}

async function installImplant(invIndex) {
    try {
        const resp = await fetch('/api/implant/install', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ inv_index: invIndex })
        });
        const data = await resp.json();
        if (data.success) {
            // Show surgery roll
            if (data.surgery_roll) addDiceResult({...data.surgery_roll, skill: 'medicine', attribute: 'intelligence'});
            addNarrativeMessage(`${data.message}\n🧠 Человечность: ${data.humanity} (−${data.humanity_lost})`, 'system');
            if (data.side_effects?.length) {
                addNarrativeMessage('⚠️ Побочные эффекты: ' + data.side_effects.join(', '), 'system');
            }
            if (data.credits !== undefined && gameState) {
                gameState.character.credits = data.credits; updateCreditsUI(data.credits);
            }
        } else {
            if (data.surgery_roll) addDiceResult({...data.surgery_roll, skill: 'medicine', attribute: 'intelligence'});
            addNarrativeMessage(`${data.message}\n${(data.complications || []).join('\n')}`, 'system');
        }
        renderImplantPanel(document.getElementById('side-panel-content'));
    } catch(e) { addNarrativeMessage('⚠ Ошибка установки импланта', 'system'); }
}

async function removeImplant(invIndex) {
    if (!confirm('Удалить имплант? Часть бонусов будет потеряна.')) return;
    try {
        const resp = await fetch('/api/implant/remove', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ inv_index: invIndex })
        });
        const data = await resp.json();
        if (data.success) {
            addNarrativeMessage(`${data.message}\n🧠 Человечность: ${data.humanity} (+${data.humanity_restored})`, 'system');
        } else {
            addNarrativeMessage(`⚠ ${data.error || 'Ошибка'}`, 'system');
        }
        renderImplantPanel(document.getElementById('side-panel-content'));
    } catch(e) { addNarrativeMessage('⚠ Ошибка удаления', 'system'); }
}

async function renderShopPanel(container) {
    container.innerHTML = '<div class="empty-state">Загрузка...</div>';
    try {
        const data = await (await fetch('/api/shop')).json();
        const credits = data.credits || gameState?.character?.credits || 0;
        const items = data.items || [];
        const priceMod = data.price_modifier || 1.0;
        const shopName = data.shop_name || 'Магазин';
        const security = data.security || 'medium';

        // Group by category
        const categories = {};
        const CAT_NAMES = {weapons:'⚔️ ОРУЖИЕ', armor:'🛡 БРОНЯ', implants:'🧬 ИМПЛАНТЫ', gadgets:'🔧 ГАДЖЕТЫ', consumables:'💊 РАСХОДНИКИ', materials:'📦 МАТЕРИАЛЫ'};
        items.forEach(i => {
            if (!categories[i.category]) categories[i.category] = [];
            categories[i.category].push(i);
        });

        let html = `<div class="shop-header-name">${shopName}</div>`;
        html += `<div class="shop-credits">Баланс: ₡${credits.toLocaleString('ru-RU')}</div>`;
        if (security === 'none' || security === 'low') {
            html += `<div class="world-econ down">🏴 Чёрный рынок — нелегальные товары</div>`;
        }

        // Price indicator
        if (priceMod > 1.05) html += `<div class="world-econ up">📈 Цены повышены (×${priceMod.toFixed(2)})</div>`;
        else if (priceMod < 0.95) html += `<div class="world-econ down">📉 Цены снижены (×${priceMod.toFixed(2)})</div>`;

        // Filter buttons
        html += '<div class="shop-filter">';
        html += `<span class="shop-filter-btn active" onclick="filterShop(this, 'all')">Все</span>`;
        for (const [cat, name] of Object.entries(CAT_NAMES)) {
            if (categories[cat]) html += `<span class="shop-filter-btn" onclick="filterShop(this, '${cat}')">${name.split(' ')[0]}</span>`;
        }
        html += '</div>';

        for (const [cat, catItems] of Object.entries(categories)) {
            html += `<div class="shop-category" data-cat="${cat}">${CAT_NAMES[cat] || cat}</div>`;
            catItems.forEach(item => {
                const canBuy = credits >= item.price;
                html += `<div class="shop-item" data-cat="${cat}">
                    <div class="shop-item-info">
                        <div class="shop-item-name rarity-${item.rarity}">${item.name}</div>
                        <div class="shop-item-stats">${item.stats}${item.stock == null ? "" : " · На складе " + item.stock}</div>
                    </div>
                    <span class="shop-item-price ${canBuy ? '' : 'too-expensive'}">₡${item.price.toLocaleString('ru-RU')}</span>
                    <button class="btn-buy" ${canBuy ? '' : 'disabled'} onclick="buyItem('${item.id}', ${item.price})">Купить</button>
                </div>`;
            });
        }
        container.innerHTML = html;
    } catch { container.innerHTML = '<div class="empty-state">Ошибка загрузки магазина</div>'; }
}

function filterShop(btn, category) {
    document.querySelectorAll('.shop-filter-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    document.querySelectorAll('.shop-item, .shop-category').forEach(el => {
        if (category === 'all') el.style.display = '';
        else el.style.display = el.dataset.cat === category ? '' : 'none';
    });
}

async function buyItem(itemId, quote) {
    try {
        const resp = await fetch('/api/shop/buy', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ item_id: itemId, quote })
        });
        const data = await resp.json();
        if (data.success) {
            addNarrativeMessage(`🛒 ${data.message}`, 'system');
            if (gameState) { gameState.character.credits = data.credits; updateCreditsUI(data.credits); }
            if (data.game_state) { gameState = data.game_state; updateGameUI(gameState); }
            // Refresh shop panel
            const content = document.getElementById('side-panel-content');
            renderShopPanel(content);
        } else {
            addNarrativeMessage(`⚠ ${data.error}`, 'system');
            if (resp.status === 409) renderShopPanel(document.getElementById('side-panel-content'));
        }
    } catch { addNarrativeMessage('⚠ Ошибка покупки', 'system'); }
}

function updateCreditsUI(credits) {
    setText('credits-text', (credits || 0).toLocaleString('ru-RU'));
    if (gameState) renderDesk(gameState);
}

async function renderWorldPanel(container, refresh = false) {
    const revision = ++worldPanelRevision;
    const scroll = refresh ? container.scrollTop : 0;
    const showAccounts = refresh && container.querySelector('.public-accounts')?.open;
    if (!refresh) container.innerHTML = '<div class="empty-state">Загрузка...</div>';
    try {
        const options = {signal: AbortSignal.timeout(4000)};
        let response = await fetch('/api/world', options);
        if (revision !== worldPanelRevision) return;
        if (response.status === 409 && refresh) {
            // A completed turn may still be releasing its stream lock.
            await sleep(120);
            if (revision !== worldPanelRevision) return;
            response = await fetch('/api/world', options);
        }
        if (revision !== worldPanelRevision) return;
        if (!response.ok) throw new Error('World snapshot unavailable');
        const data = await response.json();
        if (revision !== worldPanelRevision) return;
        let html = '';

        // Economy
        const pm = data.price_modifier || 1.0;
        if (pm !== 1.0) {
            const cls = pm > 1.05 ? 'up' : pm < 0.95 ? 'down' : '';
            html += `<div class="world-econ ${cls}">📊 Индекс цен: ×${pm.toFixed(2)} | Нестабильность: ${data.instability || 0}%</div>`;
        }

        const scale = data.price_scale;
        if (scale) {
            if (scale.preset?.id === 'solar-living-2387') {
                const count = scale.preset.pilots.length;
                const unavailable = scale.preset.blocked.length ? ' · Снабжение водной службы требует поставок с Земли' : '';
                html += '<div class="world-econ">Живая экономика 2387 · активных пилотов: ' + count + unavailable + '</div>';
            }
            html += '<div class="world-econ">Масштаб цен: индивидуальный паёк на трое суток ' +
                scale.ration_pack_price + ' ₡ без местной наценки · базовая смена техника ' + scale.technician_shift + ' ₡</div>';
        }

        // News
        const news = data.news_history || [];
        if (news.length) {
            html += '<div class="panel-section-title">📡 РАДИОФОН</div>';
            news.reverse().forEach(n => { html += `<div class="world-news-item">${n}</div>`; });
        }

        // Latest context
        const ctx = data.last_context || {};
        if (ctx.rumors?.length) {
            html += '<div class="panel-section-title">🗣 СЛУХИ</div>';
            ctx.rumors.forEach(r => { html += `<div class="world-rumor-item">${r}</div>`; });
        }
        if (ctx.atmosphere) {
            html += '<div class="panel-section-title">🌆 АТМОСФЕРА</div>';
            html += `<div class="world-news-item">${ctx.atmosphere}</div>`;
        }

        const verified = [
            ['Районная доска', data.district_news],
            ['Хозяйственная сводка Нью-Токио', data.supply_news],
            ['Резерв фильтров · Южнополярная колония', data.filter_news],
            ['Грузовой бюллетень · Доки Сектора 7', data.cargo_news],
            ['Межпланетная торговая сводка', data.solar_news],
            ['Региональный бюллетень', data.regional_news],
        ];
        if (!html && !data.market && !verified.some(([, rows]) => rows?.length)) html = '<div class="empty-state">Пока нет событий</div>';
        container.innerHTML = html;
        if (data.public_accounts_available) addPublicAccounts(container, showAccounts);
        if (data.lunar_service_reviews?.length || data.lunar_service_review_notice) {
            const card = document.createElement('section');
            card.className = 'world-market';
            const title = document.createElement('strong');
            title.textContent = 'Гражданская сверка плана замен';
            const note = document.createElement('p');
            note.textContent = data.lunar_service_review_notice || 'Можно подать одну заявку на расчёт. Подпись и фактическое распределение остаются за гражданской сменой.';
            card.append(title, note);
            for (const offer of data.lunar_service_reviews || []) {
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'world-action';
                button.textContent = offer.title + ' · циклов ожидания: ' + offer.waiting_cycles;
                button.onclick = () => sendAction(offer.action, offer.title);
                card.append(button);
            }
            container.prepend(card);
        }
        if (data.market) {
            const market = data.market;
            const card = document.createElement('div');
            card.className = 'world-market';
            const title = document.createElement('strong');
            title.textContent = 'Грузовое окно · сверка на день ' + market.window;
            card.append(title);
            const status = document.createElement('p');
            status.textContent = market.limit ? 'Обработка: ' + market.used + ' из ' + market.limit + ' грузовых мест'
                : 'Смена закрыта. Новые партии ждут обработки.';
            card.append(status);
            if (market.local) {
                const stock = document.createElement('p');
                stock.textContent = market.local.label + ' · на складе: ' + market.local.stock;
                const tariff = market.local.tariff_change;
                if (!market.local.stock && Number.isInteger(tariff)) stock.textContent += ' · нет в продаже';
                else if (Number.isInteger(tariff)) stock.textContent += ' · к базовой цене: ' + (tariff > 0 ? '+' : '') + tariff + '%';
                card.append(stock);
            }
            container.prepend(card);
        }
        if (data.solar_trade) {
            const trade = data.solar_trade;
            const card = document.createElement('div');
            card.className = 'world-market solar-trade';
            const title = document.createElement('strong');
            title.textContent = 'Торговый узел · ' + trade.node;
            card.append(title);
            const line = text => {
                const row = document.createElement('p');
                row.textContent = text;
                card.append(row);
            };
            line(trade.role_note);
            if (trade.garden_docket) {
                const docket = trade.garden_docket;
                line('Закупки Белого Сада · ' + docket.reason);
                if (docket.review) line(docket.review);
                if (Number.isInteger(docket.deadline)) line('Предложения принимают до дня ' + docket.deadline + '.');
            }
            if (trade.water_recovery) {
                const aid = trade.water_recovery;
                line('Резерв водной службы · отправлено ' + aid.shipped + ' из ' + aid.limit
                    + ' · принято ' + aid.arrived + '. Склад меняется только после приёмки.');
            }
            if (trade.production_status_line) line(trade.production_status_line);
            if (trade.ceres_water_loop) {
                const reuse = trade.ceres_water_loop;
                line(reuse.line + ' Всего принято единиц воды: ' + reuse.accepted +
                    (reuse.due == null ? '' : ' · проверка: день ' + reuse.due));
                if (reuse.payer === 'workshop') line('Очистка воды: из заработанной выручки мастерских Цереры.');
            }
            if (trade.ceres_ration_cofinance?.last) {
                const support = trade.ceres_ration_cofinance;
                line('Принятые пайки: мастерские оплатили ' + support.last.workshop
                    + ' ₡, оператор — ' + support.last.operator
                    + ' ₡. Циклов с доплатой: ' + support.cycles + '.');
            }
            if (trade.ceres_nutrient_corridor) {
                const freight = trade.ceres_nutrient_corridor;
                line(freight.line);
                if (freight.payer === 'workshop') line('Фрахт смеси: из заработанной выручки мастерских Цереры.');
            }
            if (trade.ceres_local_food) {
                const trial = trade.ceres_local_food;
                const status = {candidate:'Разведка не начата', survey:'Обследование идёт', dry:'Пригодная вода не подтверждена',
                    proved:'Вода подтверждена, площадка не введена', fitting:'Монтаж и испытания',
                    ready:'Участок допущен к работе', depleted:'Подтверждённый запас воды исчерпан'};
                if (trial.frames) line('Монтаж: возвратные каркасы — ' + trial.frames + '. Ремонтные лоты не списаны.');
                line('Продовольственный участок Цереры: ' + (status[trial.phase] || 'нет данных') +
                    ' · принято местных партий: ' + (trial.accepted || 0) +
                    (trial.due == null ? '' : ' · следующая проверка день ' + trial.due));
            }
            if (trade.agroluna_local_refit) {
                const refit = trade.agroluna_local_refit;
                line('NF31 · местных восстановлений оплачено: ' + refit.paid_refits + ' · установлено узлов: '
                    + refit.fitted + ' · израсходовано партий лома: ' + refit.scrap_lots + '.');
                if (Number.isInteger(refit.due)) line('Лунный узел на испытании до дня ' + refit.due + '.');
            }
            if (trade.reserve_release) {
                const ration = trade.reserve_release;
                line('Пусковой запас Цереры · в резерве: ' + ration.reserve_lots
                    + ' · выдано населению за кампанию: ' + ration.issued_lots + ' партий.');
                if (Number.isInteger(ration.last_day)) {
                    line('День ' + ration.last_day + ' · населению выдано партий пайков: '
                        + ration.last_lots + '. Промышленного перезапуска не было.');
                }
            }
            if (trade.material_recovery) {
                const materials = trade.material_recovery;
                line('Переплавка Белого Сада · списанных корпусов: ' + materials.discarded_cores
                    + ' · принято узлов после испытаний: ' + materials.certified + '.');
                if (Number.isInteger(materials.inspection_day)) {
                    line('Партия на испытаниях до дня ' + materials.inspection_day + '. На складе её ещё нет.');
                }
            }
            if (trade.mars_preventive_service) {
                const service = trade.mars_preventive_service;
                line('Белый Сад · урожаи на повторно калиброванном узле: ' + service.reused + '.');
                if (service.hold_spares) line('Пилот: единственный запасной узел можно оставить на складе.');
                if (Number.isInteger(service.next_cycle)) {
                    line('Установленный узел допущен к циклу дня ' + service.next_cycle + '; урожай ещё не подтверждён.');
                }
            }
            for (const offer of [...(data.freight_watch || []), ...(data.restart_petitions || []), ...(data.garden_proposals || [])]) {
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'world-action';
                button.textContent = offer.title;
                button.onclick = () => sendAction(offer.action, offer.title);
                card.append(button);
            }
            if (Number.isInteger(trade.food_stock)) {
                const ration = trade.ration_price === null ? 'нет в продаже' : trade.ration_price + ' ₡';
                line(Number.isInteger(trade.retail_packs)
                    ? 'Паёк на трое суток: ' + ration + ' · доступно ' + trade.retail_packs + ' шт. · ' + trade.retail_district
                    : 'Пайки: ' + trade.food_stock + ' партий, ' + ration + ' · ' + trade.retail_district);
                line('Ремкомплекты: ' + trade.parts_stock + ' партий. Не хватило пайков за период: ' + trade.shortage + '.');
                for (const fact of trade.food_window_lines || []) line(fact);
            }
            if (trade.minerals) {
                const ore = trade.minerals;
                line('Руда: ' + ore.ore_in_stock + ' на складе, ' + ore.inbound_ore + ' в пути. Лом: ' + ore.scrap_in_stock + '.');
                if (ore.primary_exhausted) line('Основная выработка исчерпана.');
                line('Партия ремкомплектов: ' + (trade.parts_price === null ? 'нет в продаже' : trade.parts_price + ' ₡'));
                for (const site of ore.sources) line(site.name + ': ' + site.status);
            }
            if (trade.treasury) {
                const budget = trade.treasury;
                line('Остаток сметы промышленного узла: ' + budget.balance + ' ₡ · резерв: ' + budget.reserve + ' ₡');
                line('Роялти и сборы: ' + (budget.royalties + budget.fees) + ' ₡ · разведка: ' + budget.survey_spend + ' ₡ · содержание: ' + budget.public_costs + ' ₡');
                if (budget.public_arrears) {
                    line('Просрочка фонда по содержанию: ' + budget.public_arrears + ' ₡');
                }
                const statuses = {survey:'в разведке', proved:'запас подтверждён', operating:'введён', barren:'запас не подтвердился'};
                if (budget.cofund) {
                    const terms = budget.cofund;
                    line('Разведка «' + terms.name + '»: казна выделяет ' + terms.public_share + ' ₡, не хватает ' + terms.gap + ' ₡.');
                    line('Взнос безвозвратный. Не даёт права на участок и не гарантирует добычу.');
                }
                for (const project of budget.program) {
                    line(project.name + ': ' + statuses[project.status] +
                         (project.patron_share ? ' · частный взнос ' + project.patron_share + ' ₡' : ''));
                }
            }
            if (data.ceres_investment) {
                const company = data.ceres_investment;
                line('Твоя проектная компания · «' + company.name + '» · ' + (company.holding ? 'концессия у компании' : 'права переданы'));
                line('Личный вклад: ' + company.capital + ' ₡ · в кассе компании: ' + company.operating_cash + ' ₡. Это не личный кошелёк.');
                addCompanyAccounts(card);
            }
            for (const offer of data.ceres_offers || []) {
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'world-action';
                button.textContent = offer.title;
                button.onclick = () => sendAction(offer.action, offer.title);
                card.append(button);
            }
            if (Number.isInteger(trade.parts_quote)) line('Новый заказ партий с Цереры: от ' + trade.parts_quote + ' ₡ без фрахта.');
            for (const ship of trade.in_transit || []) {
                line(ship.from + ' → ' + ship.to + ': ' + ship.goods + ' × ' + ship.qty + ' · ожидается в день ' + ship.eta);
            }
            container.prepend(card);
        }
        if (data.civic_shift) {
            const shift = data.civic_shift;
            const card = document.createElement('section');
            card.className = 'world-market civic-shift';
            const line = (tag, text) => {
                const row = document.createElement(tag);
                row.textContent = text;
                card.append(row);
            };
            const button = (label, action) => {
                const row = document.createElement('button');
                row.type = 'button';
                row.className = 'world-action';
                row.textContent = label;
                row.onclick = () => sendAction(action, label);
                card.append(row);
            };
            line('strong', 'Районные смены · Церера');
            if (shift.submitted) line('p', 'Твоя работа внесена в ведомость. Ждём районной приёмки.');
            if (shift.receipt) line('p', shift.receipt.paid
                ? 'Последняя смена принята: выплачено ' + shift.receipt.paid + ' ₡.'
                : 'На последнем расчёте смена не понадобилась. Выплаты не было.');
            if (shift.offer.length) line('p', 'Длительность: ' + shift.minutes + ' мин. Оплата после приёмки: ' + shift.wage + ' ₡.');
            if (!shift.submitted && !shift.offer.length && Number.isInteger(shift.minute_limit)) {
                line('p', 'До ближайшего расчёта уже не успеть закончить смену.');
            }
            for (const site of shift.offer) {
                if (site.action) button('Отработать смену · ' + site.site, site.action);
                else if (site.move) button('К рабочему месту · ' + site.site, site.move);
                else line('p', site.site + ': нужен допуск по профильному навыку и возрасту.');
            }
            container.prepend(card);
        }
        for (const [heading, rows] of verified) {
            if (!rows?.length) continue;
            const local = document.createElement('section');
            const title = document.createElement('h4');
            title.textContent = heading + ' · подтверждено';
            local.append(title);
            for (const entry of [...rows].reverse()) {
                const item = document.createElement('p');
                item.textContent = entry.text;
                local.append(item);
            }
            if (data.market) container.querySelector('.world-market').after(local);
            else container.prepend(local);
        }
        if (refresh) container.scrollTop = scroll;
    } catch {
        if (revision !== worldPanelRevision) return;
        container.innerHTML = '<div class="empty-state">Сводка недоступна. Открой «Мир» заново.</div>';
    }
}

function addCompanyAccounts(parent) {
    const box = document.createElement('details');
    box.className = 'company-accounts';
    const heading = document.createElement('summary');
    heading.textContent = 'Выписка моей компании';
    const body = document.createElement('div');
    box.append(heading, body);
    parent.append(box);
    let loading = false;
    box.addEventListener('toggle', async () => {
        if (!box.open || loading) return;
        loading = true;
        body.textContent = 'Сверяю проводки…';
        const add = text => {
            const row = document.createElement('p');
            row.textContent = text;
            body.append(row);
        };
        const cash = n => new Intl.NumberFormat('ru-RU').format(n) + ' ₡';
        try {
            const response = await fetch('/api/world/company-accounts', {cache:'no-store'});
            if (!response.ok) throw Error();
            const r = await response.json();
            body.textContent = '';
            if (!r.verified) {
                add('Касса компании не сверена с проводками. Итоги пока скрыты.');
                return;
            }
            const a = r.received, p = r.paid;
            add('Вклад владельца: ' + cash(a.capital) + ' · покупка прав: ' + cash(p.acquisition));
            add('Принятая руда: ' + r.accepted_lots + ' партий · выручка: ' + cash(a.accepted_ore));
            add('Добыча: ' + cash(p.extraction) + ' · роялти: ' + cash(p.royalty) + ' · сборы: ' + cash(p.site_fees));
            add('Оборот от добычи после этих расходов: ' + cash(r.known_operating_cash_flow));
            if (a.disposal_cash) add('При передаче прав перечислено компании: ' + cash(a.disposal_cash));
            if (a.other || p.other) add('Прочие проводки: +' + cash(a.other) + ' / −' + cash(p.other));
            add('У покупателя до приёмки: ' + cash(r.reserved_at_buyer) + ' · в кассе компании: ' + cash(r.cash));
            if (r.holding) add('Руда на участке: ' + r.remaining_lots + ' партий · просрочено по сборам: ' + cash(r.site_arrears));
            add('Уже выплаченные дивиденды: ' + cash(p.dividends) + ' · защищённая оборотка: ' + cash(r.distribution.floor));
            add('Это движение денег, не оценка компании.');
            const offer = r.distribution.offer;
            if (offer) {
                const pay = document.createElement('button');
                pay.type = 'button';
                pay.className = 'world-action';
                pay.textContent = 'Выплатить дивиденды: ' + cash(offer.amount);
                pay.onclick = () => sendAction(offer.action, pay.textContent);
                body.append(pay);
            } else {
                add('Для выплаты нужны принятая руда, свободная касса, отсутствие просрочки и 90 суток после выкупа или предыдущей выплаты. Оформление в порту.');
            }
        } catch {
            body.textContent = 'Выписка сейчас недоступна. Сверни и открой снова.';
        } finally {
            loading = false;
        }
    });
}

function addPublicAccounts(container, initiallyOpen = false) {
    const box = document.createElement('details');
    box.className = 'world-market public-accounts';
    const heading = document.createElement('summary');
    heading.textContent = 'Публичные бюджеты и обязательства';
    const body = document.createElement('div');
    box.append(heading, body);
    container.append(box);
    let loading = false;
    box.addEventListener('toggle', async () => {
        if (!box.open || loading) return;
        const add = (parent, tag, text) => {
            const item = document.createElement(tag);
            item.textContent = text;
            parent.append(item);
        };
        const cash = value => Number(value).toLocaleString('ru-RU') + ' ₡';
        loading = true;
        body.textContent = 'Запрашиваю выписку…';
        try {
            const result = await fetch('/api/world/public-accounts');
            if (!result.ok) throw Error();
            const report = await result.json();
            body.textContent = '';
            if (!report.books.length) {
                add(body, 'p', 'Для этого места нет опубликованной выписки.');
                return;
            }
            add(body, 'p', (report.place || 'Поселение') + ' · отдельные программы, не весь бюджет или капитал региона.');
            if (report.combined) {
                const total = report.combined;
                add(body, 'p', 'Итого по этим программам, без переводов между ними: поступило '
                    + cash(total.received) + ' · выплачено ' + cash(total.paid) + ' · остаток ' + cash(total.cash) + '.');
            }
            for (const book of report.books) {
                const card = document.createElement('section');
                card.className = 'world-market';
                add(card, 'strong', book.title);
                add(card, 'p', 'На старте ' + cash(book.opening) + ' · поступило ' + cash(book.received)
                    + ' · выплачено ' + cash(book.paid) + ' · остаток ' + cash(book.cash));
                if (book.interprogram) {
                    add(card, 'p', 'Переводы между программами: +' + cash(book.interprogram.received)
                        + ' / −' + cash(book.interprogram.paid) + '. Не включены в оборот.');
                }
                if (!book.balanced) add(card, 'p', 'Остаток расходится с проводками.');
                add(card, 'p', 'За ' + report.window_days + ' суток: +' + cash(book.recent.received)
                    + ' / −' + cash(book.recent.paid) + '. Внутренние переводы (' + cash(book.internal_moves) + ') не входят в оборот.');
                for (const row of book.accounts) {
                    add(card, 'p', row.label + ': ' + cash(row.cash) + '. Основание: ' + row.basis);
                }
                for (const row of book.receipt_types) add(card, 'p', row.label + ': +' + cash(row.amount));
                for (const row of book.payment_types) add(card, 'p', row.label + ': −' + cash(row.amount));
                for (const row of book.separate_facts) add(card, 'p', row.label + ': ' + row.amount + ' ' + row.unit);
                if (book.utility_reconciled === false) add(card, 'p', 'Доступные суммы водной службы скрыты до сверки услуг и грузов.');
                const fiscal = book.fiscal_position;
                if (fiscal) {
                    add(card, 'strong', 'Что фонд может потратить');
                    add(card, 'p', 'Просрочено к оплате: ' + cash(fiscal.service_payable)
                        + ' · план на следующее содержание: ' + cash(fiscal.next_service_plan)
                        + ' · защищённый резерв: ' + cash(fiscal.reserve_floor) + '.');
                    add(card, 'p', 'Долги операторов не входят в кассу и не раскрываются.');
                    if (fiscal.cash_reconciled) {
                        add(card, 'p', 'После просрочки: ' + cash(fiscal.cash_after_payable)
                            + ' · предел на разведку: ' + cash(fiscal.survey_capacity)
                            + ' · защита следующей разведки: ' + cash(fiscal.next_survey_plan) + '.');
                        if (fiscal.maintenance_shortfall) add(card, 'p', 'Не хватает на содержание: '
                            + cash(fiscal.maintenance_shortfall) + '.');
                        if (fiscal.civic) add(card, 'p', 'Районным сменам при текущем остатке: до '
                            + cash(fiscal.civic.indicative_payment) + '. Не обещание выплаты.');
                    } else {
                        add(card, 'p', 'Доступные к расходованию суммы скрыты до сверки кассы.');
                    }
                    if (!fiscal.royalty_reconciled) add(card, 'p', 'Роялти не сверены с принятыми поставками.');
                    add(card, 'p', 'Частные концессии, рудные запасы и стоимость инфраструктуры не включены в кассу фонда.');
                }
                body.append(card);
            }
            if (report.freight_contracts) {
                const card = document.createElement('section');
                card.className = 'world-market';
                const r = report.freight_contracts;
                add(card, 'strong', 'Расчёты по рейсам L-01');
                if (!r.verified) {
                    add(card, 'p', 'Расчёты не сверены; разбивка не опубликована.');
                } else {
                    const stage = {ordered:'утверждён', in_transit:'в рейсе', received:'принят'};
                    add(card, 'p', 'Оплачено за принятые рейсы: ' + cash(r.gross));
                    add(card, 'p', 'Базовый рейс: ' + stage[r.base.status] + ' · оплачено: ' + cash(r.base.gross));
                    const b = r.additional;
                    if (b) {
                        add(card, 'p', 'Дополнительные партии: принято ' + b.delivered + ' модулей · оплачено ' + cash(b.gross));
                        add(card, 'p', 'Погашено тела ссуды: ' + cash(b.principal) + ' · комиссия: ' + cash(b.interest));
                        add(card, 'p', 'После погашения по накладным осталось ' + cash(b.cash_after_credit)
                            + ' до учёта работ и модулей. Это не прибыль.');
                        add(card, 'p', 'Издержки отправленных партий: модули ' + cash(b.modules)
                            + ' · терминал ' + cash(b.handling) + ' · рейс ' + cash(b.voyage));
                        add(card, 'p', 'Под будущую приёмку: ' + cash(b.committed) + ' · возвращено из брони: ' + cash(b.expired));
                        if (b.outstanding) add(card, 'p', 'Ссуда в открытом рейсе: ' + cash(b.outstanding)
                            + ' · комиссия при приёмке: ' + cash(b.pending_fee) + '. Это не долг сметы.');
                    }
                }
                body.append(card);
            }
            if (report.national_appropriations?.length) {
                const sheet = document.createElement('section');
                sheet.className = 'world-market';
                add(sheet, 'strong', 'Пять земных подписантов');
                add(sheet, 'p', 'Только утверждённые сметы для L-01. Переводы не складываются с остатком колонии.');
                for (const actor of report.national_appropriations) {
                    add(sheet, 'strong', actor.actor);
                    for (const row of actor.programmes) {
                        add(sheet, 'p', row.verified
                            ? row.label + ': перечислено ' + cash(row.paid) + ' · остаток ' + cash(row.remaining)
                                + ' · просрочка ' + cash(row.overdue)
                                + (row.last_assessment_day === null ? '.'
                                    : ' · ещё не начислено ' + cash(row.unassessed)
                                      + ' · последний взнос по графику: день ' + row.last_assessment_day + '.')
                            : row.label + ': проводки не сверены, расходные суммы скрыты.');
                    }
                }
                body.append(sheet);
            }
            if (report.concessions?.length) {
                const register = document.createElement('section');
                register.className = 'world-market';
                add(register, 'strong', 'Реестр промышленных концессий');
                add(register, 'p', 'Цена переоформления не является оценкой запасов или капиталом Цереры.');
                for (const row of report.concessions) {
                    add(register, 'p', row.name + ' · ' + row.status + ' · запас на участке: ' + row.remaining_lots + ' партий.');
                    if (row.evidence === 'unreconciled') add(register, 'p', 'Право не сходится с журналом. Цена не опубликована.');
                    if (row.evidence === 'historical_unknown') add(register, 'p', 'Историческая стоимость не подтверждена.');
                    if (row.initial_basis) add(register, 'p', row.initial_basis === 'permit'
                        ? 'Первоначальный допуск оплачен.' : 'Ввод разведанного участка оплачен.');
                    const deal = row.last_transfer;
                    if (deal) add(register, 'p', 'Переоформление, день ' + deal.day + ': ' + cash(deal.price)
                        + ' · просрочка закрыта.');
                }
                body.append(register);
            }
        } catch {
            body.textContent = 'Выписка недоступна. Сверни и открой снова.';
        } finally {
            loading = false;
        }
    });
    if (initiallyOpen) box.open = true;
}

function showWorldEvent(data) {
    const ticker = document.getElementById('news-ticker');
    const tickerText = document.getElementById('ticker-text');
    if (!ticker || !tickerText) return;

    const parts = [];
    if (data.news?.length) parts.push(...data.news);
    if (data.rumors?.length) parts.push(...data.rumors.map(r => `[СЛУХ] ${r}`));
    if (data.economic_event) parts.push(`[ЭКОНОМИКА] ${data.economic_event}`);

    if (parts.length) {
        ticker.classList.remove('hidden');
        tickerText.textContent = parts.join(' ● ');
        // Auto-hide after 15 seconds
        setTimeout(() => ticker.classList.add('hidden'), 15000);
    }
}

async function renderQuestsPanel(container) {
    try {
        const data = await apiFetch('/api/quests');
        if (data._error) throw Error();
        container.replaceChildren();
        const add = (el,tag,text,cls) => {
            const n = document.createElement(tag);
            n.textContent = text;
            if (cls) n.className=cls;
            el.append(n);
            return n;
        };
        if (gameState?.mvp || gameState?.ghetto) {
            const m = gameState.mvp || gameState.ghetto;
            const summary = add(container,'section','','quest-item');
            add(summary,'h3',m.title,'panel-section-title');
            add(summary,'p',m.status);
            add(summary,'p',m.note);
            if (m.source) add(summary,'p',m.source);
            if (m.followup) {
                const story = add(container,'section','','quest-item');
                add(story,'h3',m.followup.title,'panel-section-title');
                add(story,'p',m.followup.note);
                if (m.followup.issuance) add(story,'p',m.followup.issuance.note);
            }
            const history = add(container,'section','','quest-item');
            add(history,'h3','События района','panel-section-title');
            const entries = gameState.ghetto?.journal || gameState.corridor?.journal || [];
            if (!entries.length) add(history,'p','Пока записей нет.');
            for (const entry of [...entries].reverse()) add(history,'p',entry);
        } else if (gameState?.ghetto_history?.length) {
            add(container,'h3','Ночлег на Улице Швов','panel-section-title');
            for (const entry of [...gameState.ghetto_history].reverse()) add(container,'p',entry);
        } else if (!data.active?.length && !data.completed?.length) {
            add(container,'p','Нет заданий','empty-state');
        }
        for (const [name,list] of [['В работе',data.active],['Завершено',data.completed]]) {
            if (!list?.length) continue;
            add(container,'h3',name,'panel-section-title');
            for (const quest of list) {
                const item = add(container,'section','','quest-item');
                add(item,'strong',quest.title);
                add(item,'p',quest.description);
                if (list !== data.active) continue;
                const step = quest.stages?.[quest.current_stage];
                if (step) add(item,'p','Цель · ' + step);
                if (quest.source_id && gameState?.work_order) {
                    const jump=add(item,'button','Перейти к заявке','btn');
                    jump.onclick=()=>{closeSidePanel();document.getElementById('today').scrollTop=0;};
                }
            }
        }
    } catch { container.textContent = 'Не удалось открыть журнал.'; }
}

// ---- MAP PANEL ----
async function renderMapPanel(container, destination = null) {
    const loading = desktopElement('div', 'Загрузка…', 'empty-state');
    container.replaceChildren(loading);
    try {
        const response = await fetch('/api/map/location');
        if (!response.ok) throw new Error('map unavailable');
        const data = await response.json();
        if (!loading.isConnected || !desktopMapIsOpen()) return;
        if (data.district_graph) { container.replaceChildren(((gameState?.mvp || gameState?.ghetto) ? drawDesktopMap : drawDistrictGraph)(data.district_graph,destination)); return; }
        let html = '';

        // Current location
        const loc = data.location || {};
        html += `<div class="panel-section-title">📍 ТЕКУЩЕЕ ПОЛОЖЕНИЕ</div>`;
        html += `<div class="map-location-card">`;
        html += `<div class="map-planet">🌍 ${loc.planet || '?'}</div>`;
        if (loc.country) html += `<div class="map-city">🗺 ${loc.country}</div>`;
        html += `<div class="map-city">🏙 ${loc.city || '?'}</div>`;
        html += `<div class="map-district">📌 ${loc.district || '?'}</div>`;
        if (loc.place) html += `<div class="map-place">🏢 ${loc.place}</div>`;
        html += `</div>`;

        // Description
        if (data.description) {
            html += `<div class="map-description">${data.description.replace(/\n/g, '<br>')}</div>`;
        }

        // Establishments in current district
        const estabs = data.establishments || [];
        if (estabs.length) {
            html += `<div class="panel-section-title">🏢 ЗАВЕДЕНИЯ</div>`;
            estabs.forEach(e => {
                const services = (e.services || []).join(', ');
                html += `<div class="map-establishment" onclick="visitPlace('${e.name.replace(/'/g, "\\'")}')">
                    <div class="map-estab-name">${e.name}</div>
                    <div class="map-estab-services">${services}</div>
                </div>`;
            });
        }

        // Other districts
        const districts = data.districts || [];
        if (districts.length > 1) {
            html += `<div class="panel-section-title">🗺 РАЙОНЫ ${loc.city || ''}</div>`;
            districts.forEach(d => {
                const isCurrent = d.name === loc.district;
                html += `<div class="map-district-item ${isCurrent ? 'current' : ''}" onclick="${isCurrent ? '' : `moveToDistrict('${d.name.replace(/'/g, "\\'")}')`}">
                    <div class="map-dist-name">${isCurrent ? '📌 ' : ''}${d.name}</div>
                    <div class="map-dist-info">${d.type} | Безопасность: ${d.security}</div>
                </div>`;
            });
        }

        // Cities on planet
        const cities = data.cities || [];
        if (cities.length > 1) {
            html += `<div class="panel-section-title">🏙 ГОРОДА</div>`;
            cities.forEach(c => {
                const isCurrent = c === loc.city;
                html += `<div class="map-city-item ${isCurrent ? 'current' : ''}" onclick="${isCurrent ? '' : `moveToCity('${c.replace(/'/g, "\\'")}')`}">
                    ${isCurrent ? '📌 ' : '🚊 '}${c}
                </div>`;
            });
        }

        // Routes to other planets
        const routes = data.routes || {};
        if (Object.keys(routes).length) {
            html += `<div class="panel-section-title">🚀 МАРШРУТЫ</div>`;
            for (const [dest, info] of Object.entries(routes)) {
                const riskEmoji = info.risk === 'minimal' ? '🟢' : info.risk === 'low' ? '🟡' : info.risk === 'medium' ? '🟠' : '🔴';
                html += `<div class="map-route-item" onclick="moveToPlanet('${dest}')">
                    <div class="map-route-dest">🚀 ${dest}</div>
                    <div class="map-route-info">${info.time} | Δv ${info.delta_v} | ${riskEmoji} ${info.risk}</div>
                </div>`;
            }
        }

        container.innerHTML = html;
    } catch { if (loading.isConnected && desktopMapIsOpen()) loading.textContent = 'Ошибка загрузки карты'; }
}

async function moveToDistrict(district) {
    try {
        const resp = await fetch('/api/map/move', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ district })
        });
        const data = await resp.json();
        if (data.success) {
            addNarrativeMessage(`📍 Перемещение в район: ${district}`, 'system');
            if (data.travel_event) handleTravelEvent(data.travel_event);
            if (data.new_npc) addNarrativeMessage(`👤 В толпе замечаешь нового человека...`, 'system');
            closeSidePanel();
            gameState = await fetch("/api/state").then(response => response.json());
            updateGameUI(gameState);
        }
    } catch { addNarrativeMessage('⚠ Ошибка перемещения', 'system'); }
}

async function moveToCity(city) {
    try {
        const resp = await fetch('/api/map/move', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ city })
        });
        const data = await resp.json();
        if (data.success) {
            addNarrativeMessage(`🏙 Перемещение в город: ${city}`, 'system');
            closeSidePanel();
            gameState = await fetch("/api/state").then(response => response.json());
            updateGameUI(gameState);
        }
    } catch { addNarrativeMessage('⚠ Ошибка перемещения', 'system'); }
}

async function moveToPlanet(planet) {
    if (!confirm(`Перелёт до ${planet} может занять много часов. Продолжить?`)) return;
    try {
        const resp = await fetch('/api/map/move', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ planet })
        });
        const data = await resp.json();
        if (data.success) {
            addNarrativeMessage(`🚀 ${data.message}`, 'system');
            closeSidePanel();
            gameState = await fetch("/api/state").then(response => response.json());
            updateGameUI(gameState);
        } else {
            addNarrativeMessage(`⚠ ${data.error}`, 'system');
        }
    } catch { addNarrativeMessage('⚠ Ошибка перелёта', 'system'); }
}

async function visitPlace(place) {
    closeSidePanel();
    const room = gameState.citylife?.rooms.find(r => r.address === place);
    if (room) {
        document.getElementById('city-panel').open = true;
        if (!room.current) return sendAction(room.label);
        return;
    }
    const label = 'Район · Войти · ' + place;
    const local = gameState.corridor?.neighborhood;
    if (local?.actions.some(a => a.label === label)) return sendAction(label);
    if (local && gameState.location.place === place) return;
    if (gameState.corridor) {
        if (gameState?.mvp) { togglePanel('map'); return; }
        addNarrativeMessage('Выбирай открытые адреса через панель района или «Улицы и жители».', 'system');
        return;
    }
    try {
        const response = await fetch('/api/map/move', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({place})
        });
        const data = await response.json();
        if (!data.success) return addNarrativeMessage(data.error || 'Адрес недоступен.', 'system');
        gameState = await fetch('/api/state').then(r => r.json());
        updateGameUI(gameState);
        addNarrativeMessage('Вход · ' + place + ' · 8 мин', 'system');
    } catch { addNarrativeMessage('Не удалось обновить карту.', 'system'); }
}

// ---- NPC PANEL ----
async function renderNPCPanel(container) {
    container.innerHTML = '<div class="empty-state">Загрузка...</div>';
    try {
        const data = await (await fetch('/api/npcs')).json();
        const npcs = data.npcs || [];
        if (!npcs.length) { container.innerHTML = '<div class="empty-state">Вы ещё никого не встретили</div>'; return; }

        let html = `<div class="panel-section-title">👥 ИЗВЕСТНЫЕ NPC (${data.total})</div>`;
        npcs.forEach(npc => {
            const impClass = npc.importance === 'major' ? 'npc-major' : npc.importance === 'notable' ? 'npc-notable' : '';
            const dispEmoji = npc.disposition === 'дружелюбный' ? '💚' : npc.disposition === 'враждебный' ? '❤️‍🔥' : npc.disposition === 'настороженный' ? '💛' : '⚪';
            html += `<div class="npc-card ${impClass}">
                <div class="npc-name">${dispEmoji} ${npc.name}</div>
                <div class="npc-info">${npc.role} | ${npc.faction}</div>
                <div class="npc-appearance">${(npc.appearance || []).join('; ')}</div>
                ${npc.resident ? `<div class="npc-info">${npc.workplace} · ${npc.personality} · доверие ${npc.trust}/5</div>` : ''}
                <div class="npc-speech">Речь: ${npc.speech_style} | Встреч: ${npc.met_count}</div>
                ${npc.notes?.length ? `<div class="npc-notes">${npc.notes.slice(-2).join('; ')}</div>` : ''}
            </div>`;
        });
        container.innerHTML = html;
        const search = document.createElement('input');
        search.type = 'search';
        search.placeholder = 'Имя, район, профессия, характер';
        search.setAttribute('aria-label', 'Поиск знакомых');
        search.className = 'life-search';
        search.oninput = () => container.querySelectorAll('.npc-card').forEach(card => {
            card.hidden = !card.textContent.toLowerCase().includes(search.value.trim().toLowerCase());
        });
        container.prepend(search);
    } catch { container.innerHTML = '<div class="empty-state">Ошибка</div>'; }
}

// ---- CRAFTING PANEL ----
async function renderCraftingPanel(container) {
    container.innerHTML = '<div class="empty-state">Загрузка...</div>';
    try {
        const data = await (await fetch('/api/crafting/recipes')).json();
        if (data.note) { container.textContent = data.note; return; }
        const recipes = data.recipes || [];
        let html = '<div class="panel-section-title">🔧 ЧЕРТЕЖИ</div>';

        recipes.forEach(r => {
            const recipe = r.recipe;
            const canCraft = r.can_craft;
            const missing = r.missing || [];
            const materials = recipe.materials.map(m => `${m.name} ×${m.qty}`).join(', ');

            html += `<div class="craft-recipe ${canCraft ? 'craftable' : 'locked'}">
                <div class="craft-name">${recipe.name}</div>
                <div class="craft-result rarity-${recipe.result.rarity}">${recipe.result.name} — ${recipe.result.stats}</div>
                <div class="craft-materials">Материалы: ${materials}</div>
                <div class="craft-skill">Навык: ${recipe.skill} (DC ${recipe.difficulty}) | Ваш: ${r.skill_value}</div>
                ${missing.length ? `<div class="craft-missing">❌ ${missing.join(', ')}</div>` : ''}
                ${canCraft ? `<button class="btn-craft" onclick="doCraft('${recipe.id}')">⚒ Создать (${recipe.time_minutes} мин)</button>` : ''}
            </div>`;
        });

        // Materials reference
        html += '<div class="panel-section-title">📦 МАТЕРИАЛЫ (покупай в магазине)</div>';
        const mats = data.materials || [];
        html += '<div class="craft-materials-list">';
        mats.forEach(m => {
            html += `<span class="craft-mat rarity-${m.rarity}">${m.name} ₡${m.price}</span>`;
        });
        html += '</div>';

        container.innerHTML = html;
    } catch { container.innerHTML = '<div class="empty-state">Ошибка</div>'; }
}

async function doCraft(recipeId) {
    try {
        const resp = await fetch('/api/crafting/craft', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ recipe_id: recipeId })
        });
        const data = await resp.json();
        if (data.success) {
            addNarrativeMessage(`⚒ Создано: ${data.item.name} (${data.item.stats})`, 'system');
        } else {
            addNarrativeMessage(`❌ ${data.reason || 'Ошибка крафта'}`, 'system');
        }
        // Refresh crafting panel
        const content = document.getElementById('side-panel-content');
        if (document.getElementById('side-panel').dataset.current === 'crafting') {
            renderCraftingPanel(content);
        }
    } catch { addNarrativeMessage('⚠ Ошибка крафта', 'system'); }
}

// ---- ENHANCED CHARACTER PANEL (with psychology, perks, property) ----
function renderCharacterPanelExtras() {
    if (!gameState) return '';
    const c = gameState.character || {};
    let html = '';

    // Psychology
    const stress = c.stress || 30;
    const humanity = c.humanity || 60;
    html += '<div class="panel-section-title">🧠 ПСИХОЛОГИЯ</div>';
    html += `<div class="psych-bar"><span>Стресс</span><div class="bar-bg"><div class="bar-fill stress" style="width:${stress}%"></div></div><span>${stress}%</span></div>`;
    html += `<div class="psych-bar"><span>Человечность</span><div class="bar-bg"><div class="bar-fill humanity" style="width:${humanity}%"></div></div><span>${humanity}%</span></div>`;

    // Skill points
    const sp = c.unspent_skill_points || 0;
    if (sp > 0) {
        html += `<div class="panel-section-title">⬆ ОЧКИ НАВЫКОВ: ${sp}</div>`;
        html += '<div class="skill-up-grid">';
        for (const [k, v] of Object.entries(c.skills || {})) {
            html += `<div class="skill-up-item" onclick="spendSkillPoint('${k}')"><span>${skillLabel(k)} ${v}</span><span class="skill-up-btn">+</span></div>`;
        }
        html += '</div>';
    }

    // Perks — load async
    const perks = c.perks || [];
    if (perks.length) {
        html += '<div class="panel-section-title">🏆 ПЕРКИ</div>';
        perks.forEach(p => {
            html += `<div class="perk-item"><b>${p.name}</b>: ${p.description}</div>`;
        });
    }

    // Perk selection button (always show if eligible)
    html += '<div id="perks-available-section"></div>';
    // Trigger async perk loading
    setTimeout(() => loadAvailablePerks(), 50);

    return html;
}

async function loadAvailablePerks() {
    const section = document.getElementById('perks-available-section');
    if (!section) return;
    try {
        const data = await apiFetch('/api/perks');
        if (data._error) return;
        const avail = data.available || [];
        section.replaceChildren();
        if (data.note) { section.textContent = data.note; return; }
        if (avail.length === 0) return;

        let html = '<div class="panel-section-title">🌟 ДОСТУПНЫЕ ПЕРКИ</div>';
        avail.forEach(p => {
            html += `<div class="perk-available" onclick="selectPerk('${p.id}')">
                <div class="perk-name-avail">${p.name}</div>
                <div class="perk-desc-avail">${p.description}</div>
                ${p.requirement ? `<div class="perk-req">${p.requirement}</div>` : ''}
            </div>`;
        });
        section.innerHTML = html;
    } catch {}
}

async function selectPerk(perkId) {
    const resp = await apiFetch('/api/perks/select', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ perk_id: perkId })
    });
    if (resp.success) {
        showToast(`🌟 Перк получен: ${resp.perk?.name || perkId}`, 'success');
        addNarrativeMessage(`🌟 Новый перк: ${resp.perk?.name || perkId}`, 'system');
        renderCharacterPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Не удалось выбрать перк', 'error'); }
}

async function spendSkillPoint(skill) {
    try {
        const resp = await fetch('/api/levelup/spend', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ skill })
        });
        const data = await resp.json();
        if (data.success) {
            addNarrativeMessage(`⬆ ${skillLabel(skill)}: ${data.new_value} (осталось очков: ${data.remaining})`, 'system');
            // Update local state
            if (gameState?.character) {
                gameState.character.skills[skill] = data.new_value;
                gameState.character.unspent_skill_points = data.remaining;
            }
            // Refresh panel
            const content = document.getElementById('side-panel-content');
            renderCharacterPanel(content);
        }
    } catch { addNarrativeMessage('⚠ Ошибка', 'system'); }
}

// ---- TRAVEL EVENT HANDLING ----
function handleTravelEvent(event) {
    if (!event) return;
    const emoji = event.type === 'encounter' ? '⚔' : event.type === 'opportunity' ? '💡' : event.type === 'hazard' ? '⚠' : '🌆';
    addNarrativeMessage(`${emoji} ${event.text}`, 'system');
}

// ═══════════════════════════════════════════════════
// COMPANIONS PANEL
// ═══════════════════════════════════════════════════
async function renderCompanionsPanel(container) {
    container.innerHTML = '<div class="empty-state">Загрузка...</div>';
    try {
        const team = await apiFetch('/api/companions/team');
        const avail = await apiFetch('/api/companions/available');
        let html = '';

        // Current team
        const companions = team.companions || [];
        html += `<div class="panel-section-title">🤝 ГРУППА (${companions.length}/3)</div>`;
        if (companions.length === 0) {
            html += '<div class="empty-state">Нет компаньонов. Ищите союзников в мире!</div>';
        }
        companions.forEach(c => {
            const loyalty = c.loyalty || 50;
            const loyClass = loyalty >= 70 ? 'high' : loyalty >= 40 ? 'mid' : 'low';
            const skills = Object.entries(c.skills || {}).map(([s,v]) => `${skillLabel(s)} +${v}`).join(', ');
            html += `<div class="companion-card">
                <div class="companion-name">${c.nickname ? c.nickname + ' — ' : ''}${c.name || c.id}</div>
                <div class="companion-type">${c.type || 'Союзник'}</div>
                ${skills ? `<div class="companion-bonus">⚡ ${skills}</div>` : ''}
                <div class="companion-loyalty ${loyClass}">Лояльность: <div class="bar-bg"><div class="bar-fill" style="width:${loyalty}%;background:${loyalty>=70?'#44ff44':loyalty>=40?'#ffaa00':'#ff4444'}"></div></div> ${loyalty}%</div>
                ${c.personal_quest ? `<div class="companion-quest">📜 ${c.personal_quest}</div>` : ''}
                <button class="btn-dismiss" onclick="dismissCompanion('${c.id}')">Отпустить</button>
            </div>`;
        });

        // Combat bonus
        if (team.combat_bonus) {
            const bonusStr = Object.entries(team.combat_bonus).map(([k,v]) => `${k}: +${v}`).join(', ');
            if (bonusStr) html += `<div class="companion-combat-bonus">⚔️ Бонус группы: ${bonusStr}</div>`;
        }

        // Available recruits — location-based
        const recruits = avail.recruits || [];
        const locName = avail.location || '';
        html += `<div class="panel-section-title">📢 ДОСТУПНЫЕ НАЁМНИКИ ${locName ? '<span style="color:var(--text2);font-size:11px">(' + locName + ')</span>' : ''}</div>`;
        if (recruits.length === 0) {
            html += '<div class="empty-state">Здесь никого нет. Попробуйте в другом районе или городе.</div>';
        }
        recruits.forEach(r => {
            const skills = Object.entries(r.skills || {}).map(([s,v]) => `${skillLabel(s)} +${v}`).join(', ');
            const typeIcon = r.type === 'combat' ? '⚔️' : r.type === 'tech' ? '💻' : r.type === 'social' ? '🗣️' : '👤';
            html += `<div class="recruit-card">
                <div class="companion-name">${typeIcon} ${r.nickname ? r.nickname + ' — ' : ''}${r.name}</div>
                <div class="companion-type">${r.type || '?'}${r.faction ? ' │ ' + r.faction : ''}</div>
                ${r.description ? `<div class="recruit-desc">${r.description}</div>` : ''}
                ${skills ? `<div class="companion-bonus">⚡ ${skills}</div>` : ''}
                ${r.location ? `<div class="recruit-loc">📍 ${r.location}</div>` : ''}
                ${r.dialogue?.greeting ? `<div class="recruit-quote">"${r.dialogue.greeting}"</div>` : ''}
                <div class="recruit-footer">
                    ${r.cost ? `<span class="recruit-cost">₡${r.cost.toLocaleString('ru-RU')}</span>` : ''}
                    <button class="btn-buy" onclick="recruitCompanion(${JSON.stringify(r).replace(/"/g,'&quot;')})">Нанять</button>
                </div>
            </div>`;
        });

        container.innerHTML = html;
    } catch { container.innerHTML = '<div class="empty-state">Ошибка загрузки</div>'; }
}

async function recruitCompanion(companion) {
    const resp = await apiFetch('/api/companions/recruit', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ companion })
    });
    if (resp.success) {
        showToast(`🤝 ${companion.name || 'Компаньон'} присоединился!`, 'success');
        addNarrativeMessage(`🤝 ${companion.name} присоединился к группе!`, 'system');
        renderCompanionsPanel(document.getElementById('side-panel-content'));
    } else {
        showToast(resp.error || 'Не удалось нанять', 'error');
    }
}

async function dismissCompanion(id) {
    const resp = await apiFetch('/api/companions/dismiss', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ companion_id: id })
    });
    if (resp.success) {
        showToast('Компаньон отпущен', 'info');
        renderCompanionsPanel(document.getElementById('side-panel-content'));
    }
}

// ═══════════════════════════════════════════════════
// SHIP PANEL
// ═══════════════════════════════════════════════════
async function renderShipPanel(container) {
    container.innerHTML = '<div class="empty-state">Загрузка...</div>';
    try {
        const data = await apiFetch('/api/ship/info');
        const ship = data.ship;
        let html = '';

        if (!ship) {
            html += '<div class="empty-state">У вас нет корабля</div>';
            html += '<div class="panel-section-title">🚀 КУПИТЬ КОРАБЛЬ</div>';
            const classes = [
                {id: 'shuttle', name: 'Шаттл «Искра»', desc: 'Малый, дешёвый, без оружия', price: '~25,000'},
                {id: 'courier', name: 'Курьер «Стриж»', desc: 'Быстрый, лёгкое вооружение', price: '~75,000'},
                {id: 'freighter', name: 'Грузовик «Бык»', desc: 'Большой трюм, медленный', price: '~120,000'},
                {id: 'gunship', name: 'Канонерка «Коршун»', desc: 'Боевой, хорошая броня', price: '~200,000'},
            ];
            classes.forEach(c => {
                html += `<div class="ship-class-card">
                    <div class="ship-class-name">${c.name}</div>
                    <div class="ship-class-desc">${c.desc}</div>
                    <div class="ship-class-price">₡${c.price}</div>
                    <button class="btn-buy" onclick="buyShip('${c.id}')">Купить</button>
                </div>`;
            });
        } else {
            // Ship info
            const fuelPct = Math.round(ship.fuel / ship.fuel_max * 100);
            const hullPct = Math.round(ship.hull / ship.hull_max * 100);
            html += `<div class="ship-info">
                <div class="ship-name-big">${ship.name || 'Безымянный'}</div>
                <div class="ship-class-label">${ship.ship_class || '?'}</div>
            </div>`;

            html += `<div class="ship-stats">
                <div class="ship-stat">
                    <span>🛡 Корпус</span>
                    <div class="bar-bg"><div class="bar-fill hp-fill" style="width:${hullPct}%"></div></div>
                    <span>${ship.hull}/${ship.hull_max}</span>
                </div>
                <div class="ship-stat">
                    <span>⛽ Топливо</span>
                    <div class="bar-bg"><div class="bar-fill xp-fill" style="width:${fuelPct}%"></div></div>
                    <span>${ship.fuel}/${ship.fuel_max}</span>
                </div>
                ${ship.shields_max ? `<div class="ship-stat"><span>🔵 Щиты</span><span>${ship.shields || 0}/${ship.shields_max}</span></div>` : ''}
                ${ship.weapons ? `<div class="ship-stat"><span>⚔️ Оружие</span><span>${ship.weapons}</span></div>` : ''}
                ${ship.cargo_max ? `<div class="ship-stat"><span>📦 Трюм</span><span>${(ship.cargo || []).length}/${ship.cargo_max}</span></div>` : ''}
            </div>`;

            // Cargo
            if (ship.cargo_capacity || ship.cargo_max) {
                const cargo = ship.cargo || [];
                const cap = ship.cargo_capacity || ship.cargo_max || 0;
                html += `<div class="panel-section-title">📦 ТРЮМ (${cargo.length}/${cap})</div>`;
                if (cargo.length > 0) {
                    cargo.forEach(item => {
                        const name = typeof item === 'string' ? item : (item.name || '?');
                        html += `<div class="ship-upgrade">${name}</div>`;
                    });
                } else {
                    html += '<div class="empty-state">Пусто</div>';
                }
                html += `<button class="btn-buy" onclick="loadCargoPrompt()">📦 Загрузить груз</button>`;
            }

            // Upgrades
            if (ship.upgrades && ship.upgrades.length > 0) {
                html += '<div class="panel-section-title">⚙️ МОДИФИКАЦИИ</div>';
                ship.upgrades.forEach(u => {
                    html += `<div class="ship-upgrade">${u.name || u}</div>`;
                });
            }

            // Actions
            html += '<div class="ship-actions">';
            if (fuelPct < 100) {
                html += `<button class="btn-buy" onclick="refuelShip()">⛽ Заправить (₡${((ship.fuel_max - ship.fuel) * 5)})</button>`;
            }
            if (hullPct < 100) {
                html += `<button class="btn-buy" onclick="repairShip()">🔧 Ремонт</button>`;
            }
            html += `<button class="btn-buy" onclick="upgradeShipPrompt()">⚙️ Улучшить</button>`;
            html += '</div>';
        }
        container.innerHTML = html;
    } catch { container.innerHTML = '<div class="empty-state">Ошибка</div>'; }
}

async function buyShip(shipClass) {
    const name = prompt('Назовите свой корабль:') || null;
    const resp = await apiFetch('/api/ship/buy', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ class: shipClass, name })
    });
    if (resp.success || resp.ship) {
        showToast(`🚀 Корабль куплен!`, 'success');
        addNarrativeMessage(`🚀 Вы приобрели корабль "${name || shipClass}"!`, 'system');
        renderShipPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Не удалось купить', 'error'); }
}

async function refuelShip() {
    const resp = await apiFetch('/api/ship/refuel', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}' });
    if (resp.refueled) {
        showToast(`⛽ Заправлено! -₡${resp.cost}`, 'success');
        if (gameState?.character) gameState.character.credits -= resp.cost;
        updateCreditsUI(gameState?.character?.credits);
        renderShipPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Ошибка заправки', 'error'); }
}

async function repairShip() {
    const resp = await apiFetch('/api/ship/repair', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}' });
    if (resp.repaired || resp.success) {
        showToast(`🔧 Ремонт завершён! -₡${resp.cost || 0}`, 'success');
        renderShipPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Ошибка ремонта', 'error'); }
}

async function loadCargoPrompt() {
    const item = prompt('Какой предмет загрузить в трюм?');
    if (!item) return;
    const resp = await apiFetch('/api/ship/cargo/load', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ item, qty: 1 })
    });
    if (resp.success || resp.loaded) {
        showToast(`📦 Загружено: ${item}`, 'success');
        renderShipPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Не удалось загрузить', 'error'); }
}

async function upgradeShipPrompt() {
    const upgradeId = prompt('ID улучшения (shields, weapons, engines, stealth):');
    if (!upgradeId) return;
    const resp = await apiFetch('/api/ship/upgrade', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ upgrade_id: upgradeId })
    });
    if (resp.success || resp.installed) {
        showToast(`⚙️ Установлено: ${upgradeId}`, 'success');
        renderShipPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Не удалось установить', 'error'); }
}

// ═══════════════════════════════════════════════════
// PROPERTY PANEL
// ═══════════════════════════════════════════════════
async function renderPropertyPanel(container) {
    container.innerHTML = '<div class="empty-state">Загрузка...</div>';
    try {
        const data = await apiFetch('/api/property/list');
        const props = data.properties || [];
        let html = '';

        // Owned properties
        html += `<div class="panel-section-title">🏠 НЕДВИЖИМОСТЬ (${props.length})</div>`;
        if (props.length === 0) {
            html += '<div class="empty-state">Нет собственности</div>';
        }
        props.forEach(p => {
            const condClass = p.condition >= 70 ? 'good' : p.condition >= 40 ? 'fair' : 'bad';
            html += `<div class="property-card">
                <div class="property-name">${p.name}</div>
                <div class="property-type">${p.type} | 📍 ${typeof p.location === 'object' ? (p.location.district || p.location.city || '?') : p.location}</div>
                <div class="property-stats">
                    ${p.income_per_cycle > 0 ? `<span class="prop-income">💰 Доход: ₡${p.income_per_cycle}/цикл</span>` : ''}
                    <span>📦 Хранилище: ${(p.stored_items || []).length}/${p.storage_capacity}</span>
                    <span>🛡 Защита: ${p.defense_level}</span>
                    <span class="prop-cond ${condClass}">⚙ Состояние: ${p.condition}%</span>
                </div>
                <div class="property-features">${(p.features || []).map(f => `<span class="prop-feat">${f}</span>`).join('')}</div>
                <button class="btn-buy" onclick="storeItemInProperty('${p.id}')">📦 Положить предмет</button>
            </div>`;
        });

        // Income summary
        if (props.some(p => p.income_per_cycle > 0)) {
            const incomeData = await apiFetch('/api/property/income');
            if (incomeData.total_income > 0) {
                html += `<div class="property-income-total">💰 Общий доход: ₡${incomeData.total_income.toLocaleString('ru-RU')}/цикл</div>`;
            }
        }

        // Buy new property
        html += '<div class="panel-section-title">🏗 КУПИТЬ НЕДВИЖИМОСТЬ</div>';
        const types = [
            {id:'apartment', name:'Квартира', desc:'Отдых, сохранение', price:'~15,000'},
            {id:'warehouse', name:'Склад', desc:'100 слотов хранения, крафт-станция', price:'~30,000'},
            {id:'shop', name:'Магазин', desc:'Пассивный доход ₡500/цикл', price:'~50,000'},
            {id:'bar', name:'Бар', desc:'Доход ₡400, слухи, рекруты', price:'~45,000'},
            {id:'hideout', name:'Убежище', desc:'Скрытный, высокая защита', price:'~25,000'},
            {id:'office', name:'Офис фиксера', desc:'Доход ₡800, квесты, контакты', price:'~80,000'},
        ];
        types.forEach(t => {
            html += `<div class="ship-class-card">
                <div class="ship-class-name">${t.name}</div>
                <div class="ship-class-desc">${t.desc}</div>
                <div class="ship-class-price">₡${t.price}</div>
                <button class="btn-buy" onclick="buyProperty('${t.id}')">Купить</button>
            </div>`;
        });

        container.innerHTML = html;
    } catch { container.innerHTML = '<div class="empty-state">Ошибка</div>'; }
}

async function buyProperty(propType) {
    const name = prompt('Название (или оставьте пустым):') || null;
    const loc = gameState?.location || {};
    const resp = await apiFetch('/api/property/buy', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ type: propType, location: loc, name })
    });
    if (resp.acquired) {
        showToast(`🏠 Приобретено: ${resp.acquired.name}`, 'success');
        addNarrativeMessage(`🏠 Вы купили ${resp.acquired.name}!`, 'system');
        renderPropertyPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Не удалось купить', 'error'); }
}

async function storeItemInProperty(propertyId) {
    const item = prompt('Какой предмет положить на хранение?');
    if (!item) return;
    const resp = await apiFetch('/api/property/store', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ property_id: propertyId, item })
    });
    if (resp.stored) {
        showToast(`📦 ${item} на хранении (${resp.capacity})`, 'success');
        renderPropertyPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Не удалось', 'error'); }
}

// ═══════════════════════════════════════════════════
// HACKING PANEL
// ═══════════════════════════════════════════════════
async function renderHackingPanel(container) {
    // Check if there's an active hack
    const hack = engine_hackState;
    let html = '';

    if (hack && hack.status === 'active') {
        // Active hacking session
        html += `<div class="hack-header">
            <div class="hack-target">🎯 ${hack.target || 'Система'}</div>
            <div class="hack-alert ${hack.alert >= 4 ? 'critical' : hack.alert >= 2 ? 'warning' : ''}">
                ⚠️ Тревога: ${hack.alert || 0}/${hack.max_alert || 5}
            </div>
            <div class="hack-turns">Ходов: ${hack.turns_left || '?'}</div>
        </div>`;

        // Network nodes
        html += '<div class="panel-section-title">🔗 СЕТЬ</div><div class="hack-nodes">';
        (hack.nodes || []).forEach((node, i) => {
            const isCurrent = i === hack.current_node;
            const isCleared = node.cleared;
            html += `<div class="hack-node ${isCurrent ? 'current' : ''} ${isCleared ? 'cleared' : ''}">
                <span class="node-idx">${i + 1}</span>
                <span class="node-ice">${isCleared ? '✅' : node.ice_type || '???'}</span>
                ${node.data ? `<span class="node-data">📦 ${node.data}</span>` : ''}
            </div>`;
        });
        html += '</div>';

        // Actions
        html += '<div class="panel-section-title">⌨️ ДЕЙСТВИЯ</div><div class="hack-actions">';
        const actions = [
            {id: 'crack_ice', label: '🔓 Взломать ICE', desc: 'Прямой взлом (шумно)'},
            {id: 'stealth_bypass', label: '🥷 Обойти', desc: 'Тихий обход (+1 ход)'},
            {id: 'advance', label: '➡️ Следующий нод', desc: 'Продвинуться вглубь'},
            {id: 'extract_data', label: '📥 Извлечь данные', desc: 'Скачать из текущего нода'},
            {id: 'disconnect', label: '🔌 Отключиться', desc: 'Безопасный выход'},
        ];
        actions.forEach(a => {
            html += `<button class="hack-action-btn" onclick="doHackAction('${a.id}')">
                <div class="hack-action-name">${a.label}</div>
                <div class="hack-action-desc">${a.desc}</div>
            </button>`;
        });
        html += '</div>';
    } else {
        // No active hack — show location-aware targets
        html += '<div class="empty-state">Нет активного взлома</div>';
        html += '<div class="panel-section-title">🎯 НАЧАТЬ ВЗЛОМ</div>';
        html += '<div id="hack-targets-list">Загрузка...</div>';
        setTimeout(() => loadHackTargets(), 50);
    }
    container.innerHTML = html;
}

async function loadHackTargets() {
    const el = document.getElementById('hack-targets-list');
    if (!el) return;
    try {
        const data = await apiFetch('/api/hacking/targets');
        if (data._error || !data.targets || data.targets.length === 0) {
            el.innerHTML = '<div class="empty-state">В этой локации нечего взламывать. Найдите терминал или сеть.</div>';
            return;
        }
        let html = '';
        if (data.location_name) {
            html += `<div class="hack-location">📍 ${data.location_name}</div>`;
        }
        data.targets.forEach(t => {
            const locked = t.requires_skill && (gameState?.character?.skills?.hacking || 0) < t.requires_skill;
            html += `<button class="hack-target-btn ${locked ? 'locked' : ''}" 
                ${locked ? 'disabled' : `onclick="startHack('${t.id}')"`}>
                <div class="hack-action-name">${t.name}</div>
                <div class="hack-action-desc">${t.desc}</div>
                ${t.difficulty ? `<div class="hack-diff">Сложность: ${t.difficulty}</div>` : ''}
                ${locked ? `<div class="hack-req">Нужен Хакинг ${t.requires_skill}+</div>` : ''}
            </button>`;
        });
        el.innerHTML = html;
    } catch { el.innerHTML = '<div class="empty-state">Ошибка загрузки</div>'; }
}

let engine_hackState = null;

async function startHack(targetType) {
    const resp = await apiFetch('/api/hacking/start', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ target_type: targetType })
    });
    if (resp.status === 'active' || resp.nodes) {
        engine_hackState = resp;
        showToast('💻 Подключение установлено!', 'info');
        addNarrativeMessage(`💻 Хакинг: подключение к "${targetType}"...`, 'system');
        renderHackingPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || resp.narrative || 'Ошибка подключения', 'error'); }
}

async function doHackAction(action) {
    const resp = await apiFetch('/api/hacking/action', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ action })
    });
    if (resp.narrative) addNarrativeMessage(`💻 ${resp.narrative}`, 'system');
    if (resp.status === 'completed' || resp.status === 'detected' || resp.status === 'disconnected') {
        engine_hackState = null;
        if (resp.loot) {
            showToast(`💻 Взлом завершён! Добыча: ${resp.loot.map(l=>l.name||l).join(', ')}`, 'success', 5000);
        } else if (resp.status === 'detected') {
            showToast('🚨 Обнаружены! Соединение разорвано!', 'error');
        } else {
            showToast('💻 Отключились', 'info');
        }
    } else {
        engine_hackState = resp;
    }
    renderHackingPanel(document.getElementById('side-panel-content'));
}

// ═══════════════════════════════════════════════════
// INVESTIGATION PANEL
// ═══════════════════════════════════════════════════
async function renderInvestigationPanel(container) {
    container.innerHTML = '<div class="empty-state">Загрузка...</div>';
    try {
        const data = await apiFetch('/api/investigation/list');
        const cases = data.active || [];
        let html = '';

        if (cases.length === 0) {
            html += '<div class="empty-state">Нет активных расследований</div>';
        }

        // Open new case button
        html += `<button class="btn-buy" style="margin:8px 0" onclick="openNewCase()">🔍 Открыть новое дело</button>`;

        cases.forEach(c => {
            const cluesPct = c.clues ? Math.round(c.clues.length / (c.required_clues || 5) * 100) : 0;
            html += `<div class="case-card">
                <div class="case-title">📁 ${c.name || c.type || 'Дело'}</div>
                <div class="case-type">${c.type || '?'} | Статус: ${c.status || 'открыто'}</div>
                <div class="case-progress">
                    <span>Улики: ${(c.clues || []).length}/${c.required_clues || 5}</span>
                    <div class="bar-bg"><div class="bar-fill xp-fill" style="width:${cluesPct}%"></div></div>
                </div>`;

            // Show clues
            if (c.clues && c.clues.length > 0) {
                html += '<div class="case-clues">';
                c.clues.forEach(clue => {
                    html += `<div class="clue-item">🔎 <b>${clue.type || '?'}:</b> ${clue.description || clue.text || '?'}</div>`;
                });
                html += '</div>';
            }

            // Suspects
            if (c.suspects && c.suspects.length > 0) {
                html += '<div class="case-suspects">';
                c.suspects.forEach(s => {
                    html += `<div class="suspect-item">🧑 ${s.name || s}: ${s.motive || '?'}</div>`;
                });
                html += '</div>';
            }

            // Conclude button
            if (cluesPct >= 60) {
                html += `<button class="btn-buy" onclick="concludeCase('${c.id || 0}')">📋 Сделать выводы</button>`;
            }
            html += `<div class="case-actions">
                <button class="btn-buy" onclick="addClueToCase('${c.id || 0}')">🔎 Добавить улику</button>
                <button class="btn-buy" onclick="addSuspectToCase('${c.id || 0}')">🧑 Добавить подозреваемого</button>
            </div>`;
            html += '</div>';
        });

        if (data.closed_count > 0) {
            html += `<div class="panel-section-title">✅ Закрытые дела: ${data.closed_count}</div>`;
        }

        container.innerHTML = html;
    } catch { container.innerHTML = '<div class="empty-state">Ошибка</div>'; }
}

async function concludeCase(caseId) {
    const suspect = prompt('Кого вы обвиняете? (введите имя)');
    if (!suspect) return;
    const resp = await apiFetch('/api/investigation/conclude', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ case_id: caseId, suspect })
    });
    if (resp.success || resp.result) {
        showToast(`📋 Дело закрыто: ${resp.result || 'Вердикт вынесен'}`, 'success', 5000);
        addNarrativeMessage(`📋 Расследование завершено: ${resp.result || resp.narrative || ''}`, 'system');
        renderInvestigationPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Не удалось', 'error'); }
}

async function openNewCase() {
    const name = prompt('Название дела (или оставьте пустым):');
    const types = ['murder', 'theft', 'conspiracy', 'missing_person', 'sabotage'];
    const type = prompt(`Тип дела (${types.join(', ')}):`) || 'theft';
    const resp = await apiFetch('/api/investigation/open', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ type, name: name || undefined })
    });
    if (resp.name || resp.id) {
        showToast(`🔍 Дело открыто: ${resp.name || type}`, 'success');
        addNarrativeMessage(`🔍 Новое расследование: ${resp.name || type}`, 'system');
        renderInvestigationPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Ошибка', 'error'); }
}

async function addClueToCase(caseId) {
    const clueType = prompt('Тип улики (witness, physical, digital, document):') || 'physical';
    const description = prompt('Описание улики:');
    if (!description) return;
    const resp = await apiFetch('/api/investigation/clue', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ case_id: caseId, type: clueType, description })
    });
    if (resp.success || resp.added) {
        showToast(`🔎 Улика добавлена`, 'success');
        renderInvestigationPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Ошибка', 'error'); }
}

async function addSuspectToCase(caseId) {
    const name = prompt('Имя подозреваемого:');
    if (!name) return;
    const motive = prompt('Предполагаемый мотив:') || '';
    const resp = await apiFetch('/api/investigation/suspect', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ case_id: caseId, name, motive })
    });
    if (resp.success || resp.added) {
        showToast(`🧑 Подозреваемый добавлен: ${name}`, 'success');
        renderInvestigationPanel(document.getElementById('side-panel-content'));
    } else { showToast(resp.error || 'Ошибка', 'error'); }
}

// ═══════════════════════════════════════════════════
// FACTIONS PANEL
// ═══════════════════════════════════════════════════
async function renderFactionsPanel(container) {
    container.innerHTML = '<div class="empty-state">Загрузка...</div>';
    try {
        const data = await apiFetch('/api/factions');
        const factions = data.factions || [];
        const nearby = document.createElement('section');
        nearby.className = 'local-groups';
        const line = (tag, text) => {
            const n = document.createElement(tag);
            n.textContent = text;
            nearby.append(n);
        };
        line('h3', 'В этом районе');
        for (const f of data.local || []) {
            line('strong', f.name + (f.code ? ' · ' + f.code : ''));
            line('p', f.standing + ' · ' + (f.score > 0 ? '+' : '') + f.score);
        }
        if (!data.local?.length) line('p','Нет сведений о местных организациях.');
        if (gameState?.orbit?.groups.length) {
            line('h3','Договор столовой');
            for (const group of gameState.orbit.groups) line('p',group);
            line('p',gameState.orbit.shipment);
        }
        const percent = Math.round((data.modifier - 1) * 100);
        line('small', percent ? 'Цены по репутации ' + (percent > 0 ? '+' : '') + percent + '%' : 'Репутация пока не меняет цены.');
        let html = '<div class="panel-section-title">РЕПУТАЦИЯ</div>';

        if (factions.length === 0) {
            html += '<div class="empty-state">Пока нет данных о репутации</div>';
        }

        factions.forEach(f => {
            const rep = f.reputation || 0;
            const pct = Math.min(100, Math.max(0, 50 + rep / 2));
            const color = rep >= 50 ? '#44ff44' : rep >= 20 ? '#88ff88' : rep >= -20 ? '#aaaaaa' : rep >= -50 ? '#ffaa00' : '#ff4444';
            const standing = f.standing || (rep >= 50 ? 'Союзник' : rep >= 20 ? 'Дружелюбный' : rep >= -20 ? 'Нейтральный' : rep >= -50 ? 'Подозрительный' : 'Враждебный');
            html += `<div class="faction-card">
                <div class="faction-header">
                    <span class="faction-name">${f.faction}</span>
                    <span class="faction-standing" style="color:${color}">${standing}</span>
                </div>
                <div class="faction-bar">
                    <div class="bar-bg"><div class="bar-fill" style="width:${pct}%;background:${color}"></div></div>
                    <span class="faction-rep" style="color:${color}">${rep >= 0 ? '+' : ''}${rep}</span>
                </div>
            </div>`;
        });

        html += '<div class="panel-section-title" style="margin-top:16px;font-size:0.8em;color:#666">Репутация меняется от ваших действий. Помощь фракции повышает статус, враждебные действия — понижают.</div>';
        container.innerHTML = html;
        container.prepend(nearby);
    } catch { container.innerHTML = '<div class="empty-state">Ошибка</div>'; }
}

// ---- Helpers ----
function setText(id, text) { const el = document.getElementById(id); if (el) el.textContent = text; }
function formatNum(n) { return n?.toLocaleString('ru-RU') || '0'; }
function formatDate(iso) {
    if (!iso) return '?';
    try { return new Date(iso).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }); } catch { return iso; }
}
function showLoading(show) { document.getElementById('loading-overlay').classList.toggle('hidden', !show); }

// ---- Init ----
document.addEventListener('DOMContentLoaded', () => { bootSequence(); });

function renderDistrict(d) {
    const panel = document.getElementById('district-panel');
    panel.classList.toggle('hidden', !d);
    const body = document.getElementById('district-body');
    body.replaceChildren();
    if (!d) return;
    const local = d.neighborhood;
    setText('district-heading', (local?.place || 'Индустриальный коридор') + ' · День ' + d.day + ' · ' + d.role);
    const put = (parent, tag, text) => {
        const el = document.createElement(tag);
        el.textContent = text;
        parent.appendChild(el);
        return el;
    };
    function buttons(box, id) {
        const actions = d.actions.filter(a => a.scene === id);
        actions.forEach(a => {
            const button = put(box, 'button', a.label.replace('Район · ', '') + ' · ' + a.minutes + ' мин');
            button.className = 'btn btn-sm';
            button.onclick = () => sendAction(a.label);
        });

    }
    if (local && (local.place || local.task)) {
        const box = put(body, 'details', '');
        box.className = 'neighbors';
        put(box, 'summary', 'Люди и снабжение · ' + local.people.length + ' на смене');
        if (local.task) put(box, 'strong', local.task);
        if (local.market) put(box, 'p', local.market);
        if (local.notice) put(box, 'small', local.notice);
        local.people.forEach(line => put(box, 'p', line));
        local.actions.forEach(a => {
            const b = put(box, 'button', a.label.slice('Район · '.length) + ' · ' + a.minutes + ' мин');
            b.className = 'btn btn-sm';
            b.onclick = () => sendAction(a.label);
        });
        box.open = Boolean(local.task || local.look || local.place && local.place !== 'Индустриальный коридор'
            || local.actions.some(a => a.op === 'accept'));
    }
    if (d.season) renderSeason(body, d.season, put);
    if (!d.season || d.day <= 7) put(body, 'p', d.dispatch);
    const cards = put(body, 'div', '');
    cards.className = 'district-cards';
    d.scenes.forEach(s => {
        const box = put(cards, 'article', '');
        put(box, 'strong', s.title + ' · ' + s.source);
        put(box, 'small', s.address);
        put(box, 'p', s.setup);
        if (s.reason) put(box, 'p', s.reason);
        buttons(box, s.id);
    });
    const map = put(body, 'div', '');
    put(map, 'p', d.look);
    buttons(map, null);
    const log = put(body, 'details', '');
    put(log, 'summary', 'Журнал и связи · ' + d.trust.join(' · '));
    put(log, 'p', d.scope);
    put(log, 'p', d.items.join(' · '));
    d.journal.slice().reverse().forEach(line => put(log, 'p', line));
    body.scrollTop = 0;
}

document.getElementById('season-mode').onchange = event => {
    const hint = document.getElementById('season-hint');
    hint.hidden = event.target.value === 'corridor';
    hint.textContent = 'Работа и счета на 90 дней. Деньги берутся из кошелька героя. Цены и законы пробные.';
};

function renderSeason(body, s, put) {
    const box = put(body, 'div', '');
    box.className = 'season';
    const duration = minutes => {
        const days = Math.floor(minutes/1440);
        const hours = Math.floor((minutes%1440)/60);
        return [days && days+' д', hours && hours+' ч', minutes%60 && minutes%60+' мин'].filter(Boolean).join(' ');
    };
    put(box, 'strong', 'Сезон · ' + s.closed + '/90 суток');
    const meter = put(box, 'progress', '');
    meter.max = 90;
    meter.value = s.closed;
    put(box, 'p', s.summary);
    const actionRow = story => {
        for (const a of s.actions.filter(a=>a.story === story)) {
            const btn = put(box, 'button', a.label.replace('Район · ', '') + ' · ' + duration(a.minutes));
            btn.className = 'btn btn-sm';
            btn.onclick = () => sendAction(a.label);
        }
    };
    if (s.finish) put(box, 'p', s.finish);
    if (s.card) {
        put(box, 'strong', s.card.title + ' · ' + s.card.source + ' · до конца дня ' + s.card.until);
        put(box, 'p', s.card.setup);
        put(box, 'small', s.card.address);
        actionRow(true);
        if (!s.actions.some(a=>a.story)) put(box, 'p', 'До утра не хватает времени.');
    }
    if (!s.finish && s.history.length) put(box, 'p', s.history[s.history.length-1]);
    if (s.actions.some(a=>a.label.includes('пятидневки'))) {
        put(box,'small','При ускорении незавершённые дела решатся без тебя. Рабочий план включает до трёх смен.');
    }
    actionRow(false);
    const ledger = put(box,'details','');
    put(ledger,'summary','Счета, новости и итоги месяцев');
    put(ledger,'p',s.prices);
    put(ledger,'p','В 08:00 оплачиваются еда и проезд. Каждый 10-й день добавляется жильё. Каждый 30-й — обслуживание и 480 ₡ семейных расходов. Долг гасится из доступных денег в конце суток.');
    for (const m of s.months) put(ledger,'p',m.text);
    for (const text of [s.council, s.housing, s.residence]) put(ledger,'p',text);
    for (const line of [...s.history].reverse()) put(ledger,'p',line);
}

function renderCity(city) {
    const panel = document.getElementById('city-panel');
    const body = document.getElementById('city-body');
    const lifeOpen = body.querySelector('.city-life')?.open;
    body.replaceChildren();
    panel.classList.toggle('hidden', !city || !(city.rooms.length || city.task || city.life?.job || city.life?.diary.length));
    if (!city) return;
    const active = city.rooms.find(room => room.current);
    setText('city-title', 'Улицы и жители · ' + (city.zone || '') + ' · ' + city.shift + (city.task ? ' · есть дело' : ''));
    function add(tag, text, parent = body) {
        const node = document.createElement(tag);
        node.textContent = text;
        parent.appendChild(node);
        return node;
    }
    function button(item, label, parent = body) {
        const t = item.minutes;
        const span = [t >= 1440 && Math.floor(t/1440)+' д', t%1440 >= 60 && Math.floor(t%1440/60)+' ч', t%60 && t%60+' мин'].filter(Boolean).join(' ');
        const node = add('button', label + ' · ' + span, parent);
        node.className = 'btn btn-sm';
        node.onclick = () => sendAction(item.label);
        return node;
    }
    if (city.filters) {
        const section = add('section', '', body);
        section.className = 'home-visit';
        add('h4', 'Резерв фильтров', section);
        add('p', city.filters.text, section);
        const latest = city.filters.reports.at(-1);
        if (latest) {
            add('p', latest.text, section);
            const scene = add('button', 'Сцена у доски фильтров', section);
            scene.className = 'btn btn-sm';
            scene.onclick = () => sendAction('Сцена у доски фильтров');
        }
    }
    const community = city.community;
    const incident = city.incident;
    if (incident?.current) {
        const card = add('div', '');
        card.className = 'home-visit';
        add('h4', incident.current.headline, card);
        add('p', incident.current.public, card);
        add('small', 'Источник: районная доска · ' + incident.current.address, card);
        if (incident.witness) add('p', incident.witness, card);
        if (incident.hint) add('small', incident.hint, card);
        for (const action of incident.actions) button(action, action.title, card);
        const destination = city.rooms.find(room => !room.current && room.address === incident.current.address);
        if (destination) button(destination, 'К предприятию', card);
    }
    if (city.task) add('strong', city.task);
    if (community?.homes.some(row => row.includes('есть новости'))) add('strong', 'У знакомых есть новости. Приглашения на районной доске.');
    if (community?.visit.length) {
        const box = add('div', '');
        box.className = 'home-visit';
        add('strong', city.look + ' · до 22:00', box);
        community.visit.forEach(line => add('p', line, box));
    }
    city.referrals.forEach(line => add('strong', line));
    if (active) add('h4', active.address);
    if (!community?.visit.length) add('p', city.look);
    city.people.forEach(line => add('p', line).className = 'city-neighbor');
    if (active && !city.people.length) add('small', 'Здесь никого нет. Проверь соседнюю комнату или вернись к 08:00.');
    const isCommunity = a => ['support', 'visit', 'skip'].includes(a.op);
    city.actions.filter(a => !isCommunity(a)).forEach(a => button(a, a.label.replace('Город · ', '')));
    const life = city.life;
    if (life) {
        const box = add('details', '');
        box.className = 'city-life';
        box.open = Boolean(lifeOpen && panel.open);
        const shift = life.actions.find(a => a.op === 'shift');
        const hint = life.case ? 'выбор смены' : shift ? 'смена доступна' : life.job ? 'есть договор' : 'поиск работы';
        add('summary', 'Работа и связи · ' + hint, box);
        if (life.job) add('strong', life.job, box);
        if (life.case) add('p', life.case, box).className = 'city-neighbor';
        life.advice.forEach(line => add('small', line, box));
        for (const a of life.actions.filter(a => a.op !== 'resign')) {
            const node = button(a, a.label.replace('Город · ', ''), box);
            if (['hire', 'shift', 'reconcile'].includes(a.op)) node.classList.add('skill-match');
        }
        if (life.report) add('p', life.report, box);
        if (life.contacts.length) {
            const contacts = add('details', '', box);
            add('summary', 'Личные связи · ' + life.contacts.length, contacts);
            life.contacts.forEach(line => add('p', line, contacts));
        }
        if (life.diary.length) {
            add('strong', 'Личный журнал', box);
            life.diary.slice().reverse().forEach(line => add('small', line, box));
        }
        const resign = life.actions.find(a => a.op === 'resign');
        if (resign) {
            const exit = add('details', '', box);
            add('summary', 'Уйти с работы', exit);
            add('small', 'При новом найме стаж на этом месте начнётся заново.', exit);
            button(resign, 'Подтвердить увольнение', exit);
        }
    }
    if (community) {
        const group = add('details', '');
        group.className = 'city-council';
        add('summary', 'Районная доска · до решения ' + community.next + ' сут. · приглашений ' + community.homes.length, group);
        if (community.homes.length) {
            add('strong', 'В гости с 18:00 до 22:00', group);
            community.homes.forEach(line => add('p', line, group));
            city.actions.filter(a => a.op === 'visit').forEach(a => button(a, a.label.replace('Город · ', ''), group));
        } else add('small', 'При доверии 2 знакомые приглашают домой и принимают подпись под обращением.', group);
        add('strong', 'Куда пойдут средства района', group);
        add('small', 'Раз в пять суток можно поддержать одну инициативу в одном районе. Итог зависит и от жителей.', group);
        community.partners.forEach(line => add('p', line, group));
        if (community.support) add('strong', 'Твоя подпись · ' + community.support, group);
        city.actions.filter(a => a.op === 'support').forEach(a => button(a, a.label.replace('Город · ', ''), group));
        add('strong', 'Загрузка предприятий', group);
        community.firms.forEach(line => add('p', line, group));
        community.bulletin.slice().reverse().forEach(line => add('small', line, group));
        if (incident?.receipts.length) {
            add('strong', 'Подтверждённые итоги очереди', group);
            incident.receipts.slice().reverse().forEach(row => add('p', row.text, group));
        }
        const skip = city.actions.find(a => a.op === 'skip');
        if (skip) {
            add('small', 'Время пойдёт до 08:00 дня расчёта. Счета и сроки продолжат действовать.', group);
            button(skip, skip.label.replace('Город · ', ''), group);
        }
    }
    if (city.notice) add('small', city.notice);
    if (city.profile) add('p', 'Твоя биография · ' + city.profile);
    const grid = add('div', '');
    grid.className = 'street-grid';
    city.rooms.forEach(r => {
        const node = button(r, r.address, grid);
        node.disabled = r.current;
        add('small', r.skill + ' · ' + r.rank + (r.match.length ? ' · ' + r.match.join(' / ') : ''), node);
        if (r.match.length) node.classList.add('skill-match');
    });
    body.scrollTop = 0;
    if (lifeOpen && panel.open) body.querySelector('.city-life')?.scrollIntoView({block: 'start'});
}

document.getElementById('city-panel').addEventListener('toggle', event => {
    if (event.target.open) document.getElementById('district-panel').open = false;
});
document.getElementById('district-panel').addEventListener('toggle', event => {
    if (event.target.open) document.getElementById('city-panel').open = false;
});
