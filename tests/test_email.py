"""What the notifier contract cannot know about email: encryption, the message, and a session that ends badly."""
import smtplib
from email.message import EmailMessage

import pytest
from test_doctor import check, owners, setup, token_info      # noqa: F401  `setup` is a fixture

from dexraflow.notify import get_notifier
from dexraflow.notify.email import EmailNotifier, plain
from dexraflow.testing import FakeHTTP, FakeSMTP

PASSWORD = "made-up-mail-password"
SETTINGS = {"EMAIL_HOST": "mail.example.com", "EMAIL_USER": "alerts@example.com", "EMAIL_PASSWORD": PASSWORD,
            "EMAIL_FROM": "alerts@example.com", "EMAIL_TO": "ops@example.com, sales@example.com"}


def step(command, status, **sent):
    return {"request": {"method": command, "url": "mail.example.com", "json_contains": sent}, "response": {"status": status}}


def send(exchanges, text="Hello.", card=None, **settings):
    http = FakeHTTP(exchanges, where="email")
    n = EmailNotifier({**SETTINGS, **settings}, smtp=FakeSMTP(http))
    result = n.send(text, card)
    http.assert_done()
    return result, n, http


def test_port_465_is_encrypted_from_the_start():
    ok, _, http = send([step("CONNECT", 220, tls=True, certificate_checked=True), step("AUTH", 235), step("SEND", 250)], EMAIL_PORT="465")
    assert ok and http.calls[0]["url"] == "mail.example.com:465"


@pytest.mark.parametrize("port", ["", "25", "2525"])
def test_without_starttls_no_login_and_no_message_leave(port, caplog):
    ok, n, http = send([step("CONNECT", 220, tls=False), step("STARTTLS", 502)], EMAIL_PORT=port)
    assert ok is False and n.last_error == "DX207" and n.ready()
    assert http.calls[0]["url"].endswith(port or ":587")
    assert "code=DX207 the email was not sent (SMTPNotSupportedError)" in caplog.text


@pytest.mark.parametrize("command,status,code", [("CONNECT", 421, "DX501"), ("STARTTLS", 454, "DX501"), ("AUTH", 535, "DX207"),
                                                 ("AUTH", 454, "DX501"), ("SEND", 451, "DX401"), ("SEND", 550, "DX207")])
def test_a_failed_step_is_logged_with_its_code_alone(command, status, code, caplog):
    steps = [step("CONNECT", 220), step("STARTTLS", 220), step("AUTH", 235), step("SEND", 250)]
    at = [s["request"]["method"] for s in steps].index(command)
    ok, n, _ = send([*steps[:at], step(command, status)])
    assert ok is False and n.last_error == code
    assert f"code={code}" in caplog.text and f"SMTP {status}" in caplog.text
    assert PASSWORD not in caplog.text and "@" not in caplog.text


@pytest.mark.parametrize("change,named", [({"EMAIL_HOST": ""}, "EMAIL_HOST"), ({"EMAIL_TO": " "}, "EMAIL_TO"),
                                          ({"EMAIL_PORT": "smtp"}, "EMAIL_PORT"), ({"EMAIL_PORT": "70000"}, "EMAIL_PORT")])
def test_a_missing_setting_is_named_and_nothing_is_sent(change, named, caplog):
    ok, n, http = send([], **change)
    assert ok is False and not n.ready() and http.calls == [] and n.last_error == "DX102"
    assert f"no email was sent: set {named}" in caplog.text


def test_the_card_is_sent_whole_as_normal_text():
    card = {"title": "Owner assigned", "sentence": "<https://crm.example.com/1|ada@example.com> had no owner. Now: *Riley*.",
            "facts": [("Lead", "<https://crm.example.com/1|ada@example.com>"), ("Form", None)], "next_step": "To undo: `dexraflow undo 1`",
            "footer": "Dexraflow action 1", "mention": "<@U0123ABCD>"}
    _, _, http = send([step("CONNECT", 220), step("STARTTLS", 220), step("AUTH", 235), step("SEND", 250)], "fallback", card)
    sent = http.calls[-1]["json"]
    assert sent == {"from": "alerts@example.com", "to": ["ops@example.com", "sales@example.com"], "subject": "Owner assigned", "text": (
        "Owner assigned\n\nada@example.com (https://crm.example.com/1) had no owner. Now: Riley.\n\n"
        "Lead: ada@example.com (https://crm.example.com/1)\n\nTo undo: `dexraflow undo 1`\n\nDexraflow action 1\n")}


