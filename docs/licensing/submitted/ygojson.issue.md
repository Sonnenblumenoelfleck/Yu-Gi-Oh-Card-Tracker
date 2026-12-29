Hello,

I maintain a fork of OpenYuGi, an MIT-licensed, self-hosted Yu-Gi-Oh! collection tracker:
https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker
(original project: https://github.com/DJ-Cat-N-Cheese/Yu-Gi-Oh-Card-Tracker).

The fork uses the release asset `individual.zip` to know which cards were released in which region on which day,
so that decks can be built and checked for older formats. Before offering this to the original project, I would
like to ask whether that is fine with you. This is a non-commercial, open-source use and a separate question from
#11.

**What the software does**

- Each OpenYuGi server downloads
  `https://github.com/iconmaster5326/YGOJSON/releases/download/v1/individual.zip` itself, with a User-Agent naming
  the project. It does so automatically once, when the server first builds its indexes, and again whenever an
  administrator rebuilds them. The download is currently not conditional.
- The archive is streamed once and reduced to release facts, and then deleted. Per set and locale, the facts are the
  set-code prefix, release date, language and printed cards (password and number suffix), plus set names,
  distribution and formats. Card texts are not kept. The facts are combined with YGOPRODeck's set list into an index
  of which cards were released where and when.
- An OpenYuGi server is a web application with accounts, used in a browser. Each owner decides whether their server
  is used only privately or is reachable from the internet; the software allows both.
- The people with an account on a server see release dates, regional set codes and the card pools of past days. They
  can also read them through the server's REST API (`/api/v1/editions`). There are no MCP tools for this, and it is
  not shown to duel guests.
- Server backups leave the extract and the index out; they are rebuilt.
- The project does not include the archive or the extract in its repository, releases or images, and does not run a
  server that offers them.
- Code: https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker/blob/release/2026-12-complete/src/services/history/sources.py

**Questions**

1. May an MIT-licensed, self-hosted application download, cache and process the data this way, and show what it
   derives from it to the people with an account on each server, including through its API?
2. Does it make a difference to you whether a server is reachable from the internet?
3. Is YGOJSON's MIT licence meant to cover the generated data as well, and which attribution would you like?
4. Would you prefer a minimum interval between downloads, or a check of the release's ETag first?

I understand that parts of the data come from Yugipedia (CC BY-SA), YGOPRODeck and YAML Yugi, and that card data
belongs to Konami. I am only asking about your own work. If you would rather it were not used this way, I will keep
it out of the original project.

Thank you for YGOJSON.
