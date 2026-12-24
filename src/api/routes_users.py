"""Accounts (multi-user, fork): ``/api/v1/users`` for administrators, ``/api/v1/session/profile`` for everybody's own.

Administrators create accounts, change names, roles and state, reset passwords and end an account's sessions. They
do not see other accounts' data through these routes: only what the account list holds (never a password hash).
The last active administrator can neither lose the role nor be deactivated. Deactivating an account, changing its
role or its password ends its sessions; its keys stop working while it is deactivated.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field

from src.api.auth import Principal, get_principal, public_route, require_scope
from src.api.common import ADMIN, _io_bound, make_router
from src.services import personal_backup
from src.services.api_key_service import FailedAttemptLimiter
from src.services.invitations import InvitationError, invitations
from src.services.users import MAX_DISPLAY_NAME_LENGTH, MAX_PASSWORD_LENGTH, MAX_USERNAME_LENGTH, AccountError, user_store
from src.web import live, sessions

router = make_router("users")
Role = Literal["admin", "user"]


class Account(BaseModel):
    id: str = Field(..., description="Immutable; names the account everywhere")
    username: str
    display_name: str = ""
    email: str = ""
    role: Role
    active: bool
    created_at: str
    last_login_at: str = ""
    password_changed_at: str = ""
    bootstrap: bool = Field(False, description="The account taken over from the single-user installation")
    sessions: int = Field(0, description="Signed-in devices now")


class AccountCreate(BaseModel):
    model_config = {"extra": "forbid"}

    username: str = Field(..., max_length=MAX_USERNAME_LENGTH)
    password: str = Field(..., max_length=MAX_PASSWORD_LENGTH)
    role: Role = "user"
    display_name: str = Field("", max_length=MAX_DISPLAY_NAME_LENGTH)
    email: str = Field("", max_length=320)


class AccountChange(BaseModel):
    model_config = {"extra": "forbid"}

    username: Optional[str] = Field(None, max_length=MAX_USERNAME_LENGTH)
    display_name: Optional[str] = Field(None, max_length=MAX_DISPLAY_NAME_LENGTH)
    email: Optional[str] = Field(None, max_length=320)
    role: Optional[Role] = None
    active: Optional[bool] = None


class PasswordReset(BaseModel):
    model_config = {"extra": "forbid"}

    password: str = Field(..., max_length=MAX_PASSWORD_LENGTH)


class ProfileChange(BaseModel):
    model_config = {"extra": "forbid"}

    display_name: Optional[str] = Field(None, max_length=MAX_DISPLAY_NAME_LENGTH)
    email: Optional[str] = Field(None, max_length=320)


class SessionsEnded(BaseModel):
    ended: int


def _account(user: Any) -> Dict[str, Any]:
    found = user.public()
    found["sessions"] = len(sessions.session_store.list(user.id))
    return found


def _refused(error: AccountError) -> HTTPException:
    code = status.HTTP_404_NOT_FOUND if error.code == "not_found" else status.HTTP_409_CONFLICT if error.code in ("taken", "last_admin", "managed") else status.HTTP_400_BAD_REQUEST
    return HTTPException(code, detail=str(error))


@router.get("/users", response_model=List[Account], dependencies=ADMIN)
async def list_accounts() -> List[Dict[str, Any]]:
    """Every account of the server, the oldest first."""
    return await _io_bound(lambda: [_account(u) for u in user_store.list()])


@router.post("/users", response_model=Account, status_code=201, dependencies=ADMIN)
async def create_account(body: AccountCreate) -> Dict[str, Any]:
    """A new account. It begins with no collections and no decks of its own."""
    try:
        user = await _io_bound(user_store.create, body.username, body.password, body.role, body.display_name, body.email)
    except AccountError as error:
        raise _refused(error) from None
    return await _io_bound(_account, user)


@router.patch("/users/{user_id}", response_model=Account, dependencies=ADMIN)
async def change_account(user_id: str, body: AccountChange, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """Name, display name, email, role, active. The last active administrator stays one."""
    def work() -> Any:
        user = user_store.update(user_id, username=body.username, display_name=body.display_name, email=body.email)
        if body.role is not None:
            user = user_store.set_role(user_id, body.role)
        if body.active is not None:
            user = user_store.set_active(user_id, body.active)
        return user
    try:
        user = await _io_bound(work)
    except AccountError as error:
        raise _refused(error) from None
    live.channel.wake()  # open live channels of an account that changed check again
    return await _io_bound(_account, user)


@router.post("/users/{user_id}/password", response_model=Account, dependencies=ADMIN)
async def reset_password(user_id: str, body: PasswordReset) -> Dict[str, Any]:
    """Set a new password for an account; its devices are signed out."""
    try:
        user = await _io_bound(lambda: user_store.set_password(user_id, body.password, by_admin=True))
    except AccountError as error:
        raise _refused(error) from None
    live.channel.wake()
    return await _io_bound(_account, user)


@router.delete("/users/{user_id}/sessions", response_model=SessionsEnded, dependencies=ADMIN)
async def end_sessions(user_id: str) -> Dict[str, Any]:
    """Sign out every device of an account."""
    if await _io_bound(user_store.get, user_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="There is no such account.")
    ended = await _io_bound(lambda: sessions.session_store.end_all(None, user_id))
    live.channel.wake()
    return {"ended": ended}


@router.patch("/session/profile", response_model=Account, dependencies=[Depends(require_scope("write"))])
async def change_profile(body: ProfileChange, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """The own display name and email address."""
    if not principal.user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Only an account has a profile")
    try:
        user = await _io_bound(lambda: user_store.update(principal.user_id, display_name=body.display_name, email=body.email))
    except AccountError as error:
        raise _refused(error) from None
    return await _io_bound(_account, user)



# ------------------------------------------------------------------ the own account's backup (multi-user, fork)
MAX_UPLOAD = 4 * 1024 ** 3


class BackupPlan(BaseModel):
    account_id: Optional[str] = None
    username: Optional[str] = None
    created_at: Optional[str] = None
    files: int
    bytes: int
    parts: List[str]
    collections: List[str]
    decks: int
    replaced: List[str] = Field([], description="After a restore: the personal parts that were replaced")
    saved_before: Optional[str] = Field(None, description="After a restore: the backup of the state before it, in the account's folder")


async def _upload(request: Request) -> str:
    """The request's body in a temporary file (removed by the caller); at most MAX_UPLOAD bytes."""
    import tempfile

    fd, path = tempfile.mkstemp(prefix=".openyugi-personal-", suffix=".zip")
    size = 0
    try:
        with os.fdopen(fd, "wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="The backup is too large")
                out.write(chunk)
    except BaseException:
        os.remove(path)
        raise
    return path


def _who(principal: Principal) -> Any:
    if not principal.user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Only an account has its own data")
    user = user_store.get(principal.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Not signed in")
    return user


@router.get("/session/backup", response_class=FileResponse, dependencies=[Depends(require_scope("admin"))],
            responses={200: {"content": {"application/zip": {}}, "description": "The account's own data"}})
async def export_own_data(principal: Principal = Depends(get_principal)) -> Any:
    """The own collections, storages and their pictures, decks, ledger, imports, preferences, values, card scans and duels as one
    file. No shared data, no credentials, no history."""
    import tempfile

    user = await _io_bound(_who, principal)
    fd, path = tempfile.mkstemp(prefix=".openyugi-personal-", suffix=".zip")
    os.close(fd)
    await _io_bound(personal_backup.export, user.id, user.username, path)
    name = f"openyugi-{''.join(c for c in user.username if c.isalnum()) or 'account'}-{datetime.now(timezone.utc):%Y%m%d}.zip"
    return FileResponse(path, media_type="application/zip", filename=name, background=BackgroundTask(os.remove, path))


@router.post("/session/backup/check", response_model=BackupPlan, dependencies=[Depends(require_scope("admin"))],
             openapi_extra={"requestBody": {"required": True, "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}}})
async def check_own_backup(request: Request, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """What restoring this backup would write into the own account. Writes nothing."""
    user = await _io_bound(_who, principal)
    path = await _upload(request)
    try:
        return await _io_bound(personal_backup.check, path, user.id)
    except personal_backup.PersonalBackupError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(error)) from None
    finally:
        os.remove(path)


@router.post("/session/backup/restore", response_model=BackupPlan, dependencies=[Depends(require_scope("admin"))],
             openapi_extra={"requestBody": {"required": True, "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}}})
async def restore_own_backup(request: Request, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """Replace the own personal data with the backup's; the state before is saved in the account's folder first. Never writes
    into another account."""
    user = await _io_bound(_who, principal)
    path = await _upload(request)
    try:
        return await _io_bound(personal_backup.restore, path, user.id, user.username)
    except personal_backup.PersonalBackupError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(error)) from None
    finally:
        os.remove(path)


# ------------------------------------------------------------------ invitations and registration (multi-user, fork)
class InvitationOut(BaseModel):
    id: str
    role: Role
    created_by: str
    created_at: str
    expires_at: str
    note: str = ""
    used_at: str = ""
    used_by: str = ""
    revoked_at: str = ""
    state: Literal["open", "used", "expired", "revoked"]


class InvitationMade(InvitationOut):
    token: str = Field(..., description="Shown once: goes into the link /register?invitation=…")


class InvitationAsk(BaseModel):
    model_config = {"extra": "forbid"}

    role: Role = "user"
    hours: int = Field(72, ge=1, le=30 * 24)
    note: str = Field("", max_length=200)


class RegistrationPolicy(BaseModel):
    model_config = {"extra": "forbid"}

    registration: Literal["invite", "open"] = Field(..., description="invite: accounts by administrators and invitations only")


class RegisterAsk(BaseModel):
    model_config = {"extra": "forbid"}

    invitation: Optional[str] = Field(None, max_length=200, description="The token of the invitation; without one only if registration is open")
    username: str = Field(..., max_length=MAX_USERNAME_LENGTH)
    password: str = Field(..., max_length=MAX_PASSWORD_LENGTH)
    display_name: str = Field("", max_length=MAX_DISPLAY_NAME_LENGTH)
    email: str = Field("", max_length=320)


@router.get("/invitations", response_model=List[InvitationOut], dependencies=ADMIN)
async def list_invitations() -> List[Dict[str, Any]]:
    return await _io_bound(lambda: [i.public() for i in invitations.list()])


@router.post("/invitations", response_model=InvitationMade, status_code=201, dependencies=ADMIN)
async def make_invitation(body: InvitationAsk, principal: Principal = Depends(get_principal)) -> Dict[str, Any]:
    """An invitation for one account; its token is shown once. The role is the invitation's, never the newcomer's choice."""
    try:
        made, token = await _io_bound(invitations.create, principal.user_id or "", body.role, body.hours, body.note)
    except AccountError as error:
        raise _refused(error) from None
    return {**made.public(), "token": token}


@router.delete("/invitations/{invitation_id}", response_model=InvitationOut, dependencies=ADMIN)
async def revoke_invitation(invitation_id: str) -> Dict[str, Any]:
    try:
        return (await _io_bound(invitations.revoke, invitation_id)).public()
    except AccountError as error:
        raise _refused(error) from None


@router.get("/registration", response_model=RegistrationPolicy, dependencies=ADMIN)
async def registration_policy() -> Dict[str, Any]:
    return {"registration": await _io_bound(invitations.mode)}


@router.patch("/registration", response_model=RegistrationPolicy, dependencies=ADMIN)
async def change_registration(body: RegistrationPolicy) -> Dict[str, Any]:
    """Open registration makes standard users only; it is off unless switched on here."""
    return {"registration": await _io_bound(invitations.set_mode, body.registration)}


public_router = APIRouter(prefix="/api/v1", tags=["users"], dependencies=[Depends(public_route)])
registration_limiter = FailedAttemptLimiter(max_failures=10, window_seconds=3600)  # every attempt counts


@public_router.post("/session/register", response_model=Account, status_code=201)
async def register(body: RegisterAsk, request: Request) -> Dict[str, Any]:
    """Make an account with an invitation, or without one if an administrator opened registration. Sign in afterwards."""
    client = request.client.host if request.client else "unknown"
    retry_after = registration_limiter.begin_attempt(client)
    if retry_after:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=f"Too many attempts. Try again in {retry_after} seconds.",
                            headers={"Retry-After": str(retry_after)})
    # begin_attempt counted it; it is never cleared, so successful registrations count as well
    try:
        user = await _io_bound(invitations.register, body.invitation, body.username, body.password, body.display_name, body.email)
    except InvitationError as error:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(error)) from None
    except AccountError as error:
        raise _refused(error) from None
    return await _io_bound(_account, user)
