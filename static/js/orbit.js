// Same actions, saves and state for all three reading layouts.
function drawer(show = !document.body.classList.contains('drawer')) {
    document.body.classList.toggle('drawer',show);
    document.querySelector('.draw-nav').setAttribute('aria-expanded',String(show));
}

function setSkin(value) {
    const current = ['paper','orbit','pulse'].includes(value) ? value : 'orbit';
    document.documentElement.dataset.skin = current;
    document.querySelectorAll('.skin').forEach(select => { select.value = current; });
    try { localStorage.setItem('nexus.orbit.layout', current); } catch {}
}

function renderDesk(state) {
    const c = state.character, loc = state.location || {}, run = state.corridor, street = state.citylife;
    const chapter = state.ghetto;
    const s = run?.season, b = s?.budget;
    const info = document.getElementById('today-info');
    const game = document.getElementById('screen-game');
    game.classList.toggle('solo',!chapter && !run && !state.orbit && !state.work_order && !state.dispatch && document.getElementById('city-panel').classList.contains('hidden'));
    setText('monogram',(c.name || '?').trim().slice(0,1).toUpperCase());
    setText('game-char-class',(c.specialization_name || c.origin_name || 'Герой') + ' · ур. ' + c.level);
    setText('scene-context',[loc.planet,loc.city,run && 'День ' + run.day].filter(Boolean).join('   /   '));
    const roomTitle = loc.place?.split(' › ').pop() || loc.district || loc.city || 'История';
    setText('scene-title', chapter?.title || state.mvp?.title || roomTitle);
    if (chapter) setText('scene-context', [loc.city,roomTitle].filter(Boolean).join(' / '));
    if (state.mvp) setText('scene-context', [loc.city, roomTitle, 'День ' + run.day].filter(Boolean).join(' / '));
    document.getElementById('game-location').title = document.getElementById('game-location').textContent;
    info.replaceChildren();
    renderConnections(state);
    function add(tag,text,css) {
        const node = document.createElement(tag);
        node.textContent = text;
        if (css) node.className = css;
        info.append(node);
        return node;
    }
    add('div',run ? 'Сегодня   /   ' + run.day + (s && run.day<=90 ? ' из 90' : '') : 'Сегодня', 'eyebrow');
    const mvp = state.mvp;
    renderDesktop(state);
    const desk = document.getElementById('today');
    desk.classList.toggle('desk-focus', Boolean(mvp || chapter));
    if (chapter) desk.classList.remove('desk-expand');
    const more = document.getElementById('extra-desk-toggle');
    more.classList.toggle('hidden', !mvp);
    more.onclick = () => more.setAttribute('aria-expanded', String(desk.classList.toggle('desk-expand')));
    renderMvpChoices(mvp || chapter);
    if (chapter) {
        add('strong',chapter.status,'order-title');
        add('p',chapter.note);
        if (chapter.relationship) add('p',chapter.relationship);
        if (chapter.destination) {
            const map = add('button','Показать место на карте','desktop-counter');
            map.type = 'button';
            map.onclick = () => togglePanel('map',chapter.destination);
        }
        return;
    }
    if (mvp) {
        add('strong', mvp.title, 'order-title');
        add('p', mvp.status);
        add('p', mvp.note);
        for (const chapter of [mvp.followup, mvp.school?.dispatch || mvp.school].filter(Boolean)) {
            const story = add('section', '', 'mvp-followup');
            story.append(desktopElement('strong', chapter.title), desktopElement('p', chapter.note));
            if (chapter.issuance) story.append(desktopElement('p', chapter.issuance.note, 'mvp-issuance'));
            if (chapter.destinations.length) {
                const map = desktopElement('button', 'На карте: ' + chapter.destinations.join(' / '), 'desktop-counter');
                map.type = 'button';
                map.onclick = () => togglePanel('map');
                story.append(map);
            }
        }
        if (b) add('small', 'К утру −' + b.next + ' ₡' + (b.debt ? ' · долг ' + b.debt + ' ₡' : ''));
        if (mvp.source) {
            const sources = add('details', '');
            const summary = document.createElement('summary');
            summary.textContent = 'Источник и полномочия';
            const fact = document.createElement('p');
            fact.textContent = mvp.source + ' ' + mvp.scope;
            sources.append(summary, fact);
        }
        return;
    }
    const task = street?.task || run?.neighborhood?.task;
    const order = state.work_order;
    if (order) {
        add('strong',order.title + ' · ' + order.step,'order-title');
        add('p',order.address);
        add('p',order.minutes_left == null ? 'Четыре часа с начала диагностики.' : 'Осталось ' + order.minutes_left + ' мин');
        if (order.move) add('button','Войти · 8 мин','order-link').onclick=()=>sendAction(order.move);
        else if (!order.local) add('button','Открыть карту','order-link').onclick=()=>togglePanel('map');
        else if (!order.actions.length) add('p','На этот этап уже не хватает времени.','shortfall');
        for (const a of order.actions) {
            add('button',a.label.replace('Заявка · ',''),'order-link').onclick=()=>sendAction(a.label);
        }
    } else if (state.dispatch) add('p',state.dispatch);
    if (b && !s.finish) {
        const balance = c.credits - b.debt - b.reserve;
        add('strong', 'К утру  −' + b.next + ' ₡' + (b.debt ? '   ·   долг ' + b.debt + ' ₡' : ''));
        const days = Math.min(5,91-run.day);
        if (b.shifts >= 15) add('p','Ставка сезона · ' + b.wage + ' ₡');
        add('p','Счета за ' + days + ' сут. по текущим ценам · ' + b.reserve + ' ₡');
        if (balance < 0) add('p','Не хватает ' + formatNum(-balance) + ' ₡ с учётом долга.', 'shortfall');
    }
    if (street?.life?.case || task) {
        const link = add('button',street?.life?.case ? 'Выбрать заказ смены  →' : task,'desk-link');
        link.onclick = () => {
            if (street?.life?.case) return openWork();
            const target = document.getElementById(street?.task ? 'city-panel':'district-panel');
            target.open=true;
            target.scrollIntoView({block:'nearest'});
        };
    } else if (street?.life?.job) {
        const btn = add('button','Мой договор  →','desk-link');
        btn.onclick = openWork;
    } else if (!b || s.finish) add('p',run?.role || 'Открытая игра');
    if (s?.card) {
        const card = add('button',s.card.title + ' · до конца дня ' + s.card.until + '  →','desk-link');
        card.onclick = () => {
            document.getElementById('district-panel').open=true;
            document.querySelector('#district-body .season')?.scrollIntoView({block:'start'});
        };
    }
}

