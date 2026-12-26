# Development roadmap and handover

Kept up to date with every checkpoint. Order (owner's brief of 24 December 2026): React migration → secure
multi-user support → per-user persistence and backups → multi-user resource efficiency → sharing and social features
→ later phases (memory and scanner isolation, strategic duel AI, simulation, …).

## Current milestone

State of 25 December 2026. Branches and pull requests in the fork (nothing goes upstream without the owner's decision):

| Branch | PR | Base | State |
| --- | --- | --- | --- |
| `release/2026-12-upstream-merge` (local `merge/upstream-2026-12-23`) | #1 | `main` | React release; head 1d6271a9; CI fixes for narrow screens, WebKit, timing; Advisor empty deck; scanner without OpenCV |
| `feature/multi-user-support` | #2 (draft) | the release branch | accounts, isolation, scanner per account, personal prices, admin backups, deletion; head 23a252be |
| `feature/user-sharing-and-social` | (local; draft PR into the multi-user branch once its checks pass) | the multi-user branch | friends, blocking, notifications, duel invitations, deck and collection sharing, trading; audit |

How changes are checked before a push (since 25 December): ruff, the contract and security tests, the full pytest
suite (`--basetemp` on the disk: the scanner tests need 18 GB), and the whole browser suite in all four projects of
GitHub (Chromium and WebKit, 390 and 1440 px). WebKit runs in the Playwright container (`pw-webkit`,
`PW_TEST_CONNECT_WS_ENDPOINT=ws://127.0.0.1:3123/`), as it cannot run on the development machine; script
`scratchpad/ci_local.sh`. GitHub's workflows run only for pull requests into `main`: PR #2 and later ones are started by
`gh workflow run ... --ref <branch>`.

Open (under investigation, not dismissed):
- `app/live.spec.ts:12` failed in full runs of the multi-user branch only: a page whose own change was answered before
  it heard of a change made just before loaded the collection again; the news reached it late because every live
  channel looked up every session's account (fixed in c1262cbe). Since then it passed in the full local runs of all
  four projects and on GitHub; it also failed once on upstream's own code (upstream PR #743, WebKit 390, a change
  that touches neither collections nor the live channel), so part of it is the test's timing on loaded runners.
- WebKit, once each on the release branch and not on upstream so far: `money/orders.spec.ts:35` (an import's save
  answered 409, the plan's base changed while parallel tests ran) and `sealed/more.spec.ts:70`; neither repeats alone,
  in repetition or under parallel load. `system/updates.spec.ts:199` fails in WebKit on upstream too.
- WebKit on GitHub, once each, not repeatable locally (25 of 25 and 20 of 20): `decks/undo.spec.ts:231` (the folder
  button was clicked, the trace shows the click done and the button still `aria-expanded="false"`, no menu; upstream
  code in this area is unchanged), `system/standsStill.spec.ts:13` ("Page crashed": the browser itself; the same
  test failed on upstream's own CI), `cards/open-gone.spec.ts:236` (a held live message did not arrive within 5 s;
  the same file failed on upstream's own CI). One job ran out of its 30 minutes because installing WebKit's system
  packages took 28 of them on that runner.

Comparison on GitHub (25 December, the same runners and workflow, three runs each; branches `ci/upstream-baseline*`
hold upstream's main unchanged, `ci/release-*` the release branch): unchanged upstream was green in none of three
runs (4 failed tests: `app/wayBack.spec.ts:81`; `app/signIn.spec.ts:96` and `cards/whole.spec.ts:215`;
`app/standsStill.spec.ts:12`), the release branch in none of three (6: `add/add.spec.ts:820`, `app/wayBack.spec.ts:81`,
`system/standsStill.spec.ts:13`; `decks/undo.spec.ts:221`; `import/import.spec.ts:565`, `sets/sets.spec.ts:151`). A
different test fails each time, also without any change of ours; none of them fails locally in all four projects.
Tests whose cause could be found were fixed here and offered upstream (#742); the others stay listed above. Locally,
before every push, the full suite runs in all four projects.

Upstream contributions opened: #742 (scan session without OpenCV, missing imports, four browser tests that depended
on timing) and #743 (file-based update jobs in a child process). Both are the owner's to decide on.

Next steps, in order: the full local CI of the multi-user branch, then push and GitHub checks; merge the multi-user
branch into the social branch, its full local CI, publish it as a draft PR into the multi-user branch; upstream
contribution `contrib/job-child-processes` (full test run under way); then the roadmap phases A (memory and I/O), B
(strategic duel AI), C (simulation-driven generator), D (historical formats), E (REST and MCP), F (mobile and scanner).

## Done

| Milestone | Result | Where |
| --- | --- | --- |
| A – React migration | every fork function on the original project's React app; tested; published | branch `release/2026-12-upstream-merge` (`4c9aba30`), tag `checkpoint-react-release-2026-12`, PR #1 into the fork's `main` (open, for review); notes in [Release-2026-12-upstream-merge](Release-2026-12-upstream-merge.md) |

## Test commands

```bash
python -m pytest tests/                       # from a clean checkout; OPENYUGI_DUEL_DIR for the engine tests
cd web && npm run types && npm run lint && npx vitest run && npm run build
cd web && npx vite build --mode e2e && npx playwright test --project=chromium-390 --project=chromium-1440
```

Results of the React release: pytest 6578 passed, 4 failed (also on the unchanged original project), 9 skipped;
browser 1736 passed, 16 failed (13 identical with the original project, 3 pass alone), 80 skipped.

## Known bugs and limits

- Tests failing on the original project as well: `test_interrupted_rename` (2), `test_scan_filing` (changing),
  `test_history_lines::test_a_corrected_card_was_not_bought_again` (order of equal times).
- Multi-user branch, full run at `877443ef`: 6622 passed, 7 failed (the three above, and four scanner-engine tests that need 18 GB free disk space), 9 skipped.
- `test_scanner_engine` needs 18 GB of free disk space; below that four tests fail on every branch.
- WebKit cannot run on the development machine.
- Deck Generator euro budget bug is still in the fork's earlier published branches (fixed from the React release on).

## Licensing questions (open)

- YAML Yugi data: no licence grant for the data (pipeline AGPL only): permission needed before redistribution.
- BabelCDB: no licence; never redistributed.
- TCGTracking: no API terms; opt-in only.

## Performance (React release, 2 CPUs, 4 GB, Debian 12)

After the first updates 951 MB in the server, flat over eight update cycles (894 MB); peak 1.49 GB processes,
2.03 GB with file cache.

## Next steps

See the stage table in [MultiUser](MultiUser.md): B1 first.
