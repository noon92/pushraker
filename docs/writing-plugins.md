[Pushraker](../README.md) › [Guide](guide.md) › [Plugins](plugins.md) › Writing a plugin

# Writing a plugin

A plugin adds hardware Pushraker doesn't know: an MMU, a dryer. It lives
in your own GitHub repository, or a .zip of its folder. Users add it under
**Pushraker › Plugins and harnesses › Third-party plugins**.

For a new printer, write a harness instead: see the
[porting guide](porting-guide.md).

## The repository

```
my-dryer/
├── plugin.json
├── __init__.py
└── locales/          optional: its texts in other languages
```

`plugin.json` and `__init__.py` go at the top of the repository, or one
folder down (`plugins/my_dryer/`) for a repository with several. The
whole download must be under 5 MB.

Pushraker downloads the default branch.

## plugin.json

```json
{
  "id": "my_dryer",
  "name": "My dryer",
  "description": "My dryer: drying done, faults.",
  "match": {"objects_all": ["my_dryer"]},
  "url": "https://github.com/you/my-dryer",
  "docs": "https://github.com/you/my-dryer#readme",
  "installed_note": "Optional: what to do after installing"
}
```

- **id:** lowercase letters, digits and `_`, 2 to 41 characters. Not an
  official plugin's id.
- **match:** when the plugin is used, from Klipper's object list:
  `objects_all` (all of these), `objects_any` (one of these). Without it,
  the plugin is never used on its own and never shows **Detected**.
- **options:** the plugin's own settings, shown in its **Settings**: a list
  of `{"id", "type", "default", "label", "info"}`. `type` is `bool` (a
  tick box), `address` (a server's address), `login` (a user name for it) or
  `secret` (a password or token: stored apart, never shown again or put in
  a backup). Pushraker calls your module's `clean_option(key, value)`, if
  there is one, before it stores one of these three. Read them with
  `pushraker.extensions.REGISTRY.options("my_dryer")` and
  `.secret("my_dryer", "token")`.
- **url:** your project page. **docs:** your guide, a full `https://`
  address. Both are optional.

## \_\_init\_\_.py

Pushraker loads the module and looks for these names. Use only absolute
imports (`from pushraker import mmu`).

### A dryer

```python
class Dryer:
    object = "my_dryer"            # its Klipper object
    name = "My dryer"              # said in notifications
    fields = ["drying", "humidity", "connected"]

    def chambers(self, st):
        # st: the object's status. "" for a dryer with one chamber.
        return {"": {"drying": bool(st.get("drying")),
                     "humidity": st.get("humidity"),
                     "faults": []}}          # [(fault, code)]

    def connected(self, st):
        return st.get("connected")           # True, False or None

    def error(self, st):
        return ""

def dryer_adapters(objects):
    return [Dryer()] if "my_dryer" in objects else []
```

A chamber can also have `paused`, `minutes` (left), `temperature`, and
`finished` (True when the dryer says it ended by itself). A dryer that
can't give all of them names the ones it can: `rows = ("dryer_done",)`.
Notifications:
drying done, fault, humidity high, not responding, back.

### An MMU

```python
from pushraker import mmu

MMU_TYPE = "my_mmu"                        # templates: mmu.my_mmu.*

def mmu_fields(objects):
    return {"my_mmu": ["slots", "current"]}  # what to subscribe to

def mmu_units(status, objects):
    st = status.get("my_mmu") or {}
    slots = [mmu.slot("My MMU", i + 1, status=s.get("state", "unknown"),
                      material=s.get("material"), color=s.get("color"),
                      active=(i == st.get("current")), word="bay")
             for i, s in enumerate(st.get("slots") or [])]
    return [mmu.unit(MMU_TYPE, "0", "My MMU", "", slots, word="bay")]
def mmu_error(status):                     # optional: its errors as Error
    e = (status.get("my_mmu") or {}).get("error")
    if not e:
        return None
    return {"key": e["id"],                # the same error, the same key
            "kind": "My MMU", "code": e["code"], "where": "slot 2",
            "details": e["text"],          # as the printer's fault says it
            "message": "Slot 2: the filament didn't arrive."}
def tool_spools(status, objects):       # optional: its Spoolman spools
    st = status.get("my_mmu") or {}
    return [{"tool": i,                    # the slicer's tool: T0 is 0
             "spool_id": s.get("spool_id"),  # None: no spool chosen
             "extruder": "extruder",       # the toolhead the slot feeds
             "unit": "0", "slot": i + 1,   # as mmu_units names them
             "active": i == st.get("current")}   # loaded now
            for i, s in enumerate(st.get("slots") or [])]
```

`tool_spools` is optional, for an MMU whose software knows which
Spoolman spool is in each slot. With it, **Not enough filament** and
**Spool running low** check each tool's spool, on a printer with one
toolhead or several. Leave a tool out when its spool can't be known (two
slots that claim the same tool). Without it, a printer with one toolhead
is checked by Moonraker's active spool, and a printer with several
toolheads isn't checked.

