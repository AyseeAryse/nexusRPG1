/* Shared state, desktop presentation only. Artwork never drives game state. */
let currentDesktopChoices = [];
const artworkRoot = '/static/artwork/';
let artwork = null;
let artworkPending = false;
const artworkCache = new Set();

function desktopElement(tag, text, cls) {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (cls) el.className = cls;
    return el;
}

function desktopTab(active) {
    document.querySelectorAll('[data-desktop-tab]').forEach(tab => {
        if (tab.dataset.desktopTab === active) tab.setAttribute('aria-current','page');
        else tab.removeAttribute('aria-current');
    });
}

function desktopMinutes(t) {
    const d = Math.floor(t/1440), h = Math.floor(t/60)%24, m = t%60;
    return [d && d+' сут.', h && h+' ч', m && m+' мин'].filter(Boolean).join(' ') || '0 мин';
}

async function loadArtwork() {
    if (artworkPending || artwork) return;
    artworkPending = true;
    try {
        const r = await fetch(artworkRoot + 'manifest.json', {cache:'no-cache'});
        const data = r.ok ? await r.json() : null;
        artwork = data?.version === 1 ? data : {};
    } catch {
        artwork = {};
    } finally {
        artworkPending = false;
        if (gameState?.mvp || gameState?.ghetto) {
            placeArtwork(gameState);
            const surface = document.getElementById('side-panel');
            if (!surface.classList.contains('hidden') && surface.dataset.current === 'character') {
                renderDesktopHero(document.getElementById('side-panel-content'));
            }
        }
    }
}

function artEntries(group, key) {
    if (!key || !Object.hasOwn(artwork?.[group] || {}, key)) return [];
    const items = artwork[group][key];
    if (!Array.isArray(items)) return [];
    return items.filter(item => typeof item.src === 'string'
        && /^(?:[a-z0-9_-]+\/)*[a-z0-9_-]+\.(?:png|jpe?g|webp)$/i.test(item.src));
}

function artEntry(group, key, variant = 'default') {
    const items = artEntries(group, key);
    return items.find(i => i.variant === variant) || items.find(i => i.variant === 'default') || items[0];
}

function matchArt(img, item, fallback) {
    if (!item || artworkCache.has(item.src)) {
        if (!fallback || fallback.src === item?.src || artworkCache.has(fallback.src)) return false;
        return matchArt(img, fallback);
    }
    const src = artworkRoot + item.src;
    img.alt = item.alt || '';
    img.onerror = () => {
        artworkCache.add(item.src);
        if (fallback?.src !== item.src && matchArt(img, fallback)) return;
        img.hidden = true;
        if (img.closest('figure')) img.closest('figure').hidden = true;
    };
    img.hidden = false;
    if (img.getAttribute('src') !== src) img.src = src;
    return true;
}

function locationArt(state, key) {
    if (key === 'bench' && state?.mvp?.role_id === 'tech' && !state.mvp.reserve_repaired) {
        return artEntry('locations',key,'service');
    }
    return artEntry('locations', key, state?.mvp?.day >= 3 && !state.mvp.shipment_arrived ? 'late' : 'default');
}

function placeArtwork(state) {
    const loc = state.ghetto || state.corridor?.neighborhood;
    const slot = document.getElementById('desktop-location');
    const current = loc?.location_id;
    slot.hidden = !matchArt(slot.querySelector('img'), locationArt(state,current),
        artEntry('locations', current));
    slot.querySelector('figcaption').textContent = state.location?.place?.split(' › ').slice(-2).join(' · ') || '';
    const people = document.getElementById('desktop-people');
    people.replaceChildren();
    for (const person of loc?.present || []) {
        const row = desktopElement('div', null, 'desktop-person');
        const img = desktopElement('img');
        if (matchArt(img, artEntry('npcs', person.id))) row.append(img);
        const text = desktopElement('span');
        text.append(desktopElement('b', person.name), desktopElement('small', person.role));
        row.append(text);
        people.append(row);
    }
}

