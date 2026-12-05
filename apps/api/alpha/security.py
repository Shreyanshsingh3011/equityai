"""Encryption, single-use account actions and RFC 6238 TOTP."""

import base64, hashlib, hmac, json, os, secrets, smtplib, ssl, struct, time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select, update
from .branding import PRODUCT_NAME
from .store import AuthAction, AuthState, Session, User, db, audit, now


def cipher():
    key = os.getenv("APP_ENCRYPTION_KEY")
    if not key:
        raise ValueError(
            "APP_ENCRYPTION_KEY is required for encrypted credentials and MFA"
        )
    return Fernet(key.encode())


def encrypt(value):
    return cipher().encrypt(value.encode()).decode()


def decrypt(value):
    return cipher().decrypt(value.encode()).decode()


def totp(secret, step):
    raw = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8))
    digest = hmac.new(raw, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 15
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 1000000
    return f"{code:06d}"


def verify_totp(s, user_id, code):
    state = s.get(AuthState, user_id, with_for_update=True)
    if not state or not state.mfa_enabled:
        return True
    digest = hashlib.sha256(str(code).encode()).hexdigest()
    hashes = json.loads(state.recovery_hashes)
    if digest in hashes:
        previous = state.recovery_hashes
        hashes.remove(digest)
        return (
            s.execute(
                update(AuthState)
                .where(
                    AuthState.user_id == user_id, AuthState.recovery_hashes == previous
                )
                .values(recovery_hashes=json.dumps(hashes))
            ).rowcount
            == 1
        )
    if not isinstance(code, str) or len(code) != 6 or not code.isdigit():
        return False
    secret = decrypt(state.mfa_secret)
    step = int(time.time() // 30)
    matched = next(
        (
            v
            for v in (step - 1, step, step + 1)
            if v > state.last_totp_step and hmac.compare_digest(totp(secret, v), code)
        ),
        None,
    )
    if matched is None:
        return False
    # Conditional update prevents replay even when two requests race.
    return (
        s.execute(
            update(AuthState)
            .where(AuthState.user_id == user_id, AuthState.last_totp_step < matched)
            .values(last_totp_step=matched)
        ).rowcount
        == 1
    )


def public_url():
    value = os.getenv("APP_PUBLIC_URL", "http://127.0.0.1:3000").rstrip("/")
    if not (
        value.startswith("https://")
        or value.startswith(("http://127.0.0.1:", "http://localhost:"))
    ):
        raise ValueError("A trusted HTTPS APP_PUBLIC_URL is required")
    return value


def delivery_status():
    return (
        "smtp"
        if os.getenv("SMTP_HOST")
        else (
            "unconfigured"
            if os.getenv("APP_ENV") == "production"
            else "development_outbox"
        )
    )


def send_account_email(email, kind, token):
    path = "/verify-email" if kind == "verify_email" else "/reset-password"
    link = f"{public_url()}{path}#token={quote(token)}"
    message = EmailMessage()
    message["To"] = email
    message["From"] = os.getenv("MAIL_FROM", "EquityAI <development@localhost>")
    message["Subject"] = f"{PRODUCT_NAME}: " + (
        "verify your email" if kind == "verify_email" else "reset your password"
    )
    message.set_content(
        f'Open this one-use link to {"verify your email" if kind=="verify_email" else "reset your password"}:\n\n{link}\n\nIt expires in 30 minutes. If you did not request this, ignore this message.'
    )
    if os.getenv("SMTP_HOST"):
        with smtplib.SMTP(
            os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=10
        ) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if os.getenv("SMTP_USER"):
                smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            smtp.send_message(message)
    else:
        if os.getenv("APP_ENV") == "production":
            raise ValueError("Email delivery is not configured")
        folder = Path(
            os.getenv(
                "DEV_OUTBOX_DIR",
                str(Path(__file__).resolve().parents[3] / ".private/outbox"),
            )
        )
        folder.mkdir(parents=True, exist_ok=True)
        (folder / (secrets.token_hex(16) + ".eml")).write_text(
            message.as_string(), encoding="utf-8"
        )


def issue_action(s, user, kind):
    token = secrets.token_urlsafe(40)
    s.add(
        AuthAction(
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            user_id=user.id,
            kind=kind,
            expires_at=(datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(),
        )
    )
    return token


def consume_action(s, token, kind):
    digest = hashlib.sha256(token.encode()).hexdigest()
    action = s.get(AuthAction, digest, with_for_update=True)
    if (
        not action
        or action.kind != kind
        or action.expires_at < now()
        or action.consumed_at
    ):
        return None
    changed = s.execute(
        update(AuthAction)
        .where(AuthAction.token_hash == digest, AuthAction.consumed_at.is_(None))
        .values(consumed_at=now())
    ).rowcount
    return action.user_id if changed == 1 else None
