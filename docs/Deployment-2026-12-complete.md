# Installing the complete release of December 2026 (`release/2026-12-complete`)

One branch with everything of the fork's nine pull requests (#1 to #9), for a native installation in
`/opt/openyugi` on Debian 12 (Proxmox LXC, Python 3.11), served on port 8080. Run every command as root inside the
container; Git and Python run as the service user. Nothing here touches another container.

```bash
APP=/opt/openyugi
OLDVENV=/opt/openyugi/.venv                 # the venv the service uses now (see "systemctl cat")
VENV=/opt/openyugi/.venv-2026-12            # a new one beside it: the old stays untouched for a rollback
SVC=openyugi.service
FORK=https://github.com/Sonnenblumenoelfleck/Yu-Gi-Oh-Card-Tracker.git
BRANCH=release/2026-12-complete
BACKUP=/root/openyugi-backup-$(date +%Y%m%d-%H%M%S)
as_app() { runuser -u openyugi -- "$@"; }
```

## What it contains

| PR | Content |
| --- | --- |
| #1 | React web app instead of NiceGUI (FastAPI + uvicorn), every upstream feature up to the merge base, CI fixes |
| #2 | Accounts, roles, invitations, isolation per account, scanner per account, personal prices, admin backups, recoverable account deletion |
| #3 | Friends, blocking, notifications, duel invitations, deck and collection sharing, trading (both sides confirm; atomic per account) |
| #4 | An account's services leave memory together (consistency fix); Low Memory mode, child processes for heavy jobs (from the earlier memory branch) |
| #5 | Strategic computer opponent (easy, normal, hard), one shared planning system, duel simulation; multi-turn planning **off** |
| #6 | Deck Generator: simulated duels for the best proposals (effort Expert) and as a condition for improvements |
| #7 | Historical formats: a region and a day (card pool, ban list, rule of the time) |
| #8 | REST `/api/v1/simulations` per account, with scopes |
| #9 | Browser tests of the new choices and of a duel against the strategic computer on phone widths |

Plus the fixes found while consolidating (multiplayer rooms: "Back to the room"; several browser tests).

## Resources

Measured in a Debian 12 container with 2 CPUs, 4 GB and no swap: the whole upgrade (old version started, packages
replaced in place, new version started twice, rollback started) peaked at 1.7–2.2 GB; with a new venv the installation
of PyTorch by pip peaks at 3.1 GB, so install with the service stopped (step 1 stops it); the new version with three accounts
busy and two strategic AI duels at 0.8–1.0 GB (docs/StrategicAI-Benchmarks.md). Disk: the new venv takes about
1.6 GB (PyTorch for the CPU only); the backup about the size of `data/`.

## 1. Check, stop, back up (one-time migration backup)

```bash
systemctl cat $SVC                          # note ExecStart, User, WorkingDirectory, Environment, the port
as_app git -C $APP rev-parse --short HEAD   # e.g. 67286fd or 6ad0afe1
as_app git -C $APP status --porcelain       # local changes are kept (no reset, no clean)
df -h $APP /root

systemctl stop $SVC
pgrep -af "main.py|server.py" || echo "nothing of OpenYuGi runs"

mkdir -p "$BACKUP"
tar --exclude="./.venv" --exclude="./.venv-2026-12" --exclude="./data/duel" -C "$APP" -czpf "$BACKUP/openyugi-app.tar.gz" .
as_app "$OLDVENV/bin/pip" freeze > "$BACKUP/pip-freeze.txt"
systemctl cat $SVC > "$BACKUP/openyugi.service.txt"
as_app git -C $APP rev-parse HEAD > "$BACKUP/git-head.txt"
as_app git -C $APP branch --show-current > "$BACKUP/git-branch.txt"
tar -tzf "$BACKUP/openyugi-app.tar.gz" > "$BACKUP/contents.txt" && echo "archive OK"
grep -c "^\./data/collections/" "$BACKUP/contents.txt"; grep -E "^\./config\.json$" "$BACKUP/contents.txt"
```

This backup is **required**: the new version adds files (`data/users.json`, the catalog overlay, its own backups)
that the old one does not use, and its packages replace the old ones. In addition, the new version makes its own
backup of `data/` and `config.json` at its first start (`data/backups/openyugi-before-update-v3-*.zip`) before it
changes anything; it is no substitute for the one above (it does not hold the code, the venv list or the service).

## 2. The branch

```bash
as_app git -C $APP remote add fork "$FORK" 2>/dev/null || as_app git -C $APP remote set-url fork "$FORK"
as_app git -C $APP fetch fork "$BRANCH"
as_app git -C $APP switch -c "$BRANCH" --track "fork/$BRANCH"
as_app git -C $APP log --oneline -1
```

