# KlipperScreen AFC Touch

AFC Touch adds an **AFC** (Automated Filament Control) panel to KlipperScreen. Check the loaded filament, change lanes, edit spools or switch to manual feed from the touchscreen.

**[Try it without a printer](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/preview/?w=480&h=272&lanes=8&scenario=normal)** · [Install](#install) · [First steps](#usage) · [Manual feed](#manual-feed-with-virtual-bypass) · [Screenshots](#screenshots) · [Update](#update) · [Troubleshooting](#troubleshooting)

![AFC Touch showing Lane 2 loaded and four of eight lanes on a 480×272 display](docs/screenshots/unload-480x272.png)

## Requirements

Start with a working [Klipper](https://www.klipper3d.org/) printer running [Moonraker](https://moonraker.readthedocs.io/), [AFC](https://github.com/AFCProject/AFC-Klipper-Add-On) and [KlipperScreen](https://klipperscreen.readthedocs.io/). You can optionally connect [Spoolman](https://github.com/Donkie/Spoolman) to track your filament inventory.

On a Creality K1 or K1 Max, check which interface your display runs. This panel needs KlipperScreen (GTK3). It won't appear in Guppy Screen.

## Install

**Wait until the printer is idle.** Installation restarts KlipperScreen and may restart Moonraker. Already installed? [Update instead](#update).

1. Connect to your Klipper host over SSH as your usual user.
2. Copy and run the commands below. Run the installer without `sudo`. It may ask for your password to restart services.

```bash
cd ~
git clone https://github.com/MysteriousRSA/KlipperScreen-AFC-Touch.git
cd KlipperScreen-AFC-Touch
chmod +x scripts/install.sh scripts/uninstall.sh
./scripts/install.sh
```

3. If the installer finds the ArmoredTurtle AFC screen add-on, choose **y** to back it up and replace it, or **N** to stop. This only replaces the touchscreen interface. Keep the AFC Klipper add-on installed.
4. After KlipperScreen restarts, tap **AFC** on the main menu. Check that the lane numbers and loaded filament match your printer.

<details>
<summary>Custom paths, backups and unattended installation</summary>

The installer links the panel, helpers, icon and menu into KlipperScreen. Keep the cloned repository in place. It adds `[include afc_lite_menu.conf]` to `KlipperScreen.conf` and sets up Moonraker's Update Manager when `moonraker.conf` is present.

The installer verifies the previous screen add-on backup before removing it. It stores backups of managed files under `~/printer_data/config/AFC_Touch/unmodified_backups/`.

If you use custom paths, replace the last command in step 2 with the following, using your own directories.

```bash
KLIPPERSCREEN_DIR=/path/to/KlipperScreen PRINTER_CONFIG_DIR=/path/to/config ./scripts/install.sh
```

KlipperScreen will use the `AFC_Touch` folder inside that config directory after a restart. Use the same paths for future installs and uninstalls.

For unattended installation, `./scripts/install.sh --remove-official` backs up and removes the previous ArmoredTurtle screen add-on without asking.

</details>

## Usage

### Read the overview

Each card represents one filament lane. **LOADED** is the lane feeding the toolhead. **READY** means filament is available in that lane. **UP NEXT** shows the next lane AFC has selected. Empty lanes have a dashed spool.

On a small display, **L2** means **Lane 2**. Tap **1/2 ▶** to see the next page, then **2/2 ▶** to return. Larger displays have separate **◀** and **▶** buttons.

| Control | What it does |
|---|---|
| Up arrow above a toolhead | **Unload** the active lane. Tap twice to confirm. |
| Circled checkmark | **Prep** runs AFC's `PREP` command on one tap. It replaces Unload when no lane is loaded. |
| Branching arrow | **Bypass** switches to [manual feed](#manual-feed-with-virtual-bypass). Amber means bypass is on. |
| ↻ | **Refresh** printer status and loaded spool information. |
| ⚙ | **[Settings](#settings)** opens the Display, Filament and Nozzle tabs. |

### Load or unload filament

- **Load** a ready lane by tapping its card, then **Load to Toolhead**.
- **Unload** by tapping the up arrow above the toolhead. Check the lane number, then press **Tap Again** within four seconds. Let the prompt expire to cancel. On a small screen, **Unload L2?** means **Unload Lane 2?**.
- **Eject a spool** by opening its lane and tapping **Eject Spool** twice. Unload the toolhead first if that lane is loaded.

| 1. Tap the toolhead icon beside the branching arrow | 2. Confirm the lane and tap again |
|---|---|
| ![Eight-lane overview with Unload available for Lane 2](docs/screenshots/unload-480x272.png) | ![Unload Lane 2 prompt with the red Tap Again button](docs/screenshots/confirm-unload-480x272.png) |

**Unload, Eject Spool, Reset and both bypass directions** require two taps within four seconds. Leaving the page cancels the prompt. Motion controls stay locked during printing, while AFC is busy or until printer status is current.

### Manual feed with virtual bypass

Use this when you want to feed filament directly to the hotend. The branching arrow controls the same `virtual_bypass` switch as Fluidd. **It never heats the hotend or moves filament.** You insert and remove filament by hand.

1. Start with the printer idle and the AFC path clear. If an AFC lane is loaded, [unload it first](#load-or-unload-filament).
2. Tap the **branching arrow** beside the Prep checkmark, then press **Tap Again** within four seconds.
3. Wait for **Bypass On** and the **BYPASS ACTIVE** banner before feeding filament manually.
4. To edit a spool, tap **Edit spools** on the banner. Bypass stays on and lane motion and preheat stay locked. The banner returns when you reopen AFC or enable bypass again.
5. **Remove the manual filament first.** Tap the branching arrow, then **Use AFC** within four seconds. Wait for the Prep checkmark to return.

[Try bypass in the simulator](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/preview/?w=480&h=272&lanes=8&scenario=unloaded) · [See the four screens](#virtual-bypass)

### Edit a spool

Tap a lane to open its details. Use KlipperScreen's **Back** button to return.

- **To edit details with or without Spoolman**, tap **Edit Color / Material** (**Edit Details** on small screens). Choose a color, material, nozzle and bed temperatures, or a backup lane for runout.
- **With Spoolman** configured in Moonraker, tap **Assign Spool** or **Change Spool**. Filter by material, pick a spool, or tap **+ New** to create one. If **Save & Sync** times out, check Spoolman before trying again to avoid creating a duplicate.
- **When you insert filament**, the picker opens automatically by default. Without Spoolman, the new spool form opens instead. Change this under **⚙ Settings → Filament → Spool prompt on insert**.

<details>
<summary>Clearing a spool, synchronization and temperature limits</summary>

- **Clear** asks AFC to remove the spool ID, material, color, weight and temperatures. It is unavailable when the lane uses `remember_spool`. The panel waits for the lane to report the change. If a change is unconfirmed, refresh before retrying.
- **Save & Sync** reuses a Spoolman filament only when the brand, material, color and both temperatures match. Otherwise it creates a separate filament so existing spools keep their settings. If the target lane or printer changes, the new spool stays in inventory for manual assignment.
- New Spool preserves custom materials and weights. If the material cannot be sent to AFC or the weight is outside 1–10,000 g, select a valid value before saving. Zero remaining weight stays zero during synchronization.
- Manual preheat is capped at 320°C for the nozzle and 160°C for the bed. The button shows the command target. Stored filament temperatures can be higher.

</details>

## Settings

Tap **⚙** on the AFC screen. Tap a tab to switch sections and swipe up for more options on small screens.

- **Display** controls text size, lane layout, contrast and animations. Start with **Auto** layout. Try **Lanes** for vertical cards or **Grid** to fit more cards on screen. **System** follows KlipperScreen's animation preference.
- **Filament** controls the spool prompt and the Spoolman filter. **Recent** becomes available after you assign a spool. The picker and this tab share the same filter. Compatible Kalico printers also show [Toolhead Smart Mode](#false-pause-after-an-unload-on-kalico).
- **Nozzle** controls what happens after a manual unload. Choosing an option saves it for future unloads. It leaves the current temperature alone.

### After a manual unload

Open **⚙ Settings → Nozzle** and choose one option.

| Option | What happens after Unload |
|---|---|
| **AFC** (default) | Leave the target set by AFC. |
| **Last load** | Cool to the nozzle target AFC Touch saw when this lane finished loading. If the lane was already loaded when you opened the panel, the target stays unchanged. |
| **Standby** | Use **−5°** and **+5°** to choose a target from 50 to 200 °C. The starting value is 150 °C. |
| **Off** | Set the nozzle target to 0 °C. The bed stays unchanged. |

Keep AFC Touch open until the unload finishes. Cooling applies only to **Unload** from the overview or lane details, outside a print. It skips paused jobs, lane changes, ejects and unloads started elsewhere. The panel checks that AFC is idle, the toolhead is clear and the nozzle is still hotter than the requested target. It leaves a lower target or a switched-off heater alone.

Editing spool details keeps cooling scheduled. Starting a new lane action, switching bypass or preheating the nozzle cancels it. If the unload fails or status is missing, cooling is skipped. Check the nozzle target before leaving the printer.

[Screen examples](#screenshots) · [Edit presets and back up settings](#config--backups) · [Uninstall](#uninstall) · [Development](#live-preview--development)

## Screenshots

### Main Layouts

| Lanes — 4 vertical bays (`800×480`) | Grid — 2×2 layout (`800×480`, `16pt`) |
|---|---|
| ![Lanes overview 800x480](docs/screenshots/overview-800x480-ams.png) | ![Grid overview 800x480](docs/screenshots/overview-800x480-grid.png) |

| Compact screen (`480×272`) | 8 lanes with paging, Z-Bolt theme (`800×480`) |
|---|---|
| ![Overview 480x272](docs/screenshots/overview-480x272.png) | ![8 lanes Z-Bolt 800x480](docs/screenshots/overview-800x480-zbolt.png) |

### Virtual Bypass

[Follow the manual feed steps](#manual-feed-with-virtual-bypass) on a 480×272 display with eight lanes.

| 1. Tap the branching arrow beside Prep | 2. Confirm with **Tap Again** |
|---|---|
| ![Unloaded AFC overview with the branching arrow beside the circled Prep checkmark](docs/screenshots/unloaded-480x272.png) | ![Enable bypass prompt with a red Tap Again button](docs/screenshots/enable-bypass-480x272.png) |
| **3. Wait for Bypass On** | **4. Remove the filament, tap the arrow, then Use AFC** |
| ![Bypass active with dimmed lanes and the Edit spools button](docs/screenshots/bypass-480x272.png) | ![Remove filament first reminder with the Use AFC button](docs/screenshots/return-afc-480x272.png) |

### Lane Controls, Settings & Themes

| Lane actions with toolhead/spool icons (`480×400`) | Font size, layout and contrast settings (`800×480`) |
|---|---|
| ![Lane detail 480x400](docs/screenshots/lane-detail-480x400.png) | ![Display settings 800x480](docs/screenshots/settings-800x480.png) |

| Filament and Kalico Smart Mode (`480×272`) | Nozzle standby after unload (`480×272`) |
|---|---|
| ![Filament settings with Toolhead Smart Mode on](docs/screenshots/settings-filament-480x272.png) | ![Nozzle settings with standby set to 150 degrees](docs/screenshots/settings-nozzle-480x272.png) |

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

## Update & Uninstall

### Update
While idle, update **afc_touch** in the Mainsail or Fluidd **Update Manager**, then restart KlipperScreen to load the new panel. You can also update and restart via SSH.

```bash
cd ~/KlipperScreen-AFC-Touch
git pull --ff-only
sudo systemctl restart KlipperScreen.service
```

**Upgrading from v0.1.0 or earlier?** After updating the code, rerun the [installer](#install) once to restrict access to the existing `unmodified_backups` folder. If you use custom paths, supply them again so KlipperScreen can find your presets after a restart.

<details>
<summary><strong>Manual Moonraker <code>update_manager</code> snippet</strong></summary>

Only add this section to `~/printer_data/config/moonraker.conf` if you have neither `[include moonraker_afc_touch.conf]` nor `[update_manager afc_touch]`. Restart Moonraker while idle.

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

When the printer is idle, run these commands over SSH.

```bash
cd ~/KlipperScreen-AFC-Touch
./scripts/uninstall.sh
```

The uninstaller backs up your settings under `~/printer_data/config/AFC_Touch_backup_<timestamp>_*/`. It restores original files and links, keeps later edits and replacement links, and removes AFC Touch entries from shared configs. Reinstalling restores settings from the newest backup.

---

## Troubleshooting

| What you see | What to check |
|---|---|
| **AFC** missing from the menu | Check that `KlipperScreen.conf` includes `[include afc_lite_menu.conf]`. If you installed to a custom folder, check the paths under [Install](#install). |
| Dimmed or dashed buttons | Wait for a print or AFC operation to finish. Tap **↻** to refresh status. A failed status check or more than six seconds without a fresh report locks the controls. |
| **Paused** after a manual unload or lane change, with no print running | On Kalico, check the toolhead sensor's [smart mode](#false-pause-after-an-unload-on-kalico). |
| Branching arrow missing | The printer must report AFC's `virtual_bypass` switch. A physical bypass sensor is read-only. |
| Branching arrow disabled | Check for a loaded lane, a fault or a busy printer. Unload the active lane separately before enabling bypass. |
| **…** or **Bypass unconfirmed** | Check the filament path and switch state in Fluidd. Tap **↻** before retrying. AFC Touch never retries the switch command automatically. |
| Only four lanes visible | Tap **1/2 ▶** to see lanes 5–8. On larger displays, use **▶**. |
| Text size unavailable | The selected layout limits text size. Try **Lanes** or a smaller font. |
| No **UP NEXT** badge | AFC must report a ready lane other than the loaded lane as `next_lane`. |
| Spoolman picker stops updating after a resize | If `KlipperScreen.log` mentions `_render_spool_list`, [update and restart KlipperScreen](#update), then reopen the picker. |

<details>
<summary>Moonraker reports untracked KlipperScreen files</summary>

The installer adds the AFC Touch links to KlipperScreen's local Git exclude file. If Moonraker still flags `panels/afc_lite.py` on a standard installation, run the following while idle.

```bash
printf "panels/afc_lite.py\nks_includes/afc_lite\nstyles/*/images/afc-lite.svg\n" >> ~/KlipperScreen/.git/info/exclude
sudo systemctl restart moonraker.service
```

</details>

<details>
<summary>How the virtual switch is checked</summary>

The branching arrow sends [`SET_FILAMENT_SENSOR SENSOR=virtual_bypass ENABLE=1` or `ENABLE=0`](https://www.klipper3d.org/G-Codes.html#filament_switch_sensor). The panel waits until [Klipper’s switch status](https://www.klipper3d.org/Status_Reference.html#filament_switch_sensor) and [AFC’s bypass state](https://github.com/AFCProject/AFC-Klipper-Add-On/blob/main/extras/AFC.py) agree. The switch cannot detect manual filament.

</details>

### False pause after an unload on Kalico

If `klippy.log` shows a toolhead sensor runout followed by `action:paused` during a manual unload, the sensor may have mistaken movement for a print. [Kalico smart mode](https://docs.kalico.gg/Config_Reference.html#filament_switch_sensor) checks the print job instead. Use it for prints from the virtual SD card, including files started from Fluidd or Mainsail. It can miss runouts on prints streamed over USB.

**To try it now**, open **⚙ Settings → Filament → Toolhead Smart Mode** while idle. Tap **On**, then **Tap Again** within four seconds. Wait for **On** to be highlighted. Choose **Off** the same way to undo it. This changes only the running sensor setting until Kalico restarts.

The control appears only when the standalone `[filament_switch_sensor toolhead_sensor]` reports Smart Mode support. AFC Touch leaves bypass and AFC's internal sensors alone. If your switch has a different name, use the console instructions below.

**To keep the setting after restarts**

1. In `printer.cfg` or an included file, find your **existing** toolhead switch section, for example `[filament_switch_sensor toolhead_sensor]`. Leave the pin and `pause_on_runout` unchanged.
2. Set `smart: true` in that section and save the file so the setting survives restarts.
3. If you haven't enabled it on screen, run these [console commands](https://docs.kalico.gg/G-Codes.html#set_filament_sensor) one at a time while idle. Replace `toolhead_sensor` with your sensor's name in both lines. The first enables smart mode immediately. The second should report `Smart: true`.

```gcode
SET_FILAMENT_SENSOR SENSOR=toolhead_sensor SMART=1
SET_FILAMENT_SENSOR SENSOR=toolhead_sensor
```

Smart mode does **not** clear an existing pause. Avoid pressing **Resume** just to clear the flag. It can move the toolhead or reheat the nozzle.

## Config & Backups

User presets and preferences live in `~/printer_data/config/AFC_Touch/` (**`/config/AFC_Touch/`** in Fluidd and Mainsail). Include this folder in your backups. Reopen AFC Touch to load edits.

| File | Format | Purpose |
|---|---|---|
| `brands.csv` | `brand` | Filament brands (updated automatically by **+ Add Brand** on screen) |
| `materials.csv` | `material,extruder_temp,bed_temp` | Materials and default extruder / bed temperatures (`°C`) |
| `colors.csv` | `name,hex` | Named color swatches (e.g., `Matte Charcoal,#2E2E2E`) |
| `settings.cfg` | `[afc_touch]` INI | Display, spool prompt, nozzle cooling, filters and recent lists |

> To reset a preset file, move it to a backup location and restart KlipperScreen while idle. Opening AFC Touch recreates missing files. CSV readers ignore lines starting with `#`.

<details>
<summary>All settings.cfg options and defaults</summary>

Use the `[afc_touch]` section in `settings.cfg`.

| Parameter | Values | Default | Description |
|---|---|---|---|
| `font_size` | `12`, `14`, `16`, `18` *(pt)* | `12` | The panel caps the size to fit your screen and converts older `text_scale` percentages automatically. |
| `layout_mode` | `auto`, `vertical`, `grid` | `auto` | Choose **Auto**, **Lanes** or **Grid**. Both `lanes` and `vertical` select **Lanes**. |
| `high_contrast` | `true` / `false` | `false` | Pure black/white high-contrast accessibility palette |
| `animations` | `off`, `auto`, `on` | `off` | Slide transitions & spool feed motion (`auto` follows GTK `gtk-enable-animations`) |
| `auto_prompt_insert` | `true` / `false` | `true` | Auto-open picker when filament is inserted into an empty lane |
| `after_unload` | `keep`, `last`, `standby`, `off` | `keep` | [Manual unload cooling](#after-a-manual-unload). `keep` leaves AFC in control. |
| `standby_temp` | 50–200 °C | `150` | Nozzle target for `standby` |
| `last_page` | Integer `>= 0` | `0` | Last viewed lane page, counting from zero |
| `spool_filter` | `ALL`, `RECENT`, or material | `ALL` | Active filter in the Spoolman picker |
| `recent_spools` | Up to 6 spool IDs | *(empty)* | Recently assigned Spoolman spool IDs |
| `recent_brands` | Up to 12 names | *(empty)* | Recent brands pinned to the top of the **Brand** grid |
| `custom_brands` | Up to 32 names | *(empty)* | Legacy/fallback custom brands (synced with `brands.csv`) |
| `recent_materials` | Up to 12 names | *(empty)* | Recent materials pinned to the top of the **Material** grid |

</details>

<details>
<summary><strong>Example CSV & <code>settings.cfg</code> files</strong></summary>

**brands.csv**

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

**colors.csv** accepts `#RRGGBB` or `RRGGBB` and labels up to 24 characters.

```csv
name,hex
White,#FFFFFF
Black,#1A1A1A
Matte Charcoal,#2E2E2E
```

**settings.cfg**

```ini
[afc_touch]
font_size = 14
high_contrast = false
animations = off
layout_mode = auto
auto_prompt_insert = true
after_unload = keep
standby_temp = 150
last_page = 0
spool_filter = ALL
recent_spools = 4, 3, 2
recent_brands = Polymaker, Bambu, eSUN
custom_brands =
recent_materials = ASA-CF, PETG, PLA
```
</details>

---

## Live Preview & Development

[Open the simulator](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/preview/) or open [preview/index.html](preview/index.html) locally. Choose **Normal** to try Unload, **Unloaded** to try bypass, or **Physical bypass** to see the read-only sensor. Commands appear only in the simulator log. Use **+ Insert Spool** and **− Remove Spool** to test the picker.

<details>
<summary>Run the automated checks</summary>

[GitHub Actions](.github/workflows/tests.yml) runs the Python suite on Linux with Python 3.8, 3.12 and 3.13, checks the shell scripts, audits contrast and tests the browser simulator with Node.js 22. It runs on pushes, pull requests and manual dispatch.

Run the same checks locally with Python 3.8+, Bash and Node.js 20+.

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check_contrast.py
bash -n scripts/common.sh
bash -n scripts/install.sh
bash -n scripts/uninstall.sh
node --test tests/preview.test.cjs
```

Installation tests run only as a non-root Linux user. They use temporary homes and simulated service commands. The panel tests use GTK stubs and record commands locally. No printer or Spoolman server is required.

</details>

## License

MIT — see [LICENSE](LICENSE).

---

I am not a developer, this isn't even vibe-coded, its full on cuck-coded.
Any and all help or feedback is appreciated
