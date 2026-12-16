"""Opening affordances for NEXUS characters, not a fixed quest itinerary.

This module only describes possible hooks to the GM. It never grants access,
moves time, spends anything, fills a missing fact, or chooses an outcome.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Lens:
    title: str
    genres: str
    tones: str
    leverage: str
    boundary: str


STREET = Lens("Нижние уровни", "городское выживание, драма сообщества",
              "тёплый, жёсткий, настороженный",
              "ищи уже показанных соседей, места ожидания и повседневные связи",
              "происхождение не делает героя ребёнком и не означает, что у него нет дома")
CHILD = Lens("Детство в нижних кварталах", "драма взросления, городской быт",
             "человечный, тревожный",
             "подхватывай помощь знакомых, доступные встречи и безопасные места",
             "герой говорит за себя; его ночлег не покупается послушанием или доступом к взрослым полномочиям")
STUDENT = Lens("Учебная среда", "академическая драма, исследование",
               "обнадёживающий, тревожный детектив",
               "используй уже знакомых наставников, учебные материалы и взаимопомощь",
               "запись об учёбе в прошлом не даёт действующий пропуск или место в группе")
MECH = Lens("Оператор меха", "техническое приключение, ответственность за смену",
            "авантюрный, серьёзный",
            "связывай задачи с фактически доступной машиной, нарядом, состоянием пути и сменой",
            "специализация сама по себе не даёт мех, допуск, право включать бой или закрывать улицу")
SHIP = Lens("Пилот", "приключение, драма экипажа",
            "авантюрный, напряжённый",
            "ищи известных членов экипажа, подтверждённые окна и обязательства наземных служб",
            "профессия не даёт корабль; бронь, отправление и фактическое прибытие различаются")
MILITARY = Lens("Военный", "драма командования, конфликт полномочий",
                "сдержанный, горько-ироничный",
                "связывай приказ с тем, кто его дал, и уже известными людьми обеих сторон",
                "служба или семейное прошлое не даёт действующий приказ и не отменяет гражданский надзор")
MAGNATE = Lens("Технологический магнат", "корпоративная стратегия",
               "холодный расчёт, сатира",
               "ищи реальные доли, контракты и подтверждённые рычаги; отделяй личный кошелёк от ресурсов компании",
               "богатство и репутация не создают безлимитный бюджет или право командовать независимыми службами")
HEIR = Lens("Наследник", "семейная драма, политический триллер",
            "камерный, холодный",
            "показывай, кто готов поговорить из-за фамилии и кто может дать ограниченный мандат",
            "фамилия не даёт подпись, место в совете или деньги траста по умолчанию")


MAGNATE_ORIGINS = ("ORIGIN_UNIQUE_MAGNATE", "ORIGIN_EARTH_TECH_MOGUL")


def is_magnate(character):
    return character.get("origin") in MAGNATE_ORIGINS


def lenses(character):
    """An origin, formative year and current specialty can contribute independently."""
    if not isinstance(character, dict):
        return ()
    origin, formative, spec = (character.get(k) for k in ("origin", "formative_years", "specialization"))
    selected = []
    if origin == "ORIGIN_EARTH_GHETTO_CHILD":
        selected.append(CHILD)
    elif origin == "ORIGIN_EARTH_SLUMS":
        age = character.get("age")
        selected.append(CHILD if isinstance(age, int) and 0 < age < 16 else STREET)
    elif origin in ("ORIGIN_EARTH_CORP_HEIR", "ORIGIN_EARTH_ELITE"):
        selected.append(HEIR)
    elif is_magnate(character):
        selected.append(MAGNATE)
    if formative == "FY_GIFTED_PROGRAM":
        selected.append(STUDENT)
    profession = {"SPEC_PILOT": SHIP, "SPEC_MECH_OPERATOR": MECH, "SPEC_SOLDIER": MILITARY}
    if isinstance(spec, str) and spec in profession:
        selected.append(profession[spec])
    return tuple(selected)


def prompt(character):
    """Only non-binding presentation and reasoning constraints enter the prompt."""
    profile = lenses(character)
    if not profile:
        return []
    lines = ["## ВОЗМОЖНЫЕ ЗАЦЕПКИ БИОГРАФИИ",
             "Это призма героя, не обязательная миссия и не список фактов об окружающем мире. "
             "Следуй заявленной цели игрока. Предлагай зацепку, только если видимая ситуация, "
             "место и источники её подтверждают. Без игрока организации и люди продолжают свои дела. "
             "Жанр задаёт тип конфликта, тон меняет подачу, но не результат и состояние."]
    lines.extend(f"{p.title}: {p.genres}; тон: {p.tones}. В сцене: {p.leverage}. Граница: {p.boundary}."
                 for p in profile)
    return lines