def test_a_line_break_cannot_add_a_header():
    _, _, http = send([step("CONNECT", 220), step("STARTTLS", 220), step("AUTH", 235), step("SEND", 250)], "x",
                      {"title": "Hi\r\nBcc: other@example.com " + "long " * 40, "sentence": "s"})
    sent = http.calls[-1]["json"]
    assert sent["to"] == ["ops@example.com", "sales@example.com"]
    assert sent["subject"].startswith("Hi Bcc: other@example.com long") and len(sent["subject"]) <= 120


@pytest.mark.parametrize("slack,normal", [
    ("<https://crm.example.com/1|Ada>", "Ada (https://crm.example.com/1)"), ("<https://example.com>", "https://example.com"),
    ("<mailto:ada@example.com|ada@example.com>", "ada@example.com"), ("<@U0123ABCD> hi", "@U0123ABCD hi"),
    ("<!subteam^S0123|@sales-leads>", "@sales-leads"), ("<!here>", "@here"), ("*bold* and 2*3*4", "bold and 2*3*4"),
    ("Ada <ada@example.com> waited < 5 min > 2", "Ada <ada@example.com> waited < 5 min > 2")])
def test_slack_formatting_becomes_normal_text(slack, normal):
    assert plain(slack) == normal


class Session:
    """An smtplib stand-in whose session goes wrong only around an accepted message."""
    def __init__(self, refused=None, goodbye=None):
        self.refused, self.goodbye, self.sent = refused or {}, goodbye, []

    def SMTP(self, *a, **k):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.goodbye:
            raise self.goodbye

    def starttls(self, context):
        pass

    def login(self, user, password):
        pass

    def send_message(self, message: EmailMessage):
        self.sent.append(message)
        return self.refused


@pytest.mark.parametrize("goodbye", [smtplib.SMTPResponseException(500, b"?"), TimeoutError()])
def test_an_accepted_message_counts_as_sent_when_the_goodbye_fails(goodbye):
    smtp = Session(goodbye=goodbye)
    n = EmailNotifier(SETTINGS, smtp=smtp)
    assert n.send("Hello.") is True and len(smtp.sent) == 1 and n.last_error is None


def test_one_refused_address_does_not_send_the_message_again(caplog):
    n = EmailNotifier(SETTINGS, smtp=Session(refused={"sales@example.com": (550, b"no such user")}))
    assert n.send("Hello.") is True
    assert "refused 1 of the addresses" in caplog.text and "@" not in caplog.text


def test_it_is_picked_by_name_and_reads_env(monkeypatch):
    monkeypatch.setenv("DEXRAFLOW_NOTIFIER", "email")
    assert isinstance(get_notifier(), EmailNotifier) and not get_notifier().ready()
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    assert get_notifier().ready()


def test_doctor_says_whether_the_chosen_notifier_is_set_up(setup, monkeypatch):      # noqa: F811
    monkeypatch.setenv("DEXRAFLOW_NOTIFIER", "email")
    code, text, _ = check([token_info(), *owners()])
    assert code == 1 and "is email, which is not set up" in text and "EMAIL_PASSWORD" in text and "SLACK_WEBHOOK_URL" not in text
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    code, text, _ = check([token_info(), *owners()])
    assert code == 0 and "is email, and its settings are filled in" in text and PASSWORD not in text
    monkeypatch.setenv("DEXRAFLOW_NOTIFIER", "pigeon")
    code, text, _ = check([token_info(), *owners()])
    assert code == 1 and "names no notifier: pigeon" in text
