[Pushraker](../README.md) › [Guide](guide.md) › Destinations

# Destinations (notification services)

A destination is a place Pushraker sends notifications to: an app on your
phone, an email account or a program of your own.

- **Choose:** [Compare the services](#choosing-a-destination) ·
  [What you need, and who can read it](#what-you-need) ·
  [Loud faults, quiet for the rest](#priority)
- **Set up a service:** [Bark](#bark) · [Discord](#discord) ·
  [Email](#email) · [Gotify](#gotify) · [Home Assistant](#home-assistant) ·
  [Matrix](#matrix) · [MQTT](#mqtt) · [ntfy](#ntfy) ·
  [Pushover](#pushover) · [Signal](#signal) · [Slack](#slack) ·
  [SMS](#sms) · [Telegram](#telegram) · [Webhook](#webhook)
- **Run your own server:** [ntfy server](#ntfy-server) ·
  [Gotify server](#gotify-server)
- **Settings:** [Add a destination](#adding-a-destination) ·
  [Which notifications go where](#which-notifications-go-where) ·
  [Status card](#status-card) · [Keeping it safe](#keeping-it-safe)

## Choosing a destination

**Not sure?** These three are recommended. All are free, work on an iPhone,
on Android and on a computer, and show pictures:

- **Discord, direct message** also shows a status card. Only you see the
  messages. You make a Discord bot for it, which this page explains step by
  step.
- **ntfy** has buttons. It is the quickest to set up. On its public server,
  anyone who guesses your topic can read your notifications; on a server of
  your own, only you can.
- **Email** is best for what still matters hours later. It has buttons and a
  status card, but a phone alerts you to an email less than to an app's
  notification.

If you already run **Home Assistant**, its phone app shows notifications too,
with buttons.

| | iPhone | Android | Computer | Pictures | Buttons | Status card | Channel for each printer | Self-hosted |
|---|---|---|---|---|---|---|---|---|
| [Bark](#bark) | ✅ | ➖ | ➖ | ➖ | ➖ ¹ | ➖ | ➖ | ✅ |
| **[Discord, direct message](#as-a-direct-message) (recommended)** | ✅ | ✅ | ✅ | ✅ | 3 links | ✅ | ✅ | ➖ |
| [Discord, server channel](#in-a-server-channel) | ✅ | ✅ | ✅ | ✅ | 3 links | ✅ | ➖ | ➖ |
| **[Email](#email) (recommended)** | ✅ | ✅ | ✅ | ✅ | 3 buttons | ✅ | ✅ | ✅ |
| [Gotify](#gotify) | ➖ ² | ✅ | ✅ | ➖ | 3 links | ➖ | ➖ | ✅ |
| [Home Assistant](#home-assistant) | ✅ | ✅ | Mac | ✅ ³ | 3 buttons | ➖ | ✅ | ✅ |
| [Matrix](#matrix) | ✅ | ✅ | ✅ | ✅ | 3 links | ➖ | ✅ | ✅ |
| [MQTT](#mqtt) | ➖ ⁴ | ➖ ⁴ | ➖ ⁴ | As data | ➖ | ➖ | ✅ | ✅ |
| **[ntfy](#ntfy) (recommended)** | ✅ | ✅ | ✅ | ✅ ⁵ | 3 buttons | ➖ | ✅ | ✅ |
| [Pushover](#pushover) | ✅ | ✅ | ✅ | ✅ | 1 button | ➖ | ➖ | ➖ |
| [Signal](#signal) | ✅ | ✅ | ✅ | ✅ | 3 addresses | ➖ | ✅ | ✅ ⁶ |
| [Slack](#slack) | ✅ | ✅ | ✅ | ✅ ⁷ | 3 links | ➖ | ✅ | ➖ |
| [SMS](#sms) | ✅ | ✅ | ➖ | ➖ | ➖ | ➖ | ✅ | ➖ |
| [Telegram](#telegram) | ✅ | ✅ | ✅ | ✅ | 3 links ⁸ | ➖ | ✅ | ➖ |
| [Webhook](#webhook) | ➖ ⁴ | ➖ ⁴ | ➖ ⁴ | As data | As data | ➖ | ➖ | ✅ |

✅ means yes and ➖ means no.

¹ Tapping the notification opens the first button's address.  
² Gotify's own app is for Android only.  
³ The access token must belong to an administrator.  
⁴ It goes to a program of yours, which decides what to do with it.  
⁵ On a self-hosted server, [attachments must be turned on](#ntfy-server).  
⁶ You run a small server; the messages themselves go through Signal's.  
⁷ The Slack app needs the permission `files:write`.  
⁸ Telegram ignores an address without a dot in its name, such as `http://u1`.

<a id="other-apprise-address"></a>
**Your service isn't in the table?**
[Ask for it ↗](https://github.com/noon92/pushraker/issues/new), or send the
notifications to a program of your own with a [webhook](#webhook).

- **Buttons** open the printer's web page or its camera, for example.
  "Links" are named links in the text, and "addresses" are web addresses
  under it. See [Buttons on notifications](buttons-links.md).
- **Status card** is a summary of the printer's state under the text. See
  [Status card](#status-card).
- **Channel for each printer** means that one destination can send each
  printer's notifications somewhere else. Without it, add
  [a destination for each printer](#one-printer-somewhere-else).
- **Self-hosted** means that you can run the server yourself.

### What you need

| | What you need | Who can read the notifications | Longest text |
|---|---|---|---|
| [Bark](#bark) | An iPhone with the Bark app | You | 2,500 bytes |
| [Discord](#discord), direct message | A Discord bot of your own | You | 3,500 characters |
| [Discord](#discord), server channel | A webhook for the channel | Everyone in the channel | 3,500 characters |
| [Email](#email) | Any email account that can send through SMTP | The addresses you enter | No limit |
| [Gotify](#gotify) | A Gotify server of your own, and an Android phone or a computer | Only you | No limit |
| [Home Assistant](#home-assistant) | Home Assistant, and its app on your phone | You | 2,500 bytes |
| [Matrix](#matrix) | A Matrix account for Pushraker, on a public or a self-hosted server | Everyone in the room, and whoever runs the server | 12,000 characters |
| [MQTT](#mqtt) | An MQTT broker of your own | Every program that may read the broker's messages | 4,000 characters |
| [ntfy](#ntfy), public server | Nothing to set up: choose a topic and subscribe to it in the ntfy app | **Anyone** who knows or guesses the topic | 4,000 bytes |
| [ntfy](#ntfy-server), self-hosted server | An ntfy server of your own | Only you | 4,000 bytes |
| [Pushover](#pushover) | A Pushover account and its app: a one-time purchase for each kind of device (iPhone, Android, computer) after a 30-day trial | Only you | 1,024 characters |
| [Signal](#signal) | A small self-hosted server, signal-cli-rest-api, linked to a Signal account | The recipients you enter | 2,000 bytes |
| [Slack](#slack) | A Slack workspace (the free plan is enough) and an app that you create in it | Everyone in the channel | 3,500 characters |
| [SMS](#sms) | An account with an SMS provider that has an API. Each message is paid for | The phone numbers you enter, your SMS provider and the phone companies | 306 characters, or 134 in Russian and other alphabets. [You can change it](#sms) |
| [Telegram](#telegram) | A Telegram bot of your own, which takes about a minute to make | You, or a group you choose | 3,500 characters |
| [Webhook](#webhook) | An address of your own that accepts data | Your own software | No limit |

Pushraker shortens a text that is longer, and ends it with "…". A long
list of spools is divided between several notifications instead. One English
letter is one byte, a Russian letter is two, and most emoji are
four. "No limit" means that Pushraker doesn't set one.

### Priority

Each notification has a priority, from **Min** to **Max**, which you set in
the notification's editor. It decides how insistently your phone alerts you:

| | Min and Low | High and Max |
|---|---|---|
| Bark | Silent | Shown during a Focus too, if the Focus allows it |
| Discord, direct message | Silent | The usual sound |
| Discord, server channel | Silent | The usual sound, and a mention of whoever is set in **Mention (optional)** |
| Email | No difference | No difference |
| Gotify | Low: an icon, no sound. Min: nothing on the phone | Sound and vibration |
| Home Assistant | Silent | On an iPhone, shown during a Focus too, if the Focus allows it. On Android, usually a sound and a pop-up |
| Matrix | No alert, unless you changed the app's settings | The usual sound |
| MQTT | The data says which priority it is | The data says which priority it is |
| ntfy | Silent. On Android, Min is also moved to the bottom | On Android, a pop-up with a sound and a long vibration, longest for Max. On an iPhone, shown during a Focus too, if the Focus allows it |
| Pushover | Low: no sound. Min: no alert at all | Always a sound, also during the quiet hours set in Pushover |
| Signal | No difference | No difference |
| Slack | No alert, unless you [changed Slack's settings](#slack) | A mention, which alerts whoever is set in **Mention (optional)** |
| SMS | No difference | No difference |
| Telegram | Silent | The usual sound |
| Webhook | No difference | No difference |

**To make faults loud and keep the rest quiet:**

1. Leave the faults as they are. **Error**, **Warning**, **Klipper
   shutdown**, **Power loss recovery**, **Driver running hot** and **Disk
   almost full** have Max priority unless you changed it.
2. On the printer's **Stock notifications** tab, press **Edit** beside each
   notification that should be quiet, and set its priority to **Low**. Most
   have Default priority. These have High, so decide for each whether it
   should stay loud: **Chamber heating faults**, **Dryer faults**, **Manual
   calibrations**, **Not enough filament**, **Possible print failure**,
   **Printer on** and **Upcoming pause**.
3. Press **Save & Apply**.

On Discord, Matrix and Telegram, a fault then has the usual sound, and the
rest have none. Email, Signal and webhooks make no difference between priorities, and Slack
only adds the mention. For these, untick the notifications you don't want
in the **Send to** column instead.

**Send Test** is sent with Max priority, so it doesn't show how a quiet
notification arrives. To make notifications quieter only at some times, for
example at night, use [Do not disturb](quiet.md#do-not-disturb).

## Bark

[Bark ↗](https://github.com/Finb/Bark) is a free, open-source app that
shows notifications on an iPhone. It uses the developer's public server,
or a self-hosted one.

1. Install Bark on your iPhone and open it. The app shows an address such
   as `https://api.day.app/yourkey/`. The part after the server's name is
   the device key.
2. In Pushraker, add a destination, set its **Type** to **Bark** and enter
   the key in **Device key**. Leave **Server URL** empty for the public
   server. Press **Send Test**, then **Save & Apply**.

Bark can only show pictures that are on a public website, so notifications
arrive as text. Tapping one opens its first button's address.
Anyone who has your device key can send notifications to your phone, and
notifications pass through the server you use. A self-hosted Bark server
that asks for a user name and password can't be used.

## Discord

Discord is a chat app built around servers, which are groups with
channels. Pushraker can send notifications to you as direct messages, or
post them in a channel on a server. Both ways need a Discord server that
you manage; an empty server that you create just for this is enough.

### As a direct message

Direct messages come from a Discord bot that you create.

1. Open the
   [Discord Developer Portal ↗](https://discord.com/developers/applications)
   and press **New Application**.
2. Open **Bot**, press **Reset Token**, then **Copy**. In Pushraker, add
   a destination, set its **Type** to **Discord (direct message)**, and
   paste the token into **Bot token**.
3. Press **Save & Apply**. Discord only lets a bot message you when the
   bot and you share a server. If the bot isn't in a server yet,
   Pushraker's error message contains a link: open the link, choose your
   server, press **Authorize**, then press **Save & Apply** again.
4. Notifications now arrive as direct messages to the account that made
   the bot. To send a printer's notifications to another user, enter
   that user's ID as the printer's **User ID** on the destination's tab.

If Pushraker reports that the bot can't message this user, they must be in
a server that the bot is in too, and must allow direct messages there. In
Discord, they click the server's name, open **Privacy Settings**, and allow
direct messages.

### In a server channel

Posting to a channel uses a webhook, which is an address that Discord
gives you for that channel.

1. In Discord, open the channel's **Edit Channel > Integrations >
   Webhooks** and press **New Webhook**.
2. Press **Copy Webhook URL**. In Pushraker, add a destination, set its
   **Type** to **Discord (server channel)**, and paste the address into
   **Webhook URL**.
3. Optionally, fill in **Mention (optional)** to have high and max
   priority notifications mention someone. Enter a user ID, `role:`
   followed by a role ID, `everyone` or `here`.
4. Press **Send Test**, then **Save & Apply**.

**To post in a thread, or in a forum channel,** add `?thread_id=` and the
ID of the thread or post to the end of the webhook's address. A forum
channel only takes messages for a post. To see IDs, turn on **Developer
Mode** in Discord's settings, under **Advanced**; then right-click the
thread or post and choose **Copy Thread ID**.

Discord has no priorities of its own. Pushraker shows a notification's
priority as the colour of the stripe beside the message: blue for low
priority, red for high priority, and no colour for default priority.

## Email

Pushraker can send notifications as emails from most email accounts,
through the account's SMTP server (SMTP is the standard way programs
send email). An Outlook.com, Hotmail or Live account can't be used:
Microsoft no longer lets other programs send with its password.

The recipients are set for each printer, in the **Channel** column of
the **Destinations** table on the printer's **General** tab. Enter up to
5 addresses, separated by commas.

1. In Pushraker, add a destination, set its **Type** to **Email**, and
   choose your provider under **Email provider**.
2. Fill in **Username** and **Password**. The table below says what to
   enter for each provider. For a provider that isn't in the list, choose
   **Other (SMTP)** and also fill in **SMTP server and port**. Use an app
   password or an SMTP key where your provider has them, not the password
   of your email account.
3. In **From**, enter the address that the emails are sent from. With
   Gmail, this is your Gmail address. With Brevo, it must be an address
   that you have verified there, under **Senders**.
4. Enter the recipients in the printer's **Channel**.
5. Press **Send Test**, then **Save & Apply**.

| Provider | Server | Username | Password |
|---|---|---|---|
| **Gmail** | `smtp.gmail.com`, port 587, STARTTLS | Your Gmail address | An [app password ↗](https://myaccount.google.com/apppasswords), not your Google password (Google offers app passwords only when 2-Step Verification is on) |
| **Brevo** (an email-sending service with a free plan) | `smtp-relay.brevo.com`, port 587, STARTTLS | Your SMTP login (it ends in `@smtp-brevo.com`) | An [SMTP key ↗](https://app.brevo.com/settings/keys/smtp) |
| **Other** | Your provider's SMTP server; usually port 587 with STARTTLS, or port 465 with SSL/TLS | Your provider's | Your provider's |

Choosing **Gmail** or **Brevo** under **Email provider** fills in the
server settings for you.

If Brevo refuses an email with `525 Unauthorized IP address`, Brevo's IP
blocking is on and doesn't know your network's address. Add your address
under
[Authorised IPs ↗](https://app.brevo.com/security/authorised_ips) in
Brevo, or turn the blocking off on the same page.

<img width="520" alt="Not enough filament, by email, with the spools the printer would refill from" src="screenshots/email-not-enough-filament.png" /><br>
<sub>The Not enough filament notification, by email</sub>

Pushraker groups emails into conversations, so that your inbox stays
readable:

- Each print job has its own conversation. It holds every email about
  that print, from **Print started** to **Print complete** or **Print
  cancelled**, and **Bed cooled**.
- Each printer has one general conversation for everything else,
  including Pushraker's own notifications and filament dryer
  notifications, even when they are sent during a print.

<a id="own-mail-server"></a>

### A mail server of your own

Choose **Other (SMTP)** under **Email provider**, and enter your server
under **SMTP server and port**. If your server needs no login, leave
**Username** and **Password** empty.

A certificate is a file that proves that a server is the one it says it is.
For security, Pushraker checks the mail server's certificate before it
sends your password or an email. A mail server that you run yourself often
has a certificate that it made itself. Nobody can check such a
certificate, so sending fails, and **Send Test** says that the certificate
isn't trusted. Once an email has failed for this reason, the settings page
says so too. That goes away as soon as the server's certificate is accepted,
or once you have saved another server, port, encryption, user name or
**From** address, or ticked the box below.

To send through your server anyway, tick **Don't check the server's
certificate** on the destination's tab, then press **Save & Apply**. The
box is there when **Email provider** is **Other (SMTP)** and the encryption
isn't **None**. The connection is still encrypted. Only tick the box for a
server of your own that you trust: somebody on the network in between could
pretend to be your server, and read your password and your emails.

## Gotify

[Gotify ↗](https://gotify.net) is a free, open-source notification
server that you host yourself. It is always self-hosted; there is no
public server. Gotify's own app is for Android only; on a computer, its
web page shows the notifications.

1. In Gotify's web interface, choose **Apps > Create Application** and
   copy the application's token.
2. In Pushraker, add a destination and set its **Type** to **Gotify**.
   Enter your server's address in **Server URL** and paste the token
   into **App token**.
3. Press **Send Test**, then **Save & Apply**.

⚠️ Gotify can't show pictures. Notifications arrive as text only.

Gotify has priorities from 0 to 10. Pushraker's five, from Min to Max, arrive
as 0, 3, 5, 8 and 10.

### Gotify server

To run a Gotify server with Docker, save this file as
`docker-compose.yml` in a folder of its own:

```yaml
services:
  gotify:
    image: gotify/server
    container_name: gotify
    environment:
      - GOTIFY_DEFAULTUSER_PASS=change-me
    volumes:
      - ./data:/app/data
    ports:
      - 8081:80
    restart: unless-stopped
```

Start the server by running `docker compose up -d` in the folder. Then
open `http://<server>:8081`, sign in as `admin` with the password from
the file, and change the password.

## Home Assistant

[Home Assistant ↗](https://www.home-assistant.io) is free, self-hosted
software for home automation. With this destination, notifications arrive
in Home Assistant's phone app. To use a notification in an automation instead
(for example, to flash a lamp when a print fails), use an [MQTT](#mqtt)
destination.

1. Install the Home Assistant app on your phone and sign in to your Home
   Assistant.
2. In Home Assistant, open your profile, then **Security**. Under
   **Long-lived access tokens**, press **Create token**. For pictures, the
   account must be an administrator.
3. In Pushraker, add a destination, set its **Type** to **Home
   Assistant**, enter Home Assistant's address in **Server URL** (for
   example, `http://homeassistant.local:8123`) and paste the token.
4. In Home Assistant, open **Settings > Tools > Actions** (in older
   versions **Developer tools > Actions**) and type `notify`. Your phone's action is called `notify.mobile_app_` followed by
   the phone's name. Enter it in the printer's **Notify action** in the
   **Destinations** table.
5. Press **Send Test**, then **Save & Apply**.

- **Pictures** are saved in Home Assistant's media folder, under ten names
  that are used in turn, so they don't fill it. Away from home, the phone
  must be able to reach Home Assistant to show them.
- **Priority:** on Android, each priority has its own notification
  channel ("Pushraker high", for example), so you can choose a sound for
  each in Android's settings.

## Matrix

[Matrix ↗](https://matrix.org) is an open network for messaging. It has
many servers and many apps; Element is the best known app. You can use a
public server such as matrix.org or a self-hosted one, and both are free.

1. Create a second Matrix account for Pushraker, so that notifications
   come from an account of their own and alert you. Sign up with a user name,
   an email address and a password, not with Google, Apple or another company:
   such an account has no password, and Pushraker's token needs one.
2. With your own account, create a room for the notifications. **Turn
   encryption off when you create the room.** Pushraker can't encrypt, and
   encryption can't be turned off later. Element turns it on for private
   rooms unless you clear **Enable end-to-end encryption**.
3. Invite Pushraker's account to the room. Pushraker accepts the
   invitation by itself.
4. Sign in to Element as Pushraker's account and open **Settings > Help &
   About**. The page shows the homeserver's address and, under **Access
   Token**, the token. Close Element without signing out: signing out
   makes the token invalid. **On matrix.org, don't use this token:** it
   stops working after a few minutes. Get one that lasts as described
   [below](#an-access-token-that-lasts).
5. In Pushraker, add a destination, set its **Type** to **Matrix**, and
   enter the address in **Server URL** and the token in **Access token**.
6. In Element, open the room's **Settings**. Enter the room's address (for
   example, `#printer:example.com`) or its internal room ID, which is
   under **Advanced**, in the printer's **Room** in the **Destinations**
   table. Press **Send Test**, then **Save & Apply**.

A notification with a picture arrives as two messages, the text first.
Notifications with Min or Low priority are sent as notices, which Matrix
apps don't alert you about by default.

**To keep a printer's notifications in one thread,** choose **Share** on a
message in the room, copy its link (it starts with `https://matrix.to/`)
and enter the link in **Room**.

### An access token that lasts

Some Matrix servers, matrix.org among them, sign people in with software
called Matrix Authentication Service. The access token that Element shows
there is replaced every few minutes, so notifications sent with it soon
fail with "the access token has expired or was signed out". A program that
signs in by itself gets a token that lasts:

1. The account needs a password. One that was made by signing in with
   Google, Apple or another company has none, and that company's password
   doesn't work here ("Invalid username or password"). Create another account
   with an email address and a password.
2. On a computer, open a terminal (on Windows, Command Prompt). Enter this
   command on one line, with the account's user name and password in place
   of `printerbot` and `password`. For a server other than matrix.org,
   replace `matrix-client.matrix.org` with its address too. The command
   can't take a password with `"`, `\`, `$`, `%` or `!` in it: change the
   password first.

   ```
   curl -X POST https://matrix-client.matrix.org/_matrix/client/v3/login -H "Content-Type: application/json" -d "{\"type\":\"m.login.password\",\"identifier\":{\"type\":\"m.id.user\",\"user\":\"printerbot\"},\"password\":\"password\"}"
   ```

3. The answer contains `"access_token":"..."`. Enter the text between the
   last two quotation marks in **Access token** in Pushraker, and
   `https://matrix-client.matrix.org` in **Server URL**.

Removing that sign-in from the account's list of devices ends the token.

## MQTT

[MQTT ↗](https://mqtt.org) is a way for programs and devices to pass
messages to each other. A program called a broker takes in every message and
hands it to whoever listens to its topic, which is a name such as
`pushraker/martha`. With this destination, each notification is published on
your own broker as data. Home Assistant, Node-RED, or a program you wrote can
then do what you like with it, for example turn a lamp red when a print
pauses.

1. You need a broker, for example Mosquitto. In Home Assistant, you can
   install one under **Settings > Apps > Install app > Mosquitto broker**.
2. In Pushraker, add a destination and set its **Type** to **MQTT**. In
   **MQTT broker**, enter the broker's address, for example `192.168.1.30`.
3. If your broker needs a login, enter the **Username** and **Password**.
   The Mosquitto broker in Home Assistant accepts the name and password of
   any Home Assistant user.
4. Enter a **Topic** for each printer in the **Destinations** table, for
   example `pushraker/martha`. Press **Send Test**, then **Save & Apply**.

A message is JSON data. For example:

```json
{
  "event": "paused",
  "printer": "Martha",
  "title": "⏸️ Martha paused",
  "message": "Benchy\nFilament ran out",
  "priority": "high",
  "time": "2026-12-26T18:04:11+00:00",
  "state": "paused",
  "file": "Benchy",
  "progress": 42,
  "layer": 101,
  "layers": 240,
  "eta": "2026-12-26T19:30:00+00:00",
  "reason": "Filament ran out",
  "code": null,
  "picture": "pushraker/martha/picture"
}
```

- `event` says which notification it is. The names are those in
  [Notification files](notification-files.md#a-stock-notifications-settings).
  A custom notification has `custom_` in front of its name. **Send Test**
  sends `test`.
- `state` is what the printer was doing when the notification was sent:
  `idle`, `printing`, `paused`, `complete`, `cancelled`, `error` or
  `offline`. It isn't updated between notifications.
- `file`, `progress`, `layer`, `layers` and `eta` are about the print that
  is running. `code` is an error's code. A value that isn't known or
  doesn't apply is `null`.
- `picture` is the topic where the notification's picture was published, just
  before the message. It is the picture file itself (JPEG or PNG).
- Messages aren't retained: the broker doesn't keep the last one for a
  program that connects later.
- For an encrypted connection, start the address with `mqtts://`. The
  computer or printer that Pushraker runs on must trust the broker's
  certificate.
- Pushraker only publishes. Nothing can be controlled through this
  destination. To send notifications from another program through
  Pushraker, see [Incoming notifications](incoming.md).

This automation in Home Assistant turns a lamp red when a print pauses or
fails. Home Assistant's **MQTT** integration must be set up. Open
**Settings > Automations & scenes**, create an automation, choose **Edit in
YAML** in its menu, and paste this. Replace the topic and `light.desk` with
your own.

```yaml
alias: Red lamp when a print needs me
triggers:
  - trigger: mqtt
    topic: pushraker/martha
conditions:
  - condition: template
    value_template: "{{ trigger.payload_json.event in ['paused', 'error'] }}"
actions:
  - action: light.turn_on
    target:
      entity_id: light.desk
    data:
      color_name: red
```

## ntfy

[ntfy ↗](https://ntfy.sh) is a free, open-source push notification
service. Notifications are published to a topic, which is a name you
choose, and the ntfy app on your phone shows every notification
published to the topics you subscribe to. You can use the public server,
ntfy.sh, or a self-hosted server.

⚠️ **The public server is public.** Anyone who knows or guesses your
topic can read your notifications, including camera pictures and file
names. The public server is fine for testing. Choose a long topic that
can't be guessed; Pushraker refuses a topic shorter than 16 characters
on the public server. For everyday use, set up
[a self-hosted server](#ntfy-server).

1. Add a destination and set its **Type** to **ntfy**.
2. In **Server URL**, enter the address of your own server (for example,
   `http://192.168.1.10:8080`), or press **Use public server** to use
   ntfy.sh.
3. Enter each printer's topic in the **Channel** column of the
   **Destinations** table on that printer's **General** tab.
4. On a self-hosted server, choose how Pushraker logs in under
   **Authentication**: **None**, **Access token** (a token that starts
   with `tk_`), or **Username & password**.
5. Install the [ntfy app ↗](https://docs.ntfy.sh/subscribe/phone/) on
   your phone and subscribe to the same topic.
6. Press **Send Test**, then **Save & Apply**.

**Pictures on a self-hosted server** only work when attachments are
turned on in the server's configuration. The `base-url` and
`attachment-cache-dir` lines in the `server.yml` file
[below](#ntfy-server) turn them on.

<img width="340" alt="Print complete in the ntfy app, with the snapshot taken before the printer parks" src="screenshots/ntfy-complete.png" /><br>
<sub>The Print complete notification in the ntfy app</sub>

### ntfy server

This section sets up a self-hosted ntfy server with Docker (a program
that runs server software in self-contained packages). The server can
run on any computer that runs Docker. Both the printer (or the computer
Pushraker runs on) and your phone must be able to reach the server.

1. Make a folder (for example, `ntfy/`) and save this file in it as
   `docker-compose.yml`:

   ```yaml
   services:
     ntfy:
       image: binwiederhier/ntfy
       container_name: ntfy
       command: serve
       environment:
         - TZ=Etc/UTC
       volumes:
         - ./cache:/var/cache/ntfy
         - ./etc:/etc/ntfy
       ports:
         - 8080:80
       restart: unless-stopped
   ```

2. In the same folder, save this file as `etc/server.yml`:

   ```yaml
   base-url: "http://192.168.1.10:8080"   # your ntfy server's address
   cache-file: "/var/cache/ntfy/cache.db"
   auth-file: "/var/cache/ntfy/user.db"
   auth-default-access: "deny-all"        # no reading or writing without a login
   attachment-cache-dir: "/var/cache/ntfy/attachments"
   # upstream-base-url: "https://ntfy.sh" # iPhone: see step 7
   ```

   If the server sits behind a reverse proxy, set `base-url` to the
   public HTTPS address and add the line `behind-proxy: true`.

3. Start the server by running `docker compose up -d` in the folder.

4. Create a user, and a token for Pushraker to log in with:

   ```
   docker exec -it ntfy ntfy user add --role=admin you
   docker exec -it ntfy ntfy token add you
   ```

   The second command prints the token, which starts with `tk_`.

   It is safer to give Pushraker an account that can only publish
   notifications and can't read them, so that a leaked token can't be
   used to read yours. To do that, create a second user,
   allow it to write to your topic only (in this example, `u1`), and
   create its token:

   ```
   docker exec -it ntfy ntfy user add printer
   docker exec -it ntfy ntfy access printer u1 write-only
   docker exec -it ntfy ntfy token add printer
   ```

5. In Pushraker, open the ntfy destination's tab. Enter the server's
   address in **Server URL** (in this example,
   `http://192.168.1.10:8080`), set **Authentication** to **Access
   token**, and paste the token. Then enter the topic (in this example,
   `u1`) in the **Channel** column of the **Destinations** table on the
   printer's **General** tab. Press **Send Test**, then **Save & Apply**.

6. On your phone, add your server in the ntfy app (**Settings > Manage
   users**) and subscribe to the topic. On Android, make sure
   **Instant delivery** is on for the subscription, so that
   notifications arrive without delay.

7. **iPhone only:** add the line `upstream-base-url: "https://ntfy.sh"`
   to `server.yml` and restart the server. Apple only lets a
   notification wake an iPhone through Apple's own service, which a
   self-hosted server can't use directly, so without this line
   notifications arrive silently or late. With the line, your server
   asks ntfy.sh to wake the phone. ntfy.sh receives only the
   notification's ID, never its contents. `base-url` must be exactly
   the address you added in the app.
   ([ntfy's documentation ↗](https://docs.ntfy.sh/config/#ios-instant-notifications)
   explains more.)

**To receive notifications away from home,** your phone must reach the
server from outside your network. Two common ways are
[Tailscale ↗](https://tailscale.com/), a private network between your
own devices, or a reverse proxy with HTTPS (Caddy, nginx or Cloudflare
Tunnel).

## Pushover

[Pushover ↗](https://pushover.net) is a commercial push notification
service with apps for iPhone and Android, and for a computer's browser.
After a 30-day trial, it is a one-time purchase for each of the three.

Pushover needs two codes: a **user key**, which says who gets the
notifications, and an **API token**, which says what sends them.

1. Install the Pushover app on your phone and create an account in it.
2. Find your **user key**: it is in the app's **Settings**. It is also on
   [pushover.net ↗](https://pushover.net) once you have signed in there.
3. Create an **API token**: open
   [Pushover's Create New Application page ↗](https://pushover.net/apps/build)
   and sign in. Enter a name, for example "Printer", accept the terms, and
   press **Create Application**. The next page shows the **API Token/Key**.
   Pushover calls anything that sends notifications an application; there is
   nothing to install.
4. In Pushraker, add a destination and set its **Type** to **Pushover**. Paste
   the two codes into **User key** and **Application API token**.
5. Press **Send Test**, then **Save & Apply**.

To send to some of your devices only, enter their names in
**Device (optional)**, separated by commas.

## Signal

[Signal ↗](https://signal.org) is a free, encrypted messaging app. Signal
itself has no way for programs to send messages, so this needs
[signal-cli-rest-api ↗](https://github.com/bbernhard/signal-cli-rest-api),
a free program that isn't made by Signal. It runs on a computer of yours
and is linked to a Signal account, as Signal's desktop app is.

⚠️ The program has no password. Anyone who can reach its address can send
messages as your account. Keep it on your home network, and don't open its
port to the internet.

1. On a computer that runs Docker, save this file as
   `docker-compose.yml` in a folder of its own, then run
   `docker compose up -d` in the folder:

   ```yaml
   services:
     signal:
       image: bbernhard/signal-cli-rest-api
       environment:
         - MODE=normal
       volumes:
         - ./signal:/home/.local/share/signal-cli
       ports:
         - 8080:8080
       restart: unless-stopped
   ```

   If the computer already runs something on port 8080 (ntfy's container, for
   example), write another number before the colon, such as `8081:8080`, and use
   that number in the addresses below.

2. On a computer's screen, not on your phone, open
   `http://<computer>:8080/v1/qrcodelink?device_name=pushraker` in a browser.
   It shows a QR code, which your phone has to scan. If it shows an error, wait
   a few seconds for the program to start, then reload the page.
3. In Signal on your phone, open **Settings > Linked devices**, add a device,
   and scan the code. If Signal says that the code isn't valid, reload the page
   for a new one.
4. Check that the program has your account: open
   `http://<computer>:8080/v1/accounts`. It shows your number. If it shows
   `[]`, the link was lost, even when your phone lists the new device: remove
   that device in Signal and repeat steps 2 and 3.
5. In Pushraker, add a destination and set its **Type** to **Signal**.
   Enter the computer's address in **Server URL** (for example,
   `http://192.168.1.10:8080`) and the number of the linked account in
   **Sender's number**, with the country code.
6. Enter who receives a printer's notifications in the printer's
   **Recipients** in the **Destinations** table: up to 5 numbers,
   usernames or group IDs, separated by commas. The address
   `http://<computer>:8080/v1/groups/<your number>` lists your groups with
   their IDs, which start with `group.`. If it shows `[]`, open
   `http://<computer>:8080/v1/receive/<your number>` once, then try again.
7. Press **Send Test**, then **Save & Apply**.

Signal doesn't alert you about messages from your own account. If you send to
your own number, they arrive in **Note to Self** without a sound. To be
alerted, send to a group, or link a second account.

## Slack

[Slack ↗](https://slack.com) is a messaging app for groups and
companies. Slack's free plan is enough: it shows the messages of the last
90 days and allows 10 apps. Pushraker posts through a Slack app, which is
an automated account that you create and that belongs to your workspace
(Slack's word for a group with its own channels).

**Create the Slack app:**

1. Open [Slack's list of your apps ↗](https://api.slack.com/apps) and press
   **Create New App**. Under **From scratch**, choose **Pick features**, then
   press **Continue**.
2. Enter a name, for example "Printer", and choose your workspace. Press
   **Continue** until Slack shows the app for review, then press **Create**. If
   Slack asks again, press **Create Anyway**.
3. In the menu on the left, open **OAuth & Permissions**. Scroll down to
   **Bot Token Scopes** and press **Add an OAuth Scope**. Add `chat:write`,
   which lets the app post, and then `files:write`, which lets it add
   pictures. Without `files:write`, notifications arrive as text only.
4. At the top of the same page, press **Install to** followed by your
   workspace's name, and allow it. Slack then shows the **Bot User OAuth
   Token**, which starts with `xoxb-`. Copy it.

**Add the app to a channel:**

5. In Slack, open the channel that will receive the notifications, and send
   the message `/invite @appname`, with your Slack app's name in place of
   `appname`. For an app called Printer, send `/invite @Printer`. A Slack app
   can only post in channels it was added to.
6. Open the channel's details: right-click the channel in the list on the left
   and choose **View channel details**, or use the menu at the top of the
   channel. The channel's ID is at the bottom of the **About** tab. It starts
   with C. Copy it.

**Set up Pushraker:**

7. In Pushraker, add a destination, set its **Type** to **Slack**, and paste
   the token into **Bot User OAuth Token**.
8. Paste the channel's ID into the printer's **Channel ID** in the
   **Destinations** table.
9. Press **Send Test**, then **Save & Apply**.

Unless you changed it, Slack only alerts your phone when a message
mentions you. To be alerted, do one of these:

- In Slack, open the channel's notification settings and choose every new
  message.
- In Pushraker, fill in **Mention (optional)**. Notifications with High
  or Max priority then mention the person or group you enter: a member ID
  (in Slack, open the person's profile, press **⋮** and choose **Copy
  member ID**), `here`, `channel` or `everyone`.

**To keep a printer's notifications in one thread,** copy the link of any
message in Slack (**⋮ > Copy link**) and enter the link in **Channel ID**
instead of the ID. Notifications then arrive as replies to that message.
Slack only alerts you about replies in threads that you follow.

## SMS

An SMS is a text message that any mobile phone can receive, without an app.
Pushraker sends it through an SMS provider: a company that accepts messages
from other programs through an API (an address that programs send data to) and
passes them on to the phone companies. You choose the provider, and need an
account there. **The provider charges for each message**, so a new SMS
destination starts with only the notifications that an email account gets:
the ones that shouldn't be missed.

Every provider needs the same four things, but each has its own names for
them. Your provider's instructions for sending an SMS through its API have
the address and the names.

**Before you pay for an account,** look at the example in the provider's
instructions. Pushraker can use a provider that takes the key in the message
or in a header called `Authorization`, and the message as a form or as one
simple list of names and values in JSON. It can't use a provider that needs the
key in a header with another name, such as `X-API-Key`, or one whose message
has lists or groups inside it (more `[` or `{` after the first `{`).

1. In your account with the SMS provider, create an API key.
2. In Pushraker, add a destination and set its **Type** to **SMS**.
3. Find the example for **curl** in the provider's instructions, which may call
   it the REST or HTTP API. (curl is a program that sends a web request, and its
   example shows everything Pushraker needs.) Enter the address in it as the
   **API address**, and choose the **Format** it uses: **JSON** if the message
   is between `{` and `}`, else **Form**.
4. Enter your **API key**, and as the **Sender** a number or a name that the
   provider allows.
5. Enter the provider's names for the four fields. For example, if the
   instructions show this message:

   ```
   {"api_key": "...", "from": "...", "to": "...", "message": "..."}
   ```

   the names to enter are:

   | Box | Its name |
   |---|---|
   | **Field name: API key** | `api_key` |
   | **Field name: sender** | `from` |
   | **Field name: recipient** | `to` |
   | **Field name: message** | `message` |

6. Enter the number that will receive the messages in the printer's
   **Numbers** in the **Destinations** table. The number must have its country code: the **+**
   is there already, so enter, for example, `15550101234` after it.
7. Press **Send Test**, then **Save & Apply**. The Send Test window shows what
   the provider answered.

**If the key goes in a header:** some providers want the key in the
`Authorization` header instead of in the message. Enter `Authorization` in
**Field name: API key**, and enter the key as the instructions write the
header, for example `Bearer`, a space and the key.

**If the example has `-u name:password`:** that is a header, too. Enter
`Authorization` in **Field name: API key**. As the key, enter `Basic`, a space,
and the name, a colon and the password together in base64 (a way to write text
that many programs and websites can convert to).

**If a message doesn't arrive:** read the provider's answer in the Send Test
window. When it says that the message was refused, usual reasons are no credit
in the account, a sender's number or name that the provider hasn't approved, or
a wrong field name. Providers have no common way to answer, and some accept a
message that they don't deliver. When a test is reported as sent and doesn't
arrive, look in your account with the provider.

An SMS has no picture, no buttons and no emoji.

**Longest message** sets how many SMSs one notification may take. Phone
companies count a long text as several SMSs, and the provider charges for each
of them:

| Longest message | Latin letters |
|---|---|
| 1 SMS | 160 characters |
| 2 SMS (the default) | 306 characters |
| 3 SMS | 459 characters |
| 4 SMS | 612 characters |
| 5 SMS | 765 characters |

Fewer characters fit in a text with letters of another alphabet. Pushraker cuts
a text that is longer, and ends it with "...".

**If the provider requires more fields:** enter them in **Extra fields**, as
`name=value`, with a semicolon between them. For example,
`type=text; test=false` adds two fields. They are saved with the settings, and
a backup includes them.

<a id="sms-certificate"></a>
**If the provider's certificate isn't accepted:** a certificate is a file that
proves that a server is the one it says it is. Pushraker checks it before it
sends your API key. When the provider's certificate has expired, sending fails,
and **Send Test** says so. Only the provider can renew it. To send anyway until
then, tick **Don't check the server's certificate** under **API address**, then
press **Save & Apply**. The connection is still encrypted, but somebody on the
network in between could pretend to be the provider, read your API key and send
messages at your expense. Untick the box once the certificate is renewed.

**To see how much is left in your account:** some providers have a web address
for this. Enter it in **Balance address** and press **Check balance**.
Pushraker sends the API key along, so don't write the key into the address: a
backup includes the address. Pushraker shows what the provider answers, as it is.
It doesn't check the
balance by itself, and doesn't tell you when it is low.

## Telegram

Telegram is a messaging app. Pushraker sends notifications through a
Telegram bot, which is an automated account that you create and that
belongs only to you.

1. In Telegram, open [@BotFather ↗](https://t.me/BotFather), which is
   Telegram's own bot for creating bots, and send it `/newbot`. Choose a
   name for the bot, and a username that ends in `bot`.
2. BotFather replies with a token. In Pushraker, add a destination, set
   its **Type** to **Telegram**, and paste the token into **Bot token**.
3. In Telegram, open your new bot and press **Start**. A bot can only
   write to someone who has started it.
4. Press **Send Test**, then **Save & Apply**. Pushraker finds your chat
   from your Start message. Telegram can take a few minutes to pass that
   message on: if Pushraker asks you to press Start again, wait a little,
   then press **Send Test** again.

To send a printer's notifications to a different chat, enter that chat's
ID in the printer's **Channel** for the destination (the
**Destinations** table on the printer's **General** tab).

**To send to a group instead,** add the bot to the group and send any
message in the group before you press **Save & Apply** for the first time.
Pushraker chooses the chat that the bot received its latest message from.
Once the destination is saved with your own chat, emptying **Channel**
doesn't make Pushraker look for the group. Enter the group's ID in
**Channel**, or add another Telegram destination with the same token after
you have sent a message in the group.

## Webhook

A webhook destination is for your own software: home automation such as
Home Assistant, automation tools such as Node-RED and n8n, or a script
you wrote. Add a destination, set its **Type** to **Webhook**, and paste
your software's address into **Webhook URL**. Press **Send Test**, then
**Save & Apply**.

Pushraker sends each notification you ticked for the destination to that
address, as an HTTP POST request with JSON data. For example:

```json
{
  "version": "1.0",
  "title": "✅ U1 print complete",
  "message": "Benchy\nPrint time: 1h 12m",
  "type": "success",
  "event": "complete",
  "printer": "U1",
  "web_ui": "http://u1/",
  "live_camera": "http://u1/webcam/webrtc",
  "attachments": [{"filename": "snapshot.jpg", "mimetype": "image/jpeg", "base64": "..."}]
}
```

- `type` is `info`, `success`, `warning` or `failure`.
- `event` says which notification was sent: `started`, `paused`,
  `complete`, `error` and so on. **Progress** has three marks, which are
  25, 50 and 75 % until you change them: `progress_a` is the first,
  `progress_b` the second and `progress_c` the third. A notification sent with **Send Test**
  has `test`. One sent with **Test** in its editor has its own name,
  as the notification it is a test of.
- `attachments` holds the notification's picture, encoded as base64.
- Your software should answer with a status from 200 to 299. After an
  answer that may pass (408, 425, 429, or one that begins with 5),
  Pushraker [tries again](notifications.md#sending-and-retries)
  for up to 10 minutes. After any other error, such as 401 or 404,
  it doesn't, and **Pushraker errors** reports it.

To send notifications in the other direction, from your software
through Pushraker, see [Incoming notifications](incoming.md).

## Adding a destination

Press **+ Add destination** under **Destinations** in the settings page's
menu, choose its **Type** and fill in its settings, as the service's section
on this page says. You can add up to 20 destinations, of any mix of types,
for example two ntfy servers and an email account.

A destination that you add starts with the stock notifications that are
on by default, for every printer, and with Pushraker's own system
notifications. An email account and an SMS destination start with fewer: what still matters hours
later, such as faults and **Print complete**. A webhook and an MQTT broker
start with every notification.
[Notifications](notifications.md) says which are on by default. The table on the destination's tab shows how many
notifications of each printer go to the destination; you can change
them before you press **Save & Apply**, and at any time later.

- Each destination has its own tab, with its **Type**, its **Name** and
  the settings for that type.
- **Send Test** on a destination's tab sends a test notification to that
  destination.
- When Pushraker watches several printers (standalone), all printers
  share the same destinations.
- A destination that isn't fully set up is still saved. Its missing
  settings are outlined in red, and nothing is sent to it until they are
  filled in.

In the menu, a coloured line beside each destination shows its state. A
red line means the destination isn't fully set up. Otherwise the line
has one stretch for each printer, in order of the printers' names: green
means that at least one of that printer's notifications goes to the
destination, and amber means that none does. Hovering over the line
shows which printer is which.

## Which notifications go where

Every notification has its own list of destinations, so you can send
errors everywhere and progress reports to one quiet place.

- **For one notification:** on a printer's **Stock notifications** or
  **Custom notifications** tab, open the drop-down in the **Send to**
  column and tick the destinations. With only one destination, the
  column has a single checkbox instead.
- **For all of a printer's notifications at once:** the **Destinations**
  table on a printer's **General** tab lists every destination, and the
  table on a destination's tab lists every printer. Both show how many
  of the printer's notifications go to the destination: **All**,
  **None**, or a count such as **5 of 18**. Press that button to add the
  destination to all of the printer's notifications, or to remove it
  from all of them.
- **A new custom notification** starts with the destinations that most of
  the printer's stock notifications go to (of those that are on by
  default). A destination that you keep for a few notifications isn't
  ticked. You can change this in the **Send to** column before you save.
- **Channel** is where one printer's notifications arrive on a
  destination, so that each printer can have its own. For ntfy it is the
  topic, and for email it is the recipients; both are required. Slack,
  Matrix, MQTT, Signal, SMS and Home Assistant need one too; each one's section
  on this page says what to enter. For Telegram it is another chat, and for
  Discord direct messages another user; both are optional. The channel is
  set in the same two tables.
- **System notifications** are Pushraker's own: its errors, its updates,
  newly detected hardware, and diagnostics files that are ready to
  download. They belong to no printer, and have a line of their own at the
  end of the table on a destination's tab. When you enter the first
  printer's channel, Pushraker fills in the same one for them if theirs is
  empty. After you save, it is their own: changing or removing a printer's
  channel doesn't change it. When you remove a printer whose channel they
  use, Pushraker asks you where they should go. If their channel is wrong,
  only the system notifications stop; the printers' notifications are still
  sent to the destination.
- A notification's template can also choose its destinations; see
  [Priority, topic, image](templates.md#priority-topic-image).

### One printer somewhere else

To send one printer's notifications to another place than the others':

- **ntfy, Telegram, email and the other types with a channel:** enter the
  other topic, chat or address in that printer's **Channel**, in the
  **Destinations** table on its **General** tab.
- **Bark, Discord server channels, Gotify, Pushover and webhooks**
  have no channel. Add a second destination, for example with another
  Discord webhook. In the table on its tab, press the button beside each
  of the other printers until it says **None**. On the first destination's
  tab, do the same for the printer that has moved.

## Status card

On Discord and in email, a notification also shows a status card under
its text: the printer's status, its temperatures (including the
chamber's, when the print heats the chamber), the print's progress,
print time, ETA, layer and file.

- The status card is on for every notification. To turn it off for one
  notification, clear **Status card** in that notification's editor.
- When the status card is shown, the notification's text leaves out the
  information that the card already shows.

## Keeping it safe

- Anyone who has a bot token or a webhook address can post with it. If
  one leaks, reset it where you created it and enter the new one in
  Pushraker.
- Pushraker keeps tokens and passwords in a separate file,
  `pushraker.secrets`. They are never written to the settings file
  `pushraker.conf` or to a backup, and the settings page doesn't show
  them again after they are saved.
- Anyone who can open Pushraker's settings page can change where
  notifications go. On a network you don't trust, protect the page.
  When Pushraker is installed on a printer, turn on Moonraker's
  authorization (on the Snapmaker U1: **Web Authentication** under
  **Settings > Remote Access**). Standalone, set a **Password** under
  **Pushraker › General**.
