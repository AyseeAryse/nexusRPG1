from src.content import origin_context


def test_lenses_combine_existing_lifepath_without_authoring_a_fixed_quest():
    char = {"origin":"ORIGIN_EARTH_CORP_HEIR", "formative_years":"FY_GIFTED_PROGRAM",
            "specialization":"SPEC_PILOT", "age":23, "credits":11}
    before = char.copy()
    assert origin_context.lenses(char) == (origin_context.HEIR, origin_context.STUDENT, origin_context.SHIP)
    prompt = "\n".join(origin_context.prompt(char))
    assert "не обязательная миссия" in prompt
    assert "не даёт корабль" in prompt
    assert "деньги траста" in prompt
    assert char == before


def test_slum_origin_by_itself_does_not_override_age_or_force_shelter():
    assert origin_context.lenses({"origin":"ORIGIN_EARTH_SLUMS", "age":29}) == (origin_context.STREET,)
    assert origin_context.lenses({"origin":"ORIGIN_EARTH_SLUMS", "age":12}) == (origin_context.CHILD,)
    assert "ночлеж" not in "\n".join(origin_context.prompt({"origin":"ORIGIN_EARTH_SLUMS", "age":12}))
    assert origin_context.lenses({"origin":"ORIGIN_EARTH_GHETTO_CHILD","age":12}) == (origin_context.CHILD,)
    assert origin_context.prompt({"origin":"ORIGIN_LUNA_RESIDENT"}) == []