`git switch` keeps untracked files (`data/`, `config.json`, launchers). If `status --porcelain` listed modified
tracked files, `git stash push -m "before the complete release"` first (they stay restorable).

## 3. Python dependencies (a new venv)

The web app no longer uses NiceGUI; the scanner reads text with docTR and one OpenCV package. A new venv beside the
old one keeps the old one for a rollback:

```bash
apt-get update && apt-get install -y python3-venv git g++          # g++ only for the duel engine (step 5)
as_app python3 -m venv $VENV
as_app $VENV/bin/pip install --upgrade pip
as_app $VENV/bin/pip install -r $APP/requirements.txt              # uses the PyTorch CPU index named in it
as_app $VENV/bin/python -c "import fastapi, uvicorn, pydantic, cv2, doctr; print('ok', fastapi.__version__, pydantic.__version__, cv2.__version__)"
```

`requirements.txt` pins `fastapi==0.168.3`, `uvicorn==0.58.0`, `websockets==17.4`, `httptools==0.9.0`,
`python-multipart==0.0.36`, `pydantic==2.14.4`, `py7zr==1.1.4`, and needs `pyyaml`, `requests`, `aiohttp>=3.12`,
`aiofiles`, `Pillow`, `opencv-python>=4.8,<4.10`, `pypdf`, `python-doctr[torch]` (PyTorch from
`https://download.pytorch.org/whl/cpu`), `numpy<2`, `orjson`, `beautifulsoup4`, `werkzeug>=3.1,<4`, `rapidfuzz`.
Tested instead in place (the old venv, after `pip uninstall -y opencv-python-headless opencv-contrib-python nicegui
easyocr ultralytics langdetect`): works as well, but leaves no untouched venv for a rollback.

## 4. Service on port 8080

```bash
mkdir -p /etc/systemd/system/$SVC.d
cat > /etc/systemd/system/$SVC.d/2026-12-complete.conf <<'EOF'
[Service]
WorkingDirectory=/opt/openyugi
Environment=PYTHONUNBUFFERED=1
Environment=OPENYUGI_SHOW_BROWSER=false
# Optional: the strategic computer's highest level on this server (hard costs time without a measured gain)
Environment=OPENYUGI_AI_MAX_LEVEL=normal
ExecStart=
ExecStart=/opt/openyugi/.venv-2026-12/bin/python main.py --host 0.0.0.0 --port 8080 --no-browser
Restart=on-failure
RestartSec=5
TimeoutStopSec=90
EOF
systemctl daemon-reload
systemctl cat $SVC | tail -15
```

If there is no unit yet, the whole one (`/etc/systemd/system/openyugi.service`):

```ini
[Unit]
Description=OpenYuGi
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=openyugi
Group=openyugi
WorkingDirectory=/opt/openyugi
Environment=PYTHONUNBUFFERED=1
Environment=OPENYUGI_SHOW_BROWSER=false
Environment=OPENYUGI_AI_MAX_LEVEL=normal
ExecStart=/opt/openyugi/.venv-2026-12/bin/python main.py --host 0.0.0.0 --port 8080 --no-browser
Restart=on-failure
RestartSec=5
TimeoutStopSec=90

[Install]
WantedBy=multi-user.target
```

