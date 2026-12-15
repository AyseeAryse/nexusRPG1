"""Consequences of the school case: one reference unit, two legitimate uses."""

from . import corridor

TITLE = "Последнее окно"
READ_SCHOOL = "Проверить независимый образец у Саэ"
READ_CLINIC = "Забрать пустой калибратор у Дзюна"
READ_STOCK = "Найти технический дубликат на весовой"
KEEP = "Оставить калибратор школе"
SEND = "Предложить Рин технический образец"
SEE_CLASS = "Зайти на занятие с калибратором"
SEE_DOCK = "Проверить акт передачи образца"

SOURCE = {
    "private": ("school", READ_SCHOOL, 15, "Класс акустики",
                "На записях независимого замера слышен только щелчок. Саэ показывает сам калибратор: прибор можно отправить отдельно от школьной записи."),
    "share": ("porch", READ_CLINIC, 20, "Приёмная",
              "Дзюн снимает со стенда калибратор и показывает пустое гнездо накопителя. Закрытое занятие кончилось; учебную копию вернули Ито, а прибор уже не содержит голоса."),
    "fallback": ("depot", READ_STOCK, 35, "Весовая",
                 "Кооператив достал технический дубликат: серийный номер затёрт, но Дзюн подтвердил метку мастерской на корпусе. Внутри нет носителя с записью."),
}
OUTCOME = {
    "school": "Калибратор оставили вечерней школе. Дзюн проведёт занятие для ночной группы. В порт в этот рейс экземпляр не уйдёт.",
    "port": "Рин приняла рекомендацию. Диспетчерская смена возьмёт пустой прибор в передачу следующему перевозчику; в классе временно останется макет.",
    "hold": "Окно закрыто. Рин не включила неподтверждённый прибор в ведомость; Саэ оставила его школе без обещания перевозчику.",
}
VERBS = (KEEP, SEND, SEE_CLASS, SEE_DOCK, *(item[1] for item in SOURCE.values()))


def plan(parent):
    choice = parent.get("choice")
    if choice in ("private", "share"):
        return choice, max(7, parent["ready"] + 1)
    if choice in ("pass", "missed"):
        return "fallback", 10
    return None


def _record(run, text):
    corridor.record(run, f"{TITLE} · {text}")


def _finish(run, job):
    if job["outcome"] == "port":
        job["custody"] = "carrier"
        job["lesson"] = "mockup"
        _record(run, "Диспетчерская смена передала калибратор перевозчику. Лунной приёмки ещё нет; класс провёл занятие на макете.")
    else:
        job["custody"] = "school"
        job["lesson"] = "reference"
        _record(run, "Саэ и Дзюн провели занятие с калибратором. Прибор остался в классе; грузовую отметку никто не оформлял.")


def advance(run, parent, day):
    selected = plan(parent)
    if not selected or day < selected[1]:
        return False
    source, start = selected
    job = parent.get("dispatch")
    changed = False
    if not job:
        job = parent["dispatch"] = {
            "source": source, "due": start + 2, "checked": False, "outcome": None,
            "custody": "workshop", "lesson": "pending", "due_follow": None, "seen": False,
        }
        changed = True
    if not job["outcome"] and day >= job["due"]:
        job["outcome"] = "hold"
        job["due_follow"] = job["due"] + 1
        _record(run, OUTCOME["hold"])
        changed = True
    if job["due_follow"] is not None and day >= job["due_follow"] and job["lesson"] == "pending":
        _finish(run, job)
        changed = True
    return changed


def view(parent):
    job = parent.get("dispatch")
    if not job:
        return None
    outcome = job["outcome"]
    if job["lesson"] == "mockup":
        note = ("Рин передала прибор перевозчику; прибытие ещё не подтверждено. "
                "Класс прошёл на макете. ")
        note += "Ты проверил акт передачи." if job["seen"] else "Акт передачи можно забрать у Рин."
        places = [] if job["seen"] else ["Окно перевозчика"]
    elif job["lesson"] == "reference":
        note = "Саэ и Дзюн провели занятие на настоящем калибраторе. Прибор остался в школе."
        places = [] if job["seen"] else ["Класс акустики"]
    elif outcome:
        note, places = OUTCOME[outcome], []
    elif job["checked"]:
        note = ("Прибор проверен: в порту его могут принять в следующую передачу, "
                "но ночной группе тогда достанется макет. Если оставить прибор Саэ, "
                "группа поработает на настоящем, а рейс уйдёт без него.")
        places = ["Класс акустики", "Окно перевозчика"]
    else:
        note = f"У Рин осталось одно окно. До {job['due']}-го утра подтверди, какой прибор можно отдать. Записи пациентов не участвуют."
        places = [SOURCE[job["source"]][3]]
    return {"title": TITLE, "note": note, "destinations": places, "outcome": outcome,
            "custody": job["custody"], "lesson": job["lesson"], "seen": job["seen"]}


def actions(parent, room, day, minutes_left):
    job = parent.get("dispatch")
    if not job:
        return []
    if job["outcome"]:
        if job["seen"]:
            return []
        if job["lesson"] == "reference" and room == "school":
            return [(SEE_CLASS, 20)]
        if job["lesson"] == "mockup" and room == "gate":
            return [(SEE_DOCK, 10)]
        return []
    if not job["checked"]:
        loc, verb, mins, *_ = SOURCE[job["source"]]
        choices = [(verb, mins)] if room == loc else []
    else:
        choices = {"school": [(KEEP, 20)], "gate": [(SEND, 25)]}.get(room, [])
    remaining = (job["due"] - day - 1) * corridor.DAY + minutes_left
    return [(verb, minutes) for verb, minutes in choices if minutes < remaining]


def apply(run, parent, verb, day):
    job = parent["dispatch"]
    if verb in (KEEP, SEND):
        job["outcome"] = "school" if verb == KEEP else "port"
        job["custody"] = "school" if verb == KEEP else "dispatch"
        job["due_follow"] = day + 1
        text = OUTCOME[job["outcome"]]
    elif verb in (SEE_CLASS, SEE_DOCK):
        job["seen"] = True
        text = (
            "Дзюн не подсказывает группе, где искать люфт. Ждёт, пока ученица ночной смены сама повернёт корпус и покажет щель. Саэ зачеркивает в плане слово «лекция»: сегодня группа разобралась руками."
            if verb == SEE_CLASS else
            "На акте две строки: «сдан перевозчику» заполнена, «принят лунной сменой» пуста. Рин отгибает край: «Отправить — наш кусок работы. Кто примет там, мы ещё не знаем»."
        )
    else:
        job["checked"] = True
        text = SOURCE[job["source"]][4]
    _record(run, text)
    return text
