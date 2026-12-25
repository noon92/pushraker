[Pushraker](../README.md) › [Guide](guide.md) › Destinations

# Destinations

A destination is a place Pushraker sends notifications to: a push
service that shows them on your phone, an email account, or a webhook
(an address of your own that receives each notification as data). This
page explains how destinations work and how to set up each type.

[Which notifications go where](#which-notifications-go-where) ·
[Choosing a destination](#choosing-a-destination) · [ntfy](#ntfy) ·
[Gotify](#gotify) · [Pushover](#pushover) · [Telegram](#telegram) ·
[Discord](#discord) · [Slack](#slack) · [Matrix](#matrix) ·
[Signal](#signal) · [Mattermost](#mattermost) ·
[Rocket.Chat](#rocketchat) · [Home Assistant](#home-assistant) ·
[Bark](#bark) · [Pushbullet](#pushbullet) · [Email](#email) ·
[Webhook](#webhook) · [Other](#other-apprise-address) ·
[Priority](#priority) · [Do not disturb](#do-not-disturb) ·
[Status card](#status-card) · [Keeping it safe](#keeping-it-safe)

You can add as many destinations as you like, of any mix of types, for
example two ntfy servers and an email account. To add one, press **+ Add
destination** under **Destinations** in the settings page's menu.

A destination that you add starts with the stock notifications that are
on by default, for every printer, and with Pushraker's own system
notifications. An email account starts with the ones that are sent by
email by default: the faults, **Power loss recovery** and **Not enough
filament**. The table on the destination's tab shows how many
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
  Matrix, Signal, Mattermost, Rocket.Chat and Home Assistant need one too;
  each one's section below says what to enter. For
  Telegram it is another chat, and for Discord direct messages another
  user; both are optional. The channel is set in the same two tables.
- **System notifications** are Pushraker's own: its errors, its updates and
  newly detected hardware. They belong to no printer, and have a line of
  their own at the end of the table on a destination's tab. Their
  **Channel** is optional: when it is empty, they go to a printer's. If
  their channel is wrong, only the system notifications stop; the printers'
  notifications are still sent to the destination.
- A notification's template can also choose its destinations; see
  [Priority, topic, image](templates.md#priority-topic-image).

## Choosing a destination

| Destination | What you need | Who can read the notifications |
|---|---|---|
| [ntfy](#ntfy), public server | Nothing to set up: choose a topic and subscribe to it in the ntfy app | **Anyone** who knows or guesses the topic |
| [ntfy](#ntfy-server), self-hosted server | An ntfy server of your own | Only you |
| [Gotify](#gotify) | A Gotify server of your own. Gotify shows text only, no pictures | Only you |
| [Pushover](#pushover) | A Pushover account and its app (a one-time purchase after a 30-day trial) | Only you |
| [Telegram](#telegram) | A Telegram bot of your own, which takes about a minute to make | You, or a group you choose |
| [Discord](#discord), direct message | A Discord bot of your own | You |
| [Discord](#discord), server channel | A webhook for the channel | Everyone in the channel |
| [Slack](#slack) | A Slack workspace (the free plan is enough) and an app that you create in it | Everyone in the channel |
| [Matrix](#matrix) | A Matrix account for Pushraker, on a public or a self-hosted server | Everyone in the room, and whoever runs the server |
| [Signal](#signal) | A small self-hosted server, signal-cli-rest-api, linked to a Signal account | The recipients you enter |
| [Mattermost](#mattermost) | A Mattermost server, and a bot account on it | Everyone in the channel |
| [Rocket.Chat](#rocketchat) | A Rocket.Chat server, and an account on it | Everyone in the channel, or one person |
| [Home Assistant](#home-assistant) | Home Assistant, with its app on your phone | You |
| [Bark](#bark) | An iPhone with the Bark app. Bark shows text only, no pictures from a printer | You |
| [Pushbullet](#pushbullet) | A Pushbullet account. A free one stops at 500 notifications a month | You |
| [Email](#email) | Any email account that can send through SMTP | The addresses you enter |
| [Webhook](#webhook) | An address of your own that accepts data | Your own software |

<img width="340" alt="Print complete in the ntfy app, with the snapshot taken before the printer parks" src="screenshots/ntfy-complete.png" /><br>
<sub>The Print complete notification in the ntfy app</sub>

## ntfy

[ntfy ↗](https://ntfy.sh) is a free, open-source push notification
service. Notifications are published to a topic, which is a name you
choose, and the ntfy app on your phone shows every notification
published to the topics you subscribe to. You can use the public server,
ntfy.sh, or a self-hosted server.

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

⚠️ **The public server is public.** Anyone who knows or guesses your
topic can read your notifications, including camera pictures and file
names. The public server is fine for testing. Choose a long topic that
can't be guessed; Pushraker refuses a topic shorter than 16 characters
on the public server. For everyday use, set up
[a self-hosted server](#ntfy-server).

**Pictures on a self-hosted server** only work when attachments are
turned on in the server's configuration. The `base-url` and
`attachment-cache-dir` lines in the `server.yml` file
[below](#ntfy-server) turn them on.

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
   notifications and can't read them. To do that, create a second user,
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
   printer's **General** tab. Press **Send Test**.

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

## Gotify

[Gotify ↗](https://gotify.net) is a free, open-source notification
server that you host yourself. It is always self-hosted; there is no
public server.

1. In Gotify's web interface, choose **Apps > Create Application** and
   copy the application's token.
2. In Pushraker, add a destination and set its **Type** to **Gotify**.
   Enter your server's address in **Server URL** and paste the token
   into **App token**.

⚠️ Gotify can't show pictures. Notifications arrive as text only.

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
the file, and change the password. Gotify's phone app is available for
Android only.

## Pushover

[Pushover ↗](https://pushover.net) is a commercial push notification
service with apps for iPhone and Android. After a 30-day trial, each app
is a one-time purchase.

In Pushraker, add a destination and set its **Type** to **Pushover**.
Enter your **User key**, which is shown on your Pushover dashboard, and
an **Application API token**, which you get by creating an application
on pushover.net. To send to one device only, enter its name in
**Device (optional)**.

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
4. Press **Send Test**. Pushraker finds your chat from your Start
   message.

To send a printer's notifications to a different chat, enter that chat's
ID in the printer's **Channel** for the destination (the
**Destinations** table on the printer's **General** tab).

**To send to a group instead,** add the bot to the group and send any
message in the group. Then press **Save & Apply** with the printer's
**Channel** left empty.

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
   that user's ID in the printer's **Channel** for the destination.

If Pushraker reports that the bot can't message you, the server must
allow direct messages from its members. In Discord, click the server's
name, open **Privacy Settings**, and allow direct messages.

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

Discord has no priorities of its own. Pushraker shows a notification's
priority as the colour of the stripe beside the message: blue for low
priority, red for high priority, and no colour for default priority.

## Slack

[Slack ↗](https://slack.com) is a messaging app for groups and
companies. Slack's free plan is enough: it shows the messages of the last
90 days and allows 10 apps. Pushraker posts through a Slack app, which is
an automated account that you create and that belongs to your workspace
(Slack's word for a group with its own channels).

1. Open [Slack's list of your apps ↗](https://api.slack.com/apps), press
   **Create New App**, choose **From scratch**, enter a name (for
   example, "Printer") and pick your workspace.
2. Open **OAuth & Permissions**. Under **Bot Token Scopes**, add
   `chat:write`, which lets the app post, and `files:write`, which lets it
   add pictures. Without `files:write`, notifications arrive as text only.
3. On the same page, press **Install to Workspace** and allow it. Slack
   then shows the **Bot User OAuth Token**, which starts with `xoxb-`.
4. In Pushraker, add a destination, set its **Type** to **Slack** and
   paste the token into **Bot User OAuth Token**.
5. In Slack, open the channel that will receive the notifications and send
   the message `/invite @Printer`, with your app's name. An app can only
   post in channels it was added to.
6. Click the channel's name. The channel's ID is at the bottom of the
   window that opens, and starts with C. Enter the ID in the printer's
   **Channel ID** in the **Destinations** table.
7. Press **Send Test**.

Unless you changed it, Slack only alerts your phone when a message
mentions you. To be alerted, do one of these:

- In Slack, open the channel's notification settings and choose every new
  message.
- In Pushraker, fill in **Mention (optional)**. Notifications with high
  or max priority then mention the person or group you enter: a member ID
  (in Slack, open the person's profile, press **⋮** and choose **Copy
  member ID**), `here`, `channel` or `everyone`.

**To keep a printer's notifications in one thread,** copy the link of any
message in Slack (**⋮ > Copy link**) and enter the link in **Channel ID**
instead of the ID. Notifications then arrive as replies to that message.
Slack only alerts you about replies in threads that you follow.

## Matrix

[Matrix ↗](https://matrix.org) is an open network for messaging. It has
many servers and many apps; Element is the best known app. You can use a
public server such as matrix.org or a self-hosted one, and both are free.

1. Create a second Matrix account for Pushraker, so that notifications
   come from an account of their own and alert you.
2. With your own account, create a room for the notifications. **Turn
   encryption off when you create the room.** Pushraker can't encrypt, and
   encryption can't be turned off later. Element turns it on for private
   rooms unless you clear **Enable end-to-end encryption**.
3. Invite Pushraker's account to the room. Pushraker accepts the
   invitation by itself.
4. Sign in to Element as Pushraker's account and open **Settings > Help &
   About**. The page shows the homeserver's address and, under **Access
   Token**, the token. Close Element without signing out: signing out
   makes the token invalid.
5. In Pushraker, add a destination, set its **Type** to **Matrix**, and
   enter the address in **Server URL** and the token in **Access token**.
6. In Element, open the room's **Settings**. Enter the room's address (for
   example, `#printer:example.com`) or its internal room ID, which is
   under **Advanced**, in the printer's **Room** in the **Destinations**
   table. Press **Send Test**.

A notification with a picture arrives as two messages, the text first.
Notifications with min or low priority are sent as notices, which Matrix
apps don't alert you about by default.

**To keep a printer's notifications in one thread,** choose **Share** on a
message in the room, copy its link (it starts with `https://matrix.to/`)
and enter the link in **Room**.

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
         - MODE=native
       volumes:
         - ./signal:/home/.local/share/signal-cli
       ports:
         - 8080:8080
       restart: unless-stopped
   ```

2. Open `http://<computer>:8080/v1/qrcodelink?device_name=pushraker` in a
   browser. It shows a QR code. In Signal on your phone, open **Settings >
   Linked devices**, add a device and scan the code.
3. In Pushraker, add a destination and set its **Type** to **Signal**.
   Enter the computer's address in **Server URL** (for example,
   `http://192.168.1.10:8080`) and the number of the linked account in
   **Sender's number**, with the country code.
4. Enter who receives a printer's notifications in the printer's
   **Recipients** in the **Destinations** table: up to 5 numbers,
   usernames or group IDs, separated by commas. The address
   `http://<computer>:8080/v1/groups/<your number>` lists your groups with
   their IDs, which start with `group.`. Press **Send Test**.

Signal doesn't alert you about messages from your own account. If the
linked account is your own, send to a group, or link a second account.

## Mattermost

[Mattermost ↗](https://mattermost.com) is a messaging server for groups,
similar to Slack. Its Team Edition is free and self-hosted. Pushraker
posts through a bot account, which an administrator of the server creates.

1. In Mattermost, open **System Console > Integrations > Bot Accounts** and
   set **Enable Bot Account Creation** to **true**.
2. In the main menu, open **Integrations > Bot Accounts** and press **Add
   Bot Account**. Mattermost shows the bot's token once.
3. Add the bot to your team, and then to the channel.
4. In Pushraker, add a destination, set its **Type** to **Mattermost**,
   and fill in **Server URL** and **Bot token**.
5. In Mattermost, click the channel's name and choose **View Info**. Enter
   the ID shown there in the printer's **Channel ID** in the
   **Destinations** table. Press **Send Test**.

Notifications with high priority are marked Important, and those with max
priority Urgent, on servers that have message priority. **Mention
(optional)** adds a username, `here`, `channel` or `all` to both.

**To keep a printer's notifications in one thread,** choose **Copy Link**
in a message's menu and enter the link in **Channel ID**.

## Rocket.Chat

[Rocket.Chat ↗](https://rocket.chat) is a messaging server for groups,
similar to Slack. It is free when self-hosted, within limits that a home
doesn't reach.

1. In Rocket.Chat, sign in as the account that will send the
   notifications. Use a second account for this, because Rocket.Chat
   doesn't alert you about your own messages.
2. Open the account's profile and choose **Personal Access Tokens**. Tick
   **Ignore Two Factor Authentication**, enter a name and press **Add**.
   Rocket.Chat shows the token and the user ID once.
3. In Pushraker, add a destination, set its **Type** to **Rocket.Chat**,
   and fill in **Server URL**, **User ID** and **Personal access token**.
4. Enter the printer's **Channel** in the **Destinations** table:
   `#printer` for a channel (the account must be a member of it), or
   `@name` for a direct message. Press **Send Test**.

**Mention (optional)** adds a username, `here` or `all` to notifications
with high or max priority.

**To keep a printer's notifications in one thread,** copy the link of a
message in the channel and enter the link in **Channel**.

## Home Assistant

[Home Assistant ↗](https://www.home-assistant.io) is free, self-hosted
software for home automation. With this destination, notifications arrive
in Home Assistant's own phone app. To use a notification in an automation
instead (for example, to flash a lamp when a print fails), use a
[webhook](#webhook).

1. Install the Home Assistant app on your phone and sign in to your Home
   Assistant.
2. In Home Assistant, open your profile, then **Security**. Under
   **Long-lived access tokens**, press **Create token**. For pictures, the
   account must be an administrator.
3. In Pushraker, add a destination, set its **Type** to **Home
   Assistant**, enter Home Assistant's address in **Server URL** (for
   example, `http://homeassistant.local:8123`) and paste the token.
4. In Home Assistant, open **Developer tools > Actions** and type
   `notify`. Your phone's action is called `notify.mobile_app_` followed by
   the phone's name. Enter it in the printer's **Notify action** in the
   **Destinations** table. Press **Send Test**.

- **Pictures** are saved in Home Assistant's media folder, under ten names
  that are used in turn, so they don't fill it. Away from home, the phone
  must be able to reach Home Assistant to show them.
- **Priority:** on Android, each priority has its own notification
  channel ("Pushraker high", for example), so you can choose a sound for
  each in Android's settings. On iPhone, high and max are time-sensitive
  notifications, and min and low arrive silently.

## Bark

[Bark ↗](https://github.com/Finb/Bark) is a free, open-source app that
shows notifications on an iPhone. It uses the developer's public server,
or a self-hosted one.

1. Install Bark on your iPhone and open it. The app shows an address such
   as `https://api.day.app/yourkey/`. The part after the server's name is
   the device key.
2. In Pushraker, add a destination, set its **Type** to **Bark** and enter
   the key in **Device key**. Leave **Server URL** empty for the public
   server. Press **Send Test**.

Bark can only show pictures that are on a public website, so notifications
arrive as text. Tapping one opens its first button's address. High and max
priority are time-sensitive notifications; min and low arrive silently.
Anyone who has your device key can send notifications to your phone, and
notifications pass through the server you use.

## Pushbullet

[Pushbullet ↗](https://www.pushbullet.com) shows notifications on a phone
and in a web browser. A free account can send 500 notifications a month;
after that, Pushbullet refuses them until the next month. Several printers
with progress notifications can reach that limit.

1. On Pushbullet's website, open **Settings > Account** and press **Create
   Access Token**.
2. In Pushraker, add a destination, set its **Type** to **Pushbullet** and
   paste the token into **Access token**. Press **Send Test**.

Pushbullet has no priorities.

## Email

Pushraker can send notifications as emails from any email account,
through the account's SMTP server (SMTP is the standard way programs
send email).

The recipients are set for each printer, in the **Channel** column of
the **Destinations** table on the printer's **General** tab. Enter up to
5 addresses, separated by commas.

| Provider | Server | Username | Password |
|---|---|---|---|
| **Gmail** | `smtp.gmail.com`, port 587, STARTTLS | Your Gmail address | An [app password ↗](https://myaccount.google.com/apppasswords), not your Google password |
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

## Webhook

A webhook destination is for your own software: home automation such as
Home Assistant, automation tools such as Node-RED and n8n, or a script
you wrote. Add a destination, set its **Type** to **Webhook**, and paste
your software's address into **Webhook URL**.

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
  `complete`, `error` and so on. A notification sent with **Send Test**
  has `test`.
- `attachments` holds the notification's picture, encoded as base64.
- Your software should answer with a status from 200 to 299. After an
  answer that may pass (408, 425, 429, or one that begins with 5),
  Pushraker [tries again](notifications.md#sending-and-retries)
  for up to 10 minutes. After any other error, such as 401 or 404,
  it doesn't, and **Pushraker errors** reports it.

To send notifications in the other direction, from your software
through Pushraker, see [Incoming notifications](incoming.md).

## Other (Apprise address)

[Apprise ↗](https://github.com/caronc/apprise) is the open-source software
Pushraker sends notifications with. Apprise can reach well over 100
services, among them Microsoft Teams, Google Chat, Zulip and WhatsApp. With
the type **Other (Apprise address)**, Pushraker can send to any of them.
Some of these services cost money or need a company's account.

1. Find your service in
   [Apprise's list of services ↗](https://appriseit.com/services/). Its
   page says how to write the service's address. For example, Zulip's
   address looks like `zulip://botname@organization/token/channel`.
2. In Pushraker, add a destination, set its **Type** to **Other (Apprise
   address)** and enter the address in **Apprise address**. Press **Send
   Test**.

⚠️ Only the text is sure to arrive, and perhaps the picture. Pushraker
adds the buttons as addresses under the text. Priorities and a channel for
each printer don't apply; anything the service can be told, such as a
priority, goes in the address itself.

- The address usually holds a password or a token, so Pushraker keeps the
  whole address as a secret.
- Some printers come with an older Apprise that has fewer services. The
  Creality Hi's is version 1.2.0. If a service is missing from the Apprise
  that is installed, the destination's tab says so, and nothing is sent to
  the destination.
- Services that show a notification on the computer Pushraker runs on (for
  example, `dbus://` and `windows://`) can't be used.

**Microsoft Teams and Google Chat** need an account that somebody pays
for. In Teams, notifications go through a Workflows webhook, and Microsoft
describes it for Teams with a Microsoft 365 subscription. Google only
offers webhooks to Google Workspace accounts for businesses. If you have
such an account, use the `workflows://` or `gchat://` address.
**WhatsApp** only lets businesses send from a program and charges for most
messages.

## Priority

Each notification has a priority, from **Min** to **Max**, set in the
notification's editor. The priority decides how insistently your phone
alerts you. Each destination treats priorities in its own way:

- **ntfy** has the same five priorities.
- **Gotify** receives them as its own priority numbers: 0, 3, 5, 8 and
  10.
- **Pushover** receives both High and Max as its high priority.
- **Telegram and Discord** deliver Min and Low silently.
- **Matrix, Home Assistant and Bark** deliver Min and Low silently too.
  Home Assistant and Bark on an iPhone deliver High and Max as
  time-sensitive notifications.
- **Slack, Mattermost and Rocket.Chat** mention whoever is set in
  **Mention (optional)** with High and Max.
- **Signal and Pushbullet** have no priorities.

## Do not disturb

Do not disturb makes one destination quieter at times that you choose,
for example at night or on a day off. Each destination has its own, in
the **Do not disturb** section of its tab; a destination without any
times is never quieter.

Press **+ Add times** and choose:

- **The days of the week.** A blue day is chosen.
- **The time of day**, from one time to another, or **All day**. When
  the second time is earlier than the first, for example from 22:00 to
  07:00, the times run into the next day, and the days chosen are the
  days on which they start: with Friday chosen, Do not disturb lasts
  from Friday 22:00 to Saturday 07:00.
- **What happens at those times:**
  - **Lower the priority by 1** sends each notification one priority
    lower, for example Default instead of High. A notification's
    template can set its own priority; that priority is then the one
    lowered. A notification at the lowest priority stays there and is
    still sent. Each service has its own priorities, so one step is the
    next priority that arrives differently on that service. On Pushover,
    High and Max both become normal priority. On Telegram, a
    notification with a sound arrives without one. On Discord, a
    notification with a mention arrives without the mention, and one
    with a sound arrives silently. Email, webhooks, Signal, Pushbullet
    and **Other** have no priority and aren't changed.
  - **Only faults and errors** sends only the notifications that report
    a problem: **Error**, **Warning**, **Klipper shutdown**, **Power
    loss recovery**, **Driver running hot**, **Chamber heating faults**,
    **Dryer faults**, connection lost and **Pushraker errors**. A custom
    notification or an incoming notification is sent only when its
    priority is Max.
  - **Disable "name"**, with the destination's name, sends nothing to
    the destination. The other two boxes can be ticked together; this
    box replaces them.

You can add several sets of times to one destination, for example one
that lowers the priority every night and one that disables the
destination on Saturdays. Where two sets overlap, both apply.

- A notification that isn't sent because of Do not disturb is never
  sent later, with a few exceptions: one repeat of
  [Repeat until dealt with](notifications.md#repeat-until-dealt-with),
  **Maintenance due**, and notifications about updates, which are sent at
  the next check for updates. [Notification history](guide.md#notification-history)
  shows it with **Not sent: Do not disturb** beside the destination.
- The times are in the printer's time zone, which is **Time zone** on
  the printer's **General** tab, and follow the clock when it changes
  for summer time.
- **Send Test** is always sent. When Do not disturb applies at that
  moment, the test's window says so.
- When a notification's template chooses its destinations, Do not
  disturb still applies to each of them.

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

- On a self-hosted ntfy server, give Pushraker its own user with
  **write-only** access, so that a leaked token can't be used to read
  your notifications.
- For email, use an app password or an SMTP key, not the password of
  your email account.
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
