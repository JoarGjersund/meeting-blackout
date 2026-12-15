# Meeting Blackout

Never miss a meeting again. One minute before each meeting in your calendar, **every monitor goes black** with a big reminder.

- Press **Esc** or click **Discard** to dismiss it.
- Click **Join meeting** (shown for Teams, Zoom, Meet and Webex links) to open the link and dismiss it.
- If you do nothing, the blackout **disappears when the meeting ends**.
- Starts automatically at login, and runs quietly with a tray icon.

It reads your calendar from an **iCalendar (ICS) link**, such as a published Outlook calendar, so it needs no Microsoft sign-in, app registration or admin approval. Any other calendar that offers an ICS link (Google, Nextcloud, Fastmail…) works too.

Tested on Ubuntu 24.04 with KDE Plasma on X11.

## Install (Ubuntu 24.04+ / Debian 13+)

Download the `.deb` from the [latest release](../../releases/latest), then:

```bash
sudo apt install ./meeting-blackout_*_all.deb
```

`apt` pulls in the dependencies (PyQt6, icalendar and others) from the Ubuntu or Debian archive. The package installs:

- `/usr/bin/meeting-blackout`
- an autostart entry for every user (`/etc/xdg/autostart/`) and an app-menu entry
- system-wide defaults in `/etc/meeting-blackout/config.toml`

Then **log out and back in**, or start *Meeting Blackout* from the app menu. On first run it asks for your calendar link.

### Start at login

The app starts automatically when you log in. To turn that off (or back on), use the tray menu's **Start automatically at login** checkbox, or:

```bash
meeting-blackout autostart off     # on | off | status
```

The setting is per user. It's stored as a standard XDG override in `~/.config/autostart/`, so it survives package updates and doesn't affect other users. The app needs your desktop session to draw on the screens, so it starts at login, not at boot.

### Updating

The app checks GitHub for new releases at login and every 6 hours. When there is one, you get a notification, and the tray menu shows **Install update X.Y.Z…**. Clicking it:

1. downloads the new `.deb` and checks it against the release's `SHA256SUMS`;
2. installs it with `pkexec apt-get`, which shows your desktop's normal password prompt;
3. restarts the app on the new version. If a reminder is on screen, it waits until the reminder closes.

You can also use **Check for updates** in the tray, or run `meeting-blackout update` (`--check` only reports). Set `check_updates = false` in `/etc/meeting-blackout/config.toml` to turn off the automatic checks, for example if IT manages updates.

Uninstall with `sudo apt remove meeting-blackout`.

### Without the .deb

On other distributions, or without root, use the source bundle from the release (or a clone of this repo) and run:

```bash
./install.sh     # per-user virtualenv + autostart; ./uninstall.sh to remove
```

## Get your calendar's ICS link (Outlook / Microsoft 365)

1. Open [Outlook on the web](https://outlook.office.com) and go to **Settings (⚙) → Calendar → Shared calendars**.
2. Under **Publish a calendar**, pick your calendar and **Can view all details**. Then click **Publish**.
3. Copy the **ICS** link (not the HTML one).
4. Paste it into the dialog the app shows, or use the tray icon → **Set calendar URL…**. From a terminal:

   ```bash
   meeting-blackout set-url 'https://outlook.office365.com/owa/calendar/…/calendar.ics'
   ```

Things to know:

- **The link is a secret.** Anyone who has it can read your calendar. The app stores it in `~/.config/meeting-blackout/config.toml` with mode 600. If it leaks, click **Reset links** on the same Outlook page.
- **Outlook updates the published feed with a delay**, usually a few minutes but sometimes longer. A meeting booked right before it starts may be missed.
- **Some organisations turn calendar publishing off.** If the Publish section is missing, ask IT.
- **What gets skipped:** cancelled meetings, all-day events, and entries shown as *Free*, *Working elsewhere* or *Away* (out of office). Tentative invites are kept. Meetings that start at the same time share one blackout. Outlook's feed doesn't include your RSVP, so meetings you declined still show up unless you removed them from your calendar.

## Usage

| Command | What it does |
|---|---|
| `meeting-blackout` | Run the background app (with tray icon) |
| `meeting-blackout set-url URL [--force]` | Check and save the ICS link |
| `meeting-blackout list [--hours N]` | Print upcoming meetings |
| `meeting-blackout update [--check]` | Install the latest release (`.deb` installs) |
| `meeting-blackout autostart [on\|off\|status]` | Start at login, or not |
| `meeting-blackout test-overlay [SECONDS] [--join]` | Show the blackout for a fake meeting |

Tray menu: *Set calendar URL…*, *Refresh calendar now*, *Test overlay*, *Test break reminder*, *Test lunch reminder*, *Start automatically at login*, *Lunch reminder* and *Break reminder* (checkboxes), *Check for updates*, *Install update…* (when one is available), *Quit*.

## How it works

- Downloads the ICS feed every 5 minutes, and again after the laptop wakes from sleep. Recurring meetings, moved occurrences, excluded dates and Outlook's Windows time-zone names are all handled.
- Each meeting occurrence triggers once. After you dismiss it, or it ends, it won't come back, even after a restart.
- If the app starts (or the laptop wakes) more than 5 minutes into a meeting, it won't black out the screen.
- Only one copy runs per user session.

### Lunch and break reminders

Turn each on or off with its checkbox in the tray menu; the choice is saved to your config file.

- **Lunch reminder** (on by default): once a day at `lunch_time` (11:30), the same full-screen card as the break reminder below, saying it's time for lunch. If the computer was asleep or off then, you still get it up to 15 minutes late, but not after that.
- **Break reminder** (off by default): every `break_minutes` (60), all screens go black, like for a meeting, with a random picture of a cute baby animal and a motivational quote. Press **Esc** or click **Back to work** to close it; it also lifts by itself after 5 minutes. The picture is a Creative Commons photo found through [Openverse](https://openverse.org) (only photos tagged as both cute and a baby animal are used, and the photographer is credited under it) and the quote from [ZenQuotes](https://zenquotes.io/), fetched when the reminder is due; whatever can't be loaded is left out. A break reminder never covers a meeting reminder.

## Configuration

Settings are read from `/etc/meeting-blackout/config.toml` (system defaults), then `~/.config/meeting-blackout/config.toml` (per user, wins):

| Key | Default | Meaning |
|---|---|---|
| `ics_url` | `""` | ICS link, or a list of links for several calendars |
| `lead_seconds` | `60` | Seconds before the start to black out the screens |
| `poll_minutes` | `5` | How often to download the feed |
| `max_late_minutes` | `5` | Don't trigger for meetings that started longer ago than this |
| `check_updates` | `true` | Check GitHub for new versions |
| `lunch_reminder` | `true` | Show the full-screen lunch card at `lunch_time` |
| `lunch_time` | `"11:30"` | When to show the lunch card (24-hour `HH:MM`, local time) |
| `break_reminder` | `false` | Show a notification every `break_minutes` |
| `break_minutes` | `60` | Minutes between break notifications |

The log file is `~/.local/state/meeting-blackout/meeting-blackout.log`.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[test]"
QT_QPA_PLATFORM=offscreen .venv/bin/pytest
packaging/build-deb.sh           # -> dist/meeting-blackout_<version>_all.deb
```

**Releasing:** bump `version` in `pyproject.toml` and `meeting_blackout/__init__.py`, then push a tag such as `v0.2.0`. The Release workflow runs the tests (including installing the `.deb` on Ubuntu 24.04) and publishes a GitHub release with the `.deb`, wheel, sdist, source bundle and `SHA256SUMS`.

## License

MIT
