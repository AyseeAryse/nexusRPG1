"""Crafting consumes inventory units after a valid roll and supports old stacks."""
from unittest.mock import Mock

import pytest

from src.systems.game_systems import CraftingSystem


@pytest.mark.parametrize("success", [True, False])
def test_craft_only_spends_required_units(success):
    recipe = CraftingSystem.get_recipes()[0]
    inventory = [{"name": mat["name"], "qty": mat["qty"] + 1} for mat in recipe["materials"]]
    dice = Mock()
    dice.skill_check.side_effect = lambda skill, intelligence, difficulty: {"success": success}
    result = CraftingSystem.craft(recipe["id"], inventory, {}, dice)
    assert result["success"] is success
    dice.skill_check.assert_called_once_with(0, 5, recipe["difficulty"])
    assert all(stack["qty"] == 1 for stack in inventory)
    assert len(inventory) == len(recipe["materials"]) + int(success)


def test_craft_keeps_materials_on_invalid_recipe_and_failed_roll_call():
    recipe = CraftingSystem.get_recipes()[0]
    stock = [{"name": mat["name"]} for mat in recipe["materials"] for _ in range(mat["qty"])]
    inventory = list(stock)
    dice = Mock()
    assert CraftingSystem.craft("missing", inventory, {}, dice)["reason"] == "Рецепт не найден"
    dice.skill_check.assert_not_called()
    dice.skill_check.side_effect = RuntimeError("Roll unavailable")
    with pytest.raises(RuntimeError):
        CraftingSystem.craft(recipe["id"], inventory, {}, dice)
    assert inventory == stock
