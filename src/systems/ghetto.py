"""In-world clock, access and consequences for the offline child-origin chapter."""

from heapq import heappop, heappush

from . import corridor

EPISODE = "ghetto/child"
ORIGIN_ID = "ORIGIN_EARTH_GHETTO_CHILD"
ORIGIN = {"id":ORIGIN_ID, "name":"Ребёнок из гетто", "group":"Земля",
          "description":"Улица Швов. Тебе двенадцать. Знаешь соседей и ходы, которые взрослые не замечают.",
          "credits":0, "attr_mods":{}, "skill_mods":{"survival":1},
          "start_hook":EPISODE}
PREFIX = "Ночлег · "
TITLE = "До последней двери"
ROOMS = {
    "yard": ("Двор с крышей", "Дом № 8", "Улица Швов"),
    "hall": ("Общая прачечная", "Дом № 8", "Улица Швов"),
    "cafe": ("Длинный стол", "Столовая «Отлив»", "Улица Швов"),
    "stop": ("Платформа Б", "Пересадочная галерея", "Петля Каи"),
    "desk": ("Окно 3", "Районное бюро", "Петля Каи"),
}
EDGES = (("yard","hall",3),("yard","cafe",3),("yard","stop",6),("stop","desk",4))
HARU = {"id":"haru","name":"Хару Ода","role":"Отвечает за общий ночлег"}
RIN = {"id":"rin","name":"Рин Асакура","role":"Закрывает ночную смену"}
KEN = {"id":"ken","name":"Кэн Эндо","role":"Принимает записи округа"}
OUTCOMES = {
    "deal": {
        "coop":"separate", "beds":2, "sleep":"cafe", "resource":"Разовый талон Рин на двоих", "next":"desk",
        "tie":"Хару перестаёт отдавать Рин общий список ночующих. Рин теперь ведёт свою очередь отдельно.",
        "result":"Рин отдаёт тебе два места в тёплой комнате «Отлива». Взамен ты весь первый час утренней смены развозишь её извещения. Общий ночлег закрывают; большинство соседей в эту комнату не попадает.",
        "morning":"Рин ждёт у окна бюро с твоим талоном. Разнесёшь извещения — отец сохранит место до полудня. Вернёшь талон — не будешь должен, но он должен будет уйти к восьми.",
        "follow":"Забрать маршрутный лист Рин", "final":"Кэн принимает талон Рин: в записи есть имя взрослого, который отвечает за твоё место. Он подтверждает личный проход, а Рин отдаёт маршрутный лист.",
        "reward":"Маршрутный лист Рин",
    },
    "neighbors": {
        "coop":"joint", "beds":6, "sleep":"hall", "resource":"Копия общего списка на шесть мест", "next":"hall",
        "tie":"Рин соглашается сверять ночной список с Хару и даёт ей свою подпись. Теперь они дежурят вместе.",
        "result":"Ты переворачиваешь стул под навесом: его хозяин ещё на смене. Шесть жильцов, которые уже дома, расписываются за себя, Хару — только за дежурство. Рин сверяет подписи и передаёт уведомление в бюро; Хару принимает дежурство. Они держат прачечную открытой на одну ночь для шести жильцов, включая тебя и отца. Утром нужен настоящий акт, иначе исключение не продлят.",
        "morning":"Хару держит общую дверь открытой и ждёт тебя у машин. Хару предлагает выдать подписанную копию для бюро. Если не брать её, дверь пока откроют по очереди, но следующую ночь никто не обещает.",
        "follow":"Забрать подписанную копию акта у Хару", "final":"Хару и Рин подписывают один экземпляр. Ты прячешь копию под куртку: теперь в бюро можно идти с доказательством, а не с пересказом.",
        "reward":"Подписанный акт ночного дежурства",
    },
    "timeout": {
        "coop":"conflict", "beds":3, "sleep":"cafe", "resource":"Записка на временное место у «Отлива»", "next":"cafe",
        "tie":"Хару и Рин спорят у закрытой двери. Рин оставляет свою очередь, а Хару договаривается с кухней без неё.",
        "result":"К десяти Хару закрывает прачечную по предписанию бюро. Хару сама договаривается с кухней: три человека с одеялами сидят у стены «Отлива». Отец среди них, тебе достаётся стул у двери. Остальные расходятся искать ночлег.",
        "morning":"Кухня открывается. Хару ещё здесь, но место у стены дают только до первой раздачи. Она может рассказать, куда ушли соседи; списка и подписи Рин у неё нет.",
        "follow":"Узнать у Хару, куда ушли соседи", "final":"Хару рисует два адреса на салфетке. Это не пропуск и не гарантированное место, но теперь есть кого искать после раздачи.",
        "reward":"Два адреса соседей на салфетке",
    },
}


