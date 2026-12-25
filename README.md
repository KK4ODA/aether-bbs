# Aether BBS

Amateur radio bulletin board system for VARA FM, VARA HF, [Aether HF](https://github.com/KK4ODA/aether-hf)
and AX.25 packet, with Winlink integration, APRS, multi-user chat, and multi-tier message
delivery.

> **Formerly VARA BBS.** The program was renamed when it gained first-class support for
> Aether HF, the open-source HF modem. VARA FM and VARA HF are supported exactly as before.
> Upgrading? See [Upgrading from VARA BBS](#upgrading-from-vara-bbs).

## Screenshots

![The dashboard while N1TEST is logged in: the modem instance with its session, the stations heard, the active session and the users with their roles](docs/screenshots/bbs-dashboard.png)

*The dashboard while a user is logged in: the modem instance, the stations heard, the active
session, and the users with their roles.*

| Messages | Bulletins |
|---|---|
| ![The message list: seven messages between the sample users, the first one read](docs/screenshots/bbs-messages.png) | ![The bulletin list: four bulletins in the ALL, WX, LOCAL and DX areas, one marked urgent](docs/screenshots/bbs-bulletins.png) |

Sample data in a local test: [Aether Term](https://github.com/KK4ODA/aether-term) played the
VARA FM modem on the same PC and called the board, so nothing was transmitted. The callsigns
are placeholders. `python tools/screens.py` makes these pictures again, with Aether Term
checked out beside this repository.

## Features

### Transports
- **VARA FM** and **VARA HF** over VARA's TCP host interface
- **Aether HF**, the open-source HF modem: sessions over its VARA-compatible host interface,
  plus its control API for status, faults, signal reports, heard stations, *Update required*
  warnings, and Probe / Beacon buttons on the dashboard
  ([guide](docs/AETHER_HF.md))
- **Soundmodem / Direwolf** AX.25 packet over AGWPE (both programs provide it; KISS is not
  supported, since the BBS relies on AGWPE's AX.25 connected mode)
- One transport per instance; run several instances side by side, each on its own ports
- Per-instance PTT for VARA HF (and Aether HF in host-keyed mode): OmniRig, FLrig, Hamlib,
  CM108, or serial RTS/DTR
- HF frequency scanning through OmniRig with time-of-day filtering
- `;TRANSPORT?` query: a terminal client can ask which transport it reached

### BBS
- Interactive BBS sessions with an SQLite message store
- Bulletin board with configurable areas and inter-BBS forwarding, over TCP or on the air
  (VARA FM, VARA HF or Aether HF), with other Aether BBSs or, by MBL/RLI forwarding, with
  BPQ, XRouter, FBB and JNOS
- File storage and transfer with role-based access and virus scanning
- MHeard station log (Aether HF's heard stations are added to it)
- Aether HF stations-heard table on the dashboard, with each station's last and best SNR

### Winlink
- Winlink CMS integration via [Pat](https://getpat.io)
- On-demand CMS polling (sysop via GUI, RF users via the `WL` command)
- Per-user Winlink mail forwarding (`WLREG` with encrypted password exchange)
- Winlink passwords encrypted at rest using PBKDF2-derived keys
- Internet email for RF users: inbound IMAP/POP3 polling, outbound through Winlink

### Chat
- Sysop-to-user private chat (`CH` command)
- Multi-user chat rooms / converse mode (`CHAT` command, BPQ32-style)
- Room commands: `/WHO`, `/ROOM`, `/EXIT`

### Security
- HMAC-SHA256 challenge-response authentication (password never sent over RF)
- Plaintext auth fallback for dumb terminals (configurable)
- Role-based access control: SYSOP, TRUSTED, APPROVED, PENDING, UNKNOWN, BLOCKED
- Operational modes: restricted, open, emcomm
- Rate limiting and auto-block on auth failures
- Secrets encrypted at rest (BBS passwords, Winlink passwords, gateway credentials,
  Aether HF control tokens)

### Notifications
- Push notifications via ntfy (self-hosted, no internet required) — see
  [`tools/ntfy/README_NOTIFICATIONS.txt`](tools/ntfy/README_NOTIFICATIONS.txt)
- Pushover (iOS/Android mobile push)
- SMS via USB GSM modem (AT commands)
- Configurable event triggers (new registrations, urgent bulletins, priority messages)

### Infrastructure
- APRS-IS gateway with position beaconing, and APRS beacons on the air through Aether HF
- Internet connectivity monitoring with automatic notifications
- PyQt6 GUI with dashboard, message viewer, settings, packet monitor, and log viewer
- TOML configuration with automatic migration and corrupt-config recovery
- Self-update: asks at startup when a new release is out, then installs it and restarts

## Quick Start

The full sysop and user manual is in [`docs/MANUAL.md`](docs/MANUAL.md).

1. Download the installer for your computer from the
   [latest release](https://github.com/KK4ODA/aether-bbs/releases/latest):

   | Computer | File | How |
   |---|---|---|
   | Windows 10/11 (64-bit) | `AetherBBS-<version>-windows-setup.exe` | Run it. It installs for you alone, with no administrator prompt, unless you choose all users. |
   | Mac with Apple silicon (M1 and later) | `AetherBBS-<version>-macos.dmg` | Open it and drag **Aether BBS** into Applications. |
   | Mac with an Intel processor | `AetherBBS-<version>-macos-intel.dmg` | The same. |
   | Linux (x86-64) | `AetherBBS-<version>-linux-x86_64.tar.gz` | Unpack it in a folder you own and run `AetherBBS/AetherBBS`. `AetherBBS/install-desktop-entry.sh` adds it to your application menu. |

   No Python is needed. The installers are not code-signed yet, so the first start shows a
   warning: on Windows click **More info → Run anyway**; on a Mac open
   **System Settings → Privacy & Security** and click **Open Anyway**. Linux needs
   `libxcb-cursor0` (Debian/Ubuntu) or `xcb-util-cursor` (Fedora/Arch) for the window.
2. Install your modem: VARA FM/HF, [Aether HF](https://github.com/KK4ODA/aether-hf/releases),
   or Soundmodem/Direwolf
3. Install [Pat](https://getpat.io) if you want Winlink
4. Start Aether BBS, set your station callsign, then add an instance per modem under
   **Settings → Instances**

**From source** instead: install Python 3.11 or later, run
`pip install -r requirements.txt`, then `python main.py` (or double-click `start_bbs.bat` on
Windows).

The configuration lives at:

| OS | Path |
|---|---|
| Windows | `%APPDATA%\aether-bbs\aether_bbs.toml` |
| macOS | `~/Library/Application Support/aether-bbs/aether_bbs.toml` |
| Linux | `~/.config/aether-bbs/aether_bbs.toml` |

An installed copy keeps its messages, files and logs (`logs/aether_bbs.log`) in that same
folder; they stay there when you uninstall. Run from source, they are kept in the source
folder.

## Updating

At startup Aether BBS asks GitHub whether a newer release is out. If one is, it shows what's new
and offers **Update now**, **Remind me later** or **Skip this version**. Update now installs the
release and restarts the BBS:

- **Installed copy:** the release's installer for your computer is downloaded. On Windows it
  runs silently once the BBS has closed and then starts the new version; on Linux the new app
  folder replaces the old one and the BBS restarts; on a Mac the disk image opens for you to
  drag the new app into Applications.
- **Source ZIP:** the release is downloaded and copied over the BBS folder. Every file it
  replaces is saved first under `backups/update-v<old>-<date>/`, and if the copy fails part-way
  the old files are put back. `messages/`, `files/`, `logs/` and `backups/` are never
  overwritten, and the settings in your profile folder are not touched.
- **git clone:** the copy is fast-forwarded to the release tag. Your own edits to tracked
  files stop the update until you commit or stash them.

If the new release needs new Python packages, they are installed with pip. Settings → About &
Updates has **Check for Updates**, the startup check, a periodic check, and for a git clone a
choice of every change on `master` instead of releases only.

Versions before 1.3.0 can only update a git clone. If you installed 1.2.0 or earlier from a ZIP,
download the next release by hand once; after that it updates itself. Moving from a source copy
to an installer is a fresh install: your settings carry over, and you can copy `messages/` and
`files/` from the source folder into the profile folder above to keep them.

## Transport Configuration

Each instance has one transport. The GUI writes these for you; by hand they look like:

```toml
[[instances]]
name = "VHF"
transport = "VARA_FM"       # VARA_FM, VARA_HF, SOUNDMODEM, or AETHER_HF
enabled = true
cmd_port = 8300             # modem command port; data port is cmd_port + 1
data_port = 8301

[[instances]]
name = "HF-VARA"
transport = "VARA_HF"
cmd_port = 8310
data_port = 8311
bandwidth = 2300            # 500, 2300 or 2750
[instances.ptt]
method = "OMNIRIG"          # VOX, RTS, DTR, DTRRTS, HAMLIB, CM108, OMNIRIG, FLRIG

[[instances]]
name = "HF-Aether"
transport = "AETHER_HF"
cmd_port = 8320             # must match Aether's "External programs" port (8300 by default)
data_port = 8321
auto_start = true           # launch Aether HF if it is not running
[instances.aether]
control_port = 8515         # Aether's control API
bandwidth = 0               # 0 = Aether's own setting; or 500 / 2300

[[instances]]
name = "Packet"
transport = "SOUNDMODEM"    # uses only its AGWPE port, not cmd_port/data_port
[instances.soundmodem]
protocol = "AGWPE"
host = "127.0.0.1"
port = 8000
```

Ports must be unique across enabled instances (for a Soundmodem instance, its AGWPE
`port`).

## Bulletin forwarding

Neighbour BBSs are listed under **Settings → Forwarding**. Each one is called on its own
interval and the two exchange the bulletins the other has not seen (urgent ones first):

- **Via TCP**: over the network to the neighbour's forwarding server (host and port; enable
  this BBS's own server with *server_enabled* to be called).
- **Via RF**: called on the air through a VARA FM, VARA HF or Aether HF instance. When an RF
  neighbour calls this BBS, the session goes straight to the forwarding protocol instead of
  the user menu, so both ends must list each other. A failed call waits for the next
  interval rather than being retried every minute.

```toml
[[bbs.forwarding_neighbours]]
bbs_callsign = "W2BBB-10"
via = "RF"                  # TCP or RF
instance = "HF-Aether"      # the modem instance RF calls go through
interval_minutes = 240
areas = ["ALL", "WX"]       # empty = all areas
```

Each neighbour uses one of two protocols, both for bulletins only (personal mail is never
forwarded):

- **Aether** (`protocol = "AETHER"`, the default): Aether BBS's own plain-text `FWD` lines.
  The neighbour must also run Aether BBS.
- **MBL** (`protocol = "MBL"`): MBL/RLI ASCII forwarding with BIDs, the forwarding every
  packet BBS accepts from a partner: BPQ (LinBPQ, BPQ32), XRouter, FBB and JNOS. The two
  BBSs exchange SIDs (this one sends `[AETHER-<version>-H$]`), then offer bulletins as
  `SB <area> @ <distribution> < <from> $<BID>`, both ways. There is no compression (FBB
  B0/B1/B2): BPQ refuses uncompressed FBB from other programs, while all of them take MBL.
  The neighbour's sysop must list this BBS as a forwarding partner using MBL (BPQ: a BBS
  user with forwarding enabled; XRouter: an entry in FWD.SYS).

```toml
[[bbs.forwarding_neighbours]]
bbs_callsign = "N0BBS"
protocol = "MBL"
via = "TCP"
host = "bbs.example.org"
port = 8010                 # the neighbour's telnet port
distribution = "WW"         # the @ field of the bulletins sent
login_user = ""             # blank = this BBS's callsign without SSID
password = ""               # stored encrypted; also asked of N0BBS when it logs in here
login_command = "BBS"       # opens the mailbox after login on BPQ and XRouter
```

Over TCP this BBS logs in to the neighbour's telnet port: it answers the callsign and
password prompts, then sends *login_command* once the node goes quiet. An MBL neighbour
that calls this BBS connects to the forwarding server port, gives its callsign (prompted
`Callsign :` if it waits) and, when its entry has a password, that password. On RF no login
is needed; the station's callsign identifies it. MBL forwarding has been tested against a
scripted BPQ neighbour and between two Aether BBSs, not yet against a real BPQ, XRouter,
FBB or JNOS system.

Neighbours are identified by callsign alone: list only stations you trust.

## Aether HF

Aether HF is installed and set up on its own: its Setup tab owns the rules the station runs
under, the radio, keying and sound card. Turn on **External programs** (Setup step 5, port 8300; *Host programs* before Aether 0.3)
so the BBS can attach. The BBS then sets `MYCALL` to the BBS callsign, answers calls, and shows
Aether's state, bandwidth, dial, SNR and the rules' verdict on the instance card, with a
warning for anything that would stop it working. Aether HF stations talk only to other Aether
stations on the air; an Aether BBS must never be listed as a VARA gateway.

Full setup, keying options, remote daemons and troubleshooting: [docs/AETHER_HF.md](docs/AETHER_HF.md).

## Upgrading from VARA BBS

Nothing needs to be done by hand:

- On first start, Aether BBS copies `vara-fm-bbs/vara_fm_bbs.toml` to
  `aether-bbs/aether_bbs.toml` in the same parent folder. The old file is left where it was.
- The beacon text and welcome message are renamed only if they were still at the old
  defaults. Your ntfy topic is kept, so phones stay subscribed.
- The main log is now `logs/aether_bbs.log`; older logs stay as `vara_fm_bbs.log`.
- An Aether HF instance from the prototype era (`[instances.aether] cmd_port = 8400`) has its
  ports moved to the instance's `cmd_port`/`data_port`. Point it at the port Aether's
  *External programs* setting uses (8300 by default).
- Re-running `tools/ntfy/setup_ntfy.bat` replaces the `VARA-BBS-ntfy` task with
  `Aether-BBS-ntfy`.
- APRS-IS logins now identify the software as `AetherBBS <version>`.

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests
```

`tests/test_aether.py` runs the BBS against a fake `aetherd` (host interface and control API),
so it needs no radio or Aether installation. `tools/vara_simulator.py` simulates an RF caller
for manual testing.

## Related Projects

- [Aether HF](https://github.com/KK4ODA/aether-hf) — open-source HF data modem with a
  VARA-compatible host interface
- [Pat](https://getpat.io) — Winlink client used for CMS integration

<!-- tota-support:start -->
## Support

Aether BBS is free and stays free. It is written by KK4ODA, who also runs
[Tiles on the Air](https://tilesontheair.com), a free program for portable
operators, and both are kept going by the people who use them. If Aether BBS is
useful to you, a contribution through the
[Tiles on the Air giving page](https://tilesontheair.com/Giving) helps keep this tool and Tiles
running. Nothing is ever locked behind it, and a bug report or an on-air
report helps just as much.
<!-- tota-support:end -->

## Contributors

- **KK4ODA** (Facundo) — Author
- **Claude** (Anthropic) — Co-developer

## License

Copyright (C) 2026 KK4ODA. Released under the GNU General Public License v3.0, see [LICENSE](LICENSE). The GPL is required because the program is built on PyQt6, which is licensed under GPL v3.
