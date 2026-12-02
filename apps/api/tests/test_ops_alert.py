"""Message du serveur à l'exploitant (app/jobs/ops_alert.py)."""

import asyncio
import io
import sys
from pathlib import Path

import pytest

import app.core.email as email_module
from app.core.config import settings
from app.core.email import EmailProvider, LocalEmailProvider
from app.jobs.ops_alert import MAX_BODY_CHARS, main, send_ops_alert


@pytest.fixture
def mailbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(email_module, "email_provider", LocalEmailProvider(str(tmp_path)))
    monkeypatch.setattr(settings, "ops_alert_email", "exploitant@example.tg")
    monkeypatch.setattr(settings, "billing_email", "facturation@example.tg")
    return tmp_path


def _messages(mailbox: Path) -> list[str]:
    return [path.read_text(encoding="utf-8") for path in mailbox.glob("*.txt")]


async def test_alert_goes_to_the_operator(mailbox: Path) -> None:
    assert await send_ops_alert("Sauvegarde\nen échec", "Détail\nligne 2") == 0
    (message,) = _messages(mailbox)
    assert "To: exploitant@example.tg" in message
    assert "Subject: Sauvegarde en échec\n" in message  # jamais de saut de ligne dans l'objet
    assert "Détail\nligne 2" in message


async def test_billing_address_is_used_when_no_dedicated_one(mailbox: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ops_alert_email", "")
    assert await send_ops_alert("Objet", "Texte") == 0
    assert "To: facturation@example.tg" in _messages(mailbox)[0]


async def test_missing_recipient_is_an_error_not_a_silence(mailbox: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ops_alert_email", "")
    monkeypatch.setattr(settings, "billing_email", "")
    assert await send_ops_alert("Objet", "Texte") == 2
    assert _messages(mailbox) == []


async def test_failed_delivery_is_reported_to_systemd(mailbox: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class BrokenProvider(EmailProvider):
        async def send(
            self, to: str, subject: str, body: str, *, from_name: str | None = None, reply_to: str | None = None
        ) -> None:
            raise OSError("serveur de messagerie injoignable")

    monkeypatch.setattr(email_module, "email_provider", BrokenProvider())
    assert await send_ops_alert("Objet", "Texte") == 1


async def test_command_line_reads_the_body_from_stdin(mailbox: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeStdin:
        buffer = io.BytesIO("é".encode() * MAX_BODY_CHARS + b"fin\xff")

    monkeypatch.setattr(sys, "stdin", FakeStdin())
    monkeypatch.setattr(sys, "argv", ["ops_alert", "--subject", "Contrôle"])
    # Dans un autre fil : `asyncio.run` fermerait sinon la boucle partagée par toute la suite de tests.
    with pytest.raises(SystemExit) as exit_info:
        await asyncio.to_thread(main)
    assert exit_info.value.code == 0
    body = _messages(mailbox)[0].split("\n\n", 1)[1]
    assert len(body) == MAX_BODY_CHARS
