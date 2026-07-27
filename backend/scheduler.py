import asyncio
import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from config import settings
from database import SessionLocal
from models import SyncConfig
from services import sync_service
from services.transaction_sync import run_capi_backfill, run_transaction_sync

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None


def _parse_cron(cron_str: str) -> dict:
    """Parse a cron string '0 2 * * *' into CronTrigger kwargs."""
    parts = cron_str.strip().split()
    if len(parts) != 5:
        raise ValueError(f"Invalid cron expression: {cron_str}")
    return {
        "minute": parts[0],
        "hour": parts[1],
        "day": parts[2],
        "month": parts[3],
        "day_of_week": parts[4],
    }



def _scheduled_daily_run():
    """
    Combined daily job: GHL→Meta audience sync + Stripe→CAPI conversion sync.
    Sends one email with results from both.
    """
    from services import email_service

    db = SessionLocal()
    sync_run = None
    conversion_stats = None
    anomaly_result = None

    try:
        config = db.query(SyncConfig).order_by(SyncConfig.id.desc()).first()
        if not config:
            logger.warning("Daily run skipped: no sync configuration found")
            return
        if not config.sync_enabled:
            logger.info("Daily run skipped: sync is disabled")
            return
        if sync_service.is_sync_running():
            logger.warning("Daily run skipped: a sync is already running")
            return

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            async def _run():
                nonlocal sync_run, conversion_stats, anomaly_result

                # Part 1: GHL → Meta audience sync (email suppressed)
                # Wrapped so a failure here (e.g. dead meta_access_token) doesn't
                # block Parts 2-6 — Stripe conversion drain MUST keep running
                # even when audience sync is broken. Caller still gets a failure
                # email via send_combined_sync_email's sync_run.status check.
                try:
                    logger.info("Daily run: starting GHL-Meta sync...")
                    await sync_service.run_sync(config.id, db, skip_email=True)
                except Exception as e:
                    logger.error(f"Daily run: GHL-Meta sync failed: {e}", exc_info=True)
                from models import SyncRun
                sync_run = (
                    db.query(SyncRun)
                    .filter_by(config_id=config.id)
                    .order_by(SyncRun.id.desc())
                    .first()
                )

                # Part 2: Meta Insights pull (F1)
                try:
                    from services import meta_insights
                    logger.info("Daily run: pulling Meta insights...")
                    await meta_insights.run_nightly(account_id=None, db=db, days_back=3)
                except Exception as e:
                    logger.error(f"Daily run: meta insights pull failed: {e}", exc_info=True)

                # Part 3: Cohort LTV snapshot recompute (F3)
                try:
                    from services import cohort_ltv
                    logger.info("Daily run: recomputing cohort LTV snapshots...")
                    cohort_ltv.snapshot_all(db)
                except Exception as e:
                    logger.error(f"Daily run: cohort snapshot failed: {e}", exc_info=True)

                # Part 4: Drain Stripe→EventBridge→SQS conversion queue.
                # Each drained message hits process_conversion, which runs the
                # full match → GHL attribution → CAPI send pipeline.
                try:
                    from services import sqs_conversion_drain
                    logger.info("Daily run: draining SQS conversion queue...")
                    await sqs_conversion_drain.drain_queue(db)
                except Exception as e:
                    logger.error(f"Daily run: SQS drain failed: {e}", exc_info=True)

                # Part 5: Anomaly digest (F6) — runs AFTER insights so the rules
                # see today's data. Result is bundled into the daily email.
                try:
                    from services import anomaly_detector
                    logger.info("Daily run: running anomaly detection...")
                    anomaly_result = anomaly_detector.detect_anomalies(
                        account_id=None, db=db, window_days=7,
                    )
                    logger.info(f"Daily run: {anomaly_result['counts']['total']} anomalies detected")
                except Exception as e:
                    logger.error(f"Daily run: anomaly detection failed: {e}", exc_info=True)
                    anomaly_result = None

                # Part 6: Stripe → CAPI conversion sync (historical / fallback)
                if settings.STRIPE_SECRET_KEY:
                    logger.info("Daily run: starting conversion sync...")
                    result = await run_transaction_sync(db, days_back=7)
                    new_txns = result.get("new", 0)
                    if new_txns > 0:
                        logger.info(f"Daily run: {new_txns} new transactions, sending to CAPI...")
                        capi_result = await run_capi_backfill(db, days_back=7, retry_failed=False)
                        result.update(capi_result)
                    conversion_stats = result
                else:
                    conversion_stats = {"status": "skipped"}

            loop.run_until_complete(_run())
        finally:
            loop.close()

        # Send one combined email
        if sync_run:
            try:
                email_service.send_combined_sync_email(sync_run, conversion_stats, anomaly_result)
            except Exception as e:
                logger.error(f"Failed to send combined sync email: {e}")

    except Exception as e:
        logger.error(f"Daily run failed: {e}", exc_info=True)
        if sync_run:
            try:
                from services import email_service
                email_service.send_failure_email(sync_run, str(e))
            except Exception:
                pass
    finally:
        db.close()


def _scheduled_attribution_health_check():
    """Daily attribution-health watcher — separate from the sync job so a
    sync failure doesn't suppress the health email."""
    from services.attribution_watcher import run_daily_check

    db = SessionLocal()
    try:
        run_daily_check(db, send_email_on_ok=False)
    except Exception as e:
        logger.error(f"Attribution health check failed: {e}")
    finally:
        db.close()


def start_scheduler():
    global _scheduler
    cron_kwargs = _parse_cron(settings.SYNC_SCHEDULE_CRON)
    _scheduler = BackgroundScheduler()
    _scheduler.add_job(
        _scheduled_daily_run,
        trigger=CronTrigger(**cron_kwargs),
        id="daily_run",
        name="Daily GHL-Meta + Conversion Sync",
        replace_existing=True,
    )
    # Attribution health check runs 30 min after the main sync — covers any
    # conversions the sync itself emits, plus the prior 24h baseline.
    health_cron = dict(cron_kwargs)
    base_minute = cron_kwargs.get("minute", "0")
    try:
        health_cron["minute"] = str((int(base_minute) + 30) % 60)
        if int(base_minute) + 30 >= 60:
            health_cron["hour"] = str((int(cron_kwargs.get("hour", "0")) + 1) % 24)
    except (ValueError, TypeError):
        health_cron["minute"] = "30"
    _scheduler.add_job(
        _scheduled_attribution_health_check,
        trigger=CronTrigger(**health_cron),
        id="attribution_health_check",
        name="Daily Attribution Health Check",
        replace_existing=True,
    )
    _scheduler.start()
    logger.info(
        f"Scheduler started: daily_run @ {settings.SYNC_SCHEDULE_CRON}, "
        f"attribution_health_check @ {health_cron}"
    )


def shutdown_scheduler():
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")
