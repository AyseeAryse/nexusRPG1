# Desktop UI: «Фильтры не пришли»

This layout is for the opt-in closed MVP. Older game modes keep their controls.

- **Сцена** is the running narrative. Numbered actions work by click or digit (when not editing text); where known, the cost is shown before the action. The ordinary text input and optional model guidance do not replace game-engine validation.
- **Карта** is an interactive district floor schematic derived from the actual corridor graph. A route shows the time to the selected room; clicking the action executes the next legal step only, so route access is reconciled with the engine after each move.
- **Журнал** shows the shipment's status and actual recorded district events. **Персонаж** lets the player pick a portrait solely for display, scoped to that character name/role in this browser. **Инвентарь** separates possessions from district documents.
- **Trading** is available via the proprietor at the dining room and the clerk at the return cooperative, in working hours. Their small assortment uses the actual district stock/price and the purchase changes credits, inventory and journal. It survives a save/load. There is no shared MVP shop screen and no MVP reselling. The quota on the separate action to donate to district stock is unchanged.
- **Art** (static/artwork/manifest.json, version 1) uses canonical IDs exposed by the engine. Relative paths stay inside the artwork directory. Location images fall back to the default if the late illustration is unavailable. Nearby portrait chips use only canonically present named NPCs. Unnamed proprietors remain unillustrated rather than borrowing a named NPC's portrait. All art is optional and cosmetic.
