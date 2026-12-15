"""Optional GM framing, separated from the verified record of the shipment."""

import json
import re

from . import district_incidents, lunar_filters, supply

# No caption can add a participant, guarantee a shipment, charge or change time.
FRAMING = {
    "plain": "На экране сверки новый лист. На нём только отметки о том, что уже произошло.",
    "noir": "В свете дисплея дата сверки кажется ярче всего остального.",
    "work": "Взгляд невольно цепляется за строки «Остаток» и «Выдано»: от них зависит смена.",
}
READ = {
    "посмотреть сводку поставок", "прочитать сводку поставок", "что с поставкой",
    "что с поставками", "поставка уже пришла", "пришла ли поставка", "приняли ли поставку",
    "поставку уже приняли", "уже приняли поставку", "сколько партий на складе",
}
SCENE = {"сцена у доски поставок", "опиши сцену у доски поставок"}
# Match follow-up phrasing without capturing complex player commands.
STATUS = re.compile(r"(?:поставка|поставку|партию|груз) (?:уже )?(?:приняли|доставили|приш[её]л|пришла)")


def mode(text):
    plain = district_incidents.clean(text)
    plain = plain.removesuffix(" или еще нет").rstrip(" ,")
    if plain in SCENE:
        return "scene"
    if plain in lunar_filters.QUESTIONS:
        return "lunar"
    if plain == "сцена у доски фильтров":
        return "lunar_scene"
    if plain in READ or STATUS.fullmatch(plain):
        return "read"
    return None


def framing_prompt(e, result):
    c = e.state.character
    # No inventory, budgets, names, chat history or geography outside this board.
    # The narrator receives the outcome type, not a pile of unrelated numbers.
    theme = {"delay": "задержка", "delivery": "приёмка", "inventory": "обычная сверка"}[result]
    return (
        "Ты выбираешь интонацию короткой сцены у доски в RPG. "
        'Верни строго JSON {"angle":"plain"}, {"angle":"noir"} или {"angle":"work"}. '
        "Без дополнительных ключей или текста. plain — спокойная, noir — атмосферная, work — рабочая.\n"
        f"К чему отнести кадр: {theme}. "
        f"Происхождение: {str(c.get('origin_name', ''))[:80]}. "
        f"Специализация: {str(c.get('specialization_name', ''))[:80]}."
    )


def framing(e, result):
    if getattr(e.ai, "_connected", False) is not True:
        return FRAMING["plain"]
    try:
        raw = e.ai.generate(
            system_prompt=framing_prompt(e, result),
            messages=[{"role": "user", "content": "Выбери интонацию сцены."}],
            max_tokens=22, temperature=0.2, timeout=8,
        )
        answer = json.loads(raw)
        if (isinstance(answer, dict) and set(answer) == {"angle"}
                and isinstance(answer["angle"], str) and answer["angle"] in FRAMING):
            return FRAMING[answer["angle"]]
    except (ValueError, TypeError, TimeoutError, ConnectionError):
        pass
    return FRAMING["plain"]


def read(e, requested):
    s = e.state
    if requested.startswith("lunar") or lunar_filters.visible(s):
        cols = lunar_filters.view(s)
        if not cols:
            return "Эта сводка доступна в Южнополярной колонии."
        latest = cols["reports"][-1] if cols["reports"] else None
        if not latest:
            return cols["text"]
        text = latest["source"] + " · " + latest["text"] + " " + cols["text"]
        return (framing(e, latest["kind"]) + "\n\n" + text
                if requested in ("lunar_scene", "scene") else text)
    reports = supply.feed(s)
    if not reports:
        return ("Первая хозяйственная сводка появится после сверки."
                if supply.local(s) else "Здесь нет местной доски поставок.")
    entry = reports[-1]
    text = entry["source"] + " · " + entry["text"]
    # A shipment that arrived can be entirely consumed before retail opens.
    # Put the live count after the snapshot, rather than rewriting the facts.
    text += f" Сейчас на складе: {supply.lots(s.orbit['stock'])}."
    if requested == "scene":
        return framing(e, entry["kind"]) + "\n\n" + text
    return text
