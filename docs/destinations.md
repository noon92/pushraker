[Pushraker](../README.md) › [Guide](guide.md) › Destinations

# Destinations

Where notifications go: push services, email accounts and webhooks. Add as
many as you like under **Destinations**, in any mix.

- Each has its own tab: **Type**, **Name**, and that destination's settings.
- **Send Test** on a tab tests that one.
- Every printer shares them (standalone).
- The line on the left of each: red, not set up. Otherwise a stretch for
  each printer, in name order from the top: green, some notification of
  that printer goes there; amber, none does. The line's tooltip says which
  is which.

## Which notifications go where

- **Destinations ▾** on each notification: tick where it goes. With one
  destination, it's a checkbox under its name.
- A printer's **General › Destinations**, and a destination's
  **Printers**, show how many notifications go there: **All**, **5 of 18**,
  **None**. Its menu adds the destination to all of that printer's
  notifications, or removes it from all of them.
- A new custom notification starts with the destinations that are on all
  of them.
- **Channel**, per printer: the ntfy topic and the email recipients
  (required), or another Telegram chat or Discord user (optional).
- A template can choose too: [Priority, topic, image](templates.md#priority-topic-image).

## Choosing a destination

| Destination | Setup | Who can read it |
|---|---|---|
| [ntfy](#ntfy), public server | None: pick a topic, subscribe in the app | **Anyone** who knows or guesses the topic |
| [ntfy](#ntfy-server), your own server | Self-hosted | Only you |
| [Gotify](#gotify) | Self-hosted. Text only | Only you |
| [Pushover](#pushover) | An account and the app (one-time purchase after a 30-day trial) | Only you |
| [Telegram](#telegram) | A bot of your own, made in a minute | You, or a group you choose |
| [Discord](#discord), direct message | A bot of your own | You |
| [Discord](#discord), server channel | A webhook for the channel | Everyone in the channel |
| [Email](#email) | Any email account (SMTP) | The addresses you enter |
| [Webhook](#webhook) | A URL of yours | Your own software |

<img width="340" alt="Print complete in the ntfy app, with the snapshot taken before the printer parks" src="screenshots/ntfy-complete.png" /><br>
<sub>Print complete, in ntfy</sub>

## ntfy

1. Add a destination of type **ntfy**.
2. **Server URL:** your server (e.g. `http://192.168.1.10:8080`), or
   **Use public server** for ntfy.sh.
3. **Topic:** each printer's, under its **General › Destinations**.
4. On your own server, choose **Authentication**: none, an access token
   (`tk_...`), or username and password.
5. Subscribe to the topic in the
   [ntfy app ↗](https://docs.ntfy.sh/subscribe/phone/).

⚠️ **The public server is public.** Anyone with the topic name can read
your notifications, pictures and file names included. Use it for testing,
with a long topic (under 16 characters is refused).
For everyday use, [a self-hosted server](#ntfy-server).

**Pictures on your own server** need attachments turned on: `base-url`
and `attachment-cache-dir` in its `server.yml` ([below](#ntfy-server)).

### ntfy server

Runs anywhere Docker runs. The printer and your phone both need to reach
it.

1. A folder (e.g. `ntfy/`) with this `docker-compose.yml`:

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

2. `etc/server.yml`:

   ```yaml
   base-url: "http://192.168.1.10:8080"   # your ntfy server's address
   cache-file: "/var/cache/ntfy/cache.db"
   auth-file: "/var/cache/ntfy/user.db"
   auth-default-access: "deny-all"        # no reading or writing without a login
   attachment-cache-dir: "/var/cache/ntfy/attachments"
   # upstream-base-url: "https://ntfy.sh" # iPhone: see step 7
   ```

   Behind a reverse proxy: `base-url` is the public HTTPS address, plus
   `behind-proxy: true`.

3. `docker compose up -d`

4. A user and a token for the printer:

   ```
   docker exec -it ntfy ntfy user add --role=admin you
   docker exec -it ntfy ntfy token add you
   ```

   The second prints the token (`tk_...`). Safer: a printer account that
   can only post, with `ntfy user add printer`,
   `ntfy access printer u1 write-only` and `ntfy token add printer`.

5. On the settings page: on the destination's tab, Server URL
   `http://192.168.1.10:8080`, Authentication **Access token**, paste the
   token. On the printer's **General › Destinations**, its **Channel**
   (the topic): `u1`. **Send Test**.

6. On your phone: add your server in the ntfy app (Settings > Manage
   users) and subscribe to the topic. Android: turn on *instant delivery*
   for it.

7. **iPhone:** add `upstream-base-url: "https://ntfy.sh"` to `server.yml`
   and restart the server, or notifications arrive silently. `base-url`
   must be exactly the address you added in the app. ntfy.sh only gets the
   message's ID, never the message.
   ([ntfy's docs ↗](https://docs.ntfy.sh/config/#ios-instant-notifications))

**Away from home:** [Tailscale ↗](https://tailscale.com/), or a reverse
proxy with HTTPS (Caddy, nginx, Cloudflare Tunnel).

## Gotify

1. In Gotify's web UI: **Apps > Create Application**. Copy the app token.
2. Add a destination of type **Gotify**: the **Server URL** and the token.

⚠️ Gotify can't carry pictures: text only.

### Gotify server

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

`docker compose up -d`, then sign in at `http://<server>:8081` as `admin`
and change the password. The Gotify app is Android only.

## Pushover

Add a destination of type **Pushover**: your **User key** and an
**Application API token** from [pushover.net ↗](https://pushover.net),
and optionally a device name.

## Telegram

1. In Telegram, open [@BotFather ↗](https://t.me/BotFather) and send
   `/newbot`. Choose a name and a username ending in `bot`.
2. Paste the **token** it replies with into **Bot token**.
3. Open your new bot and press **Start**.
4. Click **Send Test**: the chat is found from your Start message. (A
   printer's **Channel**, under **General › Destinations**, can name
   another chat.)

**A group instead:** add the bot to the group, send a message there, then
**Save & Apply** with the printer's **Channel** empty.

## Discord

Both ways need a server your bot or webhook lives in. An empty one you
create for this works.

**Direct message**

1. In the [Discord Developer Portal ↗](https://discord.com/developers/applications):
   **New Application**.
2. **Bot > Reset Token > Copy**. Paste it into **Bot token**.
3. **Save & Apply**. If the bot isn't in a server yet, the error has a
   link: open it, pick your server, **Authorize**, and save again.
4. Messages go to you. (A printer's **Channel**, under **General ›
   Destinations**, can name another user.)

Bot can't message you? The server must allow direct messages from its
members (server name > **Privacy Settings**).

**Server channel**

1. **Edit Channel > Integrations > Webhooks > New Webhook**.
2. **Copy Webhook URL** and paste it into **Webhook URL**.
3. Optional: a **Mention** for high and max priority (your user ID,
   `role:` and a role ID, `everyone` or `here`).

**Priority:** shown only as the side stripe's colour: blue for low, red
for high, none for default.

## Email

Any email account works, through its SMTP server. The recipients are each
printer's, under its **General › Destinations**: up to 5 addresses,
separated by commas.

Emails come in two kinds of thread. A print's own: everything from
Print started to Print complete or cancelled, and Bed cooled. And one
general thread for each printer: everything else, the system
notifications and filament dryers included, even during a print.

<img width="520" alt="Not enough filament, by email, with the spools the printer would refill from" src="screenshots/email-not-enough-filament.png" /><br>
<sub>Not enough filament, by email</sub>

| Provider | Server | Username | Password |
|---|---|---|---|
| **Gmail** | `smtp.gmail.com:587`, STARTTLS | Your Gmail address | An [app password ↗](https://myaccount.google.com/apppasswords), not your Google password |
| **Brevo** (has a free plan) | `smtp-relay.brevo.com:587`, STARTTLS | Your SMTP login (`…@smtp-brevo.com`) | An [SMTP key ↗](https://app.brevo.com/settings/keys/smtp) |
| **Other** | Your provider's; usually port 587 (STARTTLS) or 465 (SSL/TLS) | | |

- **Brevo** rejects unknown IP addresses (`525 Unauthorized IP address`)
  when its IP blocking is on: allow yours, or turn it off, under
  [Authorised IPs ↗](https://app.brevo.com/security/authorised_ips).
- Emails about one print job stay in one conversation.

## Webhook

For Home Assistant, Node-RED, n8n or your own scripts. Add a destination
of type **Webhook** and paste the URL. The webhook gets the notifications
ticked for it, each as a POST with JSON:

```json
{
  "version": "1.0",
  "title": "✅ U1 complete",
  "message": "Benchy\nPrint time: 1h 12m",
  "type": "success",
  "event": "complete",
  "printer": "U1",
  "web_ui": "http://u1/",
  "live_camera": "http://u1/webcam/webrtc",
  "attachments": [{"filename": "snapshot.jpg", "mimetype": "image/jpeg", "base64": "..."}]
}
```

- `type`: `info`, `success`, `warning` or `failure`.
- `event`: the notification (`started`, `paused`, `complete`, `error`, ...;
  `test` for Send Test).

To send notifications **into** Pushraker: [Incoming](incoming.md).

## Priority

**Min** to **Max**, set per notification.

- **Gotify:** its priorities 0, 3, 5, 8 and 10.
- **Pushover:** High and Max are both its high priority.
- **Telegram, Discord:** Min and Low arrive silently.

## Status card

Discord and email also show the printer's state under the text: status,
temperatures (the chamber's too, when the print heats it), progress,
print time, ETA, layer and file.

- On for every notification. Turn it off for one under **Status card** in
  its editor.
- The text then leaves out what the card shows.

## Keeping it safe

- Give the printer its own ntfy user with **write-only** access.
- For email, use an app password or SMTP key, not your account password.
- A leaked bot token or webhook URL lets anyone post as it: reset it.
- Tokens and passwords are kept in `pushraker.secrets`, never in
  `pushraker.conf` or a backup, and the page never shows them again.
- Anyone who can open the settings page can change where notifications
  go. On an untrusted network, turn on Moonraker's authorization (U1:
  **Web Authentication** under **Settings > Remote Access**).
