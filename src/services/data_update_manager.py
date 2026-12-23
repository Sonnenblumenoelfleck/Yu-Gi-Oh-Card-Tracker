"""Orchestrates all data updates: card databases, Cardmarket data, valuation.

Every update path – settings buttons, database editor, background scheduler –
goes through :class:`DataUpdateManager`, which guarantees:

* only one update job runs at a time (in-process and cross-process lock),
* a failing source never destroys last-known-good data,
* dependent data is refreshed automatically (a new English database triggers
  a Cardmarket mapping rebuild; new prices bump the valuation generation so
  every page shows current values without a restart),
* progress and results are reported to the UI and persisted per source.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from src.services import memory_budget
from src.services.multisource.state import (
    SOURCE_CM_CATALOG,
    SOURCE_CM_PRICE_GUIDE,
    SOURCE_VALUATION,
    SOURCE_YAML_YUGI,
    SOURCE_YGOPRODECK,
    SourceStateStore,
    UpdateLock,
)

logger = logging.getLogger(__name__)

ALL_LANGUAGES = ["en", "de", "fr", "it", "pt"]
ProgressCallback = Callable[[float, str], None]


class UpdateBusyError(RuntimeError):
    """Raised when another update job is already running."""


@dataclass
class JobStatus:
    name: str
    started_at: float = field(default_factory=time.time)
    progress: float = 0.0
    message: str = ""


def _noop_progress(_value: float, _message: str) -> None:
    pass


def upstream_catalog_automation() -> bool:
    """True when the upstream scheduler's reviewed catalog updates are active."""
    try:
        from src.services.sources import UpdateSettings
        from src.services.update_scheduler import switched_off
        settings = UpdateSettings().get()
        return bool(settings["enabled"] and settings["catalog"] and not switched_off())
    except Exception:  # pragma: no cover - settings unreadable: fall back to our own refresh
        return False


