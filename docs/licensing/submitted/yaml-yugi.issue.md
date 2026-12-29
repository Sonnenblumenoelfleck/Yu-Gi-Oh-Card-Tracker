Hello,

I maintain a fork of OpenYuGi, an MIT-licensed, self-hosted Yu-Gi-Oh! collection tracker:
https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker
(original project: https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker).

I read your answer in #436: the data under `/data` and on GitHub Pages is aggregated data, not part of the
AGPL-licensed pipeline code, and it may be used, which is preferable to hammering the wiki. That answer was given to
another project, so I would rather not assume it covers ours. Could you confirm that it also covers the use below,
before I offer this to the original project?

**What the software does with `cards.json`**

- Each OpenYuGi server downloads `https://dawnbrandbots.github.io/yaml-yugi/cards.json` itself. It uses conditional
  requests (ETag / Last-Modified) and a User-Agent naming the project. It does this once a day by default, and the
  server's owner can switch it off.
- The server keeps the file and a reduced extract locally: ids, names, card and pendulum texts in the supported
  languages, card properties and printings per region. It merges the extract into its own card databases.
- An OpenYuGi server is a web application with accounts, used in a browser. Each owner decides whether their server
  is used only privately or is reachable from the internet; the software allows both, including optional open
  registration.
- The people with an account on a server see names, texts and printings in their language. They can also read them
  through the server's REST API, and through an optional MCP server for AI assistants that uses that API. One API
  route returns the texts of the whole catalog in one language, because the web app loads them that way.
- In multiplayer duels, both players see the names and texts of the cards in play. That includes a guest without an
  account who joined through a room's link.
- An administrator's backup of a server contains its merged card databases. It stays with that owner.
- The project does not include the dataset in its repository, releases or images, and does not run a server that
  offers it.
- Code: https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/multisource/yaml_yugi.py

**Questions**

1. Is this use fine with you, and does the answer in #436 apply to it?
2. Does it make a difference to you whether a server is reachable from the internet, for example with open
   registration?
3. Would you like attribution, and if so, where (about page, settings, documentation)?

I understand that the card text belongs to Studio Dice/SHUEISHA, TV TOKYO and KONAMI, that you cannot speak for them,
that accuracy is not guaranteed, and that request quotas are GitHub's. I am only asking about your part. If you would
rather the data were not used this way, I will keep it out of the original project.

Thank you for YAML Yugi.
