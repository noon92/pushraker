This connector contains no code of the projects below. What it knows of
Prusa's printers comes from these sources, read in December 2026. **None of it
was seen on a printer yet.**

**Prusa-Firmware-Buddy** ([prusa3d/Prusa-Firmware-Buddy](https://github.com/prusa3d/Prusa-Firmware-Buddy),
GPL-3.0; `master`, and the tags 5.1.2, 6.1.3, 6.2.6, 6.3.4, 6.4.0, 6.5.1 and
6.5.3 compared for the answers)

- PrusaLink's answers: `lib/WUI/nhttp/status_renderer.cpp`,
  `lib/WUI/link_content/basic_gets.cpp`, `prusa_link_api_v1.cpp`,
  `previews.cpp`.
- What a state means: `src/state/printer_state.cpp`; the print's number,
  progress and times: `src/common/marlin_server.cpp`.
- The login: `lib/WUI/nhttp/req_parser.cpp`, `status_page.cpp`.
- The models: `include/common/printer_model_data.hpp`.
- The words on the printer's screen: `src/gui/screen_prusa_link.hpp`,
  `screen_menu_network.hpp`, `MItem_menus.hpp`.

## Requests sent

`GET` only, never a command and never the print's file: `/api/v1/status`,
`/api/v1/job`, `/api/job`, `/api/version`, `/api/v1/info` and the print's
picture, `/thumb/l/...`.

## What follows from it

| | |
|---|---|
| Finding a printer | One `GET /api/v1/status` without a login: PrusaLink answers 401 with its realm, "Printer API". The printers also announce `_prusalink._tcp` over mDNS (`lib/WUI/mdns/mdns.c`); that isn't used, as it doesn't reach a container. |
| ATTENTION | A question, a filament change or runout, a warning: PrusaLink never says which. Not an error. |
| ERROR | The word exists, but nothing on `master` sets it. After a fatal error the printer shows it on its screen, without PrusaLink: the connection is lost. |
| FINISHED, STOPPED | Without the print's number, and gone once somebody leaves that screen. |
| A restart of the printer | Seen by the login: half of its nonce is made anew at each start. |
| Firmware before 6.5 | Doesn't say which model it is. Before 6.1.3: nothing about the next pause. |
