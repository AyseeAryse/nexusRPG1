"""Build the optional offline atlas from the manuscript and the district JSON. Requires Markdown."""

import json
import re

import markdown
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
p = ROOT / "docs/worldbuilding"
d = json.loads(
    (ROOT / "game_data/active/world/corridor_2387.json").read_text(encoding="utf-8")
)
groups = {"house": "Соседи", "shop": "Мастера", "office": "Бюро"}
items = d["items"]
page = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Там, где слышно дождь · NexusRPG 2387</title>
<style>
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:24px}body{margin:0;background:#f5f3eb;color:#152c31;font:18px/1.67 Georgia,serif}
aside,button,.tag,nav,small,summary,header,footer,h2,h3,select,.fact,.mini,svg{font-family:system-ui,sans-serif}
a{color:inherit;text-decoration:none}aside{height:100vh;width:256px;position:fixed;top:0;left:0;overflow:auto;color:#adc4c8;background:#102b30;padding:26px 17px;font-size:13px}
aside b{color:#fff;display:block;font-size:19px;letter-spacing:3px}aside a{display:block;padding:7px 9px;border-radius:4px;margin:3px 0;line-height:1.4}aside a:hover,aside a.on{background:#20444a;color:#fff}
aside i{color:#84cbbb;font-style:normal;margin-right:10px;font-size:11px}aside .tag{margin:15px 8px;color:#88beaf;font-size:10px}
main{margin-left:256px}header{position:relative;overflow:hidden;background:#153c42;color:white;padding:55px 7% 47px}header>*{position:relative}
header svg{position:absolute;right:-120px;top:-140px;width:630px;opacity:.65}h1{font:normal clamp(45px,6vw,95px)/1 Georgia;letter-spacing:-2px;margin:36px 0 26px}header p{max-width:520px;font-size:17px;color:#d5eae4}
.tag{font-size:11px;letter-spacing:2px;text-transform:uppercase;color:#21796c;font-weight:700}header .tag{color:#9fe1cf}
header a,button,select{display:inline-block;font-size:14px;font-weight:600;background:#e0ebe8;border:0;padding:10px 15px;cursor:pointer;border-radius:5px;margin:4px 4px 4px 0;color:#17383d}header a:first-child{background:#ffc477}
section{padding:50px 7%;border-bottom:1px solid #c5cfca}section>p,section>ol,section>ul,section>h3,section>h2{max-width:780px}h2{font-size:clamp(28px,3.3vw,46px);font-weight:640;line-height:1.1;letter-spacing:-1.2px;margin:14px 0 28px}
h3{line-height:1.32;font-size:23px;margin:30px 0 12px}strong{color:#145c57}li{margin:12px 0}ul,ol{padding-left:1.2em}
#s1 p:first-of-type{font-size:24px;line-height:1.5}#s3 h3{color:#aa492c}#s13 ol{list-style-position:inside;padding:0}#s13 li{border-left:3px solid #bd6b45;padding:8px 20px;background:white}
summary{cursor:pointer;color:#12675e;font-weight:600;font-size:15px;padding:7px 0}details{margin:10px 0}details p{margin:10px 0}small,.mini{font-size:14px;color:#44666a;line-height:1.5}
.fact{background:#e2ede6;padding:18px 22px;border-radius:6px;font-size:16px;margin:14px 0}#chart{background:#102f36;overflow:auto;border-radius:8px}#chart svg{min-width:740px;width:100%;display:block}#chart g{cursor:pointer;pointer-events:bounding-box}#chart g circle{fill:#bee5d5;stroke:#11333c;stroke-width:4}#chart g:hover circle,#chart g.active circle{fill:#ffbd6e;stroke:#ffbd6e}#chart text{fill:#e2f2ef;font-size:14px;font-weight:550}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(310px,100%),1fr));gap:12px}article{background:white;border-radius:6px;padding:20px;font-size:17px}article h3{margin:6px 0 8px;font-size:21px}button.sel,button:hover{background:#175953;color:white}[hidden]{display:none!important}footer{padding:30px 7%;font-size:14px;background:#153c42;color:#c6e3db}
@media(max-width:865px){aside{position:static;width:100%;height:auto;padding:12px 5%}aside b{font-size:14px}aside .tag{display:none}aside nav{white-space:nowrap;overflow:auto}aside a{display:inline-block}main{margin:0}header{padding:32px 6%}header svg{opacity:.25}section{padding:34px 6%}body{font-size:17px}h1{margin-top:20px}}
@media print{aside,header nav,button,select{display:none}main{margin:0}header{color:black}section{padding:25px 0}h2,h3{break-after:avoid}article{break-inside:avoid}}
.cases{margin:16px 0 32px;display:grid;gap:10px}.case,.moment{background:white;border-radius:8px;padding:18px;font-size:17px}
.moment h3{font-size:21px;margin:10px 0}.strip{display:grid;grid-template-columns:65px minmax(65px,1fr) 88px;align-items:center;gap:10px}.strip b{font:600 15px system-ui;text-align:right}
.plot{background:#e8f0ee;height:13px;position:relative}.plot:before{content:"";display:block;border-left:1px solid #567777;height:20px;position:absolute;left:25%;top:-3px}.plot i{position:absolute;height:100%}
</style></head><body><aside><b>NEXUS / 2387</b><div class="tag">Авторский атлас</div><nav>__NAV__</nav></aside>
<main><header><svg viewBox="0 0 600 600" fill="none" aria-hidden="true"><g stroke="#70afa5" stroke-width=".7">
<circle cx="320" cy="330" r="270"/><circle cx="320" cy="330" r="205"/><circle cx="320" cy="330" r="160"/>
<path d="M80 490L550 100M160 70L470 600M120 300L590 400"/><circle cx="320" cy="330" r="100" fill="#184950"/></g>
<circle cx="483" cy="205" r="8" fill="#ffc477"/><circle cx="380" cy="479" r="5" fill="#98e7cc"/></svg>
<div class="tag">NexusRPG &nbsp; / &nbsp; Мир игры &nbsp; / &nbsp; 14.12.2026</div><h1>Там, где<br>слышно дождь</h1>
<p>Нью-Токио, южный полюс Луны и три поселения Марса. История одного мира глазами людей, которые живут в разных его частях.</p>
<nav><a href="#map">Карта района</a><a href="#season">Сезон · 90 дней</a><a href="#week">Три героя</a><a href="#s13">10 решений автора</a></nav>
</header>"""
chapters = re.split(
    "^## ", (p / "ATLAS_2387_DRAFT.md").read_text(encoding="utf-8"), flags=re.M
)[1:]
nav = []


def section(id, title, short, tag, content):
    global page
    nav.append(f'<a href="#{id}"><i>{len(nav) + 1:02d}</i>{short}</a>')
    page += f'<section id="{id}"><div class="tag">{tag}</div><h2>{title}</h2>{content}</section>'


def address(key):
    r = d["rooms"][key]
    return " › ".join(r[k] for k in ("street", "building", "name"))


coords = dict(
    flat=(90, 56),
    hall=(90, 148),
    yard=(90, 242),
    cafe=(90, 340),
    waiting=(300, 340),
    booth=(300, 447),
    school=(508, 340),
    desk=(508, 243),
    archive=(510, 148),
    stop=(300, 243),
    porch=(300, 145),
    bench=(300, 56),
    depot=(715, 145),
    dock=(715, 242),
    gate=(855, 242),
    stage=(715, 447),
)
# use separate tracks for streets that pass the street-level rooms
paths = {
    ("stage", "cafe"): "M715 447L715 531H90V340",
    ("stop", "dock"): "M300 243L422 285V391H610L715 242",
    ("porch", "depot"): "M300 145L394 65H630L715 145",
}
chart = '<p class="mini">Земля · Япония · Нью-Токио · Индустриальный коридор. Нажмите на точку, чтобы увидеть адрес, соседние помещения, время в пути и ограничения. Схема передаёт связи, расстояния условны.</p><div id="chart"><svg role="group" aria-label="Схема района" viewBox="0 0 965 570">'
for a, b, t in d["links"]:
    x, y = coords[a]
    X, Y = coords[b]
    line = paths.get((a, b), f"M{x} {y}L{X} {Y}")
    color = "#f3b66a" if (a, b) == ("stop", "dock") else "#629897"
    chart += f'<path stroke="{color}" stroke-width="2" fill="none" d="{line}"/>'
for k, (x, y) in coords.items():
    name = (
        d["rooms"][k]["name"]
        .replace("Испытательный стенд", "Стенд")
        .replace("Общественный балкон", "Балкон")
        .replace("Окно перевозчика", "Перевозчик")
    )
    chart += f'<g tabindex="0" role="button" data-room="{k}" aria-label="{name}"><circle cx="{x}" cy="{y}" r="10"/><text x="{x}" y="{y - 20}" text-anchor="middle" stroke="#102f36" stroke-width="6" paint-order="stroke">{name}</text></g>'
chart += '</svg></div><div class="mini">Золотая линия — прямой автобус. На седьмой день он останется, если накануне собрали заявки. На узком экране сдвиньте схему вбок.</div>'
for k, r in d["rooms"].items():
    access = {
        "home": "Житель",
        "city": "Сотрудник бюро",
        "tech": "Техник",
        "visit": "Нужен талон на совместный приём",
        "": "Открыто для всех ролей",
    }[r["key"]]
    chart += f'<div class="fact room" id="r-{k}"><strong>{address(k)}</strong> · {access}<p>{r["look"]}</p>'
    for a, b, t in d["links"]:
        if k in (a, b):
            dest = b if k == a else a
            chart += f'<button data-room="{dest}">{d["rooms"][dest]["name"]} · {t} мин</button>'
    chart += "</div>"
out = '<p class="mini">Выберите роль и день. Здесь видны варианты для авторского разбора, включая доступные только при определённых условиях. В игре одно дело допускает один выбор. Время в карточке указано без дороги.</p>'
for key, r in d["roles"].items():
    out += f'<button class="switch" data-hero="{key}">{r["name"]}</button>'
out += (
    '<button class="switch" data-hero="cycle">После недели</button><div id="days">'
    + "".join(f'<button data-day="{i}">{i} день</button>' for i in range(1, 8))
    + "</div>"
)
for key, r in d["roles"].items():
    out += f'<div class="fact bio" data-id="{key}"><strong>{r["tone"]} · {r["tool"]}</strong><p>{r["intro"]}</p>{r["scope"]}</div>'
out += '<div class="cards">'
for e in d["events"]:
    day = e["day"] if e["role"] != "cycle" else 8 + (e["day"] - 8) * 2
    out += f'<article data-d="{day}" data-r="{e["role"]}"><div class="tag">День {day} · {e["source"]}</div><h3>{e["title"]}</h3><small>{address(e["place"])}</small><p>{e["setup"]}</p>'
    for c in e["choices"]:
        need = c["need"]
        cond = (
            "Требуется доверие 3/5 · " + groups[need[1:]]
            if need.startswith("@")
            else "Нужно · " + items[need]
            if need
            else ""
        )
        out += f"<details><summary>{c['label']} · {c['minutes']} мин</summary><small>{cond}</small><p>{c['result']}</p><small>{groups[c['group']]} +1 · {items.get(c['give'], 'повторяемая работа')}</small></details>"
    out += (
        f"<details><summary>Если пройти мимо</summary>{e['idle']}</details></article>"
    )
out += "</div>"
short = [
    "Первые девять секунд",
    "Границы канона",
    "Семь эпох",
    "Земля",
    "Луна",
    "Марс",
    "Магия и космос",
    "Двенадцать лиц",
    "Фракции",
    "Биографии и вещи",
    "События",
    "Этапы разработки",
    "Решения автора",
]


def season_section():
    runs = json.loads((p / "SEASON_2387_RUNS.json").read_text(encoding="utf-8"))
    guide = (p / "SEASON_2387_DRAFT.md").read_text(encoding="utf-8").split("\n", 1)[1]
    html = markdown.markdown(guide)
    html += (
        '<div class="filters">'
        + "".join(
            f'<button data-person="{key}">{r["name"]}</button>'
            for key, r in d["roles"].items()
        )
        + "</div>"
    )
    for key, cases in runs.items():
        html += f'<div class="cases" data-case="{key}">'
        for name, series in zip(
            ["Первый вариант", "Второй вариант", "Без вмешательства"], cases
        ):
            html += f'<div class="case"><strong>{name}</strong>'
            for m in series:
                net = m["cash"] - m["debt"]
                html += f'<div class="strip"><small>День {m["day"]}</small><div class="plot"><i style="left:{25 + min(0, net) / 40}%;width:{abs(net) / 40}%;background:{"#a64827" if net < 0 else "#167967"}"></i></div><b>{net:,} ₡</b></div>'.replace(
                    ",", " "
                )
            html += f"<small>Доходы за сезон {series[-1]['income']} ₡ · расходы {series[-1]['cost']} ₡</small></div>"
        html += "</div>"
    html += '<h3>Календарь с развязками</h3><p class="mini">Роль выше меняет и календарь. Выберите месяц, затем раскройте нужную подсказку. Время указано без дороги.</p>'
    html += "".join(
        f'<button data-month="{i}">Дни {30 * i + 1}–{30 * i + 30}</button>'
        for i in range(3)
    )
    html += '<div class="cards">'
    for e in d["season"]["arcs"]:
        n = e["period"]
        html += f'<div class="moment" data-actor="{e["role"]}" data-period="{(n - 1) // 6}"><div class="tag">Дни {n * 5 - 4}–{n * 5} · {e["source"]}</div><h3>{e["title"]}</h3><small>{address(e["place"])}</small><p>{e["setup"]}</p>'
        for c in e["choices"]:
            html += f"<details><summary>{c['label']} · {c['minutes']} мин</summary>{c['result']}</details>"
        html += (
            "<details><summary>Без участия</summary>" + e["idle"] + "</details></div>"
        )
    html += "</div>"
    html += markdown.markdown((p / "SEASON_CHECKS.md").read_text(encoding="utf-8"))
    section(
        "season",
        "Девяносто дней в Нью-Токио",
        "Сезон · 90 дней",
        "Пробный режим · 36 новых сцен",
        html,
    )


for i, c in enumerate(chapters, 1):
    title, body = c.strip().split("\n", 1)
    tag = {
        1: "Пролог · проект",
        2: "Реестр · WB-071–099",
        7: "Правила и сценарии",
        11: "Движок и предложения",
        12: "Контрольные точки",
        13: "Предложения на проверке",
    }.get(i, "Предложение · 2387")
    section("s" + str(i), title, short[i - 1], tag, markdown.markdown(body))
    if i == 4:
        section(
            "map",
            "Индустриальный коридор",
            "Карта Нью-Токио",
            "В сборке · 16 помещений / 19 связей",
            chart,
        )
        section(
            "week",
            "Одна неделя, три жизни",
            "События недели",
            "В сборке · варианты со спойлерами",
            out,
        )
        season_section()


def neighborhood_section():
    rooms = {**d["rooms"], **d["outposts"]}

    def location(key):
        room = rooms[key]
        return " › ".join(
            [
                room.get("city", "Нью-Токио"),
                room.get("district", "Индустриальный коридор"),
                room["street"],
                room["building"],
                room["name"],
            ]
        )

    cards = [
        "<p>Утро начинается в 08:00, вечер в 16:00. При нехватке запасов один житель остаётся на дежурстве. "
        "Смена Саэ зависит и от решения школы. Адреса и цифры служат для игры.</p>"
    ]
    for planet in ("Земля", "Луна", "Марс"):
        cards.append(f'<h3>{planet}</h3><div class="cards">')
        for person in d["people"].values():
            if rooms[person["morning"]].get("planet", "Земля") != planet:
                continue
            morning, evening, dest = (
                location(person[k]) for k in ("morning", "evening", "to")
            )
            cards.append(f"""<div class="case"><small>{person["role"]} · {person["group"]}</small>
            <h3>{person["name"]}</h3><p>{person["look"]}</p><small>08:00 · {morning}<br>16:00 · {evening}</small>
            <details><summary>{person["title"]}</summary><p>«{person["ask"]}»</p>
            <strong>{person["action"]}</strong><p>{dest}</p>
            <p><b>Помочь.</b> {person["result"]}</p><p><b>Опоздать.</b> {person["missed"]}</p>
            <p><b>Встретиться после помощи.</b> «{person["familiar"]}»</p></details></div>""")
        cards.append("</div>")
    cards.append("<h3>Двенадцать адресов за пределами Земли</h3>")
    for key, room in d["outposts"].items():
        cards.append(
            f"<details><summary>{location(key)}</summary><p>{room['look']}</p></details>"
        )
    section(
        "neighbors",
        "Где их застать",
        "Люди и адреса",
        "Игровая проверка · 12 жителей · спойлеры",
        "".join(cards),
    )


neighborhood_section()


def directory_section():
    atlas = json.loads(
        (ROOT / "game_data/active/world/citylife_2387.json").read_text(encoding="utf-8")
    )
    html = [
        """<p>В игре открой «Улицы и жители» или карту. Утром и вечером в каждой комнате по два человека.
    После полуночи в здании дежурит один сотрудник. Имена и характеры зависят от кампании.</p>
    <div class="fact">40 районов · 80 улиц · 160 зданий · 320 помещений. В основе справочника 20 типов зданий. У каждого свой набор профессий и две задачи.</div>
    <label>Найти место, профессию или занятие<br><input style="width:100%;padding:12px;font:inherit" id="findStreet" type="search" placeholder="Например, архивист или Порог"></label>
    <p id="foundStreet" aria-live="polite"></p>"""
    ]
    for zone in atlas["zones"].values():
        title = " › ".join(zone[k] for k in ("planet", "city", "district"))
        html.append(
            f'<details class="case" data-street><summary>{title}</summary><p>{zone["look"]}</p><div class="cards">'
        )
        for i, key in enumerate(zone["sites"]):
            building = atlas["buildings"][key]
            street = zone["streets"][i // 2]
            html.append(
                f'<div class="fact"><small>{street}</small><h3>{building["name"]}</h3><small>{" · ".join(building["roles"])}</small>'
            )
            for r in building["rooms"]:
                html.append(f"<p><strong>{r['name']}</strong><br>{r['job']}</p>")
            html.append("</div>")
        html.append("</div></details>")
    section(
        "directory",
        "Улицы и жители",
        "Поиск по городу",
        "Справочник по пяти регионам · плейтест",
        "".join(html),
    )


directory_section()


def household_section():
    sample = json.loads((p / "HOUSEHOLD_RUNS.json").read_text(encoding="utf-8"))
    city = json.loads(
        (ROOT / "game_data/active/world/citylife_2387.json").read_text(encoding="utf-8")
    )
    parts = [
        """<p>Когда герой уезжает, жильцы продолжают работать и решать свои дела. За пять суток предприятия разбирают заказы и выплачивают зарплату. Через три расчёта у каждого дома появляется итог.</p>
    <div class="fact"><b>Как попасть в гости</b><br>Познакомься с сотрудником и выполни его поручение. При доверии 2 на районной доске появится приглашение. Вечером можно познакомиться со вторым жильцом, предложить время, внести 120 ₡ или просто послушать.</div>
    <h3>Что жители решили самостоятельно</h3>
    <p>Контрольная кампания без игрока. Каждая полоса показывает последние 15 дней к указанной дате. По 320 решений в строке.</p>
    <small><b style="color:#11665e">■ Завершили</b> &nbsp; <b style="color:#a14623">■ Отложили</b></small>"""
    ]
    for r in sample:
        parts.append(f"""<div class="case" style="margin-top:8px;padding:14px">
        <b>День {r["days"]}</b> · {r["solved"]} завершили, {r["delayed"]} отложили
        <div style="background:#c56744;border-radius:6px;overflow:hidden;margin:7px 0"><div style="background:#11665e;height:12px;width:{100 * r["solved"] / r["homes"]:.2f}%"></div></div>
        <small>Медиана остатка {r["median"]} ₡ · с долгом {r["debt"]} из {r["homes"]}</small></div>""")
    parts.append("""<p>За десять игровых лет движок рассчитал 28 800 районных решений и 76 800 исходов домашних дел. Одни и те же истории могут повторяться. Данные взяты из одного прогона с идентификатором balance.</p>
    <h3>Домашние истории</h3><p>В каждом регионе доступны шесть общих историй и две местные. У каждой четыре исхода. Здесь раскрыты последствия.</p>""")
    for story in city["households"]:
        parts.append(f"""<details class="case" data-house><summary>{story["region"]} · {story["title"]}</summary><p>{story["scene"]}</p>
        <p><strong>{story["work"]}</strong><br>{story["helped"]}</p>
        <p><strong>{story["fund"]}</strong><br>{story["funded"]}</p>
        <p><b>Уладили сами</b><br>{story["solved"]}</p>
        <p><b>Отложили</b><br>{story["delayed"]}</p></details>""")
    section(
        "families",
        "Пока тебя нет",
        "Дома и смены",
        "Плейтест · 320 домохозяйств · 160 предприятий",
        "".join(parts),
    )


household_section()
page = (
    page.replace("__NAV__", "".join(nav))
    + """
<footer>NexusRPG · редакция 14.12.2026 · По WB-001–099 и материалам пробной кампании. Справочник для автора содержит спойлеры.</footer></main>
<script>
const many = s => [...document.querySelectorAll(s)];
function filterStreets(){
 const query = document.getElementById("findStreet").value.toLowerCase().trim();
 let n=0;
 many('[data-street]').forEach(el=>{
    el.hidden = !el.textContent.toLowerCase().includes(query);
    if(!el.hidden) n++;
 });
 document.getElementById("foundStreet").textContent="Районов найдено — "+n;
}
document.getElementById("findStreet").oninput=filterStreets;
filterStreets();
function room(k) {
 many('.room').forEach(x=>x.hidden=x.id!=='r-'+k);
 many('#chart g').forEach(x=>x.classList.toggle('active',x.dataset.room===k));
}
many('[data-room]').forEach(el=>{el.onclick=()=>room(el.dataset.room);el.onkeydown=e=>{if(e.key==='Enter')el.click()}});
room('stop');
let person='home',month='0';
function showSeason(){
 many('[data-person]').forEach(b=>b.classList.toggle('sel',b.dataset.person===person));
 many('[data-month]').forEach(b=>b.classList.toggle('sel',b.dataset.month===month));
 many('[data-case]').forEach(c=>c.hidden=c.dataset.case!==person);
 many('.moment').forEach(e=>e.hidden=e.dataset.period!==month || !['all',person].includes(e.dataset.actor));
}
many('[data-person]').forEach(b=>b.onclick=()=>{person=b.dataset.person;showSeason()});
many('[data-month]').forEach(b=>b.onclick=()=>{month=b.dataset.month;showSeason()});
showSeason();
let who='home', day=1;
function view(){
 many('.bio').forEach(e=>e.hidden=e.dataset.id!==who);
 many('[data-hero]').forEach(e=>e.classList.toggle('sel',e.dataset.hero===who));
 many('[data-day]').forEach(e=>e.classList.toggle('sel',+e.dataset.day===day));
 document.getElementById('days').hidden=who==='cycle';
 many('article').forEach(e=>e.hidden=who==='cycle'?e.dataset.r!=='cycle':+e.dataset.d!==day||!['all',who].includes(e.dataset.r));
}
many('[data-hero]').forEach(e=>e.onclick=()=>{who=e.dataset.hero;view()});
many('[data-day]').forEach(e=>e.onclick=()=>{day=+e.dataset.day;view()});
view();
const tabs=many('aside a');
function highlight(){let here=many('section').filter(s=>s.getBoundingClientRect().top<150).pop();tabs.forEach(t=>t.classList.toggle('on',!!here&&t.hash==='#'+here.id))}
addEventListener('scroll',highlight,{passive:true});highlight()
</script></body></html>"""
)
(ROOT / "NexusRPG-Atlas-2387.html").write_text(page, encoding="utf-8")