ALTERNATE = {
    "deal":("Ты возвращаешь талон. Рин освобождает тебя от обхода и зовёт следующего в очереди. Отец может оставаться у стены только до восьми; личный доступ в бюро закрыт.",None),
    "neighbors":("Хару оставляет акт у себя. Прачечная пока доступна соседям по очереди; второго исключения на ночь нет. Без копии акта бюро тебя не пропустит.",None),
    "timeout":("Ты помогаешь Хару носить посуду. Хозяйка оставляет отцу место у тёплой стены до девяти. Найти соседей теперь придётся без адресов.","Талон кухни до 09:00"),
}


def enter(s, room):
    s.ghetto["room"] = room
    name, building, street = ROOMS[room]
    s.current_location = {**corridor.BASE, "place":" › ".join((street, building, name))}


def active(s):
    return bool(s.ghetto and s.ghetto["stage"] != "handoff")


def public_feed(s, now):
    """Publish the settled service result, not any child's household or names."""
    run = s.ghetto
    settled = run.get("settled_minute") if run else None
    if (not run or run["stage"] != "handoff" or not run.get("outcome")
            or type(settled) is not int or not 0 <= now - settled < 5 * corridor.DAY
            or not all(s.current_location.get(k) == corridor.BASE[k]
                       for k in ("planet", "city", "district"))):
        return []
    service = {
        "neighbors": "Общий ночлег в прачечной оставили на одну ночь",
        "deal": "Прачечная закрыта. У кухни принято разовое размещение по отдельной очереди",
        "timeout": "Прачечная закрыта. У кухни согласовано временное размещение",
    }[run["outcome"]]
    count = run["public_beds"]
    return [{"id": "ghetto:shelter:opening", "kind": "civic",
             "source": "Районная доска · Ночлег",
             "text": (f"Итог ночного решения (не текущая доступность). {service}. "
                      f"Мест по итогам ночного решения: {count}.")}]


def start(s, name, now):
    s.phase = "playing"
    s.character.update(name=name, age=12, origin=ORIGIN_ID,
                       origin_name="Ребёнок из гетто", preset_name="Житель Улицы Швов",
                       specialization_name="Ребёнок из гетто", specialization="", formative_years_name="",
                       preset_id="custom", credits=0)
    s.inventory = [{"id":"child_notebook","name":"Тетрадь со знакомыми именами","qty":1,"type":"misc"}]
    s.ghetto = dict(room="yard", stage="night", deadline=now+75, revision=0,
                    heard_rin=False, heard_haru=False, agreed_adult=False, outcome=None, journal=[], morning_choice=None)
    enter(s,"yard")
    return (
        "Тебе двенадцать. К десяти вечера надо найти два тёплых места: для себя и отца. "
        "Хару отвечает за ночлег в прачечной. Рин, диспетчер ночной смены, принесла предписание бюро о закрытии в 22:00. "
        "Отец ждёт во дворе под крышей. У тебя нет денег, печати или права спорить от имени дома. "
        "Зато ты знаешь, кого искать за бельевыми верёвками и кто ещё не вернулся со смены. "
        "Рин осталась у доски во дворе, Хару сейчас у машин."
    )


def clock(minutes):
    return f"{minutes % 1440 // 60:02d}:{minutes % 60:02d}"


def add_item(s, key, name):
    s.inventory.append({"id":"ghetto_"+key,"name":name,"qty":1,"type":"misc"})


def record(s, now, text):
    s.ghetto["journal"].append(f"{clock(now)} · {text}")


def settle(s, key, at):
    run = s.ghetto
    if run["outcome"] is not None:
        return
    outcome = OUTCOMES[key]
    stage = "handoff" if run["stage"]=="handoff" else "settled"
    run.update(outcome=key, stage=stage, public_beds=outcome["beds"], settled_minute=at,
               haru_rin=outcome["coop"])
    s.relationships["npc:haru:rin"] = {"people":["haru","rin"], "kind":outcome["coop"],
                                       "known_effect":outcome["tie"]}
    if stage=="handoff" and key=="timeout":
        notice = ("Хару закрыла прачечную по предписанию бюро. Она договорилась с «Отливом» "
                  "о трёх местах у тёплой стены; отец среди троих. Остальные ищут ночлег сами.")
        s.citylife["notice"] = notice
        record(s, at, notice)
    else:
        add_item(s, key, outcome["resource"])
        record(s, at, outcome["result"])
    record(s, at, outcome["tie"])


def advance(s, now):
    run = s.ghetto
    if not run or run["outcome"] is not None or now < run["deadline"]:
        return ""
    settle(s,"timeout",run["deadline"])
    run["revision"] += 1
    return OUTCOMES["timeout"]["result"] + " " + OUTCOMES["timeout"]["tie"]


