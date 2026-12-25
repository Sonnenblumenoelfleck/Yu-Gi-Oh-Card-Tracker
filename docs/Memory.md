# Memory and background work

OpenYuGi keeps the card catalogs of the languages you use, the price book and a few indexes in memory, so that
lists, searches and the deck tools answer at once. Expensive work, such as collecting prices, building values,
updating the catalog or building indexes, needs a lot more memory for a short time. This page explains how the
app keeps that work in bounds, what **Low Memory mode** does and how to measure memory correctly.

## What runs where

| Work | Where it runs | After it finished |
|---|---|---|
| Cardmarket and TCGplayer prices, TCGplayer products, TCGTracking links, values, thinning of old price files | In a **child process** of its own (`src/services/job_child.py`) | The process exits; all of its memory goes back to the system |
| Advisor index, edition index, deep deck generation | In a child process, as before | The process exits |
| Older Cardmarket mapping (phase 1) | In the update worker process, as before | The process exits |
| Catalog update and repair, localized supplements (YAML Yugi), set lists, exchange rates | In the server: they change the catalogs it has loaded | Memory is collected and given back (`malloc_trim`) |

All of them take a turn on **one shared slot for expensive work** (`src/services/memory_budget.py`). Normal work
in the collection, browsing and duels never waits for it.

| Mode | Expensive jobs at a time |
|---|---|
| Low Memory mode on | 1 |
| Low Memory mode off | half the CPUs, at most 3 |

## Low Memory mode

**Settings → Performance** shows the memory limit and the CPUs the app found, the jobs that run right
now and the memory of the server process. You can choose between these settings:

| Setting | Behaviour |
|---|---|
| **Auto** (default) | On when the container or machine has **6 GB or less** |
| **On** | Always on |
| **Off** | Always off |

The limits are read from the container's cgroup (`memory.max`, `cpu.max`; cgroup v1 too), not from the host. In
a Proxmox LXC with 4 GB, Auto therefore switches the mode on.

In Low Memory mode:

- Expensive jobs run **one at a time**. A deck generation that has to wait says what it waits for.
- An expensive job that got its turn **waits up to two minutes while the container is short of memory**. The
  signal is the cgroup's pressure information: work waited for memory in at least 10 % of the last 10 s.
- After an update the English reference catalog is let go again when your interface language is not English
  (`unload_reference_after_update`, on by default).

The setting is `low_memory_mode` in `config.json` (`auto`, `on`, `off`). Programs and assistants read and change it with
`GET`/`PATCH /api/v1/settings/memory` (changing needs the scope `admin`).

## Settings for the environment

| Variable | Effect |
|---|---|
| `OPENYUGI_JOBS_IN_PROCESS=1` | Run the file jobs inside the server again, as before (for debugging) |
| `MALLOC_ARENA_MAX` | If set, the app leaves glibc's arena count alone; otherwise it limits it to 2 at the start |
| `OPENYUGI_ACCOUNT_IDLE_MINUTES` | Minutes after which an unused account's services leave memory (default 30, at least 1) |
| `OPENYUGI_ACCOUNTS_IN_MEMORY` | Accounts whose services stay in memory at most (default 16, at least 2) |

## Accounts in memory (multi-user)

Each account has its own instances of the services that hold its data (persistence, operations, history, ledger,
scan session, and so on; `src/core/user_scope.py`). They stay in memory while the account is used and leave it:

- when nobody used the account for `OPENYUGI_ACCOUNT_IDLE_MINUTES` (default 30; checked every minute by
  `src/services/account_memory.py`), and
- when more than `OPENYUGI_ACCOUNTS_IN_MEMORY` accounts (default 16) are in memory, the one used longest ago first, at
  the end of a request.

An account goes **as a whole**: every service drops its instances of that account at the same time, because they
refer to each other (an account's operations hold its persistence). Before, each service dropped its oldest instance
by itself; with more than 16 active accounts an account's operations could keep a persistence that a new instance had
replaced, and a scan session went without its worker being stopped. An account stays while a request runs for it
(an open page's live channel counts) or while its scan session has pictures to read or cards to save; a request
that comes while its account is being released waits for that (in a thread, not in the event loop) and then gets new
instances. The taken-over account (`data/`) always stays. Nothing is lost when an account goes: every change is
saved when it is made, and the next request reads the account's files again.

Measured (25 December 2026, 2 CPUs / 4 GB, 10 accounts with 1000 copies each, 5 minutes of browsing, deck building,
generator runs, advisor and duels, then idle): an account's own services hold little, about 1 MB (its collections,
history, ledger); releasing the ten frees 8.5 of their 9.5 MB. The container's memory does not go down after the
release, and `malloc_trim` afterwards changes nothing either: what the server holds is live data, not freed heap.
After the start the server holds about 350 MB; its first use adds about 300 MB that stay (tracemalloc): the English
card catalog as objects with its lookup tables (about 200 MB, loaded once and shared by all accounts, no second copy),
the Cardmarket catalog, the advisor index and the duel engine's card table (about 15 MB each). So the release is above
all a fix of consistency; for memory it matters only with many accounts or large collections.

## Measuring memory correctly

In a container, `free` and most dashboards add the **file cache** to the used memory. The kernel keeps file
contents in memory as long as nothing else needs that memory, and drops them as soon as something does. A large
file cache after a price update is normal and not a leak.

| Value (cgroup v2, `/sys/fs/cgroup/…`) | Meaning |
|---|---|
| `memory.current` | Everything the container uses, file cache included |
| `memory.stat` → `anon` | Memory of the processes themselves: this is what leaks would show in |
| `memory.stat` → `file` | File cache: can be dropped at any time |
| `memory.peak` | Highest `memory.current` since the start |
| `memory.events` → `oom_kill` | Processes the kernel killed for lack of memory |
| `memory.pressure`, `io.pressure` | How long work had to wait for memory or the disk |
| `/proc/<pid>/smaps_rollup` → `Pss` | Memory of one process, shared pages divided between those that share them |

From the Proxmox host, `pct exec <id> -- cat /sys/fs/cgroup/memory.stat` shows these values for the container.

## A leak that was fixed

Before this change, every step of expensive work in the server ended with `gc.freeze()`. That call set aside
everything alive at that moment, including the step's own result and whatever its caller still held, such as a
whole parsed catalog view or a downloaded catalog. Objects in a reference circle that are set aside are never
freed. A catalog update that changed nothing therefore left about **700 MB** in the server. The job is retried
after a failure, so memory kept growing until the container ran out of it.

Now the collector is only switched back on after such a step. `settle()` (unfreeze, collect, freeze) runs only
when no expensive work is in progress: after every expensive job and after the start. At that moment only what
lasts is set aside, and whatever gets set aside too early is looked at again the next time.

## What still needs much memory

| Work | Memory | Where |
|---|---|---|
| Localized supplements (YAML Yugi) | About +500 MB for about 20 s, of which about 150 MB stays until the next collection | In the server: it builds the whole catalog view anew and swaps it |
| Catalog update | About +100 MB that stays (a fresh catalog view) | In the server |
| Phase-1 database worker (`update_worker card-db`) | About 1 GB for about 30 s | Child process, exits afterwards |
| Scanner | About 420 MB for the libraries (torch, EasyOCR, DocTR) plus the OCR models, loaded on the first scan | Stays in the server until it restarts |

With a 4 GB limit these fit, one at a time. They are candidates for further child processes.