class DataUpdateManager:
    def __init__(
        self,
        ygo_service,
        card_db_updater,
        cardmarket,
        valuation,
        state: SourceStateStore,
        lock: Optional[UpdateLock] = None,
        config_getter: Optional[Callable[..., Any]] = None,
        legacy_pricing=None,
        persistence=None,
        history=None,
        use_worker: bool = False,
    ):
        self.ygo_service = ygo_service
        self.card_db_updater = card_db_updater
        self.cardmarket = cardmarket
        self.valuation = valuation
        self.state = state
        self.lock = lock or UpdateLock()
        self._config = config_getter or (lambda key, default=None: default)
        self.legacy_pricing = legacy_pricing
        self.persistence = persistence
        self.history = history
        # Run jobs in a short-lived worker process (keeps the server's RSS small).
        self.use_worker = use_worker
        self.current_job: Optional[JobStatus] = None
        self.last_result: Dict[str, Any] = {}
        self._mapping_db_generation: Optional[int] = None
        self._scheduler_task: Optional[asyncio.Task] = None

    # ------------------------------------------------------------ helpers
    async def _off_loop(self, func, *args, **kwargs):
        return await asyncio.to_thread(func, *args, **kwargs)

    def _progress(self, callback: Optional[ProgressCallback]) -> ProgressCallback:
        def report(value: float, message: str) -> None:
            if self.current_job is not None:
                self.current_job.progress = max(0.0, min(1.0, value))
                self.current_job.message = message
            if callback:
                try:
                    callback(max(0.0, min(1.0, value)), message)
                except Exception:  # UI callbacks must never break an update
                    logger.debug("Progress callback failed", exc_info=True)
        return report

    async def _run_job(self, name: str, coro_factory, progress: Optional[ProgressCallback]):
        with self.lock.acquire(name) as acquired:
            if not acquired:
                running = self.current_job.name if self.current_job else "another update"
                raise UpdateBusyError(f"An update is already running ({running}). Please wait for it to finish.")
            self.current_job = JobStatus(name)
            started = time.monotonic()
            result: Optional[Dict[str, Any]] = None
            error: Optional[str] = None
            try:
                async with memory_budget.heavy(f"data update {name}"):  # shared with the update scheduler's jobs
                    result = dict(await coro_factory(self._progress(progress)) or {})
                result.setdefault("ok", True)
                return result
            except Exception as exc:
                error = str(exc)
                raise
            finally:
                self._release_memory()
                record = dict(result) if result is not None else {"ok": False, "error": error}
                record["duration_seconds"] = round(time.monotonic() - started, 2)
                record["finished_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
                self.last_result[name] = record
                self.current_job = None

    # --------------------------------------------------------- worker process
    def _worker_enabled(self) -> bool:
        import sys

        if getattr(sys, "frozen", False):
            return False
        if os.environ.get("OPENYUGI_UPDATE_IN_PROCESS", "").lower() in {"1", "true", "yes"}:
            return False
        return bool(self.use_worker)

    async def _run_worker(self, args: List[str], report: ProgressCallback) -> Dict[str, Any]:
        import json
        import sys

        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env = dict(os.environ)
        env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["OPENYUGI_DISABLE_SCHEDULER"] = "1"
        env["OPENYUGI_WORKER_PARENT_LOCK"] = "1"
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "src.services.update_worker", *args,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
        )

        async def drain_stderr():
            assert proc.stderr is not None
            async for raw in proc.stderr:
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    logger.info("[update worker] %s", line)

        stderr_task = asyncio.create_task(drain_stderr())
        result: Optional[Dict[str, Any]] = None
        assert proc.stdout is not None
        try:
            async for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").rstrip()
                if line.startswith("PROGRESS "):
                    _tag, value, *message = line.split(" ", 2)
                    try:
                        report(float(value), message[0] if message else "")
                    except ValueError:
                        pass
                elif line.startswith("RESULT "):
                    try:
                        result = json.loads(line[7:])
                    except ValueError:
                        result = None
            await proc.wait()
            await stderr_task
        except asyncio.CancelledError:
            # Server shutdown / cancelled job: never leave an orphaned worker behind.
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            raise
        crashed = result is None
        await self._after_worker(worker_crashed=crashed, returncode=proc.returncode)
        if crashed:
            raise RuntimeError(f"Update worker terminated unexpectedly (exit code {proc.returncode}); "
                               "existing databases were left unchanged")
        if result.get("worker_failed"):
            raise RuntimeError(result.get("error") or "update worker failed")
        return result

    async def _after_worker(self, worker_crashed: bool = False, returncode: Optional[int] = None) -> None:
        """Pick up everything the worker wrote to disk."""
        self.state.reload()
        if worker_crashed:
            for source, entry in self.state.all().items():
                if entry.get("status") == "running":
                    self.state.mark_result(
                        source, False,
                        errors=[f"Update worker terminated unexpectedly (exit code {returncode}); last-known-good data kept"],
                    )
        if hasattr(self.card_db_updater, "reload_reports"):
            self.card_db_updater.reload_reports()
        ui_lang = str(self._config("language", "en") or "en").lower()
        for lang in list(getattr(self.ygo_service, "_cards_cache", {}).keys()):
            self.ygo_service.unload_language(lang)
            self.ygo_service.generation[lang] = self.ygo_service.generation.get(lang, 0) + 1
        try:
            await self.ygo_service.load_card_database(ui_lang)
        except Exception as exc:  # the UI loads lazily again if this fails
            logger.warning("Reloading %s database after update failed: %s", ui_lang, exc)
        await self._off_loop(self.cardmarket.ensure_loaded)
        if self.legacy_pricing is not None and hasattr(self.legacy_pricing, "reload_if_changed"):
            await self._off_loop(self.legacy_pricing.reload_if_changed)
        self._release_memory()

    def _release_memory(self) -> None:
        """Free data only needed during updates (YAML Yugi, unused English reference)."""
        if hasattr(self.card_db_updater, "release_cache"):
            self.card_db_updater.release_cache()
        ui_lang = str(self._config("language", "en") or "en").lower()
        if ui_lang != "en" and self._config("unload_reference_after_update", True):
            if hasattr(self.ygo_service, "unload_language"):
                self.ygo_service.unload_language("en")
        import gc
        gc.collect()
        try:  # return freed heap pages to the OS (glibc only)
            import ctypes
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):
            pass

    def known_languages(self) -> List[str]:
        """Languages to keep updated automatically: English, the UI language and existing databases."""
        langs = ["en"]
        ui_lang = str(self._config("language", "en") or "en").lower()
        if ui_lang in ALL_LANGUAGES and ui_lang not in langs:
            langs.append(ui_lang)
        for lang in ALL_LANGUAGES:
            if lang not in langs and os.path.exists(self.ygo_service._get_db_file(lang)):
                langs.append(lang)
        return langs

    # ----------------------------------------------------- card databases
    async def update_card_database(self, language: str, progress: Optional[ProgressCallback] = None) -> Dict[str, Any]:
        async def job(report: ProgressCallback):
            if self._worker_enabled():
                return await self._run_worker(["card-db", language], report)
            report(0.05, f"Updating {language.upper()} card database (YGOPRODeck + YAML Yugi)...")
            result = await self.card_db_updater.update_language(language)
            report(0.8, "Refreshing Cardmarket product mapping...")
            await self._refresh_mapping_if_needed(report)
            report(1.0, "Card database updated.")
            return result

        return await self._run_job(f"card_db_{language}", job, progress)

    async def update_all_languages(self, progress: Optional[ProgressCallback] = None, languages: Optional[List[str]] = None) -> Dict[str, Any]:
        langs = list(languages or ALL_LANGUAGES)
        if "en" in langs:  # English first: it is the identity and pricing reference
            langs.remove("en")
            langs.insert(0, "en")

        async def job(report: ProgressCallback):
            if self._worker_enabled():
                return await self._run_worker(["card-db", *langs], report)
            results, errors = {}, {}
            for index, lang in enumerate(langs):
                report(index / (len(langs) + 1), f"Updating {lang.upper()} card database...")
                try:
                    results[lang] = await self.card_db_updater.update_language(lang)
                except Exception as exc:  # continue with the remaining languages
                    logger.error("Update of %s failed: %s", lang, exc)
                    errors[lang] = str(exc)
            report(len(langs) / (len(langs) + 1), "Refreshing Cardmarket product mapping...")
            await self._refresh_mapping_if_needed(report)
            report(1.0, "All language databases updated.")
            total = sum(r.get("cards", 0) for r in results.values())
            return {"ok": not errors, "languages": results, "errors": errors, "cards": total}

        return await self._run_job("card_db_all", job, progress)

    # ------------------------------------------------------------- prices
    async def _english_cards(self, report: ProgressCallback):
        cards = self.ygo_service._cards_cache.get("en")
        if cards is None:
            if not os.path.exists(self.ygo_service._get_db_file("en")):
                report(0.05, "English reference database missing - downloading it first...")
                await self.card_db_updater.update_language("en")
            cards = await self.ygo_service.load_card_database("en")
        return cards

    def _other_loaded_cards(self):
        extra = []
        for lang, cards in getattr(self.ygo_service, "_cards_cache", {}).items():
            if lang != "en":
                extra.extend(cards)
        return extra

    async def _refresh_mapping_if_needed(self, report: ProgressCallback, force: bool = False, catalog_sha: Optional[str] = None) -> bool:
        if not os.path.exists(self.cardmarket.catalog_path):
            return False
        en_generation = self.ygo_service.generation.get("en", 0)
        mapping_missing = not os.path.exists(self.cardmarket.mapping_path)
        policy_changed = self.cardmarket.mapping.meta.get("reprint_policy") not in (None, self.cardmarket.contested_policy())
        if not (force or mapping_missing or policy_changed or self._mapping_db_generation != en_generation):
            return False
        en_cards = await self._english_cards(report)
        if not en_cards:
            return False
        await self._off_loop(self.cardmarket.rebuild_mapping, en_cards, self._other_loaded_cards(), catalog_sha)
        self._mapping_db_generation = self.ygo_service.generation.get("en", 0)
        self.state.update_stats(SOURCE_CM_CATALOG, self.cardmarket.mapping.stats)
        return True

    async def update_supplements(self, progress: Optional[ProgressCallback] = None) -> Dict[str, Any]:
        """Refresh YAML Yugi and apply the localized supplements to every loaded language database."""
        async def job(report: ProgressCallback):
            report(0.05, "Checking YAML Yugi...")
            await self._off_loop(self.card_db_updater.refresh_yaml_yugi)
            out: Dict[str, Any] = {}
            langs = self.known_languages()
            for i, lang in enumerate(langs):
                report(0.1 + 0.85 * i / max(1, len(langs)), f"Applying localized printings ({lang})...")
                out[lang] = await self.ygo_service.apply_supplements(lang)
                self.ygo_service.generation[lang] = self.ygo_service.generation.get(lang, 0) + 1
            self.state.mark_result(SOURCE_YAML_YUGI, True, changed=True, stats={"languages": out})
            return {"languages": out}
        return await self._run_job("supplements", job, progress)

    async def update_prices(self, progress: Optional[ProgressCallback] = None, force_mapping: bool = False) -> Dict[str, Any]:
        async def job(report: ProgressCallback):
            if self._worker_enabled():
                return await self._run_worker(["prices", *(["--force-mapping"] if force_mapping else [])], report)
            report(0.05, "Downloading Cardmarket product catalog and price guide...")
            downloads = await self._off_loop(self.cardmarket.download)
            catalog = downloads.get(SOURCE_CM_CATALOG, {})
            guide = downloads.get(SOURCE_CM_PRICE_GUIDE, {})
            if not guide.get("available"):
                raise RuntimeError(f"Cardmarket price guide unavailable: {guide.get('error')}")
            report(0.4, "Building Cardmarket product mapping...")
            rebuilt = False
            if catalog.get("available"):
                rebuilt = await self._refresh_mapping_if_needed(
                    report, force=force_mapping or bool(catalog.get("changed")), catalog_sha=catalog.get("sha256")
                )
            report(0.7, "Loading prices...")
            await self._off_loop(self.cardmarket.ensure_loaded)
            summary = await self._off_loop(self.cardmarket.summary)
            self.state.update_stats(SOURCE_CM_PRICE_GUIDE, {
                key: summary.get(key) for key in (
                    "price_entries", "printing_slots_priced", "printing_slots_total", "pricing_coverage_pct",
                    "mapped_without_price", "price_guide_created_at", "price_guide_stale", "metric_label",
                )
            })
            self.state.update_stats(SOURCE_CM_CATALOG, {
                key: summary.get(key) for key in ("mapping_coverage_pct", "manual_mappings", "manual_blocks", "mapping_built_at")
            })
            report(0.8, "Recording price history for owned cards and revaluing collections...")
            valuation = await self._off_loop(self.record_owned_history_and_value)
            report(1.0, "Prices updated.")
            return {
                "ok": bool(guide.get("ok")) and bool(catalog.get("ok", True)),
                "downloads": downloads,
                "mapping_rebuilt": rebuilt,
                "summary": summary,
                "valuation": valuation,
            }

        return await self._run_job("prices", job, progress)

    def record_owned_history_and_value(self) -> Dict[str, Any]:
        """Store today's price for every owned printing (powers price charts) and value collections."""
        started = time.monotonic()
        persistence = self.persistence
        if persistence is None:
            return {}
        snapshot_date = (self.cardmarket.price_created_at or datetime.now().strftime("%Y-%m-%d"))[:10]
        legacy = self.legacy_pricing
        if legacy is not None and hasattr(legacy, "reload_if_changed"):
            legacy.reload_if_changed()
        written = 0
        seen_points: Dict[Any, Dict[str, Any]] = {}
        per_collection: Dict[str, Any] = {}
        for filename in persistence.list_collections():
            try:
                collection = persistence.load_collection(filename)
            except Exception as exc:
                logger.warning("Skipping collection %s during valuation: %s", filename, exc)
                continue
            # With the update scheduler collecting Cardmarket's daily files, the price book has every product's
            # history; points from the older mapping would only repeat (or contradict) them.
            upstream = bool(getattr(self.cardmarket, "_upstream_active", lambda: False)())
            if legacy is not None and not upstream:
                for c_card in collection.cards:
                    for variant in c_card.variants:
                        if variant.total_quantity <= 0:
                            continue
                        quote = self.cardmarket.quote(c_card.card_id, variant.set_code, variant.rarity)
                        if quote.has_price and quote.source == "cardmarket_price_guide":
                            key = (str(c_card.card_id), str(variant.variant_id))
                            if key not in seen_points:
                                seen_points[key] = {
                                    "subject": {"kind": "variant", "card_id": key[0], "variant_id": key[1]},
                                    "source": "cardmarket-priceguide", "currency": "EUR",
                                    "price_type": quote.metric or "trend", "observed_at": snapshot_date,
                                    "price": quote.price,
                                }
            valuation = self.valuation.value_collection(collection)
            per_collection[filename] = valuation.to_dict()
            if self.history is not None:
                try:
                    self.history.record(filename, valuation)
                except OSError as exc:
                    logger.warning("Could not record valuation snapshot for %s: %s", filename, exc)
        if seen_points and legacy is not None:
            history = getattr(legacy, "history", None)
            if history is not None:
                # Price history (#603) is the store of record; one point per owned printing and day.
                result = history.add_points(list(seen_points.values()),
                                            summary=f"Owned printings price snapshot ({len(seen_points)} prices)")
                written = int(result.get("accepted", 0))
            else:  # pragma: no cover - pre-#603 pricing service
                for (cid, vid), pt in seen_points.items():
                    series = legacy.daily_pricing.setdefault(cid, {}).setdefault(vid, {}).setdefault("cardmarket", {})
                    if series.get(snapshot_date) != pt["price"]:
                        series[snapshot_date] = pt["price"]
                        written += 1
                if written:
                    legacy._save_json(legacy.daily_pricing_file, legacy.daily_pricing)
        totals = {
            "collections": len(per_collection),
            "history_points_written": written,
            "collections_detail": {
                name: {k: v.get(k) for k in ("total_value", "coverage_pct", "total_qty", "priced_qty", "unpriced_qty",
                                             "stale_qty", "ambiguous_qty", "fallback_enabled", "fallback_value",
                                             "combined_value")}
                for name, v in per_collection.items()
            },
        }
        self.state.mark_result(SOURCE_VALUATION, True, changed=True, stats=totals, duration=time.monotonic() - started)
        return totals

    # ---------------------------------------------------------- scheduler
    def _interval_hours(self, key: str, default: float) -> float:
        try:
            return max(1.0, float(self._config(key, default)))
        except (TypeError, ValueError):
            return default

    def _due(self, source: str, hours: float) -> bool:
        last = self.state.get(source).get("last_attempt")
        if not last:
            return True
        try:
            then = datetime.fromisoformat(last)
        except ValueError:
            return True
        if then.tzinfo is None:
            then = then.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - then).total_seconds() >= hours * 3600

    async def run_due_updates(self) -> Dict[str, Any]:
        """One scheduler tick: run every update whose interval has elapsed."""
        if not self._config("auto_update_enabled", True):
            return {"skipped": "disabled"}
        if self.lock.locked:
            return {"skipped": "busy"}
        ran: Dict[str, Any] = {}
        db_hours = self._interval_hours("auto_update_db_hours", 24)
        yy_hours = self._interval_hours("auto_update_yaml_yugi_hours", 24)
        price_hours = self._interval_hours("auto_update_prices_hours", 24)
        try:
            if upstream_catalog_automation():
                # The reviewed automatic catalog updates (update_scheduler) keep the card databases
                # current; a raw refresh here would bypass their review. Only the localized
                # supplements are applied, without another YGOPRODeck download.
                if self._due(SOURCE_YAML_YUGI, yy_hours):
                    ran["supplements"] = await self.update_supplements()
            elif self._due(SOURCE_YGOPRODECK, db_hours) or self._due(SOURCE_YAML_YUGI, yy_hours):
                ran["card_db"] = await self.update_all_languages(languages=self.known_languages())
            if self._due(SOURCE_CM_PRICE_GUIDE, price_hours) or self._due(SOURCE_CM_CATALOG, price_hours):
                ran["prices"] = await self.update_prices()
        except UpdateBusyError:
            ran["skipped"] = "busy"
        except Exception as exc:
            logger.error("Scheduled update failed: %s", exc, exc_info=True)
            ran["error"] = str(exc)
        return ran

    def start_scheduler(self, initial_delay: float = 120.0, tick_seconds: float = 900.0) -> None:
        if os.environ.get("OPENYUGI_DISABLE_SCHEDULER", "").lower() in {"1", "true", "yes"}:
            logger.info("Automatic data updates disabled by OPENYUGI_DISABLE_SCHEDULER")
            return
        if self._scheduler_task is not None and not self._scheduler_task.done():
            return
        try:  # optional overrides, e.g. for test deployments
            if os.environ.get("OPENYUGI_SCHEDULER_DELAY"):
                initial_delay = max(0.0, float(os.environ["OPENYUGI_SCHEDULER_DELAY"]))
            if os.environ.get("OPENYUGI_SCHEDULER_TICK"):
                tick_seconds = max(1.0, float(os.environ["OPENYUGI_SCHEDULER_TICK"]))
        except ValueError:
            pass

        async def loop():
            await asyncio.sleep(initial_delay)
            while True:
                try:
                    result = await self.run_due_updates()
                    if result and result != {"skipped": "disabled"}:
                        logger.info("Scheduler tick: %s", {k: (v.get("ok") if isinstance(v, dict) else v) for k, v in result.items()})
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Scheduler tick crashed")
                await asyncio.sleep(tick_seconds)

        self._scheduler_task = asyncio.get_running_loop().create_task(loop())
        logger.info("Automatic data update scheduler started")

    async def stop_scheduler(self) -> None:
        if self._scheduler_task is not None:
            self._scheduler_task.cancel()
            try:
                await self._scheduler_task
            except (asyncio.CancelledError, Exception):
                pass
            self._scheduler_task = None

    # ------------------------------------------------------------- status
    def status(self) -> Dict[str, Any]:
        job = self.current_job
        return {
            "running": job is not None,
            "job": job.name if job else None,
            "progress": job.progress if job else None,
            "message": job.message if job else None,
            "sources": self.state.all(),
            "last_result": self.last_result,
            "merge_reports": getattr(self.card_db_updater, "last_reports", {}),
        }