// A layered, deterministic vector cityscape for the cover and scene heading.
function skyline() {
    let drawing = '<circle cx="690" cy="148" r="107" fill="var(--sun)"/>';
    for (let i=0;i<90;i++) {
        drawing+='<circle cx="'+(i*173%999)+'" cy="'+(i*i*183%180)+'" r="'+(i%3?0.75:1.3)+'" fill="var(--glow)"/>';
    }
    drawing+='<path d="M180 175Q650 24 1110 46M180 181Q650 30 1110 52" fill="none" stroke="var(--glow)" stroke-width="0.8" opacity=".7"/>';
    for (let row=0;row<3;row++) {
        let x=0;
        while (x<1010) {
            const k = (x*353+row*239)%151;
            const w=13+k%40;
            const h=18+(k*23%97)+row*22+(k%13===0?78:0);
            const y=320-h;
            const center=x+w/2;
            const tone=['var(--mist)','var(--towers)','var(--front)'][row];
            drawing+='<g fill="'+tone+'"><rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'"/><rect x="'+(x+5)+'" y="'+(y-6)+'" width="'+(w*.52)+'" height="12"/></g>';
            if (h>121) drawing+='<path d="M'+center+' '+y+'v-36" stroke="'+tone+'" stroke-width="2"/><circle cx="'+center+'" cy="'+(y-36)+'" r="2" fill="var(--sun)"/>';
            for(let j=1; j<6; j++) {
                if(k*j%5>1) drawing+='<path d="M'+(x+3)+' '+(y+j*9)+'h'+(w-6)+'" stroke="var(--glow)" opacity="'+(j%3?'.3':'.8')+'" stroke-width="2" stroke-dasharray="4 3"/>';
            }
            x+=w+(k%4);
        }
    }
    drawing+='<path d="M-10 320Q560 325 1060 186" fill="none" stroke="var(--front)" stroke-width="21"/><path d="M-10 310Q560 315 1060 176" fill="none" stroke="var(--sun)" stroke-width="3"/>';
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 320" preserveAspectRatio="xMidYMax slice" focusable="false">'+drawing+'</svg>';
}