function renderDesktopHero(container) {
    if (!gameState?.mvp || !artwork) return;
    const options = artEntries('heroes', gameState.mvp.role_id).filter(item => item.id);
    if (!options.length) return;
    container.querySelector('.desktop-hero-picker')?.remove();
    const storage = 'nexus.hero.' + gameState.mvp.role_id + '.' + gameState.character.name;
    let selected = null;
    try { selected = localStorage.getItem(storage); } catch {}
    const box = desktopElement('section', null, 'desktop-hero-picker');
    const img = desktopElement('img');
    img.hidden = true;
    const select = desktopElement('select');
    select.setAttribute('aria-label', 'Портрет героя');
    const defaultValue = desktopElement('option', 'Без портрета');
    defaultValue.value = '';
    select.append(defaultValue);
    options.forEach((item,n) => {
        const opt = desktopElement('option','Вариант ' + (n+1));
        opt.value = item.id;
        select.append(opt);
    });
    select.value = options.some(i => i.id === selected) ? selected : '';
    function show() { img.hidden = !matchArt(img, options.find(i => i.id === select.value)); }
    select.onchange = () => {
        try { localStorage.setItem(storage, select.value); } catch {}
        show();
    };
    show();
    box.append(img, desktopElement('div', 'Внешность героя', 'eyebrow'), select,
        desktopElement('small','Меняет только портрет в этом браузере.'));
    container.prepend(box);
}

function renderDesktopInventory(container, items) {
    container.replaceChildren();
    const rows = desktopElement('ul',null,'desktop-inventory');
    for (const item of items) rows.append(desktopElement('li',item.name + (item.qty > 1 ? ' ×'+item.qty : '')));
    if (!items.length) rows.append(desktopElement('li','Рюкзак пуст.'));
    container.append(desktopElement('h3','Вещи'),rows);
    const documents = gameState.corridor?.items || [];
    if (documents.length) {
        const list=desktopElement('ul',null,'desktop-inventory');
        documents.forEach(s => list.append(desktopElement('li',s)));
        container.append(desktopElement('h3','Документы и личные принадлежности'), list);
    }
}

let openTraderSite = '';
let traderBusy = false;

function desktopMerchant(state) {
    const merchant = state.mvp?.merchant, slot = document.getElementById('desktop-merchant');
    slot.replaceChildren();
    if (!merchant || openTraderSite !== merchant.site) openTraderSite = '';
    if (!merchant) return;
    const toggle = desktopElement('button', merchant.open ? (openTraderSite ? 'Закончить разговор' : 'Поговорить · ' + merchant.name) : 'Прилавок закрыт', 'desktop-counter');
    toggle.type = 'button';
    toggle.disabled = !merchant.open;
    toggle.setAttribute('aria-expanded',String(Boolean(openTraderSite)));
    toggle.onclick = () => {
        openTraderSite = openTraderSite ? '' : merchant.site;
        desktopMerchant(state);
        slot.querySelector('button')?.focus();
    };
    slot.append(toggle);
    if (!openTraderSite || !merchant.open) return;
    slot.append(desktopElement('p',merchant.greeting));
    const data = desktopElement('table');
    data.setAttribute('aria-label','Ассортимент');
    const header = data.createTHead().insertRow();
    ['Товар','Остаток','Цена',''].forEach(t => header.append(desktopElement('th',t)));
    const body = data.createTBody(), message = desktopElement('p');
    message.setAttribute('role','status');
    for (const item of merchant.items) {
        const row = body.insertRow();
        [item.name, item.stock, item.price +' ₡'].forEach(t => row.append(desktopElement('td',t)));
        const button = desktopElement('button', item.stock ? 'Купить' : 'Нет в наличии');
        button.type = 'button';
        button.disabled = !item.stock || item.price > state.character.credits || traderBusy;
        button.onclick = async () => {
            if (traderBusy || isSending) return;
            traderBusy = true;
            button.disabled = true;
            try {
                const r = await fetch('/api/shop/buy',{method:'POST',headers:{'Content-Type':'application/json'},
                    body:JSON.stringify({item_id:item.id,quote:item.price})});
                const answer = await r.json();
                if (!answer.success) { message.textContent = answer.error; return; }
                gameState = answer.game_state;
                addNarrativeMessage(answer.message,'system');
                traderBusy = false;
                updateGameUI(gameState);
            } catch {
                message.textContent = 'Не удалось связаться с кассой. Проверь журнал и инвентарь перед повтором.';
            } finally {
                traderBusy = false;
                button.disabled = !item.stock || item.price > (gameState?.character.credits ?? 0);
            }
        };
        row.insertCell().append(button);
    }
    slot.append(data,desktopElement('small','Кошелёк: '+state.character.credits+' ₡'),message);
}