`mmu_error` is optional. A new key is sent as **Error** once; the one
there when Pushraker starts isn't. When the printer raises the same error
as a fault (its message is `details`), one notification goes, with
`message`.

Errors are worded for people ([design](design.md#architecture-standalone-and-on-the-printer)):
gather every error the device can report, from its code, docs and real
logs. Use its own words where they're written for people, its docs'
where they aren't, and write them yourself where neither is: what
happened, where, what to do.

- `mmu_error(status)`: errors the MMU keeps in its status (BMCU-Klipper's
  `last_error`).
- `plain_text(text)`: words for an error text the MMU writes elsewhere (a
  pause reason, a fault on the printer's screen, the console); None when
  the text isn't the MMU's.
- `pause_text(text)`: only for an MMU whose pause reason Pushraker reads
  itself (Happy Hare: its reason and hint).
- `console_error(response)`: an error the MMU writes to the console
  (Happy Hare outside a print; AFC, whose status shows only its oldest
  message), in `mmu_error`'s shape; None for other lines. Sent once per
  repeat interval. With `mmu_error` as well, an error that both report
  (the same key) is sent once.

A slot's status is `loaded`, `ready`, `empty` or `unknown`. Name units
and slots the way the MMU names them, never by their place in a list.
`word` is what the MMU's own docs call a slot ("channel", "lane",
"gate"; "slot" if left out), so notifications say "My MMU bay 2";
`label_number=` gives the number its docs use when that isn't the slot's
number (Happy Hare's gates count from 0).
The full shape: `src/pushraker/mmu.py`.

## Other languages

This part is optional. A plugin without it is shown in English.

A plugin brings its own translations, because it is downloaded on its own.
Give every text a user sees a key that starts with the plugin's id, and
write the English beside the key. Put this near the top of `__init__.py`:

```python
import re

try:
    from pushraker.i18n import extension
    T = extension("my_dryer")
except ImportError:          # a Pushraker from before languages: in English
    def T(_key, _english, _many="", **values):
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)
```

Then use `T` for each text:

```python
T("my_dryer.fault.fan", "fan fault")
T("my_dryer.error", "{lane}: no filament detected.", lane=name)
T("my_dryer.tries", "{n} try", "{n} tries", n=count)
```

- Call `T` when the text is needed, not when the module loads: the user can
  change the language at any time. For a table of texts, store
  `functools.partial(T, "my_dryer.fault.fan", "fan fault")` and call it
  later.
- Write a whole sentence as one text, with `{names}` for the values.
- Never translate what is stored, compared or matched: ids, object names, a
  slot's status. If your code looks for words in a text, look in the
  device's own text.
- Write log lines in English. `pushraker.i18n.in_english(text)` gives the
  English of a translated text, or of an error raised with one.

The translations are gettext files in `locales/`: `my_dryer.pot` is the
English source for translators, and each translation is named for its
language's code (Polish would be `pl.po`). The header of a
language file is described in
[Translating Pushraker](translating.md#the-files-in-detail).
Texts from `plugin.json` have these keys:

- `my_dryer.manifest.description`
- `my_dryer.manifest.installed_note`
- `my_dryer.manifest.options.<option's id>.label`, and `.info`

The plugin's name stays the same in every language.

A text without a translation is shown in English. So is every text when the
language file can't be read or is over 512 KB: a language file never stops
a plugin from loading.

## Testing

1. Push to GitHub.
2. **Pushraker › Plugins and harnesses › Third-party plugins**: paste its address,
   **Add**, then **Save & Apply**.
3. The plugin is listed as **Third party**. With the hardware connected,
   its notifications and `mmu.*` values work on the next status update.

To update it, remove it and add it again.

## Rules

- No network calls, no threads, no blocking work: the plugin runs inside
  Pushraker, on the printer, next to Klipper.
- Read only your own settings. A plugin can see everything Pushraker
  can; users trust you with it.
- Don't write files outside your plugin's folder.
