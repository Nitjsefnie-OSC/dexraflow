# Email connector (notifier)

**Status: experimental.** It passes the contract tests against fixtures. It has not been
confirmed on a real mail account. Change the status only after a real run.

## What it does

It sends each of Dexraflow's messages as one plain-text email through your mail server.

## What it supports and what it does not

| Feature | Supported |
|---|---|
| One email per message, with the same facts and next step as in Slack | Yes |
| More than one recipient | Yes, separated by commas in `EMAIL_TO`. All of them see each other. |
| Encrypted connection, with the server's certificate checked | Always. Port 465 is encrypted from the start; every other port has to offer STARTTLS. |
| A server without encryption, or with a certificate this machine does not trust | No. Nothing is sent, and the password never leaves. |
| A server without a login, or a login with OAuth only | No. It needs a user and a password. |
| Slack's links and mentions | A link becomes `name (https://...)`. `<@U0123ABCD>` becomes `@U0123ABCD`. The extra tag of the rep in `slack_user_ids` is left out, since the owner's name is in the message. |
| Keep a message the server did not take and send it on the next run | Yes |
| Send a test message with `dexraflow doctor --send-test` | No. `dexraflow doctor` only says whether the settings are filled in. |

If the connection breaks after the server took a message but before it said so, the message is
sent again on the next run. An address the server refuses, while it takes the others, is noted
in the log and not tried again.

## Permissions it needs

A mail account that may send through SMTP, and nothing else. It never reads mail. Use an account
of its own, or an app password if your provider has them, instead of a person's password.

Source, read on 29 December 2026: Python's
[`smtplib`](https://docs.python.org/3/library/smtplib.html),
[`ssl`](https://docs.python.org/3/library/ssl.html#ssl.create_default_context) and
[`email.message`](https://docs.python.org/3/library/email.message.html), and
[RFC 5321, reply codes](https://www.rfc-editor.org/rfc/rfc5321#section-4.2.3).

## Settings

| Variable | What it is |
|---|---|
| `EMAIL_HOST` | The mail server, such as `smtp.example.com` |
| `EMAIL_PORT` | Optional: 587 when empty. Use 465 for a server that is encrypted from the start. |
| `EMAIL_USER` | The user name of the login |
| `EMAIL_PASSWORD` | Its password. It is a secret: Dexraflow never prints or logs it. |
| `EMAIL_FROM` | The sender, `alerts@example.com` or `Dexraflow <alerts@example.com>` |
| `EMAIL_TO` | The recipient, or several separated by commas |

Switch it on with `DEXRAFLOW_NOTIFIER=email` in `.env`. Messages then go to email and not to Slack.

## Try it on a test account

1. Put the settings of a test mailbox in `.env`, with your own address as `EMAIL_TO`.
2. Run `dexraflow doctor`. It says whether the settings are filled in.
3. Send one message:

   ```bash
   python -c "from dexraflow.util import load_dotenv; load_dotenv(); from dexraflow.notify import get_notifier; print(get_notifier().send('Dexraflow test message.'))"
   ```

   It prints `True` when the server took it. Otherwise the reason is printed above it.

## Checked

- [x] `dexraflow connector check email` passes (7 of 7, 29 December 2026)
- [ ] A real run on a mail account worked, on (date), by (who)
