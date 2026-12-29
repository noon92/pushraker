# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Sends emails, by a mail server of the user's (settings.email_url makes
the address):

  mailto(s)://<user>:<password>@<server>:<port>?from=...&name=...
      &to=a@...,b@...&mode=starttls|ssl&inline=yes&reply=...&+<header>=<value>

mailto: without encryption. Each recipient gets an email of their own: HTML
with a plain-text part, and the picture where the page shows it. A login or
an email never goes over a connection that wasn't encrypted as asked for, or
whose server's certificate isn't right.

(Without from= the sender is the login's own address, without to= the
recipient is the sender: an address written by hand in moonraker.conf.)"""

from __future__ import annotations

import html
import html.parser
import logging
import mimetypes
import os
import re
import smtplib
import socket
import ssl
from email.header import Header
from email.mime.application import MIMEApplication
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate, make_msgid
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from . import addresses, arrived, email_html, sending, services, web, within

log = logging.getLogger(sending.LOG)
# To connect and log in, and then for a message: a server that looks one
# over for longer has it already when it is given up, and it is sent again
CONNECT_TIMEOUT = 15.
MAIL_TIMEOUT = 60.
# What a mail server says when it is busy, whatever the message holds
# (component.RX_REFUSED leaves the same out for the others: 408, 425, 429)
BUSY = (421, 450, 451)
# The server of a mail provider whose domain was entered in place of it,
# as it always could be. This list is from Apprise's
# (plugins/email/templates.py), Copyright (c) Chris Caron, BSD-2-Clause:
# LICENSES-THIRD-PARTY.txt
_FASTMAIL = (
    "123mail.org 150mail.com 150ml.com 16mail.com 2-mail.com 4email.net "
    "50mail.com airpost.net allmail.net bestmail.us cluemail.com eml.cc "
    "elitemail.org emailcorner.net emailengine.net emailengine.org "
    "emailgroups.net emailplus.org emailuser.net f-m.fm fast-email.com "
    "fast-mail.org fastem.com fastemail.us fastemailer.com fastest.cc "
    "fastimap.com fastmailbox.net fastmessaging.com fea.st fmail.co.uk "
    "fmailbox.com fmgirl.com fmguy.com ftml.net h-mail.us hailmail.net "
    "imap-mail.com imap.cc imapmail.org inoutbox.com internet-e-mail.com "
    "internet-mail.org internetemails.net internetmailing.net jetemail.net "
    "justemail.net letterboxes.org mail-central.com mail-page.com "
    "mailandftp.com mailas.com mailbolt.com mailc.net mailcan.com "
    "mailforce.net mailftp.com mailhaven.com mailingaddress.org mailite.com "
    "mailmight.com mailnew.com mailsent.net mailservice.ms mailup.net "
    "mailworks.org ml1.net mm.st myfastmail.com mymacmail.com "
    "nospammail.net ownmail.net petml.com postinbox.com postpro.net "
    "proinbox.com promessage.com realemail.net reallyfast.biz "
    "reallyfast.info rushpost.com sent.as sent.at sent.com speedpost.net "
    "speedymail.org ssl-mail.com swift-mail.com the-fastest.net "
    "the-quickest.com theinternetemail.com veryfast.biz veryspeedy.net "
    "warpmail.net xsmail.com yepmail.net")
PROVIDERS: Dict[str, str] = {
    "gmail.com": "smtp.gmail.com",
    "office365.com": "smtp.office365.com",
    "163.com": "smtp.163.com", "qq.com": "smtp.qq.com",
    "foxmail.com": "smtp.qq.com", "zoho.com": "smtp.zoho.com",
    "zohomail.com": "smtp.zoho.com", "comcast.net": "smtp.comcast.net",
    "sendgrid.com": "smtp.sendgrid.net", "sendgrid.net": "smtp.sendgrid.net",
    **dict.fromkeys(_FASTMAIL.split(), "smtp.fastmail.com")}
# ...and those with a domain for each country: only those known to be theirs.
# (A server at home can be called live.lan or gmx.box, and yahoo.co.jp is a
# company of its own: a login never goes to a provider by a likeness)
for _server, _name, _endings in (
        ("smtp.mail.yahoo.com", "yahoo",
         "com ca co.uk fr de it es in co.in com.au com.br com.mx com.ar "
         "com.sg com.ph co.id com.vn"),
        ("mail.gmx.com", "gmx", "com net de at ch fr"),
        ("smtp.yandex.ru", "yandex", "com ru ua by kz uz tr com.tr fr"),
        ("smtp.fastmail.com", "fastmail",
         "com cn co.uk com.au de es fm fr im in jp mx net nl org se to tw "
         "uk us"),
        ("smtp.outlook.com", "outlook", "com com.au fr de it es"),
        ("smtp-mail.outlook.com", "hotmail", "com com.au co.uk fr de it es"),
        ("smtp-mail.outlook.com", "live", "com com.au co.uk fr it nl ca")):
    PROVIDERS.update((f"{_name}.{x}", _server) for x in _endings.split())
# Those reached by SSL when neither a port nor the kind was entered
SSL_FIRST = ("smtp.mail.yahoo.com", "smtp.yandex.ru", "smtp.fastmail.com",
             "smtp.sendgrid.net", "smtp.163.com", "smtp.comcast.net")


# What a mail server says to one thing it was asked: a few lines
ANSWER_LINES = 200
ANSWER_BYTES = 64 * 1024


class Account(NamedTuple):
    server: str
    port: int
    security: str           # starttls, ssl or none
    user: str
    password: str
    sender: Tuple[str, str]     # (name, address)
    to: List[str]
    inline: bool
    headers: Dict[str, str]     # of its own
    verify: bool


def provider(host: str) -> str:
    """The server for a provider's domain, "" for any other name."""
    return PROVIDERS.get(host.lower(), "")


