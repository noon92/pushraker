# Where the facts come from

Nobody of this project has an Anycubic printer. Everything here is from
public descriptions of the protocol, read in December 2026. No code of
theirs is in it. Marked in the code by these names:

| Name | What it is | Printers it was seen on |
|---|---|---|
| local | [chrisfore/anycubic_ha_local](https://github.com/chrisfore/anycubic_ha_local), `research/PROTOCOL-VALIDATED.md` and its issues | Kobra S1 Max, 3, 3 V2, 4, X |
| lan | [Nino6689/anycubic-lan](https://github.com/Nino6689/anycubic-lan), `docs/PROTOCOL.md`, `docs/QUESTIONS.md` | Kobra S1, X, 4 |
| cloud | [Nino6689/hass-anycubic](https://github.com/Nino6689/hass-anycubic), README | Kobra S1 |
| link | [nathacks/Kobralink](https://github.com/nathacks/Kobralink), `docs/protocol.md` | Kobra 4 |
| control | [bloodf/kobracontrol](https://github.com/bloodf/kobracontrol), `docs/protocol.md`, `docs/models.md` | Kobra X |
| bridge | [metheos/anycubic-s1-mqtt-bridge](https://github.com/metheos/anycubic-s1-mqtt-bridge), a whole recorded print in its tests | Kobra S1 |
| kobrax | [stribor/anycubic_kobrax](https://github.com/stribor/anycubic_kobrax), [grunna/ha-anycubic-kobra-x-lan](https://github.com/grunna/ha-anycubic-kobra-x-lan) | Kobra X, S1 |
| rinkhals | [Rinkhals](https://github.com/rinkhals-community/Rinkhals), `docs/docs/firmware/` | Kobra 3, S1 |

## The login

`GET /info` (port 18910) gives a token, `POST /ctrl`, signed with that
token, gives the login of the printer's own MQTT broker, encrypted with
the other half of the same token. Nothing taken out of Anycubic's
software is needed: every value comes from the printer (local, lan, link,
kobrax).

**The certificate.** Most sources connect without one (local on every
model it was tried on, lan, link). The printer also gives out a
certificate of its own with the login, which kobrax uses: it is tried when
the printer refuses the connection without one. One source (control, a
Kobra X with firmware 2.0.2.8) says that its printer accepts only the
certificate inside Anycubic Slicer Next. **That one isn't here and must
not be added** without the owner's decision. A printer that refuses
both ways over the certificate says on its page that it seems to accept
only Anycubic's own programs, and `last_try` in the diagnostics'
state.json tells it from a printer that is busy.

## Where the sources differ

| What | Said | Done here |
|---|---|---|
| How many connections the printer takes | One (link, and control for all but the Kobra X); two at once were seen on a Kobra 3 V2 and an S1 Max (local) and a Kobra X (control) | One connection. A printer that refuses it, or ends it, is left alone for longer and longer |
| Whether `/ctrl` says that the printer is full | Yes, code 19002; but also 200 while its one place was taken (both link) | 19002 is believed; 200 proves nothing |
| `print_time` | Minutes; seconds on an S1 Max (link, and a value in local) | Used only where it can be minutes |
| A slot's `status` 5 | Loaded (local, lan); ready to print from (link, from Anycubic's own page) | Ready. In use is what `loaded_slot` says |
| `last_project` | The last print (bridge, lan); not updated on a Kobra X (control) | Believed only when it changed since the print began |
| 10402 | Out of filament (local, link); a time-out (kobrax) | Out of filament |
| `consumables_percent` | How much is left (local); always 0 with an ACE Pro (local, issue 5) | Not used for any notification |

## Requests sent

All but one of these only ask: `info/query`, `multiColorBox/getInfo`,
`peripherie/query`, and once for each print `file/fileDetails` (its picture
and filament). `GET /info` and `POST /ctrl` to connect. For a picture, the
camera's stream is opened (`GET`, port 18088) and closed again: on a
Kobra X the printer turns its camera light on for that (link). The camera
sends to one program at a time (link, a Kobra 4 and X); which one gets it
when a second one asks, no source says.
Only where somebody set **Turn on light for pictures** to Yes, and only
around a picture: `light/query`, which asks for the lights, and
`light/control` (`{"type", "status", "brightness"}`), which switches one, and
is answered by a `light/report` within about 0.2 s (control). `type` 2 is the
chamber's light on a Kobra S1 (lan) and S1 Max (local); 3 is the camera's
light on a Kobra 4 (link), a Kobra X (control) and a Kobra 3 (rinkhals, which
calls its type 1 the print head's light: not used). Nobody says what a
Kobra 3 V2 or 3 Max has: none is used there.
`video/startCapture`, which the Kobra 3 and S1 need before their camera
sends anything, isn't sent. Pushraker's search for camera servers and web
pages, which it does on other printers, is off. A diagnostics download also
looks whether ports 18910, 7125 and 80 are open, and sends nothing there.
