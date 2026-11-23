"""SMTP sending and IMAP fetching. Provider-agnostic; a Graph/OAuth provider
can be added behind the same functions later."""
import email
import email.header
import email.utils
import imaplib
import re
import smtplib
from email.mime.text import MIMEText


def test_smtp(mb):
    try:
        with smtplib.SMTP(mb.smtp_host, mb.smtp_port, timeout=15) as s:
            s.ehlo()
            if mb.smtp_use_tls:
                s.starttls()
                s.ehlo()
            s.login(mb.username_or_email_smtp(), mb.get_smtp_password())
        return True, "SMTP login OK"
    except Exception as e:  # noqa: BLE001
        return False, f"SMTP failed: {e}"


def test_imap(mb):
    try:
        conn = _connect_imap(mb)
        conn.select("INBOX", readonly=True)
        conn.logout()
        return True, "IMAP login OK"
    except Exception as e:  # noqa: BLE001
        return False, f"IMAP failed: {e}"


def send_reply(mb, to_addr, subject, body):
    msg = MIMEText(body, "plain", "utf-8")
    msg["From"] = mb.email_address
    msg["To"] = to_addr
    msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    with smtplib.SMTP(mb.smtp_host, mb.smtp_port, timeout=20) as s:
        s.ehlo()
        if mb.smtp_use_tls:
            s.starttls()
            s.ehlo()
        s.login(mb.username_or_email_smtp(), mb.get_smtp_password())
        s.send_message(msg)


def _connect_imap(mb):
    if mb.imap_use_ssl:
        conn = imaplib.IMAP4_SSL(mb.imap_host, mb.imap_port)
    else:
        conn = imaplib.IMAP4(mb.imap_host, mb.imap_port)
    conn.login(mb.username_or_email_imap(), mb.get_imap_password())
    return conn


def _decode_header_value(value):
    if not value:
        return ""
    parts = email.header.decode_header(value)
    out = []
    for text, charset in parts:
        out.append(text.decode(charset or "utf-8", errors="replace") if isinstance(text, bytes) else text)
    return "".join(out)


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\n{3,}")


def _body_text(msg):
    plain, html = "", ""
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        payload = part.get_payload(decode=True) or b""
        text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        if ctype == "text/plain" and not plain:
            plain = text
        elif ctype == "text/html" and not html:
            html = text
    body = plain or _TAG_RE.sub(" ", html)
    return _WS_RE.sub("\n\n", body).strip()[:8000]


def fetch_unseen(mb, limit=25):
    """Returns a list of parsed email dicts and marks them seen on the server."""
    conn = _connect_imap(mb)
    fetched = []
    try:
        conn.select("INBOX")
        _typ, data = conn.search(None, "UNSEEN")
        for num in (data[0].split() or [])[-limit:]:
            _typ, msg_data = conn.fetch(num, "(BODY.PEEK[])")
            if not msg_data or not msg_data[0]:
                continue
            msg = email.message_from_bytes(msg_data[0][1])
            from_name, from_addr = email.utils.parseaddr(_decode_header_value(msg.get("From", "")))
            message_id = (msg.get("Message-ID") or "").strip()
            if not from_addr or not message_id:
                continue
            fetched.append({
                "message_id": message_id[:300],
                "from_addr": from_addr[:254],
                "from_name": from_name[:200],
                "subject": _decode_header_value(msg.get("Subject", ""))[:300],
                "body": _body_text(msg),
                "received_at": email.utils.parsedate_to_datetime(msg.get("Date")) if msg.get("Date") else None,
            })
            conn.store(num, "+FLAGS", "\\Seen")
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass
    return fetched
