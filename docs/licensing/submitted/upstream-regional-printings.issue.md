Before I port another piece of my fork, a design question about localized catalogs.

In the German catalog, printings mostly carry English codes. `catalog_auto._listed_by_yugipedia` only completes a regional code where the catalog already has it ("it never brings new ones in"), so `LD10-DE019` (*Vulkanischer Soldat*) and similar German printings never show up, even though the TCG-DE set lists from Yugipedia are already downloaded. YGOPRODeck's German data also has fewer cards than exist in German: about 11,600, while YAML Yugi lists 14,220 cards with a German name and 35,151 German printings.

My fork fills this from YAML Yugi's aggregated data. Its maintainer confirmed that downstream clients may use it (DawnbrandBots/yaml-yugi#450). On the fork's data this took German from 11,611 to 14,156 cards and from 39,906 to 80,626 printings. But YAML Yugi's regional lists come mostly from Yugipedia, so it wouldn't be an independent second voice for your two-of-three rule.

So, before writing a PR: do you want new regional printings and the missing localized cards in the catalog at all? If yes, which would you prefer?

1. Let the planner bring in regional codes from the Yugipedia lists it already has (with whatever extra check you'd want), and leave YAML Yugi out.
2. Add YAML Yugi as an opt-in source for localized names, texts and regional printings, going through the normal planning, review and undo.
3. Neither: it stays in my fork.

Any of these is fine with me; I'd just rather not send a large PR that works against a rule you set on purpose.
