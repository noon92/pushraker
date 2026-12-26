[Pushraker](../README.md) › [Guide](guide.md) › [Destinations](destinations.md) › Compare destinations

# Compare destinations

A destination is a place Pushraker sends notifications to. This page shows
what each type of destination can do, to help you choose one.
[Destinations](destinations.md) explains how to set up each type.

In the table, ✅ means yes and ➖ means no. 🔗 means that the notification has
links in its text in place of buttons. A small number refers to a note under
the table.

| | Pictures | Buttons | Quiet when priority is low | Stands out when priority is high | Status card | Own channel for each printer | Free | Self-hosted |
|---|---|---|---|---|---|---|---|---|
| [Discord](destinations.md#as-a-direct-message), direct message | ✅ | 🔗 | ✅ | ➖ | ✅ | ✅ | ✅ | ➖ |
| [Discord](destinations.md#in-a-server-channel), server channel | ✅ | 🔗 | ✅ | ✅ ¹⁰ | ✅ | ➖ | ✅ | ➖ |
| [Email](destinations.md#email) | ✅ | ✅ | ➖ | ➖ | ✅ | ✅ | ✅ | ✅ |
| [Home Assistant](destinations.md#home-assistant), phone app | ✅ ¹ | ✅ | ✅ | ✅ | ➖ | ✅ | ✅ | ✅ |
| [Home Assistant](destinations.md#home-assistant), Notifications panel | ➖ | 🔗 | ➖ | ➖ | ➖ | ✅ | ✅ | ✅ |
| [ntfy](destinations.md#ntfy) | ✅ ² | ✅ | ✅ | ✅ | ➖ | ✅ | ✅ | ✅ |
| [Telegram](destinations.md#telegram) | ✅ | 🔗 | ✅ | ➖ | ➖ | ✅ | ✅ | ➖ |
| [Bark](destinations.md#bark) (iPhone) | ➖ | ➖ ³ | ✅ | ✅ | ➖ | ➖ | ✅ | ✅ |
| [Gotify](destinations.md#gotify) | ➖ | 🔗 | ✅ | ✅ | ➖ | ➖ | ✅ | ✅ |
| [Matrix](destinations.md#matrix) | ✅ | 🔗 | ✅ | ➖ | ➖ | ✅ | ✅ | ✅ |
| [MQTT](destinations.md#mqtt) | ✅ ⁴ | ➖ | ➖ ⁵ | ➖ ⁵ | ➖ | ✅ | ✅ | ✅ |
| [Pushover](destinations.md#pushover) | ✅ | ✅ ⁶ | ✅ | ✅ | ➖ | ➖ | ➖ ⁷ | ➖ |
| [Signal](destinations.md#signal) | ✅ | 🔗 | ➖ | ➖ | ➖ | ✅ | ✅ | ✅ ⁸ |
| [Slack](destinations.md#slack) | ✅ ⁹ | 🔗 | ➖ | ✅ ¹⁰ | ➖ | ✅ | ✅ | ➖ |
| [Webhook](destinations.md#webhook) | ✅ ⁴ | 🔗 ⁴ | ➖ | ➖ | ➖ | ➖ | ✅ | ✅ |

¹ The access token must belong to an administrator.  
² On a self-hosted server, attachments must be turned on. See [ntfy server](destinations.md#ntfy-server).  
³ Tapping the notification opens the first button's address.  
⁴ As data, for the program that receives it.  
⁵ The data says which priority the notification has.  
⁶ Only the first button.  
⁷ Each app is a one-time purchase after a 30-day trial.  
⁸ Needs a small self-hosted server, signal-cli-rest-api. The messages themselves go through Signal's servers.  
⁹ The Slack app needs the permission `files:write`.  
¹⁰ When **Mention (optional)** is filled in: High and Max notifications mention whoever it names.

- **Pictures** are the camera's picture or the model's preview.
- **Priority** is set for each notification, from Min to Max. See
  [Priority](destinations.md#priority).
- **Status card** is the printer's state, temperatures and progress under the
  text. See [Status card](destinations.md#status-card).
- **Own channel for each printer** means that one destination can send each
  printer's notifications somewhere else, for example to a topic, a room or
  an email address of its own.
- **Self-hosted** means that you can run the server yourself.

**Other (Apprise address)** isn't in the table, because each of its services
is different. See [Other](destinations.md#other-apprise-address).