def access(run, room):
    if room == "hall" and run["outcome"] in ("deal","timeout"):
        return "Дверь ночлега опечатана. Не ломай печать."
    if room == "desk" and (run["stage"] != "morning" or run["outcome"] == "timeout"):
        return "Бюро откроется утром; для входа нужен талон или акт."
    if room == "desk" and run["outcome"] == "deal" and run["morning_choice"] == "defer":
        return "Личный талон вернули Рин."
    if room == "desk" and run["outcome"] == "neighbors" and run["morning_choice"] != "follow":
        return "Сначала забери подписанный акт у Хару в прачечной."
    return ""


def options(s, now):
    run = s.ghetto
    place = run["room"]
    out = []
    def add(key, title, minutes, dest=None):
        out.append(dict(key=key,title=title,minutes=minutes,destination=dest,
                        label=f"{PREFIX}{title} · №{run['revision']}"))
    if run["stage"] == "night":
        remaining = max(0,run["deadline"]-now)
        if place == "yard" and not run["heard_rin"] and remaining >= 5:
            add("rin","Спросить Рин о ночлеге",5)
        if place == "hall" and not run["heard_haru"] and remaining >= 7:
            add("haru","Поговорить с Хару у машин",7)
        if place == "yard" and run["heard_rin"] and remaining > 12:
            add("deal","Взять два места за утренний обход",12)
        if place == "yard" and run["heard_haru"] and not run["agreed_adult"] and remaining > 9:
            add("agreement","Уточнить у Рин, кто может подписать дежурство",9)
        if place == "hall" and run["agreed_adult"] and remaining > 25:
            add("neighbors","Позвать соседей и собрать общий список",25)
        add("wait","Переждать до закрытия",remaining)
    elif run["stage"] == "settled":
        add("morning","Перейти к утру",((6*60+40)-now)%1440)
    elif not run["morning_choice"]:
        outcome = OUTCOMES[run["outcome"]]
        if place == outcome["next"]:
            add("follow",outcome["follow"],60 if run["outcome"]=="deal" else 8)
            choices = {
                "deal":("Вернуть талон и выйти из утреннего обхода",8),
                "neighbors":("Оставить акт в прачечной и не подавать в бюро",5),
                "timeout":("Помочь кухне за место отца до девяти",25),
            }
            alternate, cost = choices[run["outcome"]]
            add("defer",alternate,cost)
    for a,b,cost in EDGES:
        if place in (a,b):
            dest = b if place == a else a
            if not access(run,dest):
                add("move", "Идти: "+ROOMS[dest][0],cost,dest)
    if run["morning_choice"]:
        add("handoff","Продолжить в свободном районе",0)
    else:
        add("handoff","Оставить дело и идти дальше",0)
    return out


def view(e):
    s, now = e.state, e._campaign_minute()
    run = s.ghetto
    if not active(s):
        return None
    outcome = OUTCOMES.get(run["outcome"])
    night = run["stage"]=="night"
    place = run["room"]
    present = {"yard":[RIN],"hall":[HARU],"desk":[KEN]}.get(place,[]) if night else []
    if outcome and run["stage"]=="morning":
        npc = RIN if run["outcome"]=="deal" else HARU
        if place==outcome["next"]:
            present = [npc]
    if night:
        note = "Найди два тёплых места для себя и отца. Оба пути могут дать тёплое место: личная койка в «Отливе» у Рин или общий ночлег, если Хару и соседи возьмут дежурство."
        status = f"Дверь опечатают в 22:00 · осталось {max(0, run['deadline']-now)} мин."
    else:
        note = outcome["morning"] if run["stage"]=="morning" else outcome["result"]
        status = "Утро после ночлега" if run["stage"]=="morning" else "Ночь решена"
        if run["morning_choice"] == "follow":
            note = outcome["final"]
        elif run["morning_choice"] == "defer":
            note = ALTERNATE[run["outcome"]][0]
    return dict(
        title=TITLE if run["stage"]!="morning" else "Утро после закрытия",
        stage=run["stage"], status=status, note=note, deadline=clock(run["deadline"]),
        revision=run["revision"], actions=options(s,now), journal=run["journal"][:],
        location_id=place, present=present, relationship=outcome["tie"] if outcome else "",
        shelter_places=run.get("public_beds"), morning_choice=run["morning_choice"],
        destination=outcome["next"] if outcome and run["stage"]=="morning" and not run["morning_choice"] else None,
    )


