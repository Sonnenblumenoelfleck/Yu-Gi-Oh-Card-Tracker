# Native Linux / Proxmox LXC deployment and migration

Target: unprivileged Debian 12 LXC, Python 3.11, no Docker, 4 vCPU / 8 GB RAM
(measured requirements: see "Resources" below).

All commands are meant to be run **as root inside the container**. Git and
Python commands run as the service user via `runuser -u openyugi --` so Git
never complains about "dubious ownership" and no root-owned files end up in
the installation.

Assumed layout (adapt the variables if yours differs):

```bash
APP=/opt/openyugi                 # git checkout, working directory of the service
VENV=/opt/openyugi/.venv
SVC=openyugi.service
FORK=https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker.git
BRANCH=feature/multi-source-database-and-pricing
BACKUP=/root/openyugi-backup-$(date +%Y%m%d-%H%M%S)
as_app() { runuser -u openyugi -- "$@"; }
```

## Resources (measured)

| State | Server RSS |
|---|---:|
| idle after start (mapping + prices loaded) | 165 MB |
| dashboard with a collection | 238 MB |
| German database loaded (Bulk Add, 80,625 printings) | 520 MB |
| collection page / Browse Sets (upstream also loads the English DB there) | 535 / 740 MB |
| after 5 database + 5 price updates, 3 minutes idle | 817 MB (stable; no orphan processes) |
| update worker, EN+DE (separate process, exits after the job) | peak ~1.05 GB |
| update worker, all five languages | peak ~1.8 GB |
| combined server + worker peak (EN+DE) | ~1.84 GB |

For comparison, the old in-process updates kept the server at ~1.5 GB after
the same sequence. Upstream (5ca33cc) on the same data: 113 MB idle, 325 MB
with the German database (39,905 printings), 495 MB after Browse Sets.
Update durations: EN+DE databases 11–15 s, all five languages ~30 s, prices
(download, mapping, valuation) ~6 s. 4 vCPU / 8 GB RAM is ample.

Disk: ~110 MB YAML Yugi raw file + ~45 MB compact cache, ~33 MB Cardmarket
files, ~25–30 MB per language database (+ up to 3 backups each). Plan for
≥ 1.5 GB free in `data/` when all five languages are used.

## 1. Check the current installation

```bash
systemctl status $SVC --no-pager
systemctl cat $SVC                       # note ExecStart, WorkingDirectory, User, Environment
df -h $APP /root
du -sh $APP/data $APP/.venv 2>/dev/null
as_app git -C $APP rev-parse HEAD        # note the commit (e.g. 00c72f4)
as_app git -C $APP branch --show-current
as_app git -C $APP remote -v
as_app git -C $APP status --porcelain    # local modifications / untracked files (kept!)
ls -la $APP/server.py $APP/config.json
```

**Custom launcher check.** The new features are wired up in `main.py`
(YAML Yugi hook, update scheduler, worker updates). Your launcher must execute
`main.py`, e.g. via `runpy.run_path('main.py', run_name='__main__')` or
`import main` + `ui.run(...)` with the pages from `main.py`:

```bash
grep -nE "runpy|import main|from main|main\.py|ui\.run|port" $APP/server.py
```

* If `server.py` runs/imports `main.py` → nothing to change; it keeps port 8095.
* If `server.py` is a **copy** of an old `main.py` (own `@ui.page` definitions,
  no reference to `main.py`), it will not start the new services. Keep the file
  untouched and use the systemd drop-in in step 10 instead, which starts
  `main.py` on port 8095 via environment variables (`OPENYUGI_PORT`, supported
  by this branch).

## 2. Stop the service

```bash
systemctl stop $SVC
systemctl is-active $SVC || true         # must print "inactive"
pgrep -af "openyugi|main.py|server.py" || echo "no OpenYuGi process left"
```

## 3. Complete backup (and validate it)

```bash
mkdir -p "$BACKUP"
# application incl. data, config, launcher, git metadata (venv excluded: it is not modified)
tar --exclude="./.venv" -C "$APP" -czpf "$BACKUP/openyugi-app.tar.gz" .
as_app "$VENV/bin/pip" freeze > "$BACKUP/pip-freeze.txt"
systemctl cat $SVC > "$BACKUP/openyugi.service.txt"
cp -a /etc/systemd/system/$SVC* "$BACKUP/" 2>/dev/null || true
as_app git -C $APP rev-parse HEAD > "$BACKUP/git-head.txt"
as_app git -C $APP branch --show-current > "$BACKUP/git-branch.txt"
as_app git -C $APP remote -v > "$BACKUP/git-remotes.txt"
as_app git -C $APP status --porcelain > "$BACKUP/git-status.txt"
# validate
tar -tzf "$BACKUP/openyugi-app.tar.gz" > "$BACKUP/contents.txt" && echo "archive OK"
grep -cE "^\./data/collections/" "$BACKUP/contents.txt"
grep -E "^\./(config\.json|server\.py)$" "$BACKUP/contents.txt"
ls -lh "$BACKUP"
```

## 4.–6. Add the fork and switch to the branch (non-destructive)

```bash
as_app git -C $APP remote add fork "$FORK" 2>/dev/null || as_app git -C $APP remote set-url fork "$FORK"
as_app git -C $APP fetch fork "$BRANCH"
# Only if 'git status --porcelain' listed modified TRACKED files (lines starting with " M"/"M "):
#   as_app git -C $APP stash push -m "pre-multisource local changes"     # keeps them, restorable
as_app git -C $APP switch -c "$BRANCH" --track "fork/$BRANCH"
as_app git -C $APP log --oneline -1
```

`git switch` never deletes untracked files (`data/`, `config.json`,
`server.py`, experimental scripts, images). No `git clean`, `reset --hard` or
`checkout -f` is used. The existing `origin` remote stays as it was.

## 7. Dependencies

This branch adds **no new Python dependencies**. Re-running the requirements
installs nothing new and does not upgrade existing packages:

