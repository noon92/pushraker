# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

# HTML emails for pushraker: a card
# with a colour bar for the kind of notification, the title, the text, the
# image inline, and the links as buttons. Inline styles and tables only, so
# it looks the same in Gmail, Outlook and phone mail apps. Apprise adds a
# plain-text version for mail apps that don't show HTML.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import datetime
import html
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import i18n

# Bar colour per Apprise notification type (as in the Discord embeds)
COLOURS = {"info": "#3D7BD9", "success": "#24743A", "warning": "#C46800",
           "failure": "#B02626"}
FONT = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,"
        "Arial,sans-serif")
IMAGE_MARK = ("<!--image-->", "<!--/image-->")
NO_IMAGE = '<p style="margin:0;color:#8a8f98;font-size:13px">%s</p>'


def _esc(text: str) -> str:
    return html.escape(text, quote=True)


# In a language written right to left, the email reads that way, and what
# isn't in the language (a title someone wrote in another, a file's name,
# a temperature) its own way. Otherwise the email is as it always was
def _own_way() -> str:
    """The attribute for a part that reads its own way ("" when the
    language reads left to right)."""
    return ' dir="auto"' if i18n.direction() == "rtl" else ""


def _value(text: str) -> str:
    own = _own_way()
    return f"<span{own}>{_esc(text)}</span>" if own else _esc(text)


def _date(when: datetime.datetime) -> str:
    """The date over the title: Thu 24 Dec 2026 · 09:15."""
    days = i18n.t("srv.email.date.days").split()
    months = i18n.t("srv.email.date.months").split()
    if len(days) != 7 or len(months) != 12:
        # (a translation that isn't 7 and 12 words: English)
        return f"{when:%a %d %b %Y · %H:%M}"
    return i18n.t("srv.email.date", weekday=days[when.weekday()],
                  day=f"{when:%d}", month=months[when.month - 1],
                  year=f"{when:%Y}", time=f"{when:%H:%M}")


def _paragraphs(body: str) -> str:
    """Blank lines separate paragraphs; the first line of each is bold
    (the file name, or the toolhead in filament notifications)."""
    out = []
    for block in (b for b in body.strip().split("\n\n") if b.strip()):
        lines = [_esc(x) for x in block.strip().split("\n")]
        if len(lines) > 1:
            lines[0] = f'<b style="color:#202226">{lines[0]}</b>'
        out.append(f'<p{_own_way()} style="margin:0 0 12px 0">'
                   + "<br>".join(lines) + "</p>")
    return "".join(out)


# The status card: the printer's state, by print_stats state (as on Discord)
CARD_STATES = {"printing": "#24743A", "paused": "#C46800",
               "complete": "#24743A", "cancelled": "#8a8f98",
               "error": "#B02626", "standby": "#3D7BD9"}


def _state(state: str) -> str:
    """The printer's state as the card says it ("" an unknown one)."""
    if state == "printing":
        return i18n.t("srv.email.card.printing")
    if state == "paused":
        return i18n.t("srv.email.card.paused")
    if state == "complete":
        return i18n.t("srv.email.card.complete")
    if state == "cancelled":
        return i18n.t("srv.email.card.cancelled")
    if state == "error":
        return i18n.t("srv.email.card.error")
    if state == "standby":
        return i18n.t("srv.email.card.ready")
    return ""


_LABEL = ('font-size:11px;color:#8a8f98;text-transform:uppercase;'
          'letter-spacing:.04em')


def _heater(value: Any) -> str:
    """(temperature, target) as 205°C / 210°C; the target left out when
    the heater is off."""
    temp, target = value
    if not target:
        return "%d°C" % round(float(temp))
    return "%d°C / %d°C" % (round(float(temp)), round(float(target)))


def _cell(label: str, value: str) -> str:
    return (f'<td style="padding:6px 8px;vertical-align:top;width:33%">'
            f'<div style="{_LABEL}">{_esc(label)}</div>'
            f'<div style="font-size:14px;color:#202226;margin-top:2px;'
            f'white-space:nowrap">{_value(value)}</div></td>')