def _address(text: str) -> str:
    """An email address; also one on this network, printer@localhost or
    root@192.168.1.3 (the settings page takes none of those)."""
    text = addresses.seen(text)
    good = addresses.email(text)
    local, at, name = text.rpartition("@")
    if good or not re.fullmatch(r"[\w.+-]{1,64}", local, re.A) or (
            "." in name and not re.fullmatch(r"[\d.]+", name)):
        return good
    name = addresses.host(name)
    return f"{local}@{name}" if name else ""


def account(meta: Dict[str, Any]) -> Optional[Account]:
    """An address as what it says; None: it can't be sent to."""
    q, user = meta["qsd"], meta["user"]
    host = addresses.host(meta["host"])
    if not host:
        return None
    security = (q.get("mode") or "starttls").lower() \
        if meta["kind"] == "mailtos" else "none"
    if security not in ("starttls", "ssl", "none"):
        return None
    sender = f"{user.partition('@')[0]}@{host}" if "@" not in user else user
    server = provider(host)
    if server:
        # (these want the whole address, or only what is before the @)
        if server in ("smtp.yandex.ru", "smtp.sendgrid.net"):
            user = user.partition("@")[0]
        elif user and "@" not in user and host != "office365.com":
            user = f"{user}@{host}"
        if security == "none" or not q.get("mode"):
            # (none of them takes a login without)
            security = "ssl" if meta["port"] == 465 or not meta["port"] \
                and server in SSL_FIRST else "starttls"
    m = re.fullmatch(r"\s*(.*?)\s*<([^<>]*)>\s*", q.get("from", ""))
    name, given = m.groups() if m else ("", q.get("from", ""))
    if not user and not given and host.startswith("localhost"):
        given = "root@" + host
    sender = _address(given or sender)
    # (each once, however often it is there)
    to = list({x.lower(): x for x in map(_address, addresses.emails(
        q.get("to") or meta["fullpath"].strip("/") or sender).split(", "))
        if x}.values())
    if not sender or not to:
        return None
    port = meta["port"] or {"starttls": 587, "ssl": 465, "none": 25}[security]
    return Account(server or host, port, security, user, meta["password"],
                   (q.get("name") or name, sender), to,
                   q.get("inline") == "yes", dict(
                       {k[1:]: v for k, v in q.items() if k[:1] == "+"},
                       **({"Reply-To": q["reply"]} if q.get("reply")
                          else {})), sending.verified(meta))


