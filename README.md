# KlipperScreen AFC Touch

A simplified, uncluttered, easy-to-read **KlipperScreen** UI addon for [AFC (Automated Filament Control)](https://github.com/ArmoredTurtle/AFC-Klipper-Add-On) systems (BoxTurtle, NightOwl, HTLF, etc.).

Built specifically for **small touchscreens** (4.3"–5", from `480×272` and `480×400` up to `800×480` and `480×800` portrait) with large touch targets, native KlipperScreen theme support, and built-in **Spoolman** integration.

**[▶ Try the live interactive preview](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/)** (runs in your browser, no printer needed)

## Screenshots

| AMS Bays + Busy Feed (800×480) | Overview (480×272) |
|---|---|
| ![AMS Bays](docs/screenshots/overview-800x480-ams.png) | ![Overview](docs/screenshots/overview-480x272.png) |

| Lane actions (480×400) | Spoolman picker (480×272) |
|---|---|
| ![Lane detail](docs/screenshots/lane-detail-480x400.png) | ![Spoolman](docs/screenshots/spoolman-480x272.png) |

| Edit color & material (480×400) | High contrast + 14pt font (480×272) |
|---|---|
| ![Edit](docs/screenshots/edit-480x400.png) | ![High contrast](docs/screenshots/high-contrast-480x272.png) |

| Error state, light theme (480×400) | New Spool creator + temps (800×480) |
|---|---|
| ![Error](docs/screenshots/error-480x400-light.png) | ![New spool](docs/screenshots/new-spool-800x480.png) |

**8 lanes on 800×480 with the Z-Bolt theme:**

![8 lanes](docs/screenshots/overview-800x480-zbolt.png)

**Portrait mode (480×800):**

<img src="docs/screenshots/overview-480x800-portrait.png" alt="Portrait mode 480x800" width="320" />

---

## Features

- **AMS-Style Spool Bays & Feed Graphics**: Vertical AMS bay cards on standard/portrait displays (and compact AMS cards on 480×272) render standing 3D-shaded filament spools with side flanges, a PTFE feeder collar + LED dot, filament thickness scaled to remaining spool weight, dashed empty bays, and animated filament feed pulses + winding motion while loading/unloading (controlled by **Slide Animations** in `⚙` Settings).
- **Focused Single-Lane Controls**: Tap any lane to open a dedicated screen showing material, **extruder / bed temperatures** (`210/60°`), weight, color name, runout backup, and oversized **Load to Toolhead** / **Unload Toolhead** / **Eject Spool** buttons.
- **Built for Low Vision & Small Screens**: Minimum `14px` text everywhere, **12pt / 14pt / 16pt / 18pt** font sizes, **High Contrast** mode, **Slide Animations** toggle (`Off` / `Auto` / `On`) via `⚙` in the header, shape + icon status badges (`✓ LOADED`, `● READY`, `→ NEXT`, `– EMPTY`, `⚠ ERROR`, `… BUSY`), and plain-language color names (`White`, `Red`, etc.) so information never relies on color alone.
- **New Spool Creator & Auto-Prompt on Insert**: Inserting filament into an empty lane automatically opens the spool picker so you can assign an existing Spoolman spool or create a **New Spool** (Brand with **More...** & **+ Add Brand**, Material with **More...** for CF/GF/engineering filaments, Color, Weight, and editable default **Extruder / Bed** temperatures) and optionally sync it to Spoolman.
- **Edit Without Spoolman**: Tap **Edit Color / Material** on any lane to change material (with **More...** filled/engineering options), color, **Runout Backup (Infinite Spool)**, or **Extruder / Bed temperatures** (`− 5°` / `+ 5°` touch steppers) without needing Spoolman or a keyboard.
- **Built-in Spoolman Picker**: Assign or clear Spoolman spools directly from any lane using **1-tap material filters** (`All`, `Recent`, `PLA`, `PETG`, `ABS`, `ASA`, `TPU`, etc.) with matching materials sorted first.
- **Editable Config Folder (`/config/AFC_Touch/`)**: `brands.csv`, `materials.csv`, `colors.csv`, and `settings.cfg` live inside your Klipper `/config/AFC_Touch/` folder so you can edit them directly in **Fluidd / Mainsail** and back them up with your printer config.
- **Native KlipperScreen Theming**: Automatically inherits your active KlipperScreen theme (`material-dark`, `material-darker`, `z-bolt`, `material-light`, etc.), audited to pass WCAG AA (≥ 4.5:1 contrast).
- **Accidental-Tap Protection**:
  - **Unload**, **Reset**, and **Eject Spool** all use a two-tap confirmation (`Tap Again`, auto-resets after 4s).
  - Manual filament actions are locked while a print is actively running.
- **Live Status & Remembered State**: Polls AFC live so spool inserts and removals update immediately, shows `Next` lane during prints and active `busy` stage, and keeps your most recently used brands, materials, and spools at the top.
- **Responsive Small-Screen Layout**: Automatically scales spacing, typography, touch targets, and grid columns from `320×240`, `480×272`, `480×400`, bar displays (`800×320`), square displays (`480×480`, `720×720`), standard (`800×480`, `1024×600`), and portrait (`320×480`, `480×800`) up to HD screens (`1280×800`, `1920×1080`), dynamically adapting to KlipperScreen's actual allocated panel area (hiding the pager when you have 4 or fewer lanes).

---

## Requirements

- [Klipper](https://www.klipper3d.org/) + [Moonraker](https://moonraker.readthedocs.io/)
- [AFC-Klipper-Add-On](https://github.com/ArmoredTurtle/AFC-Klipper-Add-On)
- [KlipperScreen](https://klipperscreen.readthedocs.io/) (GTK3)
- *(Optional)* [Spoolman](https://github.com/Donkie/Spoolman) configured in `moonraker.conf` for spool picking

> **Creality K1 / K1 Max Note:** This addon is for **KlipperScreen** (Python/GTK3), such as an external 4.3"–5" touchscreen running KlipperScreen or an X11/Wayland KlipperScreen setup. Stock rooted K1 firmware running Guppy Screen uses LVGL/C++ rather than KlipperScreen.

---

## Quick Installation

SSH into your Klipper host as your normal user (**do not run with `sudo`**) and run:

```bash
cd ~
git clone https://github.com/MysteriousRSA/KlipperScreen-AFC-Touch.git
cd KlipperScreen-AFC-Touch
chmod +x scripts/install.sh scripts/uninstall.sh
./scripts/install.sh
```

The installer will automatically:
1. Check *before modifying anything* if the official ArmoredTurtle `AFC-Klipper-Screen-Add-On` is installed and prompt you to back it up (`~/printer_data/config/AFC_Touch/official_addon_backup_<timestamp>/`) and uninstall it — answering **No** aborts cleanly with no files changed *(or pass `--remove-official` for non-interactive runs)*
2. Back up unmodified originals of every file it touches into `~/printer_data/config/AFC_Touch/unmodified_backups/`
3. Link the panel (`panels/afc_lite.py`) and helper package (`ks_includes/afc_lite`) into `~/KlipperScreen/`
4. Install the `afc-lite.svg` menu icon into your KlipperScreen theme folders
5. Link `afc_lite_menu.conf` into `~/printer_data/config/` and add `[include afc_lite_menu.conf]` to `KlipperScreen.conf`
6. Configure the Moonraker `update_manager` include (`moonraker_afc_touch.conf`) if `moonraker.conf` is present
7. Seed `~/printer_data/config/AFC_Touch/` with editable `brands.csv`, `materials.csv`, `colors.csv`, and `settings.cfg`
8. Forcefully restart `KlipperScreen.service`

### Custom Install Paths
If KlipperScreen or your printer config is in a non-default folder, pass environment variables:

```bash
KLIPPERSCREEN_DIR=/path/to/KlipperScreen PRINTER_CONFIG_DIR=/path/to/config ./scripts/install.sh
```

---

## How to Use

1. **Open AFC Touch**: Tap **AFC** from the KlipperScreen main menu (or from the print menu while printing to check active filament).
2. **Overview Screen**:
   - The top bar shows the currently loaded lane & material, a page switcher (`◀ 1/2 ▶`) if you have more than 4 lanes on a small screen, and one contextual quick button (**Unload**, **Prep**, or **Reset**).
   - Tap any **Lane Card** to manage that lane.
3. **Lane Action Screen**:
   - **Load to Toolhead** (`CHANGE_TOOL LANE=<lane>`) — loads a ready lane into the toolhead.
   - **Unload Toolhead** (`TOOL_UNLOAD`) — unloads the active lane from the toolhead.
   - **Eject Spool** (`LANE_UNLOAD LANE=<lane>`) — tap once to arm, then tap again within 4 seconds to eject.
   - **Run Prep / Reset AFC** (`PREP` / `RESET_FAILURE`) — shown automatically when a lane is empty or AFC reports an error.
4. **Spoolman Picker & New Spool Creator**:
   - Inserting filament into an empty lane opens the picker automatically (toggleable in `⚙` Settings).
   - Pick an existing Spoolman spool (`SET_SPOOL_ID LANE=<lane> SPOOL_ID=<id>`) or tap **+ New Spool** to set Brand, Material, Color, Weight, and default Extruder/Bed temperatures (`AFC_SET_SPOOL_TEMP`), then either **Save to Lane** or **Save & Sync Spoolman**.
   - Tap **Clear** in the top bar to unlink a spool (`SET_SPOOL_ID LANE=<lane> SPOOL_ID=0`).

---

## Customizing Presets & Backups (`/config/AFC_Touch/`)

AFC Touch stores its editable presets and user settings in `~/printer_data/config/AFC_Touch/` (shown as `/config/AFC_Touch/` in **Fluidd** and **Mainsail**) so you can edit them from your browser and back them up alongside your Klipper configs:

| File | Format | Purpose |
|---|---|---|
| `brands.csv` | `brand` | Filament brand list (also updated when you use **+ Add Brand** on the touchscreen) |
| `materials.csv` | `material,extruder_temp,bed_temp` | Filament materials and their default extruder / bed temperatures (`°C`) |
| `colors.csv` | `name,hex` | Named color swatches (e.g., `Matte Charcoal,#2E2E2E`) |
| `settings.cfg` | `[afc_touch]` INI | User display preferences (font size in `pt`, contrast, animations) and recent lists |

Changes made in Fluidd/Mainsail take effect automatically the next time you open the AFC Touch panel (no KlipperScreen restart required). Lines starting with `#` are ignored in all CSV files.

### `brands.csv`
One brand per line (first 32 characters kept, case-insensitive deduplication). Removing a brand from `brands.csv` removes it from the UI; adding a brand via **+ Add Brand** on the touchscreen appends it here automatically.
```csv
brand
Generic
Bambu
Polymaker
```

### `materials.csv`
Columns: `material,extruder_temp,bed_temp` (material names are uppercased; extruder temp is clamped `150–450°C`, bed temp `0–160°C`, or falls back to built-in defaults if omitted).
```csv
material,extruder_temp,bed_temp
PLA,210,60
PETG,240,80
ASA-CF,260,100
```

### `colors.csv`
Columns: `name,hex` (`#RRGGBB` or `RRGGBB`, up to 24 characters for the color label).
```csv
name,hex
White,#FFFFFF
Black,#1A1A1A
Matte Charcoal,#2E2E2E
```

### `settings.cfg` (`[afc_touch]`)
All user preferences are stored under the `[afc_touch]` section:

| Parameter | Accepted Values | Default | Description |
|---|---|---|---|
| `font_size` | `12`, `14`, `16`, `18` *(pt)* | `12` | Base UI font size in points (`pt`; legacy `text_scale` `%` auto-migrates) |
| `high_contrast` | `true` / `false` *(or `1`/`0`, `yes`/`no`, `on`/`off`)* | `false` | Pure black/white high-contrast accessibility palette |
| `animations` | `off`, `auto`, `on` | `off` | Page slide transitions (`auto` follows GTK desktop `gtk-enable-animations`) |
| `layout_mode` | `auto`, `vertical`, `grid` | `auto` | Lane overview layout (**Lanes** / **Grid**; `auto` uses 4-column **Lanes** in landscape, `2×2` **Grid** in portrait) |
| `auto_prompt_insert` | `true` / `false` | `true` | Auto-open Spoolman / New Spool picker when filament is inserted into an empty lane |
| `last_page` | Integer `>= 0` | `0` | Last viewed lane page index (for setups with >4 lanes) |
| `spool_filter` | `ALL`, `RECENT`, or material name (max 16 chars) | `ALL` | Active material filter chip in the Spoolman picker |
| `recent_spools` | Comma-separated positive integers *(up to 6)* | *(empty)* | Recently assigned Spoolman spool IDs shown under **Recent** |
| `recent_brands` | Comma-separated brand names *(up to 12)* | *(empty)* | Most recently selected brands shown at the top of the **Brand** grid |
| `custom_brands` | Comma-separated brand names *(up to 32)* | *(empty)* | Legacy/fallback custom brands (synced with `brands.csv`) |
| `recent_materials` | Comma-separated material names *(up to 12)* | *(empty)* | Most recently used materials shown at the top of the **Material** grid |

Example `settings.cfg`:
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

> **Tip (Reset to Defaults):** If you ever want to restore any file to defaults, delete it from `/config/AFC_Touch/` and reopen the AFC Touch panel — it will be regenerated automatically. Uninstalling moves a backup to `/config/AFC_Touch_backup_<timestamp>/` so you never lose custom presets.

---

## Moonraker Update Manager

`install.sh` automatically adds `[include moonraker_afc_touch.conf]` to `moonraker.conf` if present. If you prefer to add it manually, paste the following into `~/printer_data/config/moonraker.conf` and restart Moonraker:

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

---

## Updating & Uninstalling

### Update
Use **Update Manager** in Mainsail / Fluidd, or run manually via SSH:
```bash
cd ~/KlipperScreen-AFC-Touch
git pull
sudo systemctl restart KlipperScreen.service
```

### Troubleshooting: `Repo has untracked source files: ['panels/afc_lite.py']`
Moonraker flags symlinks inside `~/KlipperScreen` unless they are ignored locally. `install.sh` adds them to `~/KlipperScreen/.git/info/exclude` automatically (without modifying KlipperScreen's tracked files). If you see this warning, update and re-run the installer (or run these lines once):

```bash
printf "panels/afc_lite.py\nks_includes/afc_lite\nstyles/*/images/afc-lite.svg\n" >> ~/KlipperScreen/.git/info/exclude
sudo systemctl restart moonraker.service
```

### Uninstall
```bash
cd ~/KlipperScreen-AFC-Touch
./scripts/uninstall.sh
```
Uninstalling automatically creates a timestamped backup of `~/printer_data/config/AFC_Touch` at `~/printer_data/config/AFC_Touch_backup_<timestamp>/` and restores all KlipperScreen and Moonraker files back to their exact unmodified pre-install state (or safely strips AFC Touch's lines while preserving later manual edits). If you reinstall later, `install.sh` automatically restores your presets and settings from the newest `AFC_Touch_backup_*`.

---

## Desktop Interactive Preview

Want to preview the UI at exact screen dimensions before installing on your printer?
Open the [live preview](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/) or open [`preview/index.html`](preview/index.html) locally in any desktop web browser to test:
- Resolutions: `320×480`, `480×272`, `480×400`, `800×320`, `720×720`, `800×480`, `480×800`, `1024×600`, and `1280×800`
- KlipperScreen themes: **Material Dark**, **Material Darker**, **Z-Bolt**, and **Material Light**
- 4-lane and 8-lane setups, printing safety lock, error states, **+ Insert Spool / − Remove Spool** sensor simulation, New Spool creator, default temperatures, and Spoolman spool picking

---

## Development & Tests

Run the unit tests on any machine with Python 3.8+:

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).

---

I am not a developer, this isn't even vibe-coded, its full on cuck-coded.
Any and all help or feedback is appreciated