```bash
as_app "$VENV/bin/pip" install -r "$APP/requirements.txt"
as_app "$VENV/bin/python" -c "import orjson, requests, nicegui; print('ok', nicegui.__version__)"
```

## 8. Migrations

No schema migration is required: new optional fields load with defaults, old
databases and collections are read unchanged. Existing manually merged YAML
Yugi entries are recognised (same set code + rarity → skipped, existing
variant IDs kept), so no duplicates are created. Optional: build the
supplemented databases **before** starting the service (service is stopped, so
nothing else holds the update lock):

```bash
cd $APP && as_app "$VENV/bin/python" -m src.services.update_worker card-db en de
cd $APP && as_app "$VENV/bin/python" -m src.services.update_worker prices
```

(Add `fr it pt` if you use those languages.) Experimental standalone import
scripts are no longer needed; leave them in place or move them out of the
directory – they are untracked and not used by the application.

## 9. Validate collections and databases

```bash
cd $APP && as_app "$VENV/bin/python" -m src.tools.validate_data
```

Expect `RESULT: OK`. The report lists cards/printings per language, duplicated
printings (e.g. created by old experimental scripts – reported, not deleted,
because collections may reference them), and every collection with its
quantity, storage entries and unresolved variants. Before the first
supplemented update, German collection entries such as `LD10-DE019` are
reported as unresolved; after step 8/13 they resolve to real printings.

## 10. Start (keeping the launcher and port)

If `server.py` runs `main.py` (step 1): no change. Otherwise create a drop-in
that keeps your unit file and port but starts `main.py`:

```bash
mkdir -p /etc/systemd/system/$SVC.d
cat > /etc/systemd/system/$SVC.d/multisource.conf <<'EOF'
[Service]
Environment=OPENYUGI_HOST=0.0.0.0
Environment=OPENYUGI_PORT=8095
Environment=OPENYUGI_SHOW_BROWSER=false
ExecStart=
ExecStart=/opt/openyugi/.venv/bin/python /opt/openyugi/main.py
EOF
systemctl daemon-reload
```

```bash
systemctl start $SVC
systemctl status $SVC --no-pager
```

## 11.–12. Verify and inspect logs

```bash
sleep 15
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8095/login      # 200
journalctl -u $SVC -n 100 --no-pager
tail -n 100 $APP/logs/app.log
grep -E "Automatic data update scheduler started|Traceback|ERROR" $APP/logs/app.log | tail
```

In the browser: log in with your existing credentials, open the dashboard
(your collections), *Settings → Data sources & automatic updates*.

## 13. Initial multi-source update

*Settings → Update all sources* (or wait: the scheduler runs everything that
never ran about two minutes after start). Follow it with:

```bash
journalctl -u $SVC -f | grep -E "update worker|YAML Yugi merge|Scheduler tick"
cat $APP/data/sources/state.json
cd $APP && as_app "$VENV/bin/python" -m src.tools.validate_data
```

Spot checks: Bulk Add search `LD10-DE019` → *Vulkanischer Soldat* (Ultra
Rare); the dashboard shows *Known Market Value* with pricing coverage.

## 14. Automatic scheduling

```bash
grep -E '"auto_update' $APP/config.json || echo "defaults: enabled, 24 h"
grep "Scheduler tick" $APP/logs/app.log | tail -3
```

Intervals are set in *Settings → Data sources & automatic updates*. The
scheduler runs inside the service and needs no browser.

## Rollback

```bash
systemctl stop $SVC
rm -f /etc/systemd/system/$SVC.d/multisource.conf && systemctl daemon-reload
OLD=$(cat "$BACKUP/git-head.txt"); OLDBRANCH=$(cat "$BACKUP/git-branch.txt")
if [ -n "$OLDBRANCH" ]; then as_app git -C $APP switch "$OLDBRANCH"; else as_app git -C $APP switch --detach "$OLD"; fi
as_app git -C $APP log --oneline -1                     # must equal $OLD
```

Data – choose one:

* **Keep current data** (collections changed after the migration are kept):
  the old version reads the new files (extra fields are ignored). Only the
  supplemented printings remain in the databases.
* **Restore the pre-migration data exactly** (changes made after the migration
  are lost):

```bash
mv $APP/data $APP/data.after-migration.$(date +%s)
tar -xzpf "$BACKUP/openyugi-app.tar.gz" -C $APP ./data ./config.json
chown -R openyugi:openyugi $APP/data $APP/config.json
```

```bash
systemctl start $SVC
systemctl status $SVC --no-pager
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8095/login
```

If you had stashed local changes in step 4: `as_app git -C $APP stash pop`.
The `fork` remote can stay (harmless) or be removed with
`as_app git -C $APP remote remove fork`.

## Restoring individual things later

* Previous card database: *Settings → Database backups → Restore latest backup*
  (files in `data/backups/card_db/`).
* Previous manual Cardmarket mappings: *Settings → Restore previous manual
  mappings* (`data/backups/cardmarket_overrides/`).

---

# Upgrade to the automated duel engine (`feature/automated-duel-engine`)

This branch contains everything from `feature/multi-source-database-and-pricing`, the upstream changes
up to `6fc858e` (nested deck folders, visual playtest board) and the duel engine. The steps work both
from the database/pricing branch and directly from an upstream checkout. They never touch untracked
files (`data/`, `config.json`, your launcher).

Requirements in the CT:
* Debian 12, Python 3.11, `git`, `g++` and `python3-venv`. `meson`/`ninja` are optional: the
  resource tool installs a private, recent meson into `data/duel/.buildtools` if the system one is too
  old (Debian 12 ships 1.0.1).
* About 130 MB disk per resource bundle (up to 3 are kept) plus about 40 MB for build tools.
* About 35 MB RAM per running duel.

Verified in a Debian 12.12 / Python 3.11 / g++ 12.2 container: build in about 30 s, all real-engine
tests pass.