def _row(cells: List[Tuple[str, str]]) -> str:
    out = "".join(_cell(k, v) for k, v in cells)
    return "<tr>" + out + "<td></td>" * (3 - len(cells)) + "</tr>"


def card_html(card: Dict[str, Any]) -> str:
    """The status card's rows: status and temperatures; while printing,
    progress, print time, ETA and layer; after, the total time; the
    file. Empty when there's nothing to show."""
    state = str(card.get("state") or "")
    colour = CARD_STATES.get(state, "#3D7BD9")
    first = [(k, v) for k, v in (
        (i18n.t("srv.email.card.status"), _state(state)),
        (card.get("extruder_label") or i18n.t("srv.email.card.extruder"),
         _heater(card["extruder"]) if card.get("extruder")
         else ""),
        (i18n.t("srv.email.card.bed"),
         _heater(card["bed"]) if card.get("bed") else "")) if v]
    rows = [_row(first)] if first else []
    file = str(card.get("file") or "")
    # A finished print's progress: full
    done = file and state == "complete"
    if (file and state in ("printing", "paused")) or done:
        if done or card.get("progress") is not None:
            p = 100 if done else \
                int(min(max(float(card["progress"]), 0.), 1.) * 100)
            # The chamber (when the print heats it), left of the meter
            ch = _cell(i18n.t("srv.email.card.chamber"),
                       _heater(card["chamber"])) \
                if card.get("chamber") else ""
            rows.append(
                f'<tr>{ch}<td colspan="{2 if ch else 3}" '
                f'style="padding:8px 8px 4px 8px">'
                f'<div style="{_LABEL}">'
                + _esc(i18n.t("srv.email.card.progress", percent=p)) + '</div>'
                f'<table role="presentation" width="100%" cellpadding="0" '
                f'cellspacing="0" style="margin-top:5px;border-radius:4px;'
                f'background:#e6e8eb"><tr><td style="width:{max(p, 1)}%;'
                f'height:8px;background:{colour};border-radius:4px;'
                f'font-size:0;line-height:8px">&nbsp;</td>'
                f'<td style="font-size:0">&nbsp;</td></tr></table>'
                f'</td></tr>')
    if file and state in ("printing", "paused"):
        timing = [(k, v) for k, v in (
            (i18n.t("srv.email.card.time"), str(card.get("print_time") or "")),
            (i18n.t("srv.email.card.eta"), str(card.get("eta_text") or "")),
            (i18n.t("srv.email.card.layer"),
             "%d / %d" % (int(card["layer"]), int(card["layers"]))
             if card.get("layer") and card.get("layers") else "")) if v]
        if timing:
            rows.append(_row(timing))
    elif file and state in ("complete", "cancelled", "error") and \
            card.get("total_time"):
        rows.append(_row([(i18n.t("srv.email.card.total"),
                           str(card["total_time"]))]))
    if file and state in CARD_STATES and state != "standby":
        rows.append(f'<tr><td colspan="3" style="padding:6px 8px 8px 8px">'
                    f'<div style="{_LABEL}">'
                    + _esc(i18n.t("srv.email.card.file")) + '</div>'
                    f'<div style="font-size:14px;color:#202226;'
                    f'margin-top:2px;word-break:break-all">{_value(file)}'
                    f'</div></td></tr>')
    if not rows:
        return ""
    return ('<tr><td style="padding:8px 24px 8px 24px"><table '
            'role="presentation" width="100%" cellpadding="0" '
            'cellspacing="0" style="background:#f6f7f9;border:1px solid '
            '#e3e5e8;border-radius:8px;border-collapse:separate;'
            'padding:6px">' + "".join(rows) + '</table></td></tr>')


def _button(title: str, url: str, primary: bool) -> str:
    bg, fg = ("#202226", "#ffffff") if primary else ("#eceef1", "#202226")
    return (f'<a href="{_esc(url)}" style="display:inline-block;'
            f'background:{bg};color:{fg};text-decoration:none;'
            f'font-weight:600;font-size:14px;padding:9px 16px;'
            f'border-radius:8px;margin:0 8px 8px 0">{_esc(title)}</a>')


