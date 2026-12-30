from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..ai_service import ai_configured, summarize_article
from ..auth import get_session, new_oauth_state, set_session
from ..database import get_db
from ..dependencies import get_current_user, require_it_master
from ..entra_config_service import clear_stored_entra_credentials, entra_status, save_entra_credentials
from ..integrations_service import (
    complete_microsoft_connection,
    complete_notion_connection,
    disconnect_integration,
    integrations_overview,
    list_microsoft_channels,
    list_microsoft_teams,
    list_notion_databases,
    microsoft_authorize_url,
    notion_authorize_url,
)
from ..outlook_service import (
    complete_outlook_connection,
    disconnect_outlook,
    fetch_outlook_messages,
    get_outlook_message,
    outlook_authorize_url,
    outlook_status,
    save_outlook_message,
)
from ..publish_service import update_publish_settings
from ..schemas import (
    EntraConfigSaveRequest,
    OutlookMailSaveRequest,
    OutlookMailSummarizeRequest,
    SignalLinkCompleteRequest,
    SignalSendRequest,
)
from ..signal_service import (
    complete_signal_link,
    disconnect_signal,
    fetch_signal_messages,
    send_signal_message,
    signal_service_reachable,
    signal_status,
    start_signal_link,
)

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


def _publish_redirect(status: str, provider: str) -> RedirectResponse:
    return RedirectResponse(url=f"/publish?integration={provider}&status={status}", status_code=302)


def _mail_redirect(status: str) -> RedirectResponse:
    return RedirectResponse(url=f"/imap-mail?outlook={status}", status_code=302)


@router.get("/status")
def integration_status_route(
    db: Session = Depends(get_db),
    _admin: dict = Depends(require_it_master),
) -> dict:
    return integrations_overview(db)


@router.get("/microsoft/connect")
async def microsoft_connect(request: Request, db: Session = Depends(get_db)) -> RedirectResponse:
    state = new_oauth_state()
    session = get_session(request) or {}
    session["integration_oauth_state"] = state
    session["integration_provider"] = "microsoft"
    response = RedirectResponse(url=microsoft_authorize_url(state, db), status_code=302)
    set_session(response, session)
    return response


@router.get("/microsoft/callback")
async def microsoft_callback(
    request: Request,
    db: Session = Depends(get_db),
    code: Optional[str] = None,
    state: Optional[str] = None,
) -> RedirectResponse:
    session = get_session(request) or {}
    expected_state = session.get("integration_oauth_state")
    if not code or not state or state != expected_state:
        return _publish_redirect("error", "microsoft")

    user = session.get("user")
    if not user:
        raise HTTPException(status_code=401, detail="unauthorized")

    try:
        result = await complete_microsoft_connection(db, code=code, connected_by=user)
        update_publish_settings(
            db,
            {
                "outlook_enabled": True,
                "outlook_sender_id": result["outlook_sender_id"],
            },
        )
    except HTTPException:
        return _publish_redirect("error", "microsoft")

    response = _publish_redirect("success", "microsoft")
    session.pop("integration_oauth_state", None)
    session.pop("integration_provider", None)
    set_session(response, session)
    return response


@router.delete("/microsoft")
def microsoft_disconnect(
    db: Session = Depends(get_db),
    _admin: dict = Depends(require_it_master),
) -> dict:
    disconnect_integration(db, "microsoft")
    update_publish_settings(
        db,
        {
            "teams_enabled": False,
            "teams_team_id": "",
            "teams_channel_id": "",
            "outlook_enabled": False,
            "outlook_sender_id": "",
        },
    )
    return {"ok": True}


@router.get("/microsoft/teams")
async def microsoft_teams(
    db: Session = Depends(get_db),
    _admin: dict = Depends(require_it_master),
) -> dict:
    return {"teams": await list_microsoft_teams(db)}


@router.get("/microsoft/teams/{team_id}/channels")
async def microsoft_channels(
    team_id: str,
    db: Session = Depends(get_db),
    _admin: dict = Depends(require_it_master),
) -> dict:
    return {"channels": await list_microsoft_channels(db, team_id)}


@router.get("/notion/connect")
async def notion_connect(request: Request) -> RedirectResponse:
    state = new_oauth_state()
    session = get_session(request) or {}
    session["integration_oauth_state"] = state
    session["integration_provider"] = "notion"
    response = RedirectResponse(url=notion_authorize_url(state), status_code=302)
    set_session(response, session)
    return response


@router.get("/notion/callback")
async def notion_callback(
    request: Request,
    db: Session = Depends(get_db),
    code: Optional[str] = None,
    state: Optional[str] = None,
) -> RedirectResponse:
    session = get_session(request) or {}
    expected_state = session.get("integration_oauth_state")
    if not code or not state or state != expected_state:
        return _publish_redirect("error", "notion")

    user = session.get("user")
    if not user:
        raise HTTPException(status_code=401, detail="unauthorized")

    try:
        await complete_notion_connection(db, code=code, connected_by=user)
        update_publish_settings(db, {"notion_enabled": True})
    except HTTPException:
        return _publish_redirect("error", "notion")

    response = _publish_redirect("success", "notion")
    session.pop("integration_oauth_state", None)
    session.pop("integration_provider", None)
    set_session(response, session)
    return response


@router.delete("/notion")
def notion_disconnect(
    db: Session = Depends(get_db),
    _admin: dict = Depends(require_it_master),
) -> dict:
    disconnect_integration(db, "notion")
    update_publish_settings(
        db,
        {
            "notion_enabled": False,
            "notion_database_id": "",
        },
    )
    return {"ok": True}