```bash
APP=/opt/openyugi; VENV=$APP/.venv; SVC=openyugi.service
FORK=https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker.git
BRANCH=feature/automated-duel-engine
PORT=8080        # the port your service/launcher uses (8095 if you kept the launcher port from phase 1)
BACKUP=/root/openyugi-backup-$(date +%Y%m%d-%H%M%S)
as_app() { runuser -u openyugi -- "$@"; }

# 1 check
systemctl cat $SVC; as_app git -C $APP status --porcelain; as_app git -C $APP branch --show-current
df -h $APP

# 2 stop + 3 backup (same procedure as above)
systemctl stop $SVC && mkdir -p "$BACKUP"
tar --exclude="./.venv" --exclude="./data/duel" -C "$APP" -czpf "$BACKUP/openyugi-app.tar.gz" .
as_app git -C $APP rev-parse HEAD > "$BACKUP/git-head.txt"
as_app git -C $APP branch --show-current > "$BACKUP/git-branch.txt"
tar -tzf "$BACKUP/openyugi-app.tar.gz" >/dev/null && echo "archive OK"

# 4 build prerequisites (root, once)
apt-get update && apt-get install -y git g++ python3-venv

# 5 fork + branch (non-destructive)
as_app git -C $APP remote add fork "$FORK" 2>/dev/null || as_app git -C $APP remote set-url fork "$FORK"
as_app git -C $APP fetch fork "$BRANCH"
as_app git -C $APP switch -c "$BRANCH" --track "fork/$BRANCH"
as_app git -C $APP log --oneline -1

# 6 Python dependencies (no new packages)
as_app $VENV/bin/pip install -r $APP/requirements.txt

# 7 duel engine resources (downloads ~120 MB, builds the engine, verifies with a test duel)
cd $APP && as_app $VENV/bin/python -m duel_service.resources install
cd $APP && as_app $VENV/bin/python -m duel_service.resources status | head -40

# 8 data validation (and, when coming directly from upstream, the phase-1 data steps above)
cd $APP && as_app $VENV/bin/python -m src.tools.validate_data

# 9 start and check
systemctl start $SVC; sleep 15
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/login            # 200
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/duel/licenses    # 200 (public source offer)
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/collection       # 303 without login
journalctl -u $SVC -n 80 --no-pager; grep -E "Traceback" $APP/logs/app.log | tail
```

Then in the browser:
1. *Settings → Duel Engine* should show "installed" and "Compatibility check: passed".
2. *Playtest Board → Solo Practice* → choose a deck → *Start duel*.

For multiplayer outside your LAN, expose OpenYuGi only through HTTPS (reverse proxy); invitation links
contain the guest token.

### Rollback of the duel engine branch

```bash
systemctl stop $SVC
OLD=$(cat "$BACKUP/git-head.txt"); OLDBRANCH=$(cat "$BACKUP/git-branch.txt")
if [ -n "$OLDBRANCH" ]; then as_app git -C $APP switch "$OLDBRANCH"; else as_app git -C $APP switch --detach "$OLD"; fi
as_app git -C $APP log --oneline -1          # must equal $OLD
systemctl start $SVC; sleep 15
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/login
```

Older versions ignore `data/duel/` (engine bundles) and `data/duels/` (duel history). Leave them in
place for a later retry or remove them with
`rm -rf $APP/data/duel $APP/data/duels` to free space. Collections, decks, prices and settings are not
modified by duels, so no data restore is needed. If you need one anyway, use the archive as described in
the rollback above.

Rolling back only the duel resources (e.g. after "Update to latest"):
*Settings → Duel Engine → Roll back*, or
`cd $APP && as_app $VENV/bin/python -m duel_service.resources rollback`.

# Upgrade to the Deck Advisor (`feature/intelligent-deck-advisor`)

