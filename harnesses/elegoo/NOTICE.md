# Where what this connector knows comes from

No printer was here when it was written (Dec 2026). Every field, state and
code is from a public source. Facts of a protocol only: no code was copied.

| Short name | What | Licence |
|---|---|---|
| elegoo-link | Elegoo's own library, [ELEGOO-3D/elegoo-link](https://github.com/ELEGOO-3D/elegoo-link) (`src/lan/adapters/elegoo_fdm_cc`, `elegoo_fdm_cc2`) | Apache-2.0 |
| SDCP | the protocol's maker, [SDCP V3.0.0](https://github.com/cbd-tech/SDCP-Smart-Device-Control-Protocol-V3.0.0) | none given |
| OpenCentauri | [OpenCentauri](https://github.com/OpenCentauri/OpenCentauri), `docs/software/api.md` | MIT |
| elegoo-ha | [danielcherubini/elegoo-homeassistant](https://github.com/danielcherubini/elegoo-homeassistant), its `docs/CC2_PROTOCOL.md`, tests and issues, with recordings of both printers | MIT |
| pycentauri | [bjan/pycentauri](https://github.com/bjan/pycentauri), `docs/PROTOCOL.md`: tried on both printers | Apache-2.0 |
| sdcp-cc | [WalkerFrederick/sdcp-centauri-carbon](https://github.com/WalkerFrederick/sdcp-centauri-carbon): messages of a Centauri Carbon, firmware 1.1.29 | none given |
| elegoo-web | [runnane/elegoo-web](https://github.com/runnane/elegoo-web): the Centauri Carbon 2's code lists | none given |
| obico-cc | [julian-nld/obico-centauri-carbon](https://github.com/julian-nld/obico-centauri-carbon), `docs/PRINTER-NOTES.md`: tried on 1.4.49 and 0.4.0-o | AGPL-3.0 |
| OctoEverywhere | [QuinnDamerell/OctoPrint-OctoEverywhere](https://github.com/QuinnDamerell/OctoPrint-OctoEverywhere), `elegoo_octoeverywhere` | AGPL-3.0 |
| ha-generic | [dnviti/ha-generic-3dprinter-controller](https://github.com/dnviti/ha-generic-3dprinter-controller): tried on 1.4.49 | MIT |
| FLG | [First Layer Guide's error code index](https://firstlayerguide.com/guide/elegoo-centauri-carbon-2-combo-error-code-index/), from Elegoo's wiki | |

## Centauri Carbon, Centauri (sdcp.py)

| What | Source |
|---|---|
| WebSocket on 3030, `/websocket`, no login; requests and topics | SDCP, OpenCentauri, elegoo-link, pycentauri |
| Every request names the printer's board id. The printer's own web page sends an empty one, and obico-cc asks Cmd 0 and 1 with an empty one at each connection. Here: Cmd 1 only, and only while nothing else has said the id | SDCP, OpenCentauri, pycentauri; elegoo-ha #150, obico-cc |
| The printer sends what it is (`Attributes`, with the board id) by itself as one connects, but not while it is paused or stopped by an error. Firmware 1.4.49 says nothing while idle | pycentauri; obico-cc |
| Print states (`PrintInfo.Status`): 13 printing, 5 and 6 pausing and paused, 8 stopped, 9 complete, 14 error, 10 to 12 and 15 to 22 before and between | elegoo-link, elegoo-ha, pycentauri. sdcp-cc names 8, 9 and 10 otherwise, from watching: not used |
| Firmware 1.4.46 stays on 20 for a whole print | elegoo-ha |
| Once a print is over, `TaskId` and `Filename` are empty, and the state can be 0 by the next look | elegoo-ha #447 (1.1.29), sdcp-cc |
| How a print ended, afterwards: Cmd 321, `TaskStatus` 1 complete, 2 error, 3 stopped | SDCP, OpenCentauri; 1 and 3 seen by pycentauri and elegoo-ha |
| Cmd 321 while a print is on: tried many times by pycentauri, on OpenCentauri's firmware only; Elegoo's own firmware answers it on 1.4.49. What older firmware of Elegoo's does with it isn't recorded: after no answer it isn't sent again on that connection | pycentauri; elegoo-ha #476 |
| Why it paused: Cmd 321, `ErrorStatusReason`; 45 is what a runout gives | OpenCentauri, elegoo-ha #476 (recorded on 1.4.49) |
| State 14 can be resumed (a cover opened) | elegoo-ha |
| Ticks are seconds (a resin printer's are milliseconds) | elegoo-link, elegoo-ha, pycentauri |
| At most 5 WebSocket connections; one that is silent for 60 s is closed | pycentauri; sdcp-cc |
| An unknown command can crash the printer's program, and the print with it | pycentauri |
| Discovery: `M99999` to UDP 3000. Firmware 1.4.49 may not answer it | SDCP, elegoo-link; elegoo-ha #464 |
| The light, only for a picture and only where somebody chose that: Cmd 403, `{"LightStatus": {"SecondLight": true or false, "RgbLight": [0, 0, 0]}}`, answered with `Ack` 0; its state is `LightStatus.SecondLight` in the status (1 or 0). Sent as the printer's own web page sends it, since a known command in an unexpected form is said to crash the program too. Not sent to a printer whose status has no `LightStatus` | elegoo-ha #150 (the page's own traffic), pycentauri |
| Firmware 1.1.46 switches the light over, whatever value is sent: the status is asked for first, 403 is sent only when the light isn't as wanted, and the status is asked for again | elegoo-ha #278, OctoEverywhere |
| Firmware 1.1.29 refuses 403 while it prints (its own web page too: "modification failed") | elegoo-ha #150, obico-cc |
| Camera: MJPEG on 3031, `/video`; few connections, let go of slowly | OpenCentauri, pycentauri |
| The camera answers and sends no picture until Cmd 386, `{"Enable": 1}`: after a power cycle, and after somebody closed it on the printer's web page. Sent only while a picture is wanted and none comes, once for it; not again for a minute when that didn't help. `{"Enable": 0}` is never sent: it stops the camera for everybody. Sent during a print it did no harm (obico-cc); no source warns of a moment not to send it | OctoEverywhere, obico-cc, ha-generic |

## Centauri Carbon 2, Centauri 2 (cc2.py)

| What | Source |
|---|---|
| The printer is the MQTT broker (1883); user `elegoo`, the access code as the password; registration | elegoo-link, elegoo-ha, pycentauri |
| PING, or the printer forgets the client and answers nothing more, though its status keeps coming: every 10 s and 65 s without one by elegoo-ha, every 30 s and "several minutes" by pycentauri. Every 10 s here | elegoo-ha; pycentauri |
| LAN Only mode has to be on | elegoo-ha, pycentauri |
| `machine_status.status` and `sub_status` | elegoo-link, elegoo-ha, pycentauri, elegoo-web |
| `exception_status`: the codes | FLG and elegoo-web; those only elegoo-web has are marked in codes.py |
| How a print ended, afterwards: method 1036, `task_status` 1 complete, 2 and 3 not | elegoo-ha, pycentauri |
| A complete print's name and id go in the same message that says so | elegoo-ha |
| About 4 connections; answers stop for 5 s after three quick requests. Whether a PING counts as one isn't known: here it does | elegoo-ha; pycentauri |
| The light, only for a picture and only where somebody chose that: method 1029, `{"power": 0 or 1}`, answered with `error_code` 0; its state is `led.status` in the status | elegoo-ha, pycentauri |
| Files aren't served while printing | elegoo-ha |
| Discovery: `{"id": 0, "method": 7000}` to UDP 52700 | elegoo-link, elegoo-ha |
| Camera: MJPEG on 8080, no login | elegoo-ha, pycentauri |
| "already registered": the printer still has the place of this client's lost connection, for a minute or two. Gone on with as it is; a new name when nothing answers under the old one, or when the name was never used before: the place is another program's then. In that report the printer later refused every connection until a power cycle; whether the name had to do with it isn't known | elegoo-ha #462 and its cc2/client.py |

## Requests sent

- Centauri Carbon, Centauri: Cmd 0 (the status), 1 (what the printer is) and
  321 (how one print ended), and a ping that keeps the connection. Cmd 386
  switches the camera on when a picture is wanted and none comes. Cmd 403
  switches the light. The picture of the print's file is fetched over HTTP
  (`GET`). To find a printer, and in a diagnostics download, `M99999` to UDP
  port 3000.
- Centauri Carbon 2, Centauri 2: the registration, a PING every 10 s, and the
  methods 1001 (what the printer is), 1002 (the status), 1036 (how prints
  ended), 1045 and 1046 (a print's picture and details) and 2005 (the
  Canvas). Method 1029 switches the light. To find a printer, and in a
  diagnostics download, method 7000 to UDP port 52700.

The light is switched only where somebody set **Turn on light for pictures**
to Yes, and only around a picture. The camera's stream is opened for a picture
or while somebody watches it. Nothing that starts, pauses, stops or changes a
print is sent.

## Not known

- Both: what is reported around a power cut and the resume after it, and
  whether the print keeps its id then. For the Centauri Carbon 2,
  elegoo-ha names `machine_status` 15 (recovering after power loss) and
  `print_duration_before_power_loss`, and elegoo-web `sub_status` 2405 and
  2406 (resuming, resumed): nobody published a recording.
- Whether a pause that the slicer put into the file has a reason of its own.
- Centauri Carbon with a Canvas: Cmd 324 is in elegoo-link, but nobody says
  what older firmware does with it. Never sent.
- Centauri 2, Centauri: nobody published a recording of one.