const symbols = [
    'M4 3h12l5 5v13H3V3zm3 0v7h9V3M7 21v-7h10v7',
    'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0',
    'M4 7h16v14H4zM9 7V3h6v4M4 13h16m-9 0v2h2v-2',
    'M8 5h8v14H8zM4 8h4m8 0h4M4 16h4m8 0h4M12 2v3m0 14v3',
    'M11 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M2 19a6 6 0 0 1 12 0m1-16a3 3 0 0 1 0 6m1 4q5 0 6 6',
    'M3 19 12 3l9 16-9-3zM12 16V9',
    'M3 11 12 3l9 8v10h-6v-7H9v7H3z',
    'M3 9l2-6h14l2 6H3zm2 0v12h14V9m-9 12v-7h4v7',
    'M2 6l7-3 6 3 7-3v15l-7 3-6-3-7 3zM9 3v15m6-12v15',
    'M12 3a9 9 0 1 1-0.01 0M12 7v10M7 12h10',
    'M3 6h18v5H3zm2 5v10h14V11M9 6V3h6v3m-6 9h6',
    'M3 4h18v16H3zM7 9l3 3-3 3m6 0h4',
    'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6',
    'M5 3h14v18H5zm4 5h6m-6 4h6m-6 4h4',
    'M4 21V3l6 2 5-2 5 2v10l-5-2-5 2-6-2',
    'M3 5h18v14H3zm4 4h4v4H7zm7 0h3m-3 4h3M7 16h10',
    'M3 6h18M3 12h18M3 18h18'
];
document.querySelectorAll('[data-mark]').forEach(button=>{
    button.setAttribute('aria-label',button.title);
    button.insertAdjacentHTML('afterbegin','<svg aria-hidden="true" viewBox="0 0 24 24"><path d="'+symbols[Number(button.dataset.mark)]+'"/></svg>');
});
const drawing = skyline();
document.querySelectorAll('.horizon').forEach(el => {el.innerHTML = drawing;});
document.querySelectorAll('.skin').forEach(el=>el.onchange=()=>setSkin(el.value));
try { setSkin(localStorage.getItem('nexus.orbit.layout')); } catch { setSkin('orbit'); }
document.addEventListener('keydown',event=>{
    if (event.key==='Escape') { drawer(false); closeSidePanel(); }
});

function offerIntent(message, labels) {
    for (const label of labels) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn intent-option';
        button.textContent = label.replace(/^(Орбита|Город|Район|Поставка) · /, '').replace(/ · №\d+$/, '');
        button.onclick = () => sendAction(label);
        message.append(button);
    }
    scrollNarrative();
}

function renderConnections(state) {
    const v = state.orbit;
    const links = document.getElementById('links-body');
    const trade = document.getElementById('trade-body');
    links.replaceChildren();
    trade.replaceChildren();
    for (const panel of [links, trade]) panel.parentElement.classList.toggle('hidden', !v);
    if (!v) return;

    function line(parent, tag, text, cls = '') {
        const element = document.createElement(tag);
        element.textContent = text;
        element.className = cls;
        parent.append(element);
        return element;
    }
    function actions(parent, section) {
        for (const a of v.actions.filter(a => a.section === section)) {
            const button = line(parent, 'button', a.title + ' · ' + a.minutes + ' мин', 'btn btn-sm');
            button.dataset.op = a.op;
            button.onclick = () => sendAction(a.label);
            if (a.hint) line(parent, 'small', a.hint);
        }
    }
    v.bio.forEach((text, i) => line(links, i ? 'p' : 'strong', text));
    actions(links, 'bio');
    if (v.history.length) {
        const history = line(links, 'details', '');
        line(history, 'summary', 'Что помнит герой');
        v.history.forEach(text => line(history, 'p', text));
    }
    line(links, 'small', v.tone, 'voice-note');
    setText('trade-badge', v.stock == null ? '' : ' · ' + v.stock + ' шт.');
    line(trade,'strong',v.headline);
    if (v.stock == null) return;
    const bar = line(trade, 'meter', '');
    bar.max = Math.max(v.stock, 16);
    bar.low = 4;
    bar.high = 10;
    bar.optimum = bar.max;
    bar.value = v.stock;
    bar.setAttribute('aria-label', 'Запас рационов');
    line(trade,'p', v.market);
    line(trade,'p', v.shipment, 'cargo-note');
    for (const g of v.groups) line(trade, 'p', g);
    actions(trade, 'trade');
    if (v.reports?.length) {
        const book = line(trade, 'section', '', 'supply-records');
        line(book, 'h4', 'Последняя сверка · подтверждено');
        const latest = v.reports.at(-1);
        line(book, 'p', latest.text);
        line(book, 'small', latest.source + ' · расчёт №' + latest.period);
        const scene = line(book, 'button', 'Сцена у доски поставок', 'btn btn-sm');
        scene.onclick = () => sendAction('Сцена у доски поставок');
        if (v.reports.length > 1) {
            const archive = line(book, 'details', '');
            line(archive, 'summary', 'Предыдущие сверки');
            v.reports.slice(0, -1).reverse().forEach(row => line(archive, 'p', '№' + row.period + ' · ' + row.text));
        }
    }
    if (v.news.length) {
        line(trade, 'h4', 'Объявления подрядчиков');
        [...v.news].reverse().forEach(text => line(trade, 'p', text));
    }
    line(trade,'small',v.longhaul);
    const skip = state.citylife?.actions.find(a => a.op === 'skip');
    if (skip) {
        const btn = line(trade, 'button', 'До расчёта района · без работы', 'btn btn-sm');
        btn.onclick = () => sendAction(skip.label);
        line(trade,'small','Пройдут игровые дни. Счета и сроки действуют.');
    }
}
const sections = ['links-panel','trade-panel','city-panel','district-panel'].map(id => document.getElementById(id));
for (const panel of sections) panel.addEventListener('toggle', () => {
    if (!panel.open) return;
    for (const other of sections) if (panel !== other) other.open = false;
    panel.scrollIntoView({block:'nearest'});
});