def _at(meta: Dict[str, Any]) -> Optional[str]:
    a = account(meta)
    return a.server if a else None


# ---- the message -----------------------------------------------------------

class _Text(html.parser.HTMLParser):
    """The text of a page (email_html.py makes them), for a mail program
    that shows no HTML: a line for each cell and paragraph. (One with only a
    bar in it is an empty line.)"""
    BLOCKS = {"p", "div", "td", "h1", "h2", "h3", "li"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: List[str] = []
        self.now: Optional[str] = None      # None: nothing since the last

    def _end(self, tag: str) -> None:
        if tag in self.BLOCKS and self.now is not None:
            self.lines.append(self.now.strip())
            self.now = None

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        self._end(tag)
        if tag == "br":
            self.now = (self.now or "") + "\n"

    def handle_endtag(self, tag: str) -> None:
        self._end(tag)

    def handle_data(self, data: str) -> None:
        self.now = (self.now or "") + re.sub(r"\s+", " ", data)


def plain(page: str) -> str:
    reader = _Text()
    reader.feed(page)
    reader.close()
    return "\n".join(reader.lines + [(reader.now or "").strip()]).strip()


def message(a: Account, title: str, body: str, path: Optional[str],
            headers: Dict[str, str]) -> Any:
    """The email, all but who it is to."""
    page = email_html.is_page(body)
    picture = None
    related = False
    if path:
        name = os.path.basename(path)
        kind = mimetypes.guess_type(path)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            data = f.read()
        main, _, sub = kind.partition("/")
        picture = MIMEImage(data, sub) if main == "image" else \
            MIMEApplication(data, sub if main == "application"
                            else "octet-stream")
        ref = "cid:" + html.escape(name, quote=True)
        related = a.inline and page and f'"{ref}"' in body
        if related:
            # (an ID is ASCII without spaces, whatever the file is called)
            ident = name if re.fullmatch(r"[\w.-]+", name, re.A) else \
                "picture" + (mimetypes.guess_extension(kind) or "")
            body = body.replace(f'"{ref}"', f'"cid:{ident}"')
            picture.add_header("Content-ID", f"<{ident}>")
        picture.add_header("Content-Disposition",
                           "inline" if related else "attachment",
                           filename=name)
    text: Any = MIMEText(plain(body) if page else body, "plain", "utf-8")
    if page:
        both = MIMEMultipart("alternative")
        both.attach(text)
        both.attach(MIMEText(body, "html", "utf-8"))
        text = both
    if picture is not None:
        whole = MIMEMultipart("related" if related else "mixed")
        whole.attach(text)
        whole.attach(picture)
        text = whole
    for k, v in dict({"X-Application": sending.NAME}, **dict(
            a.headers, **headers)).items():
        # (one line, whatever is in it)
        text[k] = " ".join(str(v).split())
    title = " ".join(title.split())
    text["Subject"] = title if title.isascii() else Header(title, "utf-8")
    text["From"] = formataddr(a.sender)
    return text


# ---- sending it ------------------------------------------------------------

def _context(verify: bool) -> ssl.SSLContext:
    """What a server's certificate is checked by: this computer's list of
    who may sign one, and certifi's (a printer often has
    none)."""
    context = ssl.create_default_context()
    if not verify:
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        return context
    try:
        path = web.certificates()
        if path:
            context.load_verify_locations(path)
    except OSError:
        pass
    return context


class _Few:
    """A mail server's answers, only so much of each."""

    def __init__(self, file: Any) -> None:
        self._file, self.lines, self.size = file, 0, 0

    def readline(self, most: int = -1) -> bytes:
        line: bytes = self._file.readline(most)
        self.lines, self.size = self.lines + 1, self.size + len(line)
        if self.lines > ANSWER_LINES or self.size > ANSWER_BYTES:
            raise OSError("the answer is too long")
        return line

    def close(self) -> None:
        self._file.close()


class _Watched:
    """smtplib's SMTP, which reads whatever the server says for as long as
    it says something: here each answer has a size and a time in all."""
    sock: Any
    file: Any
    # Answers since DATA was said (0: it wasn't), and whether an email was
    # sent whole without one: it may be on its way
    _data = 0
    unsure = False

    def data(self, msg: Any) -> Any:
        self._data, self.unsure = 1, False
        try:
            return super().data(msg)        # type: ignore[misc]
        finally:
            self._data = 0

    def getreply(self) -> Tuple[int, bytes]:
        if self.sock is None:
            raise smtplib.SMTPServerDisconnected("please run connect() first")
        if self.file is None:
            self.file = _Few(self.sock.makefile("rb"))
        self.file.lines = self.file.size = 0
        self.unsure = self._data == 2       # (after "go on", all of it)
        with within.Limit(self.sock.gettimeout() or MAIL_TIMEOUT) as limit:
            limit.on(self.sock)
            try:
                said: Tuple[int, bytes] = \
                    super().getreply()          # type: ignore[misc]
            except (OSError, smtplib.SMTPException):
                if not limit.late:
                    raise
            if limit.late:
                self.close()        # type: ignore[attr-defined]
                raise socket.timeout("timed out")
        self.unsure = False
        self._data += bool(self._data)
        return said


class _Cant(Exception):
    """What this server can't do: a reason of services.CAUSES."""


def _why(e: Exception) -> str:
    """Why the server can't be used, in words component.short_cause knows:
    a server that isn't reached is waited for until there is internet.
    (By the kind of error: a system can say it in its own language)"""
    if isinstance(e, smtplib.SMTPResponseException) and \
            100 <= int(e.smtp_code) <= 999:
        # (its number says more)
        return f"({e.smtp_code}, b'{_said('', e.smtp_error)}')"
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "timed out"
    if isinstance(e, ssl.SSLError):
        return "SSL error"
    if isinstance(e, socket.gaierror):
        return "failed to resolve its name"
    if isinstance(e, ConnectionRefusedError):
        return "connection refused"
    if isinstance(e, OSError) and e.errno or isinstance(
            e, (ConnectionError, smtplib.SMTPServerDisconnected,
                smtplib.SMTPResponseException)):
        # (no way there, or cut off; what answers without a number is no
        # mail server)
        return "could not connect"
    return "failed"


def _dial(_smtp: Any, host: str, port: int, timeout: float) -> Any:
    return within.connection((host, port), timeout)


def _watched(base: Any) -> Any:
    # (below SMTP_SSL, which asks what is under it for the connection)
    plain = type("Dialed", (smtplib.SMTP,), {
        "_get_socket": lambda *a: _dial(*a)})
    return type("Smtp", (_Watched, plain) if base is smtplib.SMTP
                else (_Watched, base, plain), {})


def _connect(a: Account) -> smtplib.SMTP:
    smtp: smtplib.SMTP
    if a.security == "ssl":
        smtp = _watched(smtplib.SMTP_SSL)(
            a.server, a.port, timeout=CONNECT_TIMEOUT, context=_context(a.verify))
    else:
        smtp = _watched(smtplib.SMTP)(a.server, a.port,
                                      timeout=CONNECT_TIMEOUT)
    try:
        if a.security == "starttls":
            try:
                smtp.starttls(context=_context(a.verify))
            except smtplib.SMTPNotSupportedError:
                raise _Cant("mail_starttls") from None
        if a.user and a.password:
            try:
                smtp.login(a.user, a.password)
            except UnicodeEncodeError:
                raise _Cant("mail_letters") from None
            except smtplib.SMTPException as e:
                # (no login at all, or none by a password)
                if type(e) in (smtplib.SMTPNotSupportedError,
                               smtplib.SMTPException):
                    raise _Cant("mail_login") from None
                raise
        if smtp.sock is not None:
            smtp.sock.settimeout(MAIL_TIMEOUT)
    except Exception:
        smtp.close()
        raise
    return smtp


def _never(code: int, text: Any) -> bool:
    """A mail server's 5xx is "never", its 4xx "later". (Some say 5xx with
    a 4.x.x behind it, which is "later" too.)"""
    return 500 <= code < 600 and not _said("", text).startswith("4.")


def _said(code: Any, text: Any) -> str:
    text = text.decode("utf-8", "replace") if isinstance(text, bytes) \
        else str(text or "")
    return f"{code} {' '.join(text.split())[:200]}".strip()


def _refused(record: arrived.Record, who: str, code: int, text: Any,
             picture: bool = False) -> None:
    """One recipient's email wasn't taken: whether it ever will be."""
    # (the form short_cause reads the number from. Never whose it was: this
    # can reach a log)
    log.debug("email: (%d, b'%s')", code, _said("", text))
    if picture and code not in BUSY:
        record.failures.append("picture")
    elif _never(code, text):
        record.missed[who] = _said(code, text)
        record.failures.append("never")
    else:
        record.failures.append("later")


def _to_each(smtp: smtplib.SMTP, a: Account, mail: Any, who: List[str],
             record: arrived.Record, done: Any) -> None:
    for to in who:
        for k in ("To", "Date", "Message-ID"):
            del mail[k]
        mail["To"] = to
        mail["Date"] = formatdate(localtime=True)
        mail["Message-ID"] = make_msgid(
            domain=a.sender[1].rpartition("@")[2])
        smtp.unsure = False             # type: ignore[attr-defined]
        try:
            smtp.sendmail(a.sender[1], [to], mail.as_string())
        except smtplib.SMTPRecipientsRefused as e:
            code, text = next(iter(e.recipients.values()), (0, b""))
            _refused(record, to, code, text)
        except smtplib.SMTPResponseException as e:
            # The sender or the message, perhaps for its picture. (A busy
            # server's "try again later" isn't about that: it stays for the
            # next attempt)
            _refused(record, to, e.smtp_code, e.smtp_error, record.pictured)
        except (OSError, ValueError, smtplib.SMTPException) as e:
            log.debug("email: %s", _why(e))
            record.unsure = bool(getattr(smtp, "unsure", False))
            if arrived.unsure_too_often(arrived.current(), to):
                record.missed[to] = "timed out"
                record.failures.append("never")
            else:
                record.failures.append("later")
        else:
            done.add(("mail", to))
            record.arrived = True


@sending.sender("mailto", "mailtos", at=_at)
def send(body: str, title: str, notify_type: Any, attach: Any,
         meta: Dict[str, Any]) -> bool:
    a = account(meta)
    if a is None:
        return False
    sent = arrived.current()
    record = sent.record if sent else arrived.Record()
    done = sent.done if sent else set()
    record.apart = True
    left = []
    for who in a.to:
        if who in record.missed:
            # (no word to the server: its answer would be the same)
            record.failures.append("never")
            code = record.missed[who][:3]
            log.debug("email: %s", f"({code}, b'')" if code.isdigit()
                      else record.missed[who])
        elif ("mail", who) not in done:
            left.append(who)
    if left:
        try:
            smtp = _connect(a)
        except ssl.SSLCertVerificationError as e:
            log.debug("email: %s", e)
            why = services.cert_cause(e, "mail_certificate")
            log.warning("email: %s", services.cause(why) if why
                        else "SSL error")
            if why == "mail_certificate":
                sending.UNTRUSTED.now(meta, True)
            return False
        except _Cant as e:
            log.warning("email: %s", services.cause(str(e)))
            return False
        except (OSError, ValueError, smtplib.SMTPException) as e:
            # (what a server says of a login can have it in it: not above
            # debug, which goes to no log)
            log.debug("email: %s", _why(e))
            log.warning("email: the mail server can't be used (%s)",
                        type(e).__name__)
            return False
        try:
            _to_each(smtp, a, message(a, title, body, sending.picture(attach),
                                      meta.get("headers") or {}),
                     left, record, done)
        finally:
            try:
                smtp.quit()
            except (OSError, smtplib.SMTPException):
                smtp.close()
        if record.arrived:
            sending.UNTRUSTED.now(meta, False)
    missing = [x for x in a.to if ("mail", x) not in done]
    if missing:
        log.warning("email: %d of %d not sent", len(missing), len(a.to))
    return not missing