This branch contains everything from `feature/automated-duel-engine`, the upstream changes up to
`59a16cf` (rebuilt playtest board PR #567, Deck Manager UI PR #568) and the Deck Advisor
([DeckAdvisor.md](DeckAdvisor.md)). The steps work from the duel engine branch, from the
database/pricing branch and from an upstream checkout. They never touch untracked files (`data/`,
`config.json`, your launcher).

Requirements for 2 vCPU / 4 GB, as measured in a Debian 12 container with these limits:
* No new system or Python packages (numpy is already a requirement).
* Disk: about 1.5 MB in `data/advisor/` (index, engine facts, state, exclusions).
* RAM: about 46 MB once the Deck Advisor is first used. The index build runs in a child process for
  about 6–7 s, peaks at about 190 MB and exits.
* Duel engine resources are optional for the advisor. With them, CardScripts/BabelCDB metadata are
  used as additional evidence. If you come straight from the database/pricing branch or upstream,
  also run steps 4 and 7 of the duel engine upgrade above.

```bash
APP=/opt/openyugi; VENV=$APP/.venv; SVC=openyugi.service; PORT=8080
FORK=https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker.git
BRANCH=feature/intelligent-deck-advisor
BACKUP=/root/openyugi-backup-$(date +%Y%m%d-%H%M%S)
as_app() { runuser -u openyugi -- "$@"; }

# 1 check
systemctl cat $SVC; as_app git -C $APP status --porcelain; as_app git -C $APP branch --show-current

# 2 stop + backup
systemctl stop $SVC && mkdir -p "$BACKUP"
tar --exclude="./.venv" --exclude="./data/duel" -C "$APP" -czpf "$BACKUP/openyugi-app.tar.gz" .
as_app git -C $APP rev-parse HEAD > "$BACKUP/git-head.txt"
as_app git -C $APP branch --show-current > "$BACKUP/git-branch.txt"
tar -tzf "$BACKUP/openyugi-app.tar.gz" >/dev/null && echo "archive OK"

# 3 fork + branch (non-destructive)
as_app git -C $APP remote add fork "$FORK" 2>/dev/null || as_app git -C $APP remote set-url fork "$FORK"
as_app git -C $APP fetch fork "$BRANCH"
as_app git -C $APP switch -c "$BRANCH" --track "fork/$BRANCH"
as_app git -C $APP log --oneline -1

# 4 Python dependencies (unchanged; keeps the venv consistent)
as_app $VENV/bin/pip install -r $APP/requirements.txt

# 5 optional: build the advisor index now (otherwise it is built automatically ~20 s after start)
cd $APP && as_app $VENV/bin/python -m duel_service.card_facts --out data/advisor/card_facts.json   # only if the duel engine is installed
cd $APP && as_app $VENV/bin/python -m src.services.advisor.builder --if-changed

# 6 start and check
systemctl start $SVC; sleep 15
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/login            # 200
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/decks            # 303 without login
cat $APP/data/advisor/state.json                                                # cards, built, facts_bundle
journalctl -u $SVC -n 80 --no-pager | grep -Ei "advisor|traceback"
```

Then in the browser:
1. *Settings → Deck Advisor* shows the index (about 14,000 cards).
2. *Deck Builder* → open a deck → *Deck Advisor*.

### Rollback of the Deck Advisor branch

```bash
systemctl stop $SVC
OLD=$(cat "$BACKUP/git-head.txt"); OLDBRANCH=$(cat "$BACKUP/git-branch.txt")
if [ -n "$OLDBRANCH" ]; then as_app git -C $APP switch "$OLDBRANCH"; else as_app git -C $APP switch --detach "$OLD"; fi
as_app git -C $APP log --oneline -1          # must equal $OLD
systemctl start $SVC; sleep 15
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/login
# optional cleanup (older versions ignore it): rm -rf $APP/data/advisor
```

The advisor only writes `data/advisor/` and, when you press add/replace buttons, the deck you are
editing (exactly as manual Deck Builder edits do). Collections, prices and settings other than the
`advisor_*` keys in `config.json` are not touched, so no data restore is needed. The `advisor_*`
config keys are ignored by older versions.

To switch the advisor off without a rollback, turn off *Settings → Deck Advisor → Enable Deck
Advisor*, or set the environment variable `OPENYUGI_ADVISOR=0` in the service. To stop only the
background index maintenance, set `OPENYUGI_ADVISOR_AUTOBUILD=0`.

# Upgrade to the Deck Generator (`feature/automatic-deck-generator`)

This branch contains:
* everything from `feature/intelligent-deck-advisor`;
* upstream up to `0bc4d84`:
  * catalog overlay #591;
  * backup / restore #602;
  * price history and purchases #603;
  * scan API #606;
  * MCP server #607;
  * image sync #623;
  * fixes #596, #599, #604, #614, #616, #620, #627, #630;
* the Deck Generator ([DeckGenerator.md](DeckGenerator.md)) with:
  * historical card pools and index synchronisation;
  * strategy-first construction;
  * engine-measured lines and engine-guided optimisation;
* the multiplayer hidden-information fixes ([DuelEngine.md](DuelEngine.md#multiplayer-and-security)).

The duel engine is **not** rebuilt: existing `data/duel` bundles are reused.

**First start after the upgrade (one-time, automatic):**
* **Catalog overlay migration (#591):**
  * Each language database is compared once with a fresh YGOPRODeck download, so that local catalog
    edits move into `data/db/overlay.json`.
  * Languages are migrated one after another, each needing about 400 MB above normal while it runs.
  * YAML Yugi printings and cards are *not* treated as local edits.
  * To run it later, set `Environment=OPENYUGI_OVERLAY_MIGRATION=defer` in the unit. A refresh, or
    `POST /api/v1/db/overlay/migration`, starts it then.
* **Price history (#603):**
  * `data/prices/daily_card_pricing.json` and the offers file are imported once into
    `data/prices/price_history.json` and kept unchanged as a backup.
  * New prices, including the nightly owned-printing snapshot, go only to the price history.
* **Backups:** bundles from *Settings → Backup* no longer contain `data/duel`, `data/sources` or the
  generated Deck Advisor / Generator indexes. A restore keeps the installed engine and sources.

Requirements (measured with 2 vCPU / 4 GB, see DeckGenerator.md → Performance):
* No new system or Python packages.
* Disk: about 10 MB more in `data/` (release sources ~6 MB, edition index ~2 MB, sync state).
* RAM:
  * The generator runs in a separate worker process (memory limit 1.5 GB by default, about
    80–200 MB in practice), one at a time by default.
  * Engine line analysis runs in duel worker processes, one at a time.
  * Release sources are downloaded once a week (~57 MB transfer, reduced to ~6 MB on disk).
* Optional: `pip install -r requirements-mcp.txt` only if you want the MCP server for agents.

```bash
APP=/opt/openyugi; VENV=$APP/.venv; SVC=openyugi.service; PORT=8080
FORK=https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker.git
BRANCH=feature/automatic-deck-generator
BACKUP=/root/openyugi-backup-$(date +%Y%m%d-%H%M%S)
as_app() { runuser -u openyugi -- "$@"; }

# 1 check
systemctl cat $SVC; as_app git -C $APP status --porcelain; as_app git -C $APP branch --show-current

# 2 stop + backup (data/duel is not part of the archive; it is reused unchanged)
systemctl stop $SVC && mkdir -p "$BACKUP"
tar --exclude="./.venv" --exclude="./data/duel" -C "$APP" -czpf "$BACKUP/openyugi-app.tar.gz" .
as_app git -C $APP rev-parse HEAD > "$BACKUP/git-head.txt"
as_app git -C $APP branch --show-current > "$BACKUP/git-branch.txt"
tar -tzf "$BACKUP/openyugi-app.tar.gz" >/dev/null && echo "archive OK"

# 3 fork + branch (non-destructive; untracked data and config stay untouched)
as_app git -C $APP remote add fork "$FORK" 2>/dev/null || as_app git -C $APP remote set-url fork "$FORK"
as_app git -C $APP fetch fork "$BRANCH"
as_app git -C $APP switch -c "$BRANCH" --track "fork/$BRANCH"
as_app git -C $APP log --oneline -1

# 4 Python dependencies (unchanged; keeps the venv consistent)
as_app $VENV/bin/pip install -r $APP/requirements.txt

# 5 optional: prepare the new indexes now (otherwise done automatically after start / on first use)
cd $APP && as_app $VENV/bin/python -m src.services.history.sources            # release dates (~57 MB download, a few seconds)
cd $APP && as_app $VENV/bin/python -m src.services.history.editions           # edition index (~2 s)
cd $APP && as_app $VENV/bin/python -m src.services.advisor.builder --if-changed

# 6 start and check
systemctl start $SVC; sleep 15
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/login             # 200
curl -s -o /dev/null -w "%{http_code}\n" "http://127.0.0.1:$PORT/decks?view=generator"   # 303 without login
ls -la $APP/data/advisor/                                                         # editions.json.gz, sync_state.json
journalctl -u $SVC -n 80 --no-pager | grep -Ei "advisor|generator|traceback"
```

Then in the browser:
1. *Settings → Deck Advisor & Generator data* shows the collection revision, both indexes and the
   release-date coverage.
2. *Deck Builder → Deck Generator* → *Analyse collection* → *Generate decks*.

### Rollback of the Deck Generator branch

```bash
systemctl stop $SVC
OLD=$(cat "$BACKUP/git-head.txt"); OLDBRANCH=$(cat "$BACKUP/git-branch.txt")
if [ -n "$OLDBRANCH" ]; then as_app git -C $APP switch "$OLDBRANCH"; else as_app git -C $APP switch --detach "$OLD"; fi
as_app git -C $APP log --oneline -1          # must equal $OLD
systemctl start $SVC; sleep 15
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/login
# Notes for a rollback past the upstream merge (to the previous branch or to 3400447):
# - older versions ignore data/db/overlay.json; the card databases themselves stay as they are;
# - older versions read prices from the legacy daily/offers files, which the price history no
#   longer updates: prices recorded after the upgrade are only in data/prices/price_history.json.
# The published checkpoint of the first Deck Generator version is commit 3400447 (local tag
# checkpoint-deck-generator-v1); the tested upstream-merge checkpoint is 6f4a5e1.
# optional cleanup (older versions ignore these files):
# rm -f $APP/data/advisor/editions.json.gz $APP/data/advisor/sync_state.json; rm -rf $APP/data/sources/history
```

Generation never changes collections. Decks are only written when you press *Save as new deck*,
and never overwrite an existing deck, so no data restore is needed. New `generator_*`,
`advisor_sync_*` and `advisor_history` keys in `config.json` are ignored by older versions.

To switch off background checks without a rollback: *Settings → Deck Advisor & Generator data →
Periodic background checks*. `OPENYUGI_DISABLE_SCHEDULER=1` also stops them, together with the
other schedulers. `OPENYUGI_ADVISOR_AUTOBUILD=0` disables automatic index work at start-up.

---

# Upgrade to printing-specific pricing (Phase 5, `feature/multi-source-database-and-pricing`)

> Since 22 December 2026 the fork's `main` is this branch. `BRANCH=main` gives the same result.

From `feature/automatic-deck-generator` (`12e7c1d`) this branch adds:
* everything from the generator branch;
* upstream up to `2d29e78`, including the update scheduler, the price book and the reviewed catalog updates;
* evidence-based links between printings and Cardmarket products ([Prices.md](Prices.md)), with a new weekly
  source (TCGTracking's open API, no key);
* pricing modes, the price review page (`/prices/review`) and a read-only coverage report.

The duel engine is **not** rebuilt: existing `data/duel` bundles are reused.

**What happens on the first start (automatic):**
* **Manual Cardmarket mappings.** The mappings and blocks in `data/prices/cardmarket_overrides.json` are carried
  over once into `data/prices/recorded_links.json`, which is audited. The old file is not changed, and this is
  logged as "Manual Cardmarket mappings carried over".
* **Update scheduler.** One to five minutes after the start it fetches the following, one job at a time:
  * the Cardmarket files;
  * the ECB exchange rates;
  * TCGplayer products and prices;
  * the TCGTracking links (the first run takes about 12 minutes; later runs only fetch sets that changed).
  It then builds the values. Until then the screens use the older mapping and say so.
* **Catalog overlay migration.** If it has not run yet (see the generator section), it runs in the background as
  before.
* **Start timing.** The log names every startup step that takes longer than 0.5 s, and the moment the port opens
  (`openyugi.startup`). The loading of the older price files no longer delays the port.

**Requirements:**
* No new system or Python packages.
* Disk: `data/prices/` grows by about 1–2 MB per day of collected prices, and `data/sources/` holds about 40 MB.
* RAM: see "Performance" in [Prices.md](Prices.md).

```bash
APP=/opt/openyugi; VENV=$APP/.venv; SVC=openyugi.service; PORT=8080
FORK=https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker.git
BRANCH=feature/multi-source-database-and-pricing
BACKUP=/root/openyugi-backup-$(date +%Y%m%d-%H%M%S)
as_app() { runuser -u openyugi -- "$@"; }

# 1 check
as_app git -C $APP status --porcelain; as_app git -C $APP log --oneline -1
# 2 stop + backup (minimal: what cannot be rebuilt)
systemctl stop $SVC
mkdir -p $BACKUP && tar -C $APP -czf $BACKUP/minimal.tgz data/collections data/decks config.json \
  $( cd $APP && ls -d data/prices/recorded_links.json data/prices/collection_totals.json data/prices/raw \
     data/prices/price_history.json data/prices/cardmarket_overrides.json data/ledger data/purchases \
     data/db/overlay.json data/audit 2>/dev/null )
tar -tzf $BACKUP/minimal.tgz | head
# 3 fork + branch (non-destructive; untracked data and config stay untouched)
as_app git -C $APP fetch $FORK $BRANCH
as_app git -C $APP checkout -B $BRANCH FETCH_HEAD
# 4 Python dependencies (unchanged; keeps the venv consistent)
as_app $VENV/bin/pip install -r $APP/requirements.txt
# 5 start and check
systemctl start $SVC
journalctl -u $SVC -n 50 --no-pager | grep -E "openyugi.startup|carried over|ERROR"
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/   # 303 (to the login page) or 200
# 6 after the first price update (about 20-30 minutes): read-only coverage report, numbers only
as_app bash -c "cd $APP && $VENV/bin/python -m src.tools.price_coverage --collections"
```

**What a minimal backup needs.** Checked against the code:
* `data/collections/*.json`: the cards, the storage definitions (`storage_definitions`) and the storage
  assignments (`storage_location` of each entry);
* `data/collections/storage/`: pictures of storage places, if any;
* `data/decks/`: the decks, including their folders.

Recommended extras, because they cannot be rebuilt:
* `data/prices/recorded_links.json` (stated products);
* `data/prices/collection_totals.json` (daily totals);
* `data/prices/raw/` (a missed Cardmarket day cannot be fetched again);
* `data/prices/price_history.json`, `data/ledger/` and `data/purchases/` (purchases, recorded prices);
* `data/db/overlay.json` (your catalog edits);
* `data/audit/` (history);
* `config.json`.

Everything in `data/sources/`, `data/advisor/`, `data/duel/` and `data/prices/series/`, and the files
`links.json.gz` and `current.json.gz`, is rebuilt or downloaded again.

### Rollback of the pricing branch

```bash
systemctl stop $SVC
as_app git -C $APP checkout -B feature/automatic-deck-generator 12e7c1d   # or the previous branch head
systemctl start $SVC
```
* Older versions ignore `data/sources/tcgtracking_links.json.gz` and the new marks in the price files.
* `recorded_links.json` keeps the carried-over mappings. The old `cardmarket_overrides.json` was never changed, so
  the older mapping works as before.
* Commit `5762e28` is the head of this branch before the phase-5 integration (`98a64de` merged the generator and upstream).

---

# Upgrade to the fork's `main` from `3400447` or `12e7c1d`

Target: the fork's `main` at **`67286fd`** (published and tested) or a later commit of `main`. The commands below pin
the commit, so the result is reproducible. All commands run **as root inside the container**; git and Python run as
the service user.

## Routine backup (what you maintain by hand)

The collections, decks, physical storage definitions and storage assignments are in exactly these places:

| What | Where |
| --- | --- |
| Collections (cards, quantities, conditions, languages) | `data/collections/*.json` |
| Storage definitions (boxes, binders, layouts) | inside each collection file: `storage_definitions` |
| Storage assignments | inside each collection file: `storage_location` of every entry |
| Pictures of storage places (only if you added some) | `data/collections/storage/` |
| Decks, including folders | `data/decks/` |

```bash
APP=/opt/openyugi
BACKUP=/root/openyugi-backup-$(date +%Y%m%d-%H%M%S); mkdir -p $BACKUP
tar -C $APP -czf $BACKUP/routine.tgz data/collections data/decks
tar -tzf $BACKUP/routine.tgz | grep -c '\.json$'   # number of collection and deck files saved
```

## Additional one-time backup for this upgrade (migration only)

The first start after the upgrade runs one-time migrations (listed below). For a complete rollback of them, also keep
these files once, next to the routine backup. They are **not** part of the routine backup.

```bash
tar -C $APP -czf $BACKUP/migration-extra.tgz config.json \
  $( cd $APP && ls -d data/db/*.json data/prices data/purchases data/ledger data/audit 2>/dev/null )
```

- `config.json` holds the login, the settings and the storage secret.
- `data/db/*.json` are the card databases and, from `12e7c1d` on, the catalog overlay. From `3400447`, local catalog
  edits are moved into `data/db/overlay.json` once.
- `data/prices/` holds price history, stated product links, manual mappings, daily totals and collected price days.
- `data/purchases/` and `data/ledger/` hold purchases.
- `data/audit/` is the history.

The downloaded or generated folders are not needed: `data/images`, `data/sets`, `data/sources`, `data/advisor`,
`data/duel`, `data/prices/series`.

## One-time steps on the first start

| From | What happens automatically |
| --- | --- |
| `3400447` | The catalog overlay migration (#591): each language database is compared once with a fresh YGOPRODeck download, needing about 400 MB extra per language while it runs. The price history import (#603): `daily_card_pricing.json` is read once into `price_history.json`, and the old file stays. Scanner timestamps are moved out of the purchase date (#573). Then everything listed for `12e7c1d`. |
| `12e7c1d` | Manual Cardmarket mappings are carried over into `data/prices/recorded_links.json`; the old file stays. One to five minutes after the start, the update scheduler begins its first price collection (about 35 minutes; peak about 1.4 GB in the server process) and the weekly TCGTracking run (about 12 minutes). The reviewed catalog updates start only once the overlay migration is finished. The Deck Advisor and Generator indexes are rebuilt in the background. |

The duel engine is **not** rebuilt; an installed bundle in `data/duel` is reused.

## Commands

```bash
APP=/opt/openyugi; VENV=$APP/.venv; SVC=openyugi.service; PORT=8080
FORK=https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker.git
TARGET=67286fd            # or a later commit of the fork's main
as_app() { runuser -u openyugi -- "$@"; }

# 1 check where you are (expect 3400447 or 12e7c1d) and that no tracked file was changed
as_app git -C $APP log --oneline -1
as_app git -C $APP status --porcelain --untracked-files=no

# 2 stop, then the two backups above
systemctl stop $SVC

# 3 fetch the fork's main and switch to the pinned commit (untracked data and config stay untouched)
as_app git -C $APP fetch $FORK main
as_app git -C $APP merge-base --is-ancestor $TARGET FETCH_HEAD && echo "target is on main"
as_app git -C $APP checkout -B main $TARGET

# 4 Python dependencies (the requirements did not change; this keeps the venv consistent)
as_app $VENV/bin/pip install -r $APP/requirements.txt

# 5 start and check
systemctl start $SVC
journalctl -u $SVC -n 80 --no-pager | grep -E "openyugi.startup|carried over|overlay|ERROR"
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/   # 303 (to the login page) or 200

# 6 after the first price collection (about 35-45 minutes): read-only coverage report, numbers only
as_app bash -c "cd $APP && $VENV/bin/python -m src.tools.price_coverage --collections"
```

## Rollback

```bash
systemctl stop $SVC
as_app git -C $APP checkout -B feature/automatic-deck-generator 12e7c1d   # or 3400447
# Only if the migrations must be undone too: restore the one-time backup
# tar -C $APP -xzf $BACKUP/migration-extra.tgz
systemctl start $SVC
```

The routine backup restores collections, decks and storage on any version:
`tar -C $APP -xzf $BACKUP/routine.tgz`.

---

# Upgrade from `67286fd` to the current `main`

What changes:
- **TCGTracking becomes opt-in.** An installation that never chose explicitly has it **off** after the upgrade. No
  more requests are made and cross references are not used; the downloaded file stays in `data/sources/`. To keep using it,
  switch it on in Settings → Data sources → "Marketplace identity links (TCGTracking)". Without it,
  versions are still told apart by upstream's rules (exact, price order), and some values become "inferred" or
  "estimated" again instead of "verified".
- **Faster lists and advisor.** No file reads or index build per card.
- **Generator cancellation** waits until the worker is gone.
- Documentation of the prepared contributions.

No migration runs. No new packages are needed. The first values run after the start rebuilds links and values once
(the switch is part of their signature).

```bash
APP=/opt/openyugi; VENV=$APP/.venv; SVC=openyugi.service; PORT=8080
FORK=https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker.git
TARGET=main              # or the exact commit named in the release report
as_app() { runuser -u openyugi -- "$@"; }
BACKUP=/root/openyugi-backup-$(date +%Y%m%d-%H%M%S); mkdir -p $BACKUP

as_app git -C $APP log --oneline -1                                  # expect 67286fd
as_app git -C $APP status --porcelain --untracked-files=no           # expect nothing
systemctl stop $SVC
tar -C $APP -czf $BACKUP/routine.tgz data/collections data/decks     # routine backup (collections, decks, storage)
as_app git -C $APP fetch $FORK main
as_app git -C $APP checkout -B main FETCH_HEAD                       # fast-forward from 67286fd
as_app $VENV/bin/pip install -r $APP/requirements.txt               # unchanged; keeps the venv consistent
systemctl start $SVC
journalctl -u $SVC -n 60 --no-pager | grep -E "openyugi.startup|ERROR"
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/   # 303 or 200
```

Rollback: `systemctl stop $SVC; as_app git -C $APP checkout -B main 67286fd; systemctl start $SVC`. The opt-in
setting is ignored by `67286fd`, which uses TCGTracking again. No data needs restoring.

# Upgrade to `feature/memory-and-io-optimization` (memory fix)

This branch builds on the current `main` (`a71bb8e`). It fixes the memory growth after the upgrade to `67286fd` and
adds Low Memory mode; see [Memory](Memory.md). From `3400447` or `12e7c1d` follow the main upgrade first (it holds
the migration backups), then this section. From `67286fd` or `a71bb8e` this section is enough.

What changes:
- **No more memory growth after catalog updates.** Every catalog update kept about 700 MB in the server. A catalog
  update that is refused is retried, so memory kept growing towards the container's limit.
- **File jobs in child processes.** Prices, products, links, values and thinning run in a process of their own that
  exits afterwards.
- **One expensive job at a time** in a container with 6 GB or less (Settings → Performance; `auto`).
- The older Cardmarket mapping is no longer loaded at the start when the price book can give values.

No migration runs. No new packages are needed. Nothing in `data/` changes format.

```bash
APP=/opt/openyugi; VENV=$APP/.venv; SVC=openyugi.service; PORT=8080
FORK=https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker.git
TARGET=feature/memory-and-io-optimization
as_app() { runuser -u openyugi -- "$@"; }
BACKUP=/root/openyugi-backup-$(date +%Y%m%d-%H%M%S); mkdir -p $BACKUP

PREVIOUS=$(as_app git -C $APP rev-parse --short HEAD); echo $PREVIOUS > $BACKUP/previous-commit   # 67286fd or a71bb8e
as_app git -C $APP status --porcelain --untracked-files=no           # expect nothing
systemctl stop $SVC
tar -C $APP -czf $BACKUP/routine.tgz data/collections data/decks     # routine backup (collections, decks, storage)
as_app git -C $APP fetch $FORK $TARGET
as_app git -C $APP checkout -B memory-fix FETCH_HEAD
as_app $VENV/bin/pip install -r $APP/requirements.txt               # unchanged; keeps the venv consistent
systemctl start $SVC
journalctl -u $SVC -n 60 --no-pager | grep -E "openyugi.startup|ERROR"
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/   # 303 or 200
```

Check after a day (from the Proxmox host, `<id>` is the container):

```bash
pct exec <id> -- sh -c 'grep -E "^(anon|file) " /sys/fs/cgroup/memory.stat; cat /sys/fs/cgroup/memory.peak; grep oom_kill /sys/fs/cgroup/memory.events'
pct exec <id> -- sh -c 'journalctl -u openyugi -n 2000 --no-pager | grep "Heavy work" | tail -20'
```

`anon` is the memory of the processes; `file` is the file cache, which the kernel drops when needed. "Heavy work …
server X → Y MB" lines show every expensive job and the server's memory before and after it.

Rollback: `systemctl stop $SVC; as_app git -C $APP checkout -B main $(cat $BACKUP/previous-commit); systemctl start $SVC`.
Older versions ignore `low_memory_mode` in `config.json`. No data needs restoring.

# Upgrade to the upstream merge (React app, `release/2026-12-upstream-merge`)

This release merges the original project's `main` (`0947da05`) into the fork. The original project replaced the
NiceGUI pages with a React app that talks to the server only through `/api/v1`; every function of the fork was rebuilt
on it (list: [Fork-Porting](Fork-Porting.md)). From `a71bb8e`, `6ad0afe1` (memory fix) or a later fork commit this
section is enough. From `3400447` or `12e7c1d` follow "Upgrade to the fork's `main`" first.

What changes for the container:
- **Same port, same password.** `main.py` still reads `OPENYUGI_HOST` and `OPENYUGI_PORT`; the account and its
  password stay in `config.json`. Sign in at `http://<address>:<port>/` (there is no `/login` page any more: a
  health check that asked for it must ask for `/api/v1/session`, which answers 200).
- **New addresses.** Engine duels: Decks → Engine duel (`/playtest/engine`); invitations of rooms are
  `/duel/join/<code>?t=...` (rooms end with the server, as before). Price review: Money → Price review
  (`/money/prices`). Settings → Prices, Duel engine, Deck tools, Performance.
- **No Node, no new packages.** The built pages are part of the release (`src/web/dist`); `requirements.txt` did not
  change.
- **The first start makes a backup by itself** before the new version changes anything:
  `data/backups/openyugi-before-update-v2-*.zip` (without card pictures), then migrates the data. This takes some
  minutes with a large collection; the log says so. Keep the service running until the log shows
  "Application startup complete".
- `data/duel` (the duel engine) is reused unchanged. `OPENYUGI_SHOW_BROWSER` is no longer needed (harmless).
- `OPENYUGI_AUTO_UPDATES=off` now stops every automatic request of the fork as well (data sources, duel engine
  resources).

Measured on 24 December 2026 in a Debian 12 container with 2 CPUs and 4 GB without swap, upgrading data of an
earlier fork installation, with eight update cycles (Cardmarket prices, values, catalog, thinning):

| | Start | After the first updates | Cycles 1 → 8 (server) | Peak of the processes | Peak with file cache |
| --- | --- | --- | --- | --- | --- |
| Original project `0947da05` | 438 MB | 715 MB | 758 → 1007 MB | 1.10 GB | 1.45 GB |
| This release | 267 MB | 951 MB | 895 → 894 MB | 1.49 GB | 2.03 GB |

The fork's services (Deck Advisor index, generator, duel and price services) need more memory after the start; it
does not grow with the updates. The peak comes with the first start (migration and building the indexes). No out-of
memory kill, no error in the log.

```bash
APP=/opt/openyugi; VENV=$APP/.venv; SVC=openyugi.service; PORT=8095
FORK=https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker.git
TARGET=release/2026-12-upstream-merge
as_app() { runuser -u openyugi -- "$@"; }
BACKUP=/root/openyugi-backup-$(date +%Y%m%d-%H%M%S); mkdir -p $BACKUP

# 1 check: where you are, nothing tracked changed, which launcher runs
PREVIOUS=$(as_app git -C $APP rev-parse --short HEAD); echo $PREVIOUS > $BACKUP/previous-commit
as_app git -C $APP status --porcelain --untracked-files=no           # expect nothing
systemctl cat $SVC | grep -E "ExecStart|Environment"                 # main.py, or a launcher that runs main.py?

# 2 stop, then a complete backup of what cannot be rebuilt (data without pictures, config)
systemctl stop $SVC
tar -C $APP --exclude=./data/images --exclude=./data/img -czpf $BACKUP/data-config.tgz ./data ./config.json
tar -tzf $BACKUP/data-config.tgz > /dev/null && echo "backup OK"

# 3 fetch the release and switch to it (untracked data and config stay untouched)
as_app git -C $APP fetch $FORK $TARGET
as_app git -C $APP checkout -B upstream-merge FETCH_HEAD
as_app git -C $APP log --oneline -1

# 4 Python dependencies (unchanged; keeps the venv consistent)
as_app $VENV/bin/pip install -r $APP/requirements.txt

# 5 start; the first start backs up and migrates (minutes)
systemctl start $SVC
journalctl -u $SVC -f --no-pager | grep -m1 "Application startup complete"
curl -s -w " %{http_code}\n" http://127.0.0.1:$PORT/api/v1/session          # {"signed_in":false,...} 200
ls -l $APP/data/backups/                                                     # openyugi-before-update-v2-*.zip
```

A launcher (`server.py`) that runs `main.py` with `runpy` keeps working. One that was a copy of an old NiceGUI
`main.py` does not start the new app: use the drop-in of step 10 above (it starts `main.py` with `OPENYUGI_PORT`).

Check after the first update cycle and after a day (from the Proxmox host, `<id>` is the container):

```bash
pct exec <id> -- sh -c 'grep -E "^(anon|file) " /sys/fs/cgroup/memory.stat; cat /sys/fs/cgroup/memory.peak; grep oom_kill /sys/fs/cgroup/memory.events'
pct exec <id> -- sh -c 'journalctl -u openyugi -n 3000 --no-pager | grep -E "ERROR|Heavy work" | tail -30'
```

### Rollback of the upstream merge

The migrated data is meant for the new version. Go back with the data from before the upgrade (changes made after
the upgrade are lost; export what you need first, e.g. decks as YDK):

```bash
systemctl stop $SVC
as_app git -C $APP checkout -B main $(cat $BACKUP/previous-commit)
mv $APP/data $APP/data.after-merge.$(date +%s)
mkdir $APP/data && tar -C $APP -xzpf $BACKUP/data-config.tgz ./data ./config.json
mv $APP/data.after-merge.*/images $APP/data.after-merge.*/img $APP/data/ 2>/dev/null   # pictures: unchanged format
chown -R openyugi:openyugi $APP/data $APP/config.json
systemctl start $SVC
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/   # 303 or 200 (the older pages)
```

The automatic backup `data/backups/openyugi-before-update-v2-*.zip` holds the same state and can be restored with
the new version as well (`python -m src.cli backup restore FILE`, a dry run without `--yes`).
