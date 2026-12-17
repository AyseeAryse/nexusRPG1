"""Rules for the child's role when the narrated chapter hands over to free play."""


def supervised_child(state):
    return bool(state.ghetto and state.character.get("age", 12) < 18)


def personal_document(item):
    ident = item.get("id", "")
    return ident == "child_notebook" or (isinstance(ident, str) and ident.startswith("ghetto_"))


CUSTODY_MESSAGE = "Личные записи и документы ночлега не принимают в скупку."
WORK_MESSAGE = "Можно узнать новости района и знакомиться с соседями. Рабочий договор оформляет взрослый."