def render(title: str, body: str, links: Sequence[Tuple[str, str]],
           kind: str = "info", image: Optional[str] = None,
           when: Optional[datetime.datetime] = None,
           sender: str = "",
           card: Optional[Dict[str, Any]] = None) -> str:
    """The email's HTML. `image` is the attachment's file name (shown
    inline through Apprise's cid: support), `when` the time shown at the
    top and bottom (it also keeps Gmail from hiding repeated emails in a
    thread), `card` the status card (see card_html), under the text."""
    when = when or datetime.datetime.now()
    colour = COLOURS.get(str(kind), COLOURS["info"])
    img = ""
    if image:
        img = (IMAGE_MARK[0] +
               f'<tr><td style="padding:4px 24px 8px 24px">'
               f'<img src="cid:{_esc(image)}" alt="" width="552" '
               f'style="display:block;width:100%;max-width:552px;height:auto;'
               f'border-radius:8px;border:1px solid #e3e5e8"></td></tr>'
               + IMAGE_MARK[1])
    buttons = " ".join(_button(t, u, n == 0) for n, (t, u) in enumerate(links))
    if buttons:
        buttons = (f'<tr><td style="padding:12px 24px 8px 24px">{buttons}'
                   '</td></tr>')
    sent = f"{when:%Y-%m-%d %H:%M:%S}"
    footer = _esc(i18n.t("srv.email.sent.by", time=sent, sender=sender)
                  if sender else i18n.t("srv.email.sent", time=sent))
    # (on the outer table too: some mail apps drop the page around it)
    way = ' dir="rtl"' if i18n.direction() == "rtl" else ""
    return (
        f'<!doctype html><html{way}><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width">'
        '<meta name="color-scheme" content="light"></head>'
        f'<body style="margin:0;padding:0;background:#f2f3f5">'
        f'<table{way} role="presentation" width="100%" cellpadding="0" '
        f'cellspacing="0" style="background:#f2f3f5"><tr><td align="center" '
        f'style="padding:24px 12px">'
        f'<table role="presentation" width="100%" cellpadding="0" '
        f'cellspacing="0" style="max-width:600px;background:#ffffff;'
        f'border:1px solid #e3e5e8;border-radius:12px;font-family:{FONT};'
        f'border-collapse:separate;overflow:hidden">'
        f'<tr><td style="height:6px;line-height:6px;font-size:0;'
        f'background:{colour};border-radius:12px 12px 0 0">&nbsp;</td></tr>'
        f'<tr><td style="padding:18px 24px 0 24px;font-size:12px;'
        f'color:#8a8f98;letter-spacing:.02em">'
        f'{_esc(_date(when))}</td></tr>'
        f'<tr><td{_own_way()} style="padding:4px 24px 12px 24px;'
        f'font-size:21px;line-height:1.3;font-weight:700;color:#202226">{_esc(title)}'
        f'</td></tr>'
        f'<tr><td style="padding:0 24px 4px 24px;font-size:15px;'
        f'line-height:1.5;color:#3a3d42">{_paragraphs(body)}</td></tr>'
        f'{card_html(card) if card else ""}{img}{buttons}'
        f'<tr><td style="padding:14px 24px 18px 24px;font-size:12px;'
        f'color:#8a8f98;border-top:1px solid #eceef1">{footer}</td></tr>'
        '</table></td></tr></table></body></html>')


def without_image(page: str) -> str:
    """The page with the image replaced by a note (the last retry is sent
    without the image)."""
    start, end = IMAGE_MARK
    a, b = page.find(start), page.find(end)
    if a < 0 or b < 0:
        return page
    note = f'<tr><td style="padding:4px 24px 8px 24px">' \
        + NO_IMAGE % _esc(i18n.t("srv.email.no_image")) + '</td></tr>'
    return page[:a] + note + page[b + len(end):]


def is_page(text: str) -> bool:
    return text.startswith("<!doctype html>")


__all__: List[str] = ["render", "without_image", "is_page", "COLOURS",
                      "card_html"]
