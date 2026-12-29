# How we research a licensing question

The YAML Yugi maintainer pointed out that our question had been answered in the project's README for years (issue #450). To
avoid asking other developers what they have already answered, every licensing question goes through these steps
**before** anyone is contacted. The evidence found, and its scope, goes into [Request-log.md](Request-log.md) or the
data-source documentation, with links and the date it was checked.

## 1. Read what already exists

For the resource and for every source it draws on:

- README files, in the repository root and in subfolders that a README points to;
- `LICENSE`, `COPYING` and `NOTICE` files, in the root and in every folder (submodules included);
- project documentation, wiki and FAQ;
- the official website, its terms of service, disclaimer and privacy pages;
- API documentation: authentication, rate limits, caching guidance, attribution, permitted uses;
- GitHub issues, **open and closed**, searched for: licence, license, permission, copyright, redistribute,
  attribution, terms, commercial, data;
- GitHub discussions, if enabled;
- earlier statements of the maintainers, including answers given to other people.

## 2. Separate the layers

Write down, for each, what the evidence says, and quote it:

| Layer | Question |
| --- | --- |
| Source-code licence | Do we run, copy or link their code? (Usually not: we read data.) |
| Generated-data licence | Does the code licence cover the data? Is there a separate data licence? |
| Database rights | Is the data a compilation whose maker has rights of its own? |
| API usage conditions | Keys, rate limits, permitted clients, terms. |
| Downloading and caching | Is automated fetching invited or described? Recommended intervals? |
| Attribution | Required, appreciated or not mentioned? Wording and limits (no endorsement)? |
| Third-party content | Card texts and artwork (Konami), Yugipedia (CC BY-SA), marketplaces' data. |
| Redistribution | Passing the dataset on, as a whole or in large parts. |
| Public servers | Does anything change when an installation is reachable from the internet? |
| Network use | AGPL §13 and similar obligations. |

## 3. Decide

- **Clearly answered by existing documentation:** record the quotes, the links and the scope. **Do not** open a
  request. Implement any condition (for example attribution).
- **Answered in part:** record what is answered. Ask only about the rest, in a short message that says what was
  already found.
- **Not answered:** say precisely what is missing, and ask only that.

Ambiguity, a missing licence file, or silence is **never** permission. An answer given to someone else is context;
it counts for us only if it states that it applies generally (as YAML Yugi's maintainer did in #450) or the
maintainer confirms it for our use.

## 4. Communicate like a developer

Short, natural messages from one developer to another. No repetition of what the maintainer already wrote, no long
formal requests, no excessive thanks or apologies. If we missed something that was documented, say so briefly and
narrow or close the request. Respect the channel the project asks for (for example Project Ignis: Discord, not GitHub
issues).
