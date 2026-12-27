`hms_en.json.gz` (Bambu Lab's HMS and print error texts, English) comes from
[ha-bambulab](https://github.com/greghesp/ha-bambulab)
(`custom_components/bambu_lab/pybambu/hms_error_text/`), MIT License,
Copyright (c) 2023 ha-bambulab contributors. The texts themselves are Bambu
Lab's.

The local protocol (MQTT on 8883, implicit FTPS on 990, the A1/P1 camera on
6000) follows [OpenBambuAPI](https://github.com/Doridian/OpenBambuAPI) and
ha-bambulab, and was checked against a real A1 Mini (Dec 2026).

## Requests sent

To the printer's MQTT broker, on `device/<serial number>/request`:

- `pushing.pushall`, which asks for the whole status: at each connection, and
  again now and then (`PUSHALL_EVERY`, `QUIET_PUSHALL` in `client.py`).
- `info.get_version`, which asks for the model and the firmware's versions:
  at each connection.
- `system.ledctrl`, which switches a light. Only where somebody set **Turn on
  light for pictures** to Yes, and only around a picture.

Files are only read (`RETR`, over FTPS on 990): the print's file, for its
picture, its filament and its layers. The camera's stream is opened for a
picture, or while somebody watches the Live Camera page, and closed again.
A diagnostics download also asks for the whole status and the versions, and
lists the printer's folders (`LIST`). Nothing else is sent: no command that
starts, pauses, stops or changes a print.