@router.get("/notion/databases")
async def notion_databases(
    db: Session = Depends(get_db),
    _admin: dict = Depends(require_it_master),
) -> dict:
    return {"databases": await list_notion_databases(db)}


@router.get("/outlook/status")
def outlook_status_route(
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    return outlook_status(db, user_id=user.get("db_id", ""))


@router.get("/outlook/connect")
async def outlook_connect(
    request: Request,
    db: Session = Depends(get_db),
) -> RedirectResponse:
    state = new_oauth_state()
    session = get_session(request) or {}
    if "user" not in session:
        raise HTTPException(status_code=401, detail="unauthorized")
    session["integration_oauth_state"] = state
    session["integration_provider"] = "outlook"
    response = RedirectResponse(url=outlook_authorize_url(state, db=db), status_code=302)
    set_session(response, session)
    return response


@router.get("/entra/status")
def entra_config_status(
    db: Session = Depends(get_db),
    _user: dict = Depends(require_it_master),
) -> dict:
    return entra_status(db)


@router.put("/entra/config")
def entra_config_save(
    payload: EntraConfigSaveRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_it_master),
) -> dict:
    return {
        "entra": save_entra_credentials(
            db,
            tenant_id=payload.tenant_id,
            client_id=payload.client_id,
            client_secret=payload.client_secret,
            actor=user,
        )
    }


@router.delete("/entra/config")
def entra_config_clear(
    db: Session = Depends(get_db),
    _user: dict = Depends(require_it_master),
) -> dict:
    return {"entra": clear_stored_entra_credentials(db)}


@router.get("/outlook/callback")
async def outlook_callback(
    request: Request,
    db: Session = Depends(get_db),
    code: Optional[str] = None,
    state: Optional[str] = None,
) -> RedirectResponse:
    session = get_session(request) or {}
    expected_state = session.get("integration_oauth_state")
    if not code or not state or state != expected_state:
        return _mail_redirect("error")

    user = session.get("user")
    if not user:
        raise HTTPException(status_code=401, detail="unauthorized")

    try:
        await complete_outlook_connection(db, code=code, user=user)
    except HTTPException:
        return _mail_redirect("error")

    response = _mail_redirect("success")
    session.pop("integration_oauth_state", None)
    session.pop("integration_provider", None)
    set_session(response, session)
    return response


@router.delete("/outlook")
def outlook_disconnect(
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    disconnect_outlook(db, user_id=user.get("db_id", ""))
    return {"ok": True}


@router.get("/outlook/mail")
async def outlook_mail_list(
    q: Optional[str] = None,
    top: int = 25,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    messages = await fetch_outlook_messages(
        db,
        user_id=user.get("db_id", ""),
        top=top,
        search=q or "",
    )
    return {"messages": messages}


@router.get("/outlook/mail/message")
async def outlook_mail_get(
    id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    message = await get_outlook_message(db, user_id=user.get("db_id", ""), message_id=id)
    return {"message": message}


@router.post("/outlook/mail/save")
async def outlook_mail_save(
    payload: OutlookMailSaveRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    saved = await save_outlook_message(
        db,
        user_id=user.get("db_id", ""),
        user=user,
        message_id=payload.message_id,
        destination=payload.destination,
    )
    return {"saved": saved}


@router.post("/outlook/mail/summarize")
async def outlook_mail_summarize(
    payload: OutlookMailSummarizeRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    if not ai_configured():
        raise HTTPException(status_code=503, detail="ai_not_configured")
    message = await get_outlook_message(db, user_id=user.get("db_id", ""), message_id=payload.message_id)
    summary = summarize_article(
        title=str(message.get("subject") or ""),
        content=str(message.get("body") or ""),
        language=payload.language,
    )
    if not summary:
        raise HTTPException(status_code=502, detail="ai_summary_failed")
    return {"summary": summary}


@router.get("/signal/status")
async def signal_status_route(
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    status = signal_status(db, user_id=user.get("db_id", ""))
    status["service_reachable"] = await signal_service_reachable()
    return status


@router.post("/signal/link/start")
async def signal_link_start(
    request: Request,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    result = await start_signal_link(device_name="elphen")
    session = get_session(request) or {}
    session["signal_link_accounts_before"] = result["accounts_before"]
    # Store the snapshot server-side via the session cookie so link/complete
    # can diff against it without trusting a client-supplied list.
    response = JSONResponse({"qr_data_url": result["qr_data_url"]})
    set_session(response, session)
    return response


@router.post("/signal/link/complete")
async def signal_link_complete(
    request: Request,
    payload: SignalLinkCompleteRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    session = get_session(request) or {}
    accounts_before = session.get("signal_link_accounts_before", payload.accounts_before)
    result = await complete_signal_link(
        db,
        user_id=user.get("db_id", ""),
        accounts_before=accounts_before,
    )
    if not result.get("connected"):
        return result
    session.pop("signal_link_accounts_before", None)
    response = JSONResponse(result)
    set_session(response, session)
    return response


@router.delete("/signal")
async def signal_disconnect(
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    await disconnect_signal(db, user_id=user.get("db_id", ""))
    return {"ok": True}


@router.get("/signal/messages")
async def signal_messages_route(
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    messages = await fetch_signal_messages(db, user_id=user.get("db_id", ""))
    return {"messages": messages}


@router.post("/signal/send")
async def signal_send_route(
    payload: SignalSendRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> dict:
    await send_signal_message(
        db,
        user_id=user.get("db_id", ""),
        to_number=payload.to,
        text=payload.message,
    )
    return {"ok": True}
