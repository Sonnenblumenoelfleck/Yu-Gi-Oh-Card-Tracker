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
