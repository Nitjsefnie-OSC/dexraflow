"""Email: a notifier. EXPERIMENTAL until confirmed on a real mail account.

One plain-text email per message, over an encrypted connection only: TLS from the start on
port 465, STARTTLS on every other port. A server that offers neither gets no login and no
message. See docs/connectors/email.md.

Environment: EMAIL_HOST, EMAIL_PORT (587 when empty), EMAIL_USER, EMAIL_PASSWORD,
EMAIL_FROM, EMAIL_TO (one address, or more separated by commas).
"""
from __future__ import annotations

import logging
import os
import re
import smtplib
import ssl
import textwrap
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from typing import Any, Mapping

from ..capabilities import RICH_MESSAGES, SEND_MESSAGE
from .base import Notifier

log = logging.getLogger("dexraflow.email")
REQUIRED = ("EMAIL_HOST", "EMAIL_USER", "EMAIL_PASSWORD", "EMAIL_FROM", "EMAIL_TO")
TLS_PORT, STARTTLS_PORT = 465, 587
SENDING_LIMIT = (450, 451, 452)


def plain(text: str) -> str:
    """Slack's formatting as normal text: <https://...|name> becomes "name (https://...)",
    <@U0123ABCD> becomes @U0123ABCD, and *bold* loses its asterisks."""
    text = re.sub(r"<mailto:[^|>]*\|([^>]*)>", r"\1", text)
    text = re.sub(r"<(https?://[^|>]*)\|([^>]*)>", r"\2 (\1)", text)
    text = re.sub(r"<(https?://[^|>]*)>", r"\1", text)
    text = re.sub(r"<[@!](?:[^|>]*\|@?)?([^|>]*)>", r"@\1", text)
    return re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"\1", text)


def body(text: str, card: dict | None) -> str:
    if not card:
        return plain(text) + "\n"
    facts = [f"{label}: {value}" for label, value in card.get("facts") or [] if value]
    parts = [card["title"], card["sentence"], "\n".join(facts), card.get("next_step"), card.get("footer")]
    return "\n\n".join(plain(p) for p in parts if p) + "\n"


class EmailNotifier(Notifier):
    name = "email"
    status = "experimental"
    capabilities = frozenset({SEND_MESSAGE, RICH_MESSAGES})     # every message goes to EMAIL_TO
    env_vars = ("EMAIL_HOST", "EMAIL_PORT", "EMAIL_USER", "EMAIL_PASSWORD", "EMAIL_FROM", "EMAIL_TO")

    def __init__(self, settings: Mapping[str, str] | None = None, smtp: Any = smtplib):
        found = os.environ if settings is None else settings
        self.settings = {name: (found.get(name) or "").strip() for name in self.env_vars}
        port = self.settings["EMAIL_PORT"] or str(STARTTLS_PORT)
        self.port = int(port) if re.fullmatch("[0-9]{1,5}", port) and 0 < int(port) < 65536 else None
        self._smtp = smtp
        self.last_error: str | None = None    # the error code of the last failed send

    def missing(self) -> list[str]:
        """The names of the settings that are empty or cannot be used."""
        return [n for n in REQUIRED if not self.settings[n]] + ([] if self.port else ["EMAIL_PORT"])

    def ready(self) -> bool:
        return not self.missing()

    def _message(self, text: str, card: dict | None) -> EmailMessage:
        m = EmailMessage()
        # One line: a line break in a header is an error, and could add a header of its own.
        m["Subject"] = textwrap.shorten(plain(card["title"] if card else text.strip().split("\n")[0]), 120, placeholder="...")
        m["From"], m["To"] = self.settings["EMAIL_FROM"], self.settings["EMAIL_TO"]
        m["Date"] = formatdate()
        m["Message-ID"] = make_msgid(domain=parseaddr(self.settings["EMAIL_FROM"])[1].rpartition("@")[2] or "localhost")
        m.set_content(body(text, card))
        return m

    def _connect(self, context: ssl.SSLContext) -> Any:
        host = self.settings["EMAIL_HOST"]
        if self.port == TLS_PORT:
            return self._smtp.SMTP_SSL(host, self.port, timeout=20, context=context)
        return self._smtp.SMTP(host, self.port, timeout=20)

    def send(self, text: str, card: dict | None = None, to: str | None = None) -> bool:
        """Never raises. A message the server did not take is not retried here: the engine
        keeps it and sends it at the start of the next run."""
        self.last_error = None
        missing = self.missing()
        if missing:
            self.last_error = "DX102"
            log.error("code=DX102 no email was sent: set %s", ", ".join(missing))
            return False
        accepted = False
        try:
            message, context = self._message(text, card), ssl.create_default_context()    # checks the server's certificate
            with self._connect(context) as server:
                if self.port != TLS_PORT:
                    server.starttls(context=context)       # raises when the server does not offer it
                server.login(self.settings["EMAIL_USER"], self.settings["EMAIL_PASSWORD"])
                refused = server.send_message(message)
                accepted = True
            if refused:
                log.warning("the mail server refused %d of the addresses in EMAIL_TO", len(refused))
            return True
        except (smtplib.SMTPException, OSError, ValueError) as e:
            if accepted:                     # only the goodbye failed: sending it again would send it twice
                return True
            self._failed(e)
            return False

    def _failed(self, e: Exception) -> None:
        """Log the kind of error and the server's code. Its own words may repeat the login or an address."""
        codes = [getattr(e, "smtp_code", 0)]
        if isinstance(e, smtplib.SMTPRecipientsRefused):
            codes = [code for code, _ in e.recipients.values()]
        if any(c in SENDING_LIMIT for c in codes):
            self.last_error = "DX401"
        elif isinstance(e, (ValueError, smtplib.SMTPNotSupportedError)) or max(codes) >= 500:   # a bad certificate is a ValueError
            self.last_error = "DX207"
        else:
            self.last_error = "DX501"
        said = ", ".join(str(c) for c in sorted(set(codes)) if c > 0)
        log.error("code=%s the email was not sent (%s%s)", self.last_error, type(e).__name__, f", SMTP {said}" if said else "")