(`systemctl daemon-reload && systemctl enable openyugi`.) Other settings: Low Memory mode is a setting
(`low_memory_mode`, `auto` by default: it follows the container's memory; docs/Memory.md), docs/StrategicAI.md
(`OPENYUGI_AI_PLANNERS`, `OPENYUGI_SIMULATIONS`), docs/MultiUser.md.

## 5. The duel engine (optional; needed for engine duels, the strategic computer and simulations)

```bash
cd $APP && as_app $VENV/bin/python -m duel_service.resources install     # downloads ~120 MB, builds, verifies
cd $APP && as_app $VENV/bin/python -m duel_service.resources status | head -20
```

An engine installed earlier in `data/duel` is kept and used. The engine's resources are fetched to the server and
never redistributed (docs/DuelEngine-Licensing.md).

## 6. Start, and what happens at the first start

```bash
systemctl start $SVC; sleep 20
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8080/                       # 200
curl -s http://127.0.0.1:8080/api/v1/session                                         # {"signed_in": false, ...}
journalctl -u $SVC -n 60 --no-pager
ls $APP/data/backups/ | grep before-update                                           # the automatic backup
```

At the first start, automatically and once:

1. a backup of `data/` and `config.json` (`data/backups/openyugi-before-update-v3-*.zip`);
2. the account in `config.json` becomes the first user, role admin, with the **same name and password**
   (`OPENYUGI_ADMIN_USERNAME` / `OPENYUGI_ADMIN_PASSWORD_HASH` still win); its collections, decks and everything else
   stay where they are; nothing is moved or rewritten; API keys without an owner act for it; old sessions end once
   (sign in again);
3. catalog edits are carried into the catalog overlay; manual Cardmarket mappings become stated links.

A second start changes nothing. Further accounts are made by the administrator (Settings → Users, invitations);
open registration stays off. Locked out: `cd $APP && as_app $VENV/bin/python -m src.cli users reset-password <name>`
(docs/MultiUser.md, "Administrator recovery").

Tested on copies of an older installation (4 collections, 374 copies, 8 decks) upgraded from 67286fd and from
6ad0afe1, with packages replaced in place and (from 67286fd) with a new venv as above: the old password signs in, the account is admin, all collections and decks are there, the collection and
deck files and `config.json` are byte for byte unchanged, a second start changes nothing.

## 7. Rollback

```bash
systemctl stop $SVC
rm /etc/systemd/system/$SVC.d/2026-12-complete.conf && systemctl daemon-reload     # the old ExecStart and venv again
as_app git -C $APP switch "$(cat "$BACKUP/git-branch.txt")"                          # or: switch --detach <git-head.txt>
systemctl start $SVC
```

The old version reads `config.json` and `data/` as they were (tested from both versions: it starts and the data
is unchanged). What it does not know: accounts made after the upgrade and their data in `data/users/` (export them
first: Settings → Users → Back up), sharing and trades, catalog edits made in the new version. To go back to exactly
the state before the upgrade:

```bash
systemctl stop $SVC
mkdir /root/openyugi-after-upgrade && tar -C $APP -czpf /root/openyugi-after-upgrade/app.tar.gz --exclude="./.venv*" .
tar -C $APP -xzpf "$BACKUP/openyugi-app.tar.gz"                                     # data, config, code as before
rm /etc/systemd/system/$SVC.d/2026-12-complete.conf 2>/dev/null; systemctl daemon-reload; systemctl start $SVC
```

## 8. Update from `f22be9ee` to `release/2026-12-29`

For an installation that already runs `release/2026-12-complete` at `f22be9ee` with the venv of section 3. The
update holds: upstream's repairs of Low Memory mode (#758: a job cancelled or failed while it waits for memory
frees its slot, limits from the cgroup and the systemd `MemoryMax` above it, "Waiting for free memory" is shown),
YAML Yugi credited in Settings → About, and the MCP tool `deck_simulate`. No package changed (the requirements are
identical) and the data version stays 3, so there is no `pip install`, no migration and no automatic backup at
the start.

```bash
as_app git -C $APP rev-parse --short HEAD   # f22be9ee
as_app git -C $APP status --porcelain       # local changes are kept (no reset, no clean)
systemctl stop $SVC
mkdir -p "$BACKUP" && tar --exclude="./.venv*" --exclude="./data/duel" --exclude="./data/images" -C "$APP" -czpf "$BACKUP/openyugi-app.tar.gz" .
as_app git -C $APP rev-parse HEAD > "$BACKUP/git-head.txt"
as_app git -C $APP fetch fork release/2026-12-29
as_app git -C $APP switch -c release/2026-12-29 --track fork/release/2026-12-29
as_app git -C $APP log --oneline -1
systemctl start $SVC; sleep 20
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8080/                       # 200
journalctl -u $SVC -n 60 --no-pager
```

Rollback (the data is read by `f22be9ee` as it is; tested):

```bash
systemctl stop $SVC
as_app git -C $APP switch release/2026-12-complete    # f22be9ee
systemctl start $SVC
```

Tested on a copy of an older installation (4 collections, 374 copies, 8 decks) on Debian 12 / Python 3.11 with
2 CPUs and 4 GB, exactly this way: `f22be9ee` running on its own venv, then the switch and a restart with the same
venv without `pip` (the venv is unchanged afterwards). Up after 4 s, the old password signs in, collections, decks
and `config.json` unchanged, a second start changes nothing, after the rollback to `f22be9ee` the data is as
before. The way with a new venv (section 3) passed as well.

## Known limitations

- The strategic computer is measured against the Basic AI only (70 % of decided duels at level normal); against
  people it is not measured. Level hard costs time without a measured gain. Multi-turn planning is off.
- Historical formats: no historical ban lists come with it (add them as own lists `TCG-historical` / `OCG-historical`);
  cards behave as they do today.
- The duel engine is optional and built on the server; without it engine duels, the strategic computer and
  simulations are not offered.
- Phone widths are tested in emulated browsers (Chromium, WebKit), not on a physical iPhone; the camera needs HTTPS
  (a reverse proxy) on a phone.
- No MCP tool for simulations (the MCP tool list is at its budget); the REST API has them.