function renderMvpChoices(view) {
    const box = document.getElementById('mvp-options');
    box.classList.toggle('hidden', !view);
    if (!view) { box.replaceChildren(); return; }
    function show(options, title) {
        currentDesktopChoices = options;
        box.replaceChildren();
        const header = document.createElement('div');
        header.className = 'eyebrow';
        header.textContent = title;
        box.append(header);
        const row = document.createElement('div');
        row.className = 'mvp-choice-row';
        box.append(row);
        const add = (label, click) => {
            const b = document.createElement('button');
            b.type = 'button';
            b.className = 'quick-btn';
            b.textContent = label;
            b.onclick = click;
            row.append(b);
            return b;
        };
        options.forEach((a, index) => {
            const b = add('', () => sendAction(a.label));
            b.classList.add('desktop-choice');
            b.append(desktopElement('kbd', String(index+1)), desktopElement('span', a.title));
            const cost = [desktopMinutes(a.minutes), a.price ? '−' + a.price + ' ₡' : ''].filter(Boolean).join(' · ');
            b.append(desktopElement('small', cost));
        });
        if (view.actions.length && !gameState?.ghetto) add('Подсказка ИИ', async function event() {
            this.disabled = true;
            const expected = gameState?.mvp;
            try {
                const resp = await fetch('/api/mvp/options', {method:'POST'});
                const data = await resp.json();
                if (expected === gameState?.mvp) show(data.options?.length ? data.options : view.actions,
                    data.source === 'ai' ? 'Варианты от ведущего' : 'Доступные действия · ИИ не дал подсказку');
            } catch {
                if (expected === gameState?.mvp) show(view.actions, 'Доступные действия · ИИ не ответил');
            }
        });
    }
    show(view.actions, 'Что можно сделать');
}

const districtPlan = {
    flat:[.13,.10], hall:[.36,.10], yard:[.59,.10], cafe:[.84,.10],
    archive:[.13,.34], desk:[.36,.34], stop:[.59,.34], waiting:[.84,.34],
    bench:[.13,.59], porch:[.36,.59], school:[.59,.59], booth:[.84,.59],
    depot:[.13,.84], gate:[.36,.84], dock:[.59,.84], stage:[.84,.84]
};

function drawDistrictGraph(graph) {
    const frame = document.createElement('section');
    frame.className = 'district-map-frame';
    const title = document.createElement('div');
    title.className = 'panel-section-title';
    title.textContent = 'Индустриальный коридор · схема переходов';
    const legend = document.createElement('p');
    legend.className = 'map-legend';
    legend.textContent = 'Бирюзовый — ты здесь. Контур — один доступный переход. Серый — дальше по маршруту.';
    const plot = document.createElement('div');
    plot.className = 'district-map';
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 100 100');
    svg.setAttribute('preserveAspectRatio','none');
    svg.setAttribute('aria-hidden','true');
    for (const [a,b] of graph.edges) {
        if (!districtPlan[a] || !districtPlan[b]) continue;
        const line = document.createElementNS(svg.namespaceURI,'line');
        const [x,y] = districtPlan[a], [u,v] = districtPlan[b];
        for (const [key, value] of Object.entries({x1:x,y1:y,x2:u,y2:v})) line.setAttribute(key,value*100);
        if (a === graph.current || b === graph.current) line.classList.add('nearby');
        svg.append(line);
    }
    plot.append(svg);
    for (const n of graph.nodes) {
        if (!districtPlan[n.id]) continue;
        const [x,y] = districtPlan[n.id];
        const node = document.createElement(n.move ? 'button' : 'span');
        node.className = 'district-node';
        node.style.left = x*100 + '%';
        node.style.top = y*100 + '%';
        node.textContent = n.name;
        if (n.id === graph.current) { node.classList.add('here'); node.setAttribute('aria-current','location'); }
        if (n.locked) { node.classList.add('locked'); node.title = 'Нужен доступ'; }
        if (n.move) {
            node.type = 'button';
            const cost = document.createElement('small');
            cost.textContent = n.move.minutes + ' мин';
            node.append(cost);
            node.onclick = () => { closeSidePanel(); sendAction(n.move.label); };
        }
        plot.append(node);
    }
    frame.append(title,legend,plot);
    return frame;
}
