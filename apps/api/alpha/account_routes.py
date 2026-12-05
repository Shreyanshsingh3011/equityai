import base64, hashlib, hmac, os, secrets
from urllib.parse import quote
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select, delete
from .store import (
    User,
    Session,
    AuthState,
    AuthAction,
    db,
    audit,
    hash_password,
    verify_password,
    now,
    uid,
)
from .security import (
    encrypt,
    decrypt,
    totp,
    verify_totp,
    issue_action,
    consume_action,
    send_account_email,
    delivery_status,
)
from .branding import PRODUCT_NAME


def router(current_user, issue_session, user_json):
    r = APIRouter(prefix="/api/v1")

    class EmailRequest(BaseModel):
        email: str = Field(max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

    class TokenRequest(BaseModel):
        token: str = Field(min_length=20, max_length=200)

    class PasswordReset(TokenRequest):
        password: str = Field(min_length=12, max_length=128)
        totp_code: str = Field(default="", max_length=64)

    class PasswordCheck(BaseModel):
        password: str = Field(min_length=1, max_length=128)

    class MfaCode(BaseModel):
        code: str = Field(pattern=r"^\d{6}$")

    class MfaDisable(PasswordCheck):
        code: str = Field(min_length=6, max_length=64)

    class Bootstrap(BaseModel):
        email: str = Field(max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
        name: str = Field(min_length=1, max_length=80)
        password: str = Field(min_length=16, max_length=128)
        setup_key: str = Field(min_length=32, max_length=200)

    @r.post("/auth/bootstrap")
    def bootstrap(body: Bootstrap, response: Response):
        expected = os.getenv("BOOTSTRAP_SECRET", "")
        if not expected or not hmac.compare_digest(expected, body.setup_key):
            raise HTTPException(403, "Invalid setup key")
        with db() as s:
            if s.bind.dialect.name == "postgresql":
                from sqlalchemy import text

                s.execute(text("select pg_advisory_xact_lock(70115002)"))
            if s.scalar(select(User).where(User.role == "admin")):
                raise HTTPException(409, "Owner setup has already been completed")
            if s.scalar(select(User).where(User.email == body.email.lower())):
                raise HTTPException(409, "Use a new owner email or the operator CLI")
            user = User(
                id=uid(),
                email=body.email.lower(),
                name=body.name,
                password_hash=hash_password(body.password),
                role="admin",
            )
            s.add(user)
            s.flush()
            s.add(AuthState(user_id=user.id, email_verified=0))
            issue_session(s, user, response)
            audit(s, user.id, "owner.bootstrap")
            return user_json(user)

    @r.get("/account/security")
    def status(user=Depends(current_user)):
        with db() as s:
            state = s.get(AuthState, user.id)
            return {
                "email_verified": bool(state and state.email_verified),
                "mfa_enabled": bool(state and state.mfa_enabled),
                "email_delivery": delivery_status(),
                "demo": bool(user.demo),
            }

    @r.post("/auth/verification/request")
    def request_verification(user=Depends(current_user)):
        if delivery_status() == "unconfigured":
            raise HTTPException(
                503, "Email delivery needs to be configured by the owner"
            )
        if user.demo:
            raise HTTPException(422, "Create a real account to verify an email")
        with db() as s:
            state = s.get(AuthState, user.id)
            if state and state.email_verified:
                return {"ok": True}
            token = issue_action(s, user, "verify_email")
            send_account_email(user.email, "verify_email", token)
            audit(s, user.id, "email.verification_requested")
        return {"ok": True, "delivery": delivery_status()}

    @r.post("/auth/verification/confirm")
    def confirm_verification(body: TokenRequest):
        with db() as s:
            user_id = consume_action(s, body.token, "verify_email")
            if not user_id:
                raise HTTPException(
                    422, "This verification link is invalid, expired or already used"
                )
            state = s.get(AuthState, user_id)
            if state:
                state.email_verified = 1
            else:
                s.add(AuthState(user_id=user_id, email_verified=1))
            audit(s, user_id, "email.verified")
            return {"ok": True}

    @r.post("/auth/password/request")
    def request_reset(body: EmailRequest):
        if delivery_status() == "unconfigured":
            raise HTTPException(
                503, "Email delivery needs to be configured by the owner"
            )
        with db() as s:
            user = s.scalar(
                select(User).where(User.email == body.email.lower(), User.demo == 0)
            )
            if user:
                token = issue_action(s, user, "reset_password")
                send_account_email(user.email, "reset_password", token)
                audit(s, user.id, "password.reset_requested")
        return {
            "ok": True,
            "message": "If the account exists, a reset link has been sent through the configured delivery channel.",
        }

    @r.post("/auth/password/reset")
    def reset_password(body: PasswordReset):
        with db() as s:
            # Verify MFA before consuming the one-use reset action.
            digest = hashlib.sha256(body.token.encode()).hexdigest()
            action = s.get(AuthAction, digest)
            if (
                not action
                or action.kind != "reset_password"
                or action.expires_at < now()
                or action.consumed_at
            ):
                raise HTTPException(422, "Invalid or expired reset link")
            if not verify_totp(s, action.user_id, body.totp_code):
                raise HTTPException(401, "A fresh authenticator code is required")
            user_id = consume_action(s, body.token, "reset_password")
            if not user_id:
                raise HTTPException(422, "Reset link has already been used")
            s.get(User, user_id).password_hash = hash_password(body.password)
            s.execute(delete(Session).where(Session.user_id == user_id))
            audit(s, user_id, "password.reset_completed")
        return {"ok": True, "sessions_revoked": True}

    @r.post("/account/mfa/enroll")
    def enroll(body: PasswordCheck, user=Depends(current_user)):
        if user.demo or not verify_password(body.password, user.password_hash):
            raise HTTPException(401, "Confirm your current account password")
        secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
        with db() as s:
            state = s.get(AuthState, user.id)
            if state and state.mfa_enabled:
                raise HTTPException(409, "MFA is already enabled")
            if not state:
                state = AuthState(user_id=user.id)
                s.add(state)
            state.mfa_secret = encrypt(secret)
            state.mfa_enabled = 0
            state.last_totp_step = -1
            audit(s, user.id, "mfa.enrollment_started")
        return {
            "secret": secret,
            "uri": f'otpauth://totp/{quote(PRODUCT_NAME+":"+user.email)}?secret={secret}&issuer={quote(PRODUCT_NAME)}&algorithm=SHA1&digits=6&period=30',
        }

    @r.post("/account/mfa/confirm")
    def confirm(body: MfaCode, user=Depends(current_user)):
        import time

        with db() as s:
            state = s.get(AuthState, user.id, with_for_update=True)
            if not state or not state.mfa_secret or state.mfa_enabled:
                raise HTTPException(422, "Start MFA enrollment first")
            secret = decrypt(state.mfa_secret)
            step = int(time.time() // 30)
            match = next(
                (
                    v
                    for v in (step - 1, step, step + 1)
                    if hmac.compare_digest(totp(secret, v), body.code)
                ),
                None,
            )
            if match is None:
                raise HTTPException(422, "Invalid authenticator code")
            codes = [secrets.token_hex(12) for _ in range(8)]
            state.recovery_hashes = __import__("json").dumps(
                [hashlib.sha256(c.encode()).hexdigest() for c in codes]
            )
            state.mfa_enabled = 1
            state.last_totp_step = match
            audit(s, user.id, "mfa.enabled")
        return {"ok": True, "recovery_codes": codes}

    @r.post("/account/mfa/disable")
    def disable(body: MfaDisable, user=Depends(current_user)):
        if not verify_password(body.password, user.password_hash):
            raise HTTPException(401, "Confirm your current account password")
        with db() as s:
            if not verify_totp(s, user.id, body.code):
                raise HTTPException(
                    401, "Invalid or already used authenticator or recovery code"
                )
            state = s.get(AuthState, user.id)
            if not state or not state.mfa_enabled:
                raise HTTPException(422, "MFA is not enabled")
            state.mfa_enabled = 0
            state.mfa_secret = ""
            state.recovery_hashes = "[]"
            state.last_totp_step = -1
            s.execute(delete(Session).where(Session.user_id == user.id))
            audit(s, user.id, "mfa.disabled")
        return {"ok": True, "sessions_revoked": True}

    return r
