# Meeting Blackout

Never miss a meeting again. One minute before each meeting in your Microsoft 365 / Outlook calendar, **every monitor goes black** with a big reminder.

- Press **Esc** or click **Discard** to dismiss it.
- Click **Join meeting** (shown for Teams and other online meetings) to open the link and dismiss it.
- If you do nothing, the blackout **disappears when the meeting ends**.
- Starts automatically at login, and runs quietly with a tray icon.

Tested on Linux (KDE Plasma on X11). It uses Qt (PySide6), so it should also work on other X11 desktops.

## How it works

- Signs in with your Microsoft 365 account through MSAL (browser login, one time only). The token is cached in `~/.config/meeting-blackout/token_cache.bin` (mode 600) and refreshed silently.
- Reads the next 24 hours of your calendar from Microsoft Graph (`/me/calendarView`, read-only `Calendars.Read`) every 5 minutes, and again after the laptop wakes from sleep.
- Skips the following events: all-day, cancelled, declined, and marked as *Free*.
- Each meeting triggers once. After you dismiss it, or it ends, it won't come back, even after a restart.
- If the app starts (or the laptop wakes) more than 5 minutes into a meeting, it won't black out the screen.

## Install

Download `meeting-blackout-<version>-install.tar.gz` from the latest [GitHub release](../../releases/latest), then:

```bash
tar xzf meeting-blackout-*-install.tar.gz
cd meeting-blackout-*/
./install.sh
```

You can also clone the repo and run `./install.sh` there. Re-run `install.sh` from a newer release to upgrade.

This creates a virtualenv in `~/.local/share/meeting-blackout`, adds `~/.local/bin/meeting-blackout`, and installs an XDG autostart entry (`~/.config/autostart/meeting-blackout.desktop`).

### Register the app (one time, about 2 minutes)

Microsoft requires every app that reads your calendar to have a *client ID*. To create one:

1. Go to <https://entra.microsoft.com>, then **Applications → App registrations → New registration**.
   - Name: `Meeting Blackout`
   - Supported account types: *Accounts in any organizational directory* (or *this directory only*)
   - Redirect URI: platform **Public client/native (mobile & desktop)**, URI `http://localhost`
2. Under **Authentication → Advanced settings**, set **Allow public client flows** to **Yes**.
3. Under **API permissions**, check that **Microsoft Graph → Delegated → Calendars.Read** is listed. Add it if it isn't. `User.Read` is there by default.
4. Copy the **Application (client) ID** from the Overview page into `~/.config/meeting-blackout/config.toml`:

   ```toml
   client_id = "00000000-0000-0000-0000-000000000000"
   tenant = "organizations"
   ```

If your organization blocks user consent, the sign-in page will say *"Need admin approval"*. An admin then has to grant consent for `Calendars.Read` once.

### Sign in and start

```bash
meeting-blackout login            # opens the browser
meeting-blackout list             # check: prints your upcoming meetings
meeting-blackout &                # start now (it also starts at every login)
```

Without a usable browser on the machine, run `meeting-blackout login --device-code`.

## Usage

| Command | What it does |
|---|---|
| `meeting-blackout` | Run the background app (with tray icon) |
| `meeting-blackout login [--device-code]` | Sign in to Microsoft 365 |
| `meeting-blackout logout` | Forget the cached sign-in |
| `meeting-blackout list [--hours N]` | Print upcoming meetings |
| `meeting-blackout test-overlay [SECONDS] [--join]` | Show the blackout for a fake meeting |

## Configuration

Settings live in `~/.config/meeting-blackout/config.toml`:

| Key | Default | Meaning |
|---|---|---|
| `client_id` | `""` | Entra app registration client ID |
| `tenant` | `"organizations"` | Tenant ID or domain, or `organizations` |
| `lead_seconds` | `60` | Seconds before the start to black out the screens |
| `poll_minutes` | `5` | Calendar refresh interval |
| `max_late_minutes` | `5` | Don't trigger for meetings that started longer ago than this |

The log file is `~/.local/state/meeting-blackout/meeting-blackout.log`.

## Uninstall

```bash
./uninstall.sh
rm -rf ~/.config/meeting-blackout ~/.local/state/meeting-blackout   # optional
```

## License

MIT