function renderDesktop(state) {
    const screen = document.getElementById('screen-game');
    screen.classList.toggle('desktop-mvp', Boolean(state.mvp || state.ghetto));
    if (!(state.mvp || state.ghetto)) { openTraderSite = ''; return; }
    loadArtwork();
    placeArtwork(state);
    desktopMerchant(state);
}

document.addEventListener('keydown', e => {
    if (!(gameState?.mvp || gameState?.ghetto) || !document.getElementById('screen-game').classList.contains('active')
        || e.defaultPrevented || e.repeat || e.altKey || e.ctrlKey || e.metaKey
        || e.target.closest?.('input,textarea,select,[contenteditable]')
        || !document.getElementById('side-panel').classList.contains('hidden')
        || document.body.classList.contains('drawer') || isSending) return;
    const idx = /^[1-9]$/.test(e.key) ? Number(e.key)-1 : -1;
    if (idx < 0 || !currentDesktopChoices[idx]) return;
    e.preventDefault();
    sendAction(currentDesktopChoices[idx].label);
});

/* Schematic rendering from the actual game graph. Coordinates are UI only. */
const desktopMapPoints = {
    flat:[9,15], hall:[28,15], yard:[48,15], cafe:[70,15], stage:[91,15],
    archive:[9,43], desk:[28,43], stop:[48,43], waiting:[70,43], booth:[91,43],
    bench:[9,73], porch:[28,73], school:[70,66],
    depot:[30,94], dock:[59,93], gate:[83,93],
};
// Small interior marks suggest each room's purpose without inventing another exit.
const roomFixtures = {
    flat:[[1.1,1,4.4,2],[8.4,1,4.1,1.8],[10.5,4,2.2,4]],
    hall:[[1.2,1,2.3,2.2],[4.2,1,2.3,2.2],[7.2,1,2.3,2.2],[10.2,1,2.3,2.2]],
    yard:[[1,1,2,2],[11.5,1,2,2],[1,7,2,2],[11.5,7,2,2]],
    cafe:[[1.1,1,8,2],[11,1,2.1,6],[2,5,3,2],[6,5,3,2]],
    stop:[[1.2,1,11.2,1.5],[1.2,7,11.2,.7],[1.2,8.2,11.2,.7]],
    waiting:[[1.1,1,2.2,4.2],[10.8,1,2.2,4.2],[5.1,1,4.3,1.5]],
    booth:[[1.3,1,5,4],[9,1,3.3,3],[7.1,1,.3,6]],
    school:[[1.3,1,3.1,1.7],[5.4,1,3.1,1.7],[9.5,1,3.1,1.7],[1.3,4,3.1,1.7],[5.4,4,3.1,1.7],[9.5,4,3.1,1.7]],
    desk:[[1.3,1,6.4,2.3],[10,1,2.1,5.2],[1.3,5,4,1.5]],
    archive:[[1.2,1,10.7,1.3],[1.2,3.5,3.6,1.2],[8.2,3.5,3.6,1.2],[8.2,5.9,3.6,1.2]],
    porch:[[1.2,1,2.5,6],[7,1,5.5,2.1],[10.2,5,2.3,2.2]],
    bench:[[1.2,1,9,2.6],[11.2,1,1.3,6.4],[2.1,5,3.8,1.8]],
    depot:[[1.2,1,2.2,4.8],[10.6,1,2.2,4.8],[4.4,1.6,5.3,2.8]],
    dock:[[1,1.3,12,1.3],[2,4,4.2,3.2],[10.8,4.2,2.1,3.2]],
    gate:[[1.2,1,6.7,2.5],[10.2,1,2.2,5.2],[3.3,5,4.8,.8]],
    stage:[[1.2,1,5,3.8],[10.1,1,2.5,5.5],[6.9,1,.4,5]],
};
const corridorsVia = {
    'flat:hall':[], 'hall:yard':[], 'yard:cafe':[], 'yard:stop':[],
    'cafe:waiting':[], 'waiting:booth':[], 'waiting:school':[],
    'school:desk':[[70,57],[44,57],[28,57]], 'stop:desk':[],
    'desk:archive':[], 'stop:waiting':[], 'stop:porch':[[48,66],[38,66],[28,66]],
    'porch:bench':[], 'porch:depot':[[28,86],[30,86]],
    'depot:dock':[], 'stop:dock':[[48,78],[59,86]], 'dock:gate':[],
    'dock:stage':[[59,78],[80,78],[97,66],[97,24]],
    'stage:cafe':[],
};

