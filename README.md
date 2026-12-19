# KlipperScreen AFC Touch

A simplified, easy-to-read **KlipperScreen** UI addon for [AFC (Automated Filament Control)](https://github.com/ArmoredTurtle/AFC-Klipper-Add-On) systems (BoxTurtle, NightOwl, HTLF, etc.).

Built for **small touchscreens** (4.3"–5" and up, landscape or portrait) with oversized buttons, automatic layout scaling, native KlipperScreen themes, and built-in **Spoolman** integration.

**[▶ Try the Live Interactive Preview](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/)** &nbsp;·&nbsp; No printer needed

[Screenshots](#screenshots) · [Features](#features) · [Install](#install) · [Usage](#usage) · [Config & Backups](#config--backups) · [Update & Uninstall](#update--uninstall) · [Troubleshooting](#troubleshooting)

![AFC Touch Lanes overview on 800x480](docs/screenshots/overview-800x480-ams.png)

---

## Screenshots

### Main Layouts

| Lanes — 4 vertical bays (`800×480`) | Grid — 2×2 layout (`800×480`, `16pt`) |
|---|---|
| ![Lanes overview 800x480](docs/screenshots/overview-800x480-ams.png) | ![Grid overview 800x480](docs/screenshots/overview-800x480-grid.png) |

| Compact screen (`480×272`) | 8-lane pager + Z-Bolt theme (`800×480`) |
|---|---|
| ![Overview 480x272](docs/screenshots/overview-480x272.png) | ![8 lanes Z-Bolt 800x480](docs/screenshots/overview-800x480-zbolt.png) |

### Virtual Bypass

| AFC unloaded (`480×272`, 8 lanes) | Bypass active (`480×272`, 8 lanes) |
|---|---|
| ![Unloaded AFC overview with the branching arrow beside Prep](docs/screenshots/unloaded-480x272.png) | ![Bypass active with dimmed lanes and the Edit spools button](docs/screenshots/bypass-480x272.png) |

[Try the switch in the simulator](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/preview/?w=480&h=272&lanes=8&scenario=unloaded) or see [how to feed filament manually and return to AFC](#manual-feed-with-virtual-bypass).

### Lane Controls, Settings & Themes

| Lane actions with toolhead/spool icons (`480×400`) | Font size, layout and contrast settings (`800×480`) |
|---|---|
| ![Lane detail 480x400](docs/screenshots/lane-detail-480x400.png) | ![Display settings 800x480](docs/screenshots/settings-800x480.png) |

| High Contrast + `14pt` (`480×272`) | Error state — Light theme (`480×400`) |
|---|---|
| ![High contrast 480x272](docs/screenshots/high-contrast-480x272.png) | ![Error state light theme 480x400](docs/screenshots/error-480x400-light.png) |

### Spoolman & Filament Editing

| Spoolman picker (`480×272`) | New spool brand and material selection (`800×480`) |
|---|---|
| ![Spoolman picker 480x272](docs/screenshots/spoolman-480x272.png) | ![New spool creator 800x480](docs/screenshots/new-spool-800x480.png) |

| Edit material and color (`480×400`) | Portrait mode (`480×800`) |
|---|---|
| ![Edit lane 480x400](docs/screenshots/edit-480x400.png) | <img src="docs/screenshots/overview-480x800-portrait.png" alt="Portrait mode 480x800" width="260" /> |

---

## Features

**Display & Accessibility**
- **Lanes & Grid layouts**: Switch between **Auto**, **Lanes** (4 vertical AMS-style bays with raised spool icons and stacked material/weight so names like `ASA-CF` don't cut off), and **Grid** (`2×2` cards) right from `⚙` Settings.
- **Smart font-size cap**: Choose **12pt / 14pt / 16pt / 18pt** — AFC Touch automatically caps the maximum size that fits your display and layout so nothing clips off the bottom of the screen.
- **Low-vision friendly**: Minimum `14px` text everywhere, **High Contrast** mode, plain-language color names (`White`, `Red`, etc.), and shape + color status badges:
  - `✓ LOADED` (green) · `→ UP NEXT` (dark teal) · `● READY` (blue) · `– EMPTY` (grey) · `⚠ ERROR` (red) · `… BUSY` (cyan)
- **Native KlipperScreen theming**: Inherits `material-dark`, `material-darker`, `z-bolt`, `material-light`, etc., verified to pass WCAG AA (≥ 4.5:1 contrast).
- **Responsive from tiny to HD**: Adapts cleanly from `320×240`, `480×272`, `480×400`, bar (`800×320`), square (`480×480`, `720×720`), standard (`800×480`, `1024×600`), and portrait (`480×800`) up to `1920×1080`. Hides the page switcher when you have 4 or fewer lanes.

**Spools & Filament**
- **[Virtual bypass](#manual-feed-with-virtual-bypass)** lets you feed filament directly to the hotend. You can still edit spools while the lane controls are locked.
- **AMS-style spool graphics**: 3D-shaded standing spools with PTFE feed collar/LED dot, fill height matching remaining weight, dashed empty bays, and optional feed animations (**Slide Animations**: `Off` / `Auto` / `On`).
- **One-tap Spoolman picker**: Filter by material (`All`, `Recent`, `PLA`, `PETG`, `ABS`, `ASA`, `TPU`, …) with matching spools sorted first.
- **New Spool creator & auto-prompt**: Inserting filament into an empty lane opens the picker automatically so you can assign a Spoolman spool or create a new one (Brand, Material including filled/engineering options, Color, Weight, and editable default Extruder/Bed temps) and optionally sync it to Spoolman.
- **Works without Spoolman**: Edit material, color, **Runout Backup (Infinite Spool)**, and **Extruder / Bed temps** (`− 5°` / `+ 5°` steppers) directly on the touchscreen with no keyboard required.
- **Browser-editable config (`/config/AFC_Touch/`)**: Manage `brands.csv`, `materials.csv`, `colors.csv`, and `settings.cfg` directly in **Fluidd / Mainsail**.

**Safety & Reliability**
- **Two-tap confirmation** applies to **Unload**, **Reset**, and **Eject Spool** on the overview and lane screens. Tap the same action for the same lane again within 4 seconds. Changing lanes or leaving the page cancels confirmation.
- **Print safety lock** blocks manual actions during printing, while AFC is busy, and while waiting for current printer status. A failed poll or a gap of more than 6 seconds without a fresh poll locks the controls until status returns.
- **Quick refresh (`↻`)**: Re-syncs loaded spools and refreshes the Moonraker/Spoolman connection from the header bar.

---

## Requirements

- [Klipper](https://www.klipper3d.org/) + [Moonraker](https://moonraker.readthedocs.io/)
- [AFC-Klipper-Add-On](https://github.com/ArmoredTurtle/AFC-Klipper-Add-On)
- [KlipperScreen](https://klipperscreen.readthedocs.io/) (GTK3)
- *(Optional)* [Spoolman](https://github.com/Donkie/Spoolman) configured in `moonraker.conf`

> **Creality K1 / K1 Max note:** This addon requires **KlipperScreen** (Python/GTK3), such as an external touchscreen or X11/Wayland KlipperScreen setup. Stock rooted K1 firmware running Guppy Screen uses LVGL/C++ rather than KlipperScreen.

---

## Install

SSH into your Klipper host as your normal user (**do not run with `sudo`**):

```bash
cd ~
git clone https://github.com/MysteriousRSA/KlipperScreen-AFC-Touch.git
cd KlipperScreen-AFC-Touch
chmod +x scripts/install.sh scripts/uninstall.sh
./scripts/install.sh
```

### What `install.sh` does
1. Checks for the official ArmoredTurtle `AFC-Klipper-Screen-Add-On` **before** changing anything and prompts you to back it up and remove it *(answering No aborts cleanly)*.
2. Verifies the previous add-on backup before removing it and records the files AFC Touch manages in `~/printer_data/config/AFC_Touch/unmodified_backups/`. Installation stops if copying or verification fails.
3. Symlinks the panel (`panels/afc_lite.py`), helper package (`ks_includes/afc_lite`), icon (`afc-lite.svg`), and menu config (`afc_lite_menu.conf`).
4. Adds the Moonraker `update_manager` include (`moonraker_afc_touch.conf`) if `moonraker.conf` exists.
5. Creates editable preset files in `~/printer_data/config/AFC_Touch/` (`brands.csv`, `materials.csv`, `colors.csv`, `settings.cfg`).
6. Restarts `KlipperScreen.service`.

<details>
<summary><strong>Custom install paths & non-interactive flag</strong></summary>

If KlipperScreen or your printer config lives in a custom folder:
```bash
KLIPPERSCREEN_DIR=/path/to/KlipperScreen PRINTER_CONFIG_DIR=/path/to/config ./scripts/install.sh
```

To automatically back up and remove the official ArmoredTurtle add-on without prompting:
```bash
./scripts/install.sh --remove-official
```
</details>

---

## Usage

| Screen | What you can do |
|---|---|
| **Main Menu** | Tap **AFC** (available both when idle and while printing). |
| **Overview** | Check the active lane, material, **→ UP NEXT** lane and remaining weight. The header has **Bypass** when supported, **Unload** / **Prep** / **Reset**, **↻ Refresh** and **⚙ Settings**. Use `◀ 1/2 ▶` to change pages. On compact screens, tap **1/2 ▶** to advance and **2/2 ▶** to wrap back to the first page. |
| **Lane Screen** | Tap any lane for **Load to Toolhead** (`CHANGE_TOOL`), **Unload Toolhead** (`TOOL_UNLOAD`), **Eject Spool** (`LANE_UNLOAD`, two-tap), **Edit Color / Material**, or **Change / Assign Spool**. |
| **Insert Auto-Prompt** | Inserting filament into an empty lane opens the Spoolman picker automatically *(toggleable in `⚙` Settings)*. Tap **+ New Spool** to create a spool and optionally sync it to Spoolman, or **Clear** to remove spool data. |

### Manual feed with virtual bypass

1. With the printer idle and the AFC path clear, tap the **branching arrow** next to **Prep**. If a lane is loaded, the arrow stays disabled next to **Unload**. Unloading is a separate action. In high contrast, disabled buttons have a dashed outline.
2. Wait for **Bypass On** and the **BYPASS ACTIVE** banner before feeding filament by hand. The switch alone cannot tell whether you have inserted or removed filament.
3. To edit inventory, tap **Edit spools** on the banner, then select a lane. On small screens, **Edit Details** opens the color and material editor. The banner stays hidden until you reopen the AFC panel or re-enable bypass. Spool edits remain available when idle. Lane motion and preheat stay locked.
4. Remove the manual filament first. Tap the **branching arrow** again, then **Use AFC** within four seconds. Wait for **Prep** to return before using the lanes again.

The button changes only the same virtual switch you see in Fluidd. It sends [`SET_FILAMENT_SENSOR SENSOR=virtual_bypass ENABLE=1` or `ENABLE=0`](https://www.klipper3d.org/G-Codes.html#filament_switch_sensor). It never moves filament, runs Prep, or heats the printer. A physical bypass sensor is read-only. The toggle is hidden when the printer has no virtual switch.

While the arrow shows **…**, the panel checks that [Klipper’s switch status](https://www.klipper3d.org/Status_Reference.html#filament_switch_sensor) and [AFC’s bypass state](https://github.com/AFCProject/AFC-Klipper-Add-On/blob/main/extras/AFC.py) agree. If a change is unconfirmed or status is unavailable, check the filament path and tap **↻** to refresh before retrying. The panel never retries the switch command automatically.

### Lane controls and inventory

- Unload the toolhead before ejecting a loaded spool. If you insert filament while AFC is busy, the picker waits for AFC to become idle and checks that the filament is still present.
- **Clear** asks AFC to remove the spool ID, material, color, weight and temperatures. It is unavailable when the lane uses `remember_spool`. The panel waits for the lane to report the change. If a change is unconfirmed, refresh before retrying.
- **Save & Sync** creates a spool in Spoolman. If the connection times out, check inventory before retrying. If the target lane or printer changes, the panel leaves the new spool in inventory for manual assignment.
- New Spool preserves custom materials and weights. If the material cannot be sent to AFC or the weight is outside 1–10,000 g, select a valid value before saving. Zero remaining weight stays zero during synchronization.
- Manual preheat is capped at 320°C for the nozzle and 160°C for the bed. The button shows the command target. Stored filament temperatures can be higher.

---

## Config & Backups

All user presets and preferences live in `~/printer_data/config/AFC_Touch/` (**`/config/AFC_Touch/`** in Fluidd and Mainsail) so they are included in your Klipper backups. Edits take effect the next time you open AFC Touch — no restart needed.

| File | Format | Purpose |
|---|---|---|
| `brands.csv` | `brand` | Filament brands (updated automatically by **+ Add Brand** on screen) |
| `materials.csv` | `material,extruder_temp,bed_temp` | Materials and default extruder / bed temperatures (`°C`) |
| `colors.csv` | `name,hex` | Named color swatches (e.g., `Matte Charcoal,#2E2E2E`) |
| `settings.cfg` | `[afc_touch]` INI | Font size, layout mode, contrast, animations, and recent lists |

> **Reset any file to defaults:** Delete it from `/config/AFC_Touch/` and reopen AFC Touch — it regenerates automatically. Lines starting with `#` are ignored in CSV files.

### `settings.cfg` Options (`[afc_touch]`)

| Parameter | Values | Default | Description |
|---|---|---|---|
| `font_size` | `12`, `14`, `16`, `18` *(pt)* | `12` | Preferred font size (auto-capped if larger than the current screen/layout allows; legacy `text_scale` `%` auto-migrates) |
| `layout_mode` | `auto`, `vertical`, `grid` | `auto` | Overview layout (**Auto**, **Lanes**, or **Grid**; `lanes` also accepted as an alias for `vertical`) |
| `high_contrast` | `true` / `false` | `false` | Pure black/white high-contrast accessibility palette |
| `animations` | `off`, `auto`, `on` | `off` | Slide transitions & spool feed motion (`auto` follows GTK `gtk-enable-animations`) |
| `auto_prompt_insert` | `true` / `false` | `true` | Auto-open picker when filament is inserted into an empty lane |
| `last_page` | Integer `>= 0` | `0` | Last viewed lane page (for >4 lanes) |
| `spool_filter` | `ALL`, `RECENT`, or material | `ALL` | Active filter chip in the Spoolman picker |
| `recent_spools` | Up to 6 spool IDs | *(empty)* | Recently assigned Spoolman spool IDs |
| `recent_brands` | Up to 12 names | *(empty)* | Recent brands pinned to the top of the **Brand** grid |
| `custom_brands` | Up to 32 names | *(empty)* | Legacy/fallback custom brands (synced with `brands.csv`) |
| `recent_materials` | Up to 12 names | *(empty)* | Recent materials pinned to the top of the **Material** grid |

<details>
<summary><strong>Example CSV & <code>settings.cfg</code> files</strong></summary>

`brands.csv`:
```csv
brand
Generic
Bambu
Polymaker
```

Material names in `materials.csv` support 1–16 ASCII letters, digits, underscores, periods, plus signs or hyphens. Use `PLA-SILK` for a name with a space. The reader skips unsupported names and logs a warning. The stored extruder range is 150–450°C and the bed range is 0–160°C.
```csv
material,extruder_temp,bed_temp
PLA,210,60
PETG,240,80
ASA-CF,270,100
```

`colors.csv` *(`#RRGGBB` or `RRGGBB`, label up to 24 chars)*:
```csv
name,hex
White,#FFFFFF
Black,#1A1A1A
Matte Charcoal,#2E2E2E
```

`settings.cfg`:
```ini
[afc_touch]
font_size = 14
high_contrast = false
animations = off
layout_mode = auto
auto_prompt_insert = true
last_page = 0
spool_filter = ALL
recent_spools = 4, 3, 2
recent_brands = Polymaker, Bambu, eSUN
custom_brands =
recent_materials = ASA-CF, PETG, PLA
```
</details>

---

## Update & Uninstall

### Update
Use **Update Manager** in Mainsail / Fluidd (added automatically by `install.sh`), or update via SSH:

```bash
cd ~/KlipperScreen-AFC-Touch
git pull
sudo systemctl restart KlipperScreen.service
```

<details>
<summary><strong>Manual Moonraker <code>update_manager</code> snippet</strong></summary>

If you prefer not to use `[include moonraker_afc_touch.conf]`, paste this into `~/printer_data/config/moonraker.conf` and restart Moonraker:

```ini
[update_manager afc_touch]
type: git_repo
path: ~/KlipperScreen-AFC-Touch
origin: https://github.com/MysteriousRSA/KlipperScreen-AFC-Touch.git
primary_branch: main
is_system_service: False
info_tags:
  desc=KlipperScreen AFC Touch UI addon
```
</details>

### Uninstall
```bash
cd ~/KlipperScreen-AFC-Touch
./scripts/uninstall.sh
```

Uninstalling saves a backup under `~/printer_data/config/AFC_Touch_backup_<timestamp>_*/`. The uninstaller restores original files and links, preserves subsequent edits to shared configs and removes only AFC Touch entries from edited files. If a user has replaced a link, the replacement stays in place. Reinstalling restores settings from the newest backup automatically.

---

## Troubleshooting

- **`Repo has untracked source files: ['panels/afc_lite.py']` in Moonraker:**
  `install.sh` ignores AFC Touch symlinks locally inside `~/KlipperScreen/.git/info/exclude`. If you still see this warning, run:
  ```bash
  printf "panels/afc_lite.py\nks_includes/afc_lite\nstyles/*/images/afc-lite.svg\n" >> ~/KlipperScreen/.git/info/exclude
  sudo systemctl restart moonraker.service
  ```
- **Font size button is disabled in `⚙` Settings:**
  The UI shows the largest size that fits, such as `Font Size (Max 16pt)`, and disables larger sizes. Try **Lanes** for more vertical space per card.
- **No `→ UP NEXT` highlight shown:**
  AFC Touch displays `→ UP NEXT` whenever AFC reports `next_lane` for a ready, non-active lane (e.g., during multi-color prints/toolchanges).

---

## Live Preview & Development

Open the **[live preview](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/)** or [`preview/index.html`](preview/index.html) locally in any browser to test screen sizes, themes, 4/8 lanes, error states, **+ Insert Spool / − Remove Spool**, and Spoolman workflows.

Choose **Unloaded** to try both directions of the switch, **Bypass** to start with the banner, or **Physical bypass** to try the read-only sensor. Commands appear only in the simulator log.

[GitHub Actions](.github/workflows/tests.yml) runs the Python suite on Linux with Python 3.8, 3.12 and 3.13, checks both shell scripts, audits contrast and tests the browser simulator with Node.js 22. It runs on pushes, pull requests and manual dispatch.

Run the same checks locally with Python 3.8+, Bash and Node.js 20+.

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check_contrast.py
bash -n scripts/install.sh
bash -n scripts/uninstall.sh
node --test tests/preview.test.cjs
```

Installation tests run only as a non-root Linux user. They use temporary homes and simulated service commands. The panel tests use GTK stubs and record commands locally. No printer or Spoolman server is required.

## License

MIT — see [LICENSE](LICENSE).

---

I am not a developer, this isn't even vibe-coded, its full on cuck-coded.
Any and all help or feedback is appreciated
