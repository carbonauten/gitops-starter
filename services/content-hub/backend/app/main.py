from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from .config import get_settings
from .database import ensure_upload_dir, init_database
from .i18n import parse_accept_language, translate
from .routes import ai, analytics, articles, audit, auth, certificates, dashboard, departments, discount_codes, documenso, files, fleet_devices, health, imap_mail, integrations, libreoffice, m365, mail_server, mailbox_org, meetings, monitor, orders, products, publish, reputation, search, shop, shop_auth, shop_customers, shop_returns, strato_automation, sync, user, versions, wopi, workflow, wordpress, wordpress_sites
from .static_assets import media_type_for, resolve_asset_path, resolve_root_file

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
IMMUTABLE_CACHE = "public, max-age=31536000, immutable"

# The app moved from app.carbonauten.com to app.elphen.ag; permanently redirect
# anyone still hitting the old domain (bookmarks, indexed links, stale
# integrations) rather than letting it fall through to whatever else answers
# there. Note: fuckco2.shop runs on this same Railway app - this must stay
# scoped to the exact old app hostname, never a broader carbonauten.com match.
OLD_APP_HOST = "app.carbonauten.com"
NEW_APP_ORIGIN = "https://app.elphen.ag"


def _run_meeting_reminder_job() -> None:
    """Sync entry point for the APScheduler job below. BackgroundScheduler
    runs a job in a plain worker thread (no asyncio event loop of its own),
    so this opens its own non-request DB session - same _SessionLocal()
    pattern the asyncio background loops above use - and drives the async
    send_meeting_reminder via asyncio.run() once per meeting, so a
    slow/hung Graph or SMTP call for one meeting can't stop the others from
    at least being attempted this tick."""
    from .database import _SessionLocal
    from .meeting_service import find_meetings_needing_reminder, send_meeting_reminder

    if _SessionLocal is None:
        return
    settings = get_settings()
    db = _SessionLocal()
    try:
        meetings = find_meetings_needing_reminder(db, window_minutes=settings.meeting_reminder_window_minutes)
        for meeting in meetings:
            try:
                asyncio.run(send_meeting_reminder(db, meeting=meeting))
            except Exception:  # noqa: BLE001
                logger.exception("Meeting reminder failed for meeting %s", meeting.id)
    except Exception:  # noqa: BLE001
        logger.exception("Meeting reminder job failed")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_database(settings.effective_database_url)
    ensure_upload_dir(settings.upload_dir)

    # Thread-based (not asyncio-based) scheduler for the meeting-reminder
    # job: unlike the asyncio.sleep loops below, send_meeting_reminder needs
    # to make blocking SMTP calls (mailbox.org) alongside async Graph calls
    # (Outlook), so a dedicated worker thread is a cleaner fit than wiring
    # that into the main event loop. Created fresh per app instance (not a
    # module-level singleton) so repeated create_app() calls - e.g. one per
    # pytest `client` fixture - each get their own scheduler rather than
    # erroring on a second start() of an already-running one. The app is
    # only ever run as a single uvicorn worker (see deploy/start.sh), so
    # there's no multi-worker duplication concern to guard against here.
    meeting_reminder_scheduler = BackgroundScheduler()
    if settings.meeting_reminders_enabled:
        meeting_reminder_scheduler.add_job(
            _run_meeting_reminder_job,
            "interval",
            minutes=max(1, int(settings.meeting_reminder_interval_minutes or 2)),
            id="meeting_reminders",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        meeting_reminder_scheduler.start()

    async def scheduled_publish_loop():
        from .database import _SessionLocal
        from .workflow_service import process_due_scheduled_articles

        while True:
            await asyncio.sleep(60)
            if _SessionLocal is None:
                continue
            db = _SessionLocal()
            try:
                process_due_scheduled_articles(db)
            except Exception:  # noqa: BLE001
                logger.exception("Scheduled publish loop failed")
            finally:
                db.close()

    async def certificate_reminder_loop():
        from .certificate_service import process_due_certificate_reminders
        from .database import _SessionLocal

        while True:
            await asyncio.sleep(3600)
            if _SessionLocal is None:
                continue
            db = _SessionLocal()
            try:
                await process_due_certificate_reminders(db, send_email=True)
            except Exception:  # noqa: BLE001
                logger.exception("Certificate reminder loop failed")
            finally:
                db.close()

    async def reputation_crawl_loop():
        from .config import get_settings as _settings
        from .database import _SessionLocal
        from .reputation_service import start_crawl

        await asyncio.sleep(120)
        while True:
            if _SessionLocal is None or not _settings().reputation_crawl_enabled:
                await asyncio.sleep(3600)
                continue

            def _run_scheduled() -> None:
                db = _SessionLocal()
                try:
                    start_crawl(db, wait=True)
                finally:
                    db.close()

            try:
                await asyncio.to_thread(_run_scheduled)
            except Exception:  # noqa: BLE001
                logger.exception("Reputation crawl loop failed")
            hours = max(1, int(_settings().reputation_crawl_interval_hours or 6))
            await asyncio.sleep(hours * 3600)

    publish_task = asyncio.create_task(scheduled_publish_loop())
    reminder_task = asyncio.create_task(certificate_reminder_loop())
    reputation_task = asyncio.create_task(reputation_crawl_loop())
    try:
        yield
    finally:
        publish_task.cancel()
        reminder_task.cancel()
        reputation_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await publish_task
        with contextlib.suppress(asyncio.CancelledError):
            await reminder_task
        with contextlib.suppress(asyncio.CancelledError):
            await reputation_task
        if meeting_reminder_scheduler.running:
            meeting_reminder_scheduler.shutdown(wait=False)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version="0.7.0", lifespan=lifespan)

    @app.middleware("http")
    async def attach_language(request: Request, call_next):
        session_language = None
        from .auth import get_session

        session = get_session(request)
        if session and session.get("user"):
            session_language = session["user"].get("language")

        request.state.language = session_language or parse_accept_language(
            request.headers.get("accept-language")
        )
        response = await call_next(request)
        response.headers["Content-Language"] = request.state.language
        return response

    @app.middleware("http")
    async def redirect_old_app_domain(request: Request, call_next):
        host = (request.headers.get("host") or "").split(":")[0].lower()
        if host == OLD_APP_HOST:
            target = f"{NEW_APP_ORIGIN}{request.url.path}"
            if request.url.query:
                target = f"{target}?{request.url.query}"
            return RedirectResponse(url=target, status_code=308)
        return await call_next(request)

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        language = getattr(request.state, "language", settings.default_language)
        detail = exc.detail
        if isinstance(detail, str):
            message = translate(f"errors.{detail}", language)
            if message == f"errors.{detail}":
                message = translate("errors.generic", language)
            code = detail
        else:
            message = translate("errors.generic", language)
            code = "error"
        return JSONResponse(status_code=exc.status_code, content={"error": message, "code": code})

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        language = getattr(request.state, "language", settings.default_language)
        return JSONResponse(
            status_code=422,
            content={
                "error": translate("errors.validation", language),
                "code": "validation_error",
                # exc.errors() includes a "ctx" dict that, for a model/field
                # validator raising a plain ValueError (e.g. a cross-field
                # check in schemas.py), carries the raw exception instance -
                # not JSON-serializable on its own. jsonable_encoder renders
                # it (and anything else non-trivial in there) to a string
                # instead of blowing up the whole response with a 500.
                "details": jsonable_encoder(exc.errors()),
            },
        )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(user.router)
    app.include_router(departments.router)
    app.include_router(articles.router)
    app.include_router(files.router)
    app.include_router(libreoffice.router)
    app.include_router(documenso.router)
    app.include_router(certificates.router)
    app.include_router(products.router)
    app.include_router(discount_codes.router)
    app.include_router(orders.router)
    app.include_router(shop.router)
    app.include_router(shop_auth.router)
    app.include_router(shop_customers.router)
    app.include_router(shop_returns.router)
    app.include_router(reputation.router)
    app.include_router(m365.router)
    app.include_router(mail_server.router)
    app.include_router(fleet_devices.router)
    app.include_router(mailbox_org.router)
    app.include_router(meetings.router)
    app.include_router(wopi.router)
    app.include_router(imap_mail.router)
    app.include_router(strato_automation.router)
    app.include_router(wordpress.router)
    app.include_router(wordpress_sites.router)
    app.include_router(search.router)
    app.include_router(ai.router)
    app.include_router(dashboard.router)
    app.include_router(analytics.router)
    app.include_router(publish.router)
    app.include_router(integrations.router)
    app.include_router(versions.router)
    app.include_router(sync.router)
    app.include_router(workflow.router)
    app.include_router(audit.router)
    app.include_router(monitor.router)

    if STATIC_DIR.exists() and os.getenv("SERVE_STATIC", "true").lower() != "false":

        @app.get("/assets/{asset_name}")
        async def serve_asset(asset_name: str):
            path = resolve_asset_path(STATIC_DIR, asset_name)
            if not path:
                raise HTTPException(status_code=404, detail="not_found")
            return FileResponse(
                path,
                media_type=media_type_for(path),
                headers={"Cache-Control": IMMUTABLE_CACHE},
            )

        @app.get("/{full_path:path}")
        async def spa_fallback(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="not_found")

            root_file = resolve_root_file(STATIC_DIR, full_path)
            if root_file:
                return FileResponse(root_file, media_type=media_type_for(root_file))

            index = STATIC_DIR / "index.html"
            if index.is_file():
                return FileResponse(index, media_type="text/html; charset=utf-8")

            raise HTTPException(status_code=404, detail="not_found")

    return app


app = create_app()