def graph(e):
    s, now = e.state, e._campaign_minute()
    run = s.ghetto
    cur = run["room"]
    moves = {a["destination"]:{"label":a["label"],"minutes":a["minutes"]}
             for a in options(s,now) if a["destination"]}
    queue = [(0,cur,[])]
    routes = {}
    while queue:
        cost, node, steps = heappop(queue)
        if node in routes:
            continue
        routes[node] = {"minutes": cost, "steps": steps}
        for a,b,t in EDGES:
            if node in (a,b):
                dest=b if node==a else a
                if not access(run,dest) and dest not in routes:
                    heappush(queue,(cost+t,dest,steps+[dest]))
    return dict(current=cur, edges=EDGES, routes=routes,
                nodes=[dict(id=k,name=v[0],building=v[1],locked=bool(access(run,k)),
                            access_hint=access(run,k),move=moves.get(k)) for k,v in ROOMS.items()])


def route(e, text):
    s, now = e.state, e._campaign_minute()
    run = s.ghetto
    if not active(s):
        return None
    clean = text.casefold().strip(" .!?")
    opts = options(s,now)
    action = next((a for a in opts if a["label"]==text or a["title"].casefold()==clean),None)
    if not action and clean in ("подождать", "подождать до закрытия") and run["stage"]=="night":
        action = next(a for a in opts if a["key"]=="wait")
    if not action:
        return {"error":"Действие сейчас недоступно. Выбери ход под сценой или маршрут на карте.",
                "game_state":e._get_client_state()}
    key, minutes = action["key"], action["minutes"]
    run["revision"] += 1
    if key == "move":
        enter(s,action["destination"])
        detail = view(e)
        people = ", ".join(n["name"] for n in detail["present"])
        text = "Ты приходишь: "+ROOMS[run["room"]][0]+"."
        if people:
            text += " Здесь "+people+"."
    elif key == "rin":
        run["heard_rin"]=True
        text = "Рин показывает две свободные койки у кухни «Отлива». «Ночной пропуск могу провести по своему списку. Денег не надо: взамен разнесёшь мои извещения утром. За весь дом я отвечать не стану»."
        record(s,now+minutes,"У Рин есть два личных места. Плата — час утреннего обхода.")
    elif key == "haru":
        run["heard_haru"]=True
        text = "Хару складывает одеяла у машин. «Подпишусь за дежурство, но не за людей. Они сами решат, писать ли имена. Узнай у Рин во дворе, примет ли она такой список»."
        record(s,now+minutes,"Хару готова оставить общий ночлег, если жильцы сами подтвердят шесть мест.")
    elif key == "agreement":
        run["agreed_adult"]=True
        text = "Рин переворачивает лист с предписанием. «Кэн утром спросит, кто из взрослых отвечает. Если Хару подпишет дежурство, а жильцы распишутся только за себя, передам уведомление. По такому акту Хару имеет право оставить дверь открытой». Возвращайся к Хару."
        record(s,now+minutes,"Рин признаёт дежурство Хару, если жильцы сами подпишут свой список.")
    elif key in ("deal","neighbors"):
        settle(s,key,now+minutes)
        text = OUTCOMES[key]["result"]+" "+OUTCOMES[key]["tie"]
    elif key=="wait":
        text = "Ты ждёшь, пока часы на стене пробьют десять."
    elif key=="morning":
        result = OUTCOMES[run["outcome"]]
        enter(s,result["sleep"])
        run["stage"]="morning"
        text = result["morning"]
        record(s,now+minutes,text)
    elif key=="handoff":
        run["stage"]="handoff"
        if run["outcome"] is None:
            text = ("Ты не берёшь дело ночлега на себя. В 22:00 соседи решат его сами; "
                    "узнаешь итог из районного журнала. Ты можешь заниматься своими делами.")
            record(s,now,"Герой ушёл. Вопрос ночлега остаётся открыт до 22:00.")
        else:
            text = ("Ты выходишь в свободный район. История ночлега осталась в журнале; "
                    "мир продолжает жить. Введи свой следующий ход или открой карту.")
    else:
        result = OUTCOMES[run["outcome"]]
        run["morning_choice"]=key
        if key=="follow":
            add_item(s,"morning",result["reward"])
            text=result["final"]
            if run["outcome"]=="deal":
                text += " Ты разносишь извещения. Отец остаётся у тёплой стены до полудня."
        else:
            text, reward = ALTERNATE[run["outcome"]]
            if run["outcome"]=="deal":
                # The receipt is surrendered as part of the declared choice.
                s.inventory = [i for i in s.inventory if i.get("id")!="ghetto_deal"]
                enter(s,"stop")
            if reward:
                add_item(s,"morning",reward)
        record(s,now+minutes,text)
    s.conversation_history.append({"role":"user","content":action["title"]})
    expired = advance(s,now+minutes)
    if expired:
        text += "\n\n"+expired
    e._finalize_player_action(action["title"], {"narrative":text,"state_changes":{"_custom_time":minutes}})
    if minutes:
        e._tick_world()
    return {"narrative":text,"game_state":e._get_client_state()}
