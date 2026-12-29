[Pushraker](../README.md) › [Guide](guide.md) › Third-party software

# Third-party software

Pushraker is licensed under GPL-3.0-or-later. This page lists the free
software, pictures and texts by other people that Pushraker uses, and the
license of each.

## Installed with Pushraker

These are Python libraries: ready-made parts that Pushraker's own code uses.
Pushraker doesn't contain them. They are downloaded from their authors'
packages when Pushraker is installed, unless the printer already has them.

| Library | What Pushraker uses it for | License |
|---|---|---|
| [certifi ↗](https://github.com/certifi/python-certifi) | Checking that a web service is the one it says it is: Mozilla's list of certificate authorities | MPL-2.0 |
| [Jinja2 ↗](https://github.com/pallets/jinja) | The text of notifications | BSD-3-Clause |
| [Pillow ↗](https://github.com/python-pillow/Pillow) | Pictures | MIT-CMU |
| [Tornado ↗](https://github.com/tornadoweb/tornado) (standalone only) | The settings page and connections to printers | Apache-2.0 |

## Installed with some printers

Standalone Pushraker downloads these when you add a printer that needs them.

| Library | Which printers | License |
|---|---|---|
| [aiortc ↗](https://github.com/aiortc/aiortc) | The Creality Hi, for its camera | BSD-3-Clause |
| [paho-mqtt ↗](https://github.com/eclipse-paho/paho.mqtt.python) | Anycubic, Bambu Lab and Elegoo Centauri | EPL-2.0 or BSD-3-Clause |

## Part of Pushraker, its plugins and harnesses

These come with Pushraker, or with the plugin or harness named in the table.
The full text of each license comes with them.

| What | Where it is used | License |
|---|---|---|
| [Apprise ↗](https://github.com/caronc/apprise) | The list of mail providers' servers | [BSD-2-Clause](../LICENSES-THIRD-PARTY.txt) |
| [CodeMirror ↗](https://codemirror.net) | The CodeMirror plugin, which colors the text in the notification editor | [MIT](../plugins/codemirror/LICENSE.txt) |
| [FFmpeg ↗](https://ffmpeg.org) | The FFmpeg plugin, for cameras that only send video | [LGPL-3.0](../plugins/ffmpeg/LICENSES.txt) |
| [ha-bambulab ↗](https://github.com/greghesp/ha-bambulab) | The list of Bambu Lab's error texts, in the Bambu Lab connector | [MIT](../harnesses/bambu/LICENSE-ha-bambulab.txt) |
| [Lucide ↗](https://github.com/lucide-icons/lucide) | The reset arrow on the settings page | [ISC](../LICENSES-THIRD-PARTY.txt) |
| [Mbed TLS ↗](https://github.com/Mbed-TLS/mbedtls) | Part of the FFmpeg plugin's program | [Apache-2.0](../plugins/ffmpeg/LICENSES.txt) |
| [musl ↗](https://musl.libc.org) | Part of the FFmpeg plugin's program for Linux | [MIT](../plugins/ffmpeg/LICENSES.txt) |
| [Noto Emoji ↗](https://github.com/googlefonts/noto-emoji), by Google | The goose, Pushraker's tab icon | [Apache-2.0](../LICENSES-THIRD-PARTY.txt) |

The FFmpeg program is built from the unchanged sources of FFmpeg and Mbed TLS.
The [build files](../tools/ffmpeg) say which versions, where they come from
and how the program is made.
