"""A stand-in for `smtplib` that plays an SMTP session from the same fixtures as FakeHTTP.

Each step of the session is one exchange. `url` is the server and port, and `status` is the
server's SMTP reply code; a code of 400 or more fails the step as `smtplib` would.

  method     json_contains
  CONNECT    {"tls": true} when the connection is encrypted from the start, else false
  STARTTLS   {"certificate_checked": true} when the certificate and the server's name are checked.
             A status of 502 stands for a server that does not offer STARTTLS.
  AUTH       {"user": ...}
  SEND       {"from": ..., "to": [...], "subject": ..., "text": ...}

    EmailNotifier(settings, smtp=FakeSMTP(http))

The server's words in a failed login repeat the user and the password, so a connector that
logs them fails the contract tests.
"""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from typing import Any

from .fake_http import FakeHTTP


def _checked(context: ssl.SSLContext | None) -> bool:
    return bool(context and context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED)


class FakeSMTP:
    def __init__(self, http: FakeHTTP):
        self.http = http

    def SMTP(self, host: str, port: int, timeout: float) -> "_Session":
        return _Session(self.http, f"{host}:{port}", tls=False)

    def SMTP_SSL(self, host: str, port: int, timeout: float, context: ssl.SSLContext) -> "_Session":
        return _Session(self.http, f"{host}:{port}", tls=True, certificate_checked=_checked(context))


class _Session:
    def __init__(self, http: FakeHTTP, address: str, **opened: Any):
        self.http, self.address = http, address
        code = self._step("CONNECT", **opened)
        if code >= 400:
            raise smtplib.SMTPConnectError(code, b"not now")

    def _step(self, command: str, **sent: Any) -> int:
        return self.http.request(command, self.address, json=sent).status_code

    def __enter__(self) -> "_Session":
        return self

    def __exit__(self, *exc: Any) -> None:
        pass

    def starttls(self, context: ssl.SSLContext | None = None) -> None:
        code = self._step("STARTTLS", certificate_checked=_checked(context))
        if code == 502:
            raise smtplib.SMTPNotSupportedError("STARTTLS extension not supported by server.")
        if code >= 400:
            raise smtplib.SMTPResponseException(code, b"TLS is not available")

    def login(self, user: str, password: str) -> None:
        code = self._step("AUTH", user=user)
        if code >= 400:
            raise smtplib.SMTPAuthenticationError(code, f"no login for {user} with {password}".encode())

    def send_message(self, message: EmailMessage) -> dict:
        to = [a.addr_spec for a in message["To"].addresses]
        code = self._step("SEND", **{"from": message["From"].addresses[0].addr_spec, "to": to,
                                     "subject": str(message["Subject"]), "text": message.get_content()})
        if code >= 400:
            raise smtplib.SMTPDataError(code, b"message refused")
        return {}