function planRect(svg, parent, x, y, width, height, cls) {
    const rect = document.createElementNS(svg.namespaceURI,'rect');
    for (const [k,v] of Object.entries({x,y,width,height,class:cls})) rect.setAttribute(k,v);
    parent.append(rect);
}

function desktopMapIsOpen() {
    const panel = document.getElementById('side-panel');
    return !panel.classList.contains('hidden') && panel.dataset.current === 'map';
}

function drawDesktopMap(graph, destination = null) {
    const frame = desktopElement('section',null,'desktop-map');
    const scroll = desktopElement('div',null,'desktop-map-scroll');
    const plan = desktopElement('div',null,'desktop-plan');
    const detail = desktopElement('aside',null,'desktop-map-detail');
    const hint = desktopElement('p','Схема района. Выбери помещение, чтобы увидеть путь.','desktop-map-hint');
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 100 100');
    svg.setAttribute('preserveAspectRatio','none');
    svg.setAttribute('aria-hidden','true');
    const lines = [];
    for(const [a,b] of graph.edges) {
        const pointA = desktopMapPoints[a], pointB = desktopMapPoints[b];
        if (!pointA || !pointB) continue;
        const waypoints = corridorsVia[a+':'+b] || [...(corridorsVia[b+':'+a] || [])].reverse();
        const d = [pointA, ...waypoints, pointB].map(([x,y],i)=>(i?'L':'M')+x+' '+y).join(' ');
        const shell = document.createElementNS(svg.namespaceURI,'path');
        shell.setAttribute('d',d);
        shell.classList.add('corridor-shell');
        const line = document.createElementNS(svg.namespaceURI,'path');
        line.setAttribute('d',d);
        line.classList.add('route-corridor');
        svg.append(shell,line);
        lines.push([a,b,line]);
    }
    const floors = document.createElementNS(svg.namespaceURI,'g');
    for (const n of graph.nodes) {
        const p = desktopMapPoints[n.id];
        if (!p) continue;
        const [x,y] = p, corner = [x-7,y-5.4];
        planRect(svg,floors,...corner,14,10.8,'room-floor');
        for (const [dx,dy,w,h] of roomFixtures[n.id] || []) {
            planRect(svg,floors,corner[0]+dx,corner[1]+dy,w,h,'room-fixture');
        }
    }
    svg.append(floors);
    plan.append(svg);
    const roomButtons = new Map();
    let moving = false;
    function select(n) {
        if (moving) return;
        const route = graph.routes?.[n.id];
        const path = [graph.current, ...(route?.steps || [])];
        const first = graph.nodes.find(k => k.id === route?.steps?.[0]);
        for (const [a,b,line] of lines) {
            const x = path.indexOf(a), y = path.indexOf(b);
            line.classList.toggle('on-route',x >= 0 && y >= 0 && Math.abs(x-y) === 1);
        }
        for (const [id,btn] of roomButtons) btn.setAttribute('aria-pressed',String(id === n.id));
        detail.replaceChildren(desktopElement('h3',n.name),desktopElement('p',n.building));
        const image = desktopElement('img');
        if (matchArt(image, locationArt(gameState,n.id), artEntry('locations',n.id))) detail.append(image);
        if (n.id === graph.current) { detail.append(desktopElement('p','Ты здесь.')); return; }
        if (n.locked || !route || !first?.move) {
            detail.append(desktopElement('p', n.locked
                ? n.access_hint || 'Для этой комнаты нужен допуск.'
                : 'Доступного маршрута сейчас нет.'));
            return;
        }
        detail.append(desktopElement('p','Весь путь · '+desktopMinutes(route.minutes)));
        if (route.steps.length > 1) {
            const list = desktopElement('ol');
            route.steps.forEach(id=>list.append(desktopElement('li',graph.nodes.find(k=>k.id===id)?.name || id)));
            detail.append(list);
        }
        const go = desktopElement('button',(route.steps.length === 1 ? 'Идти' : 'Следующий переход: '+first.name)+' · '+desktopMinutes(first.move.minutes),'desktop-counter');
        go.type = 'button';
        go.dataset.mapStep = '';
        const status = desktopElement('p');
        status.setAttribute('role','status');
        go.onclick = async () => {
            if (moving || isSending) return;
            moving = true;
            go.disabled = true;
            try {
                await sendAction(first.move.label);
                if (!frame.isConnected || !desktopMapIsOpen()) return;
                const reply = await fetch('/api/map/location');
                if (!reply.ok) throw new Error('map unavailable');
                const next = (await reply.json()).district_graph;
                if (!frame.isConnected || !desktopMapIsOpen()) return;
                if (!next) {
                    detail.replaceChildren(desktopElement('p','Районная карта здесь недоступна.'));
                    return;
                }
                if (next.current === graph.current) {
                    status.textContent = 'Переход не выполнен. Маршрут обновлён.';
                }
                const updated = drawDesktopMap(next,n.id);
                if (status.textContent) updated.querySelector('.desktop-map-detail [role="status"]')?.append(status.textContent);
                const left = scroll.scrollLeft, top = scroll.scrollTop;
                frame.replaceWith(updated);
                const viewport = updated.querySelector('.desktop-map-scroll');
                viewport.scrollLeft = left;
                viewport.scrollTop = top;
                (updated.querySelector('[data-map-step]') || updated.querySelector('[aria-pressed="true"]'))?.focus({preventScroll:true});
            } catch {
                if (!frame.isConnected || !desktopMapIsOpen()) return;
                const retry = desktopElement('button','Обновить карту','desktop-counter');
                retry.type = 'button';
                retry.onclick = () => renderMapPanel(frame.parentElement);
                status.textContent = 'Не удалось обновить маршрут. Сначала обнови карту.';
                go.replaceWith(retry);
                retry.focus();
            } finally {
                moving = false;
                go.disabled = false;
            }
        };
        detail.append(go,status);
    }
    for (const n of graph.nodes) {
        const coordinate = desktopMapPoints[n.id];
        if (!coordinate) continue;
        const btn = desktopElement('button',null,'desktop-room');
        btn.type='button';
        btn.style.left = coordinate[0]+'%';
        btn.style.top = coordinate[1]+'%';
        btn.append(desktopElement('span',n.name),desktopElement('small',n.id===graph.current?'Ты здесь':n.locked?'Нет доступа':n.building));
        if (n.id === graph.current) btn.setAttribute('aria-current','location');
        if (n.locked) btn.classList.add('locked');
        btn.onclick = () => select(n);
        roomButtons.set(n.id,btn);
        plan.append(btn);
    }
    scroll.append(plan);
    frame.append(hint,scroll,detail);
    const current = graph.nodes.find(n => n.id === destination) || graph.nodes.find(n => n.id === graph.current);
    if (current) select(current);
    return frame;
}
