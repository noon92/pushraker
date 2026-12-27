This connector contains no code of the projects below. What it knows of them
comes from these sources, read in December 2026.

**Marlin** ([MarlinFirmware/Marlin](https://github.com/MarlinFirmware/Marlin),
GPL-3.0; versions 1.1.9, 2.0.9.7 and bugfix-2.1.x)

- What it writes on its serial port: `Marlin/src/core/language.h`,
  `src/feature/host_actions.cpp`, `src/module/temperature.cpp`,
  `src/sd/cardreader.cpp`, `src/gcode/host/M115.cpp`.
- "busy" while it works or waits: `src/gcode/gcode.cpp`
  (`HOST_KEEPALIVE_FEATURE`).
- The commands: [marlinfw.org](https://marlinfw.org/meta/gcode/) (M0 and M1,
  M27, M73, M105, M115, M600).

Versions 2.0.9.7 and 2.1 were also compiled for a computer and run; the tests'
recordings come from there. 1.1.9 was only read.

**OctoPrint** ([OctoPrint/OctoPrint](https://github.com/OctoPrint/OctoPrint),
AGPL-3.0; versions 1.11.8 and 2.0.3, both run)

- Its [REST API, push updates and events](https://docs.octoprint.org/).

Not checked on a real printer.

## Requests sent

To OctoPrint only, never to the printer itself:

- `GET /api/version`, `POST /api/login` with `{"passive": true}` (it starts a
  session, which the push connection asks for), `GET /api/currentuser` (what
  the API key may do) and `GET /api/settings` (the webcams): once at each
  connection.
- `/sockjs/websocket`: the login, how often messages may come (`throttle`) and
  which ones (`subscribe`). OctoPrint sends everything else by itself.
- `GET /api/files/...`: how the file's last print ended.
- `GET /downloads/files/...`: the print's file, for its picture, its layers
  and its filament.
- The webcam's snapshot address, for a picture.

Nothing that starts, pauses, stops or changes a print, and no G-code.
