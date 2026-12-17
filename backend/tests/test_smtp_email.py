"""SMTP email provider tests against a real local SMTP server (loopback only, no external network)."""
import base64
import socket
import threading

import pytest

from app.core.config import get_settings
from app.core.errors import PermanentProviderError
from app.services.email_delivery import SMTPEmailProvider
from tests.conftest import register, small_rows, upload_csv


class FakeSMTPServer:
    """Minimal blocking SMTP server that supports AUTH LOGIN and records messages."""

    def __init__(self) -> None:
        self.messages: list[dict] = []
        self.username: str | None = None
        self.password: str | None = None
        self._sock = socket.socket()
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(5)
        self.port = self._sock.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass

    def _serve(self) -> None:
        self._sock.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        conn.settimeout(5)
        stream = conn.makefile("rb")

        def send(line: str) -> None:
            conn.sendall((line + "\r\n").encode())

        send("220 localhost ESMTP test server")
        mail_from = rcpt = None
        try:
            while True:
                raw = stream.readline()
                if not raw:
                    return
                line = raw.decode(errors="replace").strip()
                cmd = line.upper()
                if cmd.startswith(("EHLO", "HELO")):
                    send("250-localhost")
                    send("250 AUTH LOGIN")
                elif cmd.startswith("AUTH LOGIN"):
                    # smtplib sends the username as an initial response when the server allows it.
                    parts = line.split()
                    if len(parts) >= 3:
                        self.username = base64.b64decode(parts[2]).decode()
                        send("334 UGFzc3dvcmQ6")
                    else:
                        send("334 VXNlcm5hbWU6")
                        self.username = base64.b64decode(stream.readline().strip()).decode()
                        send("334 UGFzc3dvcmQ6")
                    self.password = base64.b64decode(stream.readline().strip()).decode()
                    send("235 2.7.0 Authentication successful")
                elif cmd.startswith("MAIL FROM"):
                    mail_from = line
                    send("250 OK")
                elif cmd.startswith("RCPT TO"):
                    rcpt = line
                    send("250 OK")
                elif cmd == "DATA":
                    send("354 End data with <CR><LF>.<CR><LF>")
                    chunks = []
                    while True:
                        data = stream.readline()
                        if data in (b".\r\n", b".\n", b""):
                            break
                        chunks.append(data)
                    self.messages.append({"from": mail_from, "to": rcpt, "data": b"".join(chunks).decode(errors="replace")})
                    send("250 OK queued")
                elif cmd == "NOOP":
                    send("250 OK")
                elif cmd == "QUIT":
                    send("221 Bye")
                    return
                else:
                    send("250 OK")
        except OSError:
            return
        finally:
            try:
                conn.close()
            except OSError:
                pass


@pytest.fixture
def smtp_server():
    server = FakeSMTPServer()
    yield server
    server.close()


def configure_smtp(server: FakeSMTPServer | None, *, port: int | None = None, allow: bool = True) -> None:
    settings = get_settings()
    settings.email_provider = "smtp"
    settings.email_allow_real_send = allow
    settings.smtp_host = "127.0.0.1" if server or port else ""
    settings.smtp_port = port or (server.port if server else 587)
    settings.smtp_username = "smtp-user"
    settings.smtp_password = "smtp-pass"
    settings.smtp_use_tls = False
    settings.smtp_use_ssl = False
    settings.email_from_address = "outreach@leadflow.test"
    settings.email_from_name = "LeadFlow Outreach"


def test_smtp_send_is_blocked_without_explicit_flag(smtp_server):
    configure_smtp(smtp_server, allow=False)
    provider = SMTPEmailProvider()
    with pytest.raises(PermanentProviderError) as exc:
        provider.send("dana@acme.test", "Subject", "Body")
    assert "EMAIL_ALLOW_REAL_SEND" in str(exc.value)
    assert smtp_server.messages == []


def test_smtp_sends_real_message_with_auth(smtp_server):
    configure_smtp(smtp_server)
    provider = SMTPEmailProvider()
    message_id = provider.send("dana@acme.test", "Hello from LeadFlow", "Plain body text.")
    assert message_id.startswith("<") and "@" in message_id
    assert smtp_server.username == "smtp-user"
    assert smtp_server.password == "smtp-pass"
    assert len(smtp_server.messages) == 1
    data = smtp_server.messages[0]["data"]
    assert "To: dana@acme.test" in data
    assert "From: LeadFlow Outreach <outreach@leadflow.test>" in data
    assert "Subject: Hello from LeadFlow" in data
    assert f"Message-ID: {message_id}" in data
    assert "Plain body text." in data


def test_approved_draft_is_sent_through_outbox_via_smtp(client, smtp_server):
    configure_smtp(smtp_server)
    auth = register(client)
    headers = auth["headers"]
    assert upload_csv(client, headers, small_rows("smtpflow")[:1]).status_code == 202
    draft = client.get("/api/v1/drafts", headers=headers).json()["items"][0]
    approved = client.post(f"/api/v1/drafts/{draft['id']}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    detail = client.get(f"/api/v1/drafts/{draft['id']}", headers=headers).json()
    assert detail["status"] == "sent"
    delivery = detail["deliveries"][0]
    assert delivery["status"] == "sent"
    assert delivery["provider"] == "smtp"
    assert len(smtp_server.messages) == 1
    sent = smtp_server.messages[0]["data"]
    assert f"To: {draft['lead_email']}" in sent
    assert f"Message-ID: {delivery['provider_message_id']}" in sent


def test_integration_test_endpoint_checks_smtp_without_sending(client, smtp_server):
    configure_smtp(smtp_server)
    auth = register(client)
    headers = auth["headers"]

    statuses = client.get("/api/v1/integrations", headers=headers).json()
    email = {s["category"]: s for s in statuses}["email"]
    assert email["provider"] == "smtp"
    assert email["mode"] == "real"
    assert email["configured"] is True

    tested = client.post("/api/v1/integrations/email/test", headers=headers)
    assert tested.status_code == 200, tested.text
    body = tested.json()
    assert body["status"] == "connected"
    assert body["note"].startswith("Connected and authenticated to 127.0.0.1:")
    assert smtp_server.messages == []
    assert "smtp-pass" not in body["note"]


def test_integration_reports_missing_smtp_settings(client):
    settings = get_settings()
    settings.email_provider = "smtp"
    settings.email_allow_real_send = False
    settings.smtp_host = ""
    auth = register(client)
    headers = auth["headers"]
    email = {s["category"]: s for s in client.get("/api/v1/integrations", headers=headers).json()}["email"]
    assert email["configured"] is False
    assert email["status"] == "not_configured"
    assert "EMAIL_ALLOW_REAL_SEND=true" in email["note"]
    assert "SMTP_HOST" in email["note"]


def test_integration_test_reports_unreachable_smtp_server(client):
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    dead_port = probe.getsockname()[1]
    probe.close()
    configure_smtp(None, port=dead_port)
    auth = register(client)
    headers = auth["headers"]
    body = client.post("/api/v1/integrations/email/test", headers=headers).json()
    assert body["status"] == "error"
    assert body["note"].startswith("SMTP check failed:")
