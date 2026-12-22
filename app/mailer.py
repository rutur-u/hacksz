"""Transactional email through Resend (https://resend.com).

Only two messages leave the portal: the confirmation code sent after sign-up
and the password-recovery link. Delivery is best-effort — a missing key, a
timeout or a provider error is logged and reported back as ``False`` so that a
broken mail provider never turns registration into a server error.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

from app import config

logger = logging.getLogger(__name__)


class MailError(RuntimeError):
    """Resend refused the message or could not be reached."""


def configured() -> bool:
    """Whether an API key is present, meaning messages can actually be sent."""
    return bool(config.RESEND_API_KEY)


def send(to: str, subject: str, html: str, text: str) -> bool:
    """Deliver one message; True when Resend accepted it."""
    if not configured():
        logger.warning("RESEND_API_KEY is not set: skipped the email to %s", to)
        return False

    body = {
        "from": config.RESEND_FROM,
        "to": [to],
        "subject": subject,
        "html": html,
        "text": text,
    }
    request = urllib.request.Request(
        f"{config.RESEND_BASE_URL}/emails",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.RESEND_API_KEY}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config.EMAIL_SEND_TIMEOUT) as reply:
            reply.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        logger.warning("Resend rejected the email to %s: %s %s", to, error.code, detail)
        return False
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        logger.warning("Resend was unreachable for %s: %s", to, error)
        return False
    return True


def send_verification_code(to: str, full_name: str, code: str) -> bool:
    """Six-digit code that confirms the person can read this mailbox."""
    minutes = int(config.EMAIL_CODE_TTL.total_seconds() // 60)
    subject = f"Your confirmation code: {code}"
    text = (
        f"Hello {full_name},\n\n"
        f"Your campus clubs confirmation code is {code}.\n"
        f"It expires in {minutes} minutes.\n\n"
        "If you did not create this account, ignore this message and the "
        "address will not be used.\n"
    )
    html = _layout(
        "Confirm your email",
        f"<p>Hello {_escape(full_name)},</p>"
        "<p>Use this code to finish creating your campus clubs account:</p>"
        f'<p class="code">{_escape(code)}</p>'
        f"<p>The code expires in {minutes} minutes.</p>"
        "<p>If you did not create this account, ignore this message.</p>",
    )
    return send(to, subject, html, text)


def send_password_reset(to: str, full_name: str, link: str) -> bool:
    """One-time link that opens the "set a new password" form."""
    hours = int(config.PASSWORD_RESET_TTL.total_seconds() // 3600)
    subject = "Reset your campus clubs password"
    text = (
        f"Hello {full_name},\n\n"
        f"Open this link to choose a new password:\n{link}\n\n"
        f"The link works once and expires in {hours} hours. Every signed-in "
        "session is closed when you set the new password.\n\n"
        "If you did not ask for this, ignore the message: your password stays "
        "unchanged.\n"
    )
    html = _layout(
        "Choose a new password",
        f"<p>Hello {_escape(full_name)},</p>"
        "<p>Someone asked to reset the password for this account.</p>"
        f'<p><a class="button" href="{_escape(link)}">Set a new password</a></p>'
        f"<p>The link works once and expires in {hours} hours.</p>"
        "<p>If you did not ask for this, ignore the message: your password "
        "stays unchanged.</p>",
    )
    return send(to, subject, html, text)


def _escape(value: str) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _layout(title: str, body: str) -> str:
    """Minimal inline-styled email; mail clients drop external stylesheets."""
    return (
        "<!doctype html><html><body "
        'style="margin:0;padding:24px;background:#f6f7f9;'
        "font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;"
        'color:#1f2430">'
        '<div style="max-width:520px;margin:0 auto;background:#ffffff;'
        'border-radius:14px;padding:28px">'
        f'<h1 style="margin:0 0 16px;font-size:20px">{_escape(title)}</h1>'
        '<div style="font-size:15px;line-height:1.6">'
        f"{body}"
        "</div>"
        '<p style="margin-top:24px;font-size:12px;color:#6b7280">'
        "Campus clubs portal</p>"
        "</div>"
        "<style>"
        ".code{font-size:30px;font-weight:700;letter-spacing:8px;margin:20px 0}"
        ".button{display:inline-block;background:#2f6f4f;color:#ffffff;"
        "padding:12px 20px;border-radius:10px;text-decoration:none;font-weight:600}"
        "</style>"
        "</body></html>"
    )
