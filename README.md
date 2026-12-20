# KlipperScreen AFC Touch

AFC Touch adds an **AFC** (Automated Filament Control) panel to KlipperScreen. Use the touchscreen to change filament, edit spools, check sensors or switch to manual feed.

**[Try it without a printer](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/preview/?w=800&h=480&lanes=4&scenario=normal)** · [Install](#install) · [Update](#update) · [First steps](#usage) · [Manual feed](#manual-feed-with-virtual-bypass) · [Settings](#settings) · [Tools](#maintenance-tools) · [Toolchangers](#toolchangers--hybrid-setups) · [Screenshots](#screenshots) · [Troubleshooting](#troubleshooting)

![AFC Touch showing Lane 2 loaded on a BTT HDMI 4.3 (800×480) display](docs/screenshots/overview-800x480-ams.png)

## Requirements

Start with a working [Klipper](https://www.klipper3d.org/) printer running [Moonraker](https://moonraker.readthedocs.io/), [AFC](https://github.com/AFCProject/AFC-Klipper-Add-On) and [KlipperScreen](https://klipperscreen.readthedocs.io/). [Spoolman](https://github.com/Donkie/Spoolman) is optional. You can edit filament details without it.

Already using the ArmoredTurtle touchscreen panel? The installer can back up its files and disable it in place (keeping the originals untouched), and the uninstaller restores and re-enables it. Keep the AFC Klipper add-on installed.

On a Creality K1 or K1 Max, check which interface your display runs. This panel needs KlipperScreen (GTK3). It won't appear in Guppy Screen.

## Install

**Wait until the printer is idle.** Installation restarts KlipperScreen and may restart Moonraker. Already installed? [Update instead](#update).

1. Connect to your Klipper host over SSH as your usual user.
2. Run these commands without `sudo`. The installer may ask for your password to restart services.

```bash
cd ~
git clone https://github.com/MysteriousRSA/KlipperScreen-AFC-Touch.git
cd KlipperScreen-AFC-Touch
./scripts/install.sh
```

3. If prompted about the previous screen add-on, choose **y** to back up and disable it (keeping its files in place), or **N** to stop.
4. After KlipperScreen restarts, tap **AFC** on the main menu. Check that the lane numbers and loaded filament match your printer. **Keep the cloned folder in place.** KlipperScreen loads the panel from it.

**What the installer does:**
- Saves a backup of every file it touches before changing anything.
- If the official ArmoredTurtle AFC screen add-on is installed, backs up its files and **only disables it** in `KlipperScreen.conf` (your original files stay right where they are).
- Links AFC Touch into KlipperScreen, creates your editable presets folder (`AFC_Touch/`), adds Moonraker update tracking (if present), and restarts KlipperScreen.

<details>
<summary>Custom paths, backups and unattended installation</summary>

The installer links the panel, helpers, icon and menu into KlipperScreen. It adds `[include afc_lite_menu.conf]` to `KlipperScreen.conf` and sets up Moonraker's Update Manager when `moonraker.conf` is present.

The installer verifies the previous screen add-on backup before disabling its menu include in `KlipperScreen.conf`, leaving the original official files in place. Uninstalling AFC Touch restores those files and re-enables `[include AFC_menu.conf]`. It stores backups of managed files under `~/printer_data/config/AFC_Touch/unmodified_backups/`.

If you use custom paths, replace the last command in step 2 with the following, using your own directories.

```bash
KLIPPERSCREEN_DIR=/path/to/KlipperScreen PRINTER_CONFIG_DIR=/path/to/config ./scripts/install.sh
```

KlipperScreen will use the `AFC_Touch` folder inside that config directory after a restart. Use the same paths for future installs and uninstalls.

For unattended installation, `./scripts/install.sh --disable-official` backs up and disables the previous ArmoredTurtle screen add-on without asking (`--remove-official` is kept as an alias).

</details>

## Usage

### Read the overview

Each card represents one filament lane. Tap a card for its details. Use KlipperScreen's **Back** button to return.

- **✓ LOADED** marks the lane feeding the toolhead (**✓ ACTIVE** on a toolchanger for the head currently on the shuttle).
- **● READY** means filament is available in that lane (**● DOCKED** for filament staged in a parked toolhead).
- **→ UP NEXT** marks the next lane AFC has selected.
- **EMPTY** shows a dashed spool or toolhead.

On small displays, **L2** means **Lane 2**. A button like **1/2 ▶** means page 1 of 2. Tap it to advance, then tap again on the last page to return to the first. Larger displays have separate **◀** and **▶** buttons.

During a print, **Print L2** with **12/48** means Lane 2 is active and AFC reports tool change 12 of 48. The count appears when AFC supplies both numbers. Busy and error messages take priority. [Try the printing view](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/preview/?w=480&h=272&lanes=8&scenario=printing).

| Control | What it does |
|---|---|
| Up arrow above a toolhead | **Unload** the active lane. Tap twice to confirm. |
| Circled checkmark | **Prep** runs AFC's `PREP` command on one tap when no lane is loaded. |
| Branching arrow | **Bypass** switches to [manual feed](#manual-feed-with-virtual-bypass). Amber means bypass is on. |
| ↻ | **Refresh** printer status and loaded spool information. |
| ⚙ | **[Settings](#settings)** opens Display, Filament, Nozzle and [Tools](#maintenance-tools). |

### Load or unload filament

- **Load or change filament** by tapping a ready lane, then **Load to Toolhead**. This sends the command immediately.
- **Unload** by tapping the up arrow above the toolhead. Check the lane number, then press **Tap Again** within four seconds. Let the prompt expire to cancel. On a small screen, **Unload L2?** means **Unload Lane 2?**.
- **Eject a spool** by opening its lane and tapping **Eject Spool** twice. Unload the toolhead first if that lane is loaded.

| 1. Tap the toolhead icon beside the branching arrow | 2. Confirm the lane and tap again |
|---|---|
| ![Eight-lane overview with Unload available for Lane 2](docs/screenshots/unload-480x272.png) | ![Unload Lane 2 prompt with the red Tap Again button](docs/screenshots/confirm-unload-480x272.png) |

**Unload, Eject Spool, Reset and both bypass directions** require two taps within four seconds. Leaving the page cancels the prompt. Motion controls stay locked during printing, while AFC is busy or when printer status is out of date.

### Manual feed with virtual bypass

The branching arrow controls the same `virtual_bypass` switch as Fluidd. **Toggling it never heats the hotend or moves filament.** You insert and remove filament by hand. A physical bypass sensor reports its own state, so the arrow is hidden on those printers.

1. Start with the printer idle and the AFC path clear. If an AFC lane is loaded, [unload it first](#load-or-unload-filament).
2. Tap the **branching arrow** beside the Prep checkmark, then press **Tap Again** within four seconds.
3. Wait for **Bypass On** and the **BYPASS ACTIVE** banner before feeding filament manually.
4. To edit a spool, tap **Edit spools** on the banner. Bypass stays on and lane motion and preheat stay locked. The banner returns when you reopen AFC or enable bypass again.
5. **Remove the manual filament first.** Tap the branching arrow, then **Use AFC** within four seconds. Wait for the Prep checkmark to return.

[Try bypass in the simulator](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/preview/?w=480&h=272&lanes=8&scenario=unloaded) · [See the four screens](#virtual-bypass)

### Edit a spool

Tap the lane you want to edit, then choose one of these actions.

- **To edit details with or without Spoolman**, tap **Edit Color / Material** (**Edit Details** on small screens). Choose a color, material, nozzle and bed temperatures, or a backup lane for runout.
- **For a value outside the presets**, scroll to **Custom values**. Use the RGB sliders, enter a color such as `#FF8000` or `255,128,0`, type a material such as `PA-CF`, or enter the remaining weight in whole grams. **Apply** updates an existing lane immediately. On **New Spool**, you still need to save the form.
- **With Spoolman** configured in Moonraker, tap **Assign Spool** or **Change Spool**. Filter by material, pick a spool, or tap **+ New** to create one. If **Save & Sync** times out, check Spoolman before trying again to avoid creating a duplicate.
- **When you insert filament**, the picker opens automatically by default. Without Spoolman, the new spool form opens instead. Change this under **⚙ Settings → Filament → Spool prompt on insert**.

<details>
<summary>Clearing a spool, synchronization and temperature limits</summary>

- **Clear** asks AFC to remove the spool ID, material, color, weight and temperatures. It is unavailable when the lane uses `remember_spool`. The panel waits for the lane to report the change. If a change is unconfirmed, refresh before retrying.
- **Save & Sync** reuses a Spoolman filament only when the brand, material, color and both temperatures match. Otherwise it creates a separate filament so existing spools keep their settings. If the target lane or printer changes, the new spool stays in inventory for manual assignment.
- Material names accept 1–16 letters, digits or `._+-`. New spools accept 1–10,000 g. An existing lane can also have 0 g remaining.
- Manual preheat is capped at 320°C for the nozzle and 160°C for the bed. The button shows the command target. Stored filament temperatures can be higher.

</details>

## Settings

Tap **⚙** on the AFC screen. Tap a tab to switch sections and swipe up for more options. On narrow screens **Display** and **Filament** are labeled **View** and **Spools**.

- **Display** controls text size, layout, icon style, contrast and animations. Start with **Auto** layout. Choose **Lanes** for vertical cards or **Grid** for two columns. Set **Icon style** to **Spool**, **Toolhead**, or **Auto** (toolhead icons for standalone heads, spools for MMU-fed lanes). On small displays, AFC Touch may show fewer lanes per page or limit text size to keep labels readable. **System** follows KlipperScreen's animation preference.
- **Filament** controls the spool prompt and the Spoolman filter. **Recent** becomes available after you assign a spool. The picker and this tab share the same filter. Compatible Kalico printers also show [Toolhead Smart Mode](#false-pause-after-an-unload-on-kalico).
- **Nozzle** sets [cooling after a manual unload](#after-a-manual-unload). Changing this setting leaves the current nozzle target alone.
- **[Tools](#maintenance-tools)** opens diagnostics, lane control, recovery and utilities.

### Maintenance tools

Open **⚙ Settings → Tools**. Start with **Diagnostics** to see what the printer detects. Swipe up for more options. Use KlipperScreen's **Back** button to return to Tools.

**To run a command, tap it twice within four seconds.** Check the lane and the prompt before the second tap. Changing the lane or distance cancels the prompt. You can [practice in the simulator](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/preview/?w=480&h=400&lanes=8&scenario=unloaded&settings=tools) without sending commands to a printer.

| Screen | What you can do |
|---|---|
| **Diagnostics** | Check each lane's Prep and Load switches, hub, toolhead, buffer and other reported filament switches. A dash means the reading is unavailable. This screen is read-only. |
| **Lane control** | Select a lane with **◀** or **▶**. With the toolhead unloaded, choose 5, 10, 25 or 50 mm, or enter **Custom mm** (1–50 whole mm). **Feed** moves forward and **Retract** moves backward. **Test spooler** spins the spooler motor. |
| **Swap tool mapping** | Scroll down in **Lane control**. Select another tool to swap its lane assignment with the one shown at the top. Multiple mappings per lane are read-only. |
| **Recovery** | Correct AFC's loaded-lane record or use **Reset AFC** to clear an error when no lane is loaded. See the recovery notes below. |
| **Utilities** | Toggle AFC LEDs, open **Calibration** with the toolhead empty, or run Cut, Brush, Kick, Purge or Park. **Macros can heat the nozzle or move the printer.** Purge runs `AFC_POOP`. |

**Before using Recovery, check the physical filament path.** Use [Unload](#load-or-unload-filament) for a normal filament change. Both of these recovery actions can move a selector.

- **Mark lane loaded** tells AFC which lane is already in the toolhead. It requires that lane's Load switch to detect filament and can engage the motor.
- **Clear loaded lane** clears AFC's record without running the usual unload. Use it only when the filament is already clear.

If a command is dimmed, check that the printer is idle, status is current and bypass is off. The printer must also report the required command and sensors. If you see **Command accepted** or **Unconfirmed**, check the printer before trying again.

[Try lane control in the simulator](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/preview/?w=480&h=272&lanes=8&scenario=unloaded&settings=tools&tool=lane) · [Choose utility shortcuts](#config--backups)

### Toolchangers & hybrid setups

If your printer has more than one toolhead — including mixed MMU + standalone heads, multiple MMUs on different tools, or multiple MMUs sharing a toolhead — AFC Touch detects it automatically. No extra config is needed.

- **Pick up, dock, or unload:** Active heads show **✓ ACTIVE** and **On Shuttle:** in the header. Standalone heads offer **Pick Up Tool** and **Dock Tool** (plus a quick **Dock** button in the header). MMU-fed heads on the shuttle keep **Unload Toolhead** and add **Dock Tool** beside it when supported.
- **Smart layouts & icons:** Odd tool counts arrange evenly (`5×1`, `3×2`, or `4+3` centered on wide displays). Choose **Auto** under **Settings → Display → Icon style** to draw toolheads for standalone heads and spools for MMU lanes.
- **Unit filter bar:** When you have mixed standalone heads or multiple MMU units, a scrollable filter bar appears above the cards (for example, **→ BT-554 (4)**, **AMS (4)**, **● ViViD (4)**, **ACE (4)**, **Toolheads (2)**). Small indicators show which unit has a fault (**!**), is active on the shuttle (**●**), or is up next (**→**).
- **Per-tool temperatures:** Preheat buttons, cold-nozzle warnings, and post-unload cooling automatically target each lane's own extruder heater.

[See toolchanger & multi-MMU screenshots](#toolchangers--multi-mmu)

<details>
<summary>Supported commands & sensor details</summary>

- **Pick up / dock:** uses `AFC_SELECT_TOOL TOOL=<extruder>` and `AFC_UNSELECT_TOOL`.
- **Toolhead LEDs:** **Tools → Utilities** adds **Tool LED on / off** when the printer reports `AFC_SET_TOOLHEAD_LED`.
- **Virtual `tool_start`:** for standalone heads configured with `tool_start: virtual`, **Tools → Recovery** adds **Filament present / absent** (`SET_FILAMENT_SENSOR SENSOR=<extruder>_tool_start ENABLE=<0|1>`), and **Diagnostics** labels the sensor `(virtual)`.
- **Multiple tool mappings:** when AFC reports `multiple_tool_mapping`, existing multi-mapped lanes stay read-only (`SET_MAP` disabled).
- **Single-extruder MMUs:** unaffected — the filter bar stays hidden and existing controls remain unchanged.

</details>

### After a manual unload

Open **⚙ Settings → Nozzle** and choose one option. **These cooling settings can only lower the nozzle target.** If AFC has already set a lower target or switched the heater off, AFC Touch leaves it there.

| Option | What happens after Unload |
|---|---|
| **AFC** (default) | Leave the target set by AFC. |
| **Last load** | Cool to the nozzle target AFC Touch saw when this lane finished loading. If the lane was already loaded when you opened the panel, the target stays unchanged. |
| **Standby** | Use **−5°** and **+5°** to choose a target from 50 to 200 °C. The starting value is 150 °C. |
| **Off** | Set the nozzle target to 0 °C. The bed stays unchanged. |

Keep AFC Touch open until the unload finishes. Cooling applies only to **Unload** from the overview or lane details, outside a print. It skips paused jobs, lane changes, ejects and unloads started elsewhere. The panel checks that AFC is idle, the toolhead is clear and the nozzle is still hotter than the requested target.

Editing spool details keeps cooling scheduled. Starting a new lane action, switching bypass or preheating the nozzle cancels it. If the unload fails or status is missing, cooling is skipped. Check the nozzle target before leaving the printer.

[Screen examples](#screenshots) · [Edit presets and back up settings](#config--backups) · [Uninstall](#uninstall) · [Development](#live-preview--development)

## Screenshots

These examples use the [interactive simulator](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/preview/?w=800&h=480&lanes=4&scenario=normal) with a **BTT HDMI 4.3 (`800×480`)** as the primary reference display. Tap a screenshot to enlarge it. On the touchscreen, swipe up in long lists to see more options.

### Main Layouts (`800×480` BTT HDMI 4.3 / 5 / Pi 7")

| Lanes — 4 vertical bays (`800×480`) | Grid — 2×2 layout (`800×480`, `16pt`) |
|---|---|
| ![Lanes overview 800x480](docs/screenshots/overview-800x480-ams.png) | ![Grid overview 800x480](docs/screenshots/overview-800x480-grid.png) |

| 8 lanes with paging, Z-Bolt theme (`800×480`) | Tool change progress (`800×480`) |
|---|---|
| ![8 lanes Z-Bolt 800x480](docs/screenshots/overview-800x480-zbolt.png) | ![Printing from Lane 2 at tool change 12 of 48](docs/screenshots/printing-800x480.png) |

| Toolhead icon style (`800×480`) | High Contrast (`800×480`) |
|---|---|
| ![Toolhead icon style 800x480](docs/screenshots/overview-800x480-toolhead.png) | ![High contrast 800x480](docs/screenshots/high-contrast-800x480.png) |

### Toolchangers & Multi-MMU

| 5-head toolchanger (`800×480`) | Hybrid MMU + standalone heads (`800×480`) |
|---|---|
| ![Toolchanger overview 800x480](docs/screenshots/toolchanger-800x480.png) | ![Hybrid MMU and toolhead overview 800x480](docs/screenshots/hybrid-800x480.png) |

| Asymmetric multi-MMU `4+2+1` (`800×480`) | 18-lane 6-unit setup (`800×480`) |
|---|---|
| ![Multi-MMU toolchanger with arbitrary lanes per tool 800x480](docs/screenshots/multi-mmu-800x480.png) | ![18-lane 6-unit toolchanger 800x480](docs/screenshots/mega-18lane-800x480.png) |

| MMU-fed shuttle actions (`800×480`) | Interactive simulator Pipe Builder |
|---|---|
| ![MMU-fed toolhead detail showing Unload Toolhead and Dock Tool](docs/screenshots/toolchanger-detail-800x480.png) | ![Drag-and-drop Pipe Builder configuring MMU units and toolheads](docs/screenshots/pipe-builder.png) |

### Common DIY Display Sizes

| K1 / small 4.3" (`480×272`) | BTT TFT35 / 3.5" (`480×320`) |
|---|---|
| ![Overview 480x272](docs/screenshots/overview-480x272.png) | ![Overview 480x320](docs/screenshots/overview-480x320.png) |

| BTT TFT35 `18pt` auto 2×1 (`480×320`) | Square 4" HyperPixel auto 2×2 (`480×480`) |
|---|---|
| ![Overview 480x320 at 18pt](docs/screenshots/overview-480x320-18pt.png) | ![Square overview 480x480](docs/screenshots/overview-480x480.png) |

| BTT HDMI 7 / Pad 7 (`1024×600`) | BTT HDMI 7 Grid `18pt` (`1024×600`) |
|---|---|
| ![Overview 1024x600](docs/screenshots/overview-1024x600.png) | ![Grid overview 1024x600 at 18pt](docs/screenshots/overview-1024x600-grid.png) |

| Wide bar display `18pt` (`1280×400`) | Portrait HDMI 5 (`480×800`) |
|---|---|
| ![Wide bar overview 1280x400](docs/screenshots/overview-1280x400.png) | <img src="docs/screenshots/overview-480x800-portrait.png" alt="Portrait mode 480x800" width="260" /> |

### Virtual Bypass

[Follow the manual feed steps](#manual-feed-with-virtual-bypass) on a 480×272 display with eight lanes.

| 1. Tap the branching arrow beside Prep | 2. Confirm with **Tap Again** |
|---|---|
| ![Unloaded AFC overview with the branching arrow beside the circled Prep checkmark](docs/screenshots/unloaded-480x272.png) | ![Enable bypass prompt with a red Tap Again button](docs/screenshots/enable-bypass-480x272.png) |
| **3. Wait for Bypass On** | **4. Remove the filament, tap the arrow, then Use AFC** |
| ![Bypass active with dimmed lanes and the Edit spools button](docs/screenshots/bypass-480x272.png) | ![Remove filament first reminder with the Use AFC button](docs/screenshots/return-afc-480x272.png) |

### Lane Controls, Settings & Themes (`800×480`)

| Lane actions with toolhead/spool icons (`800×480`) | Text size, layout, icon style, contrast & animations (`800×480`) |
|---|---|
| ![Lane detail 800x480](docs/screenshots/lane-detail-800x480.png) | ![Display settings 800x480](docs/screenshots/settings-800x480.png) |

| Filament and Kalico Smart Mode (`800×480`) | Nozzle standby after unload (`800×480`) |
|---|---|
| ![Filament settings with Toolhead Smart Mode on](docs/screenshots/settings-filament-800x480.png) | ![Nozzle settings with standby set to 150 degrees](docs/screenshots/settings-nozzle-800x480.png) |

| Diagnostics with sample readings (`800×480`) | Lane control and tool mapping (`800×480`) |
|---|---|
| ![Diagnostics with four lanes, hub, buffer and extruder readings](docs/screenshots/diagnostics-800x480.png) | ![Manual movement, spooler test and tool assignments for eight lanes](docs/screenshots/lane-control-800x480.png) |

| Error state — Light theme (`800×480`) | Bypass active (`800×480`) |
|---|---|
| ![Error state light theme 800x480](docs/screenshots/error-800x480-light.png) | ![Bypass active 800x480](docs/screenshots/bypass-800x480.png) |

<p align="center">
  <img src="docs/screenshots/settings-320x480-narrow.png" alt="Narrow portrait settings with Refresh button 320x480" width="240" /><br/>
  <sub>Narrow portrait settings with inline Refresh button (<code>320×480</code>)</sub>
</p>

### Spoolman & Filament Editing (`800×480`)

| Spoolman picker (`800×480`) | New spool brand and material selection (`800×480`) |
|---|---|
| ![Spoolman picker 800x480](docs/screenshots/spoolman-800x480.png) | ![New spool creator 800x480](docs/screenshots/new-spool-800x480.png) |

| Edit material and color (`800×480`) | RGB color editor (`800×480`) |
|---|---|
| ![Edit lane 800x480](docs/screenshots/edit-800x480.png) | ![Color entry with a live swatch and three RGB sliders](docs/screenshots/color-800x480.png) |

---

## Update & Uninstall

### Update

Wait until the printer is idle. In the Mainsail or Fluidd **Update Manager**, update **afc_touch**, then restart KlipperScreen. If you prefer SSH, run these commands from your printer host.

```bash
cd ~/KlipperScreen-AFC-Touch &&
git pull --ff-only &&
sudo systemctl restart KlipperScreen.service
```

Open **AFC → ⚙ → Tools → Diagnostics** to check the new panel and sensor readings.

**Upgrading from v0.1.0 or earlier?** After updating, run `./scripts/install.sh` once from the existing repository to restrict access to the `unmodified_backups` folder. If you use [custom paths](#install), supply them again.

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

**What the uninstaller does:**
- Saves a backup copy of your AFC Touch settings and presets under `~/printer_data/config/AFC_Touch_backup_<timestamp>_*/` so you won't lose them if you reinstall later.
- Restores the original files it changed (while keeping any unrelated edits you made afterward).
- If the official ArmoredTurtle AFC screen add-on was disabled during install, restores any missing official files and **turns it back on** in `KlipperScreen.conf`.
- Removes AFC Touch from KlipperScreen and Moonraker, then restarts KlipperScreen (and Moonraker if installed).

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
| Only two or four lanes visible | Tap the page number with **▶** to see the next lanes. On larger displays, use **▶**. |
| **Feed**, **Retract** or **Test spooler** dimmed | In **Tools → Diagnostics**, check that the toolhead is clear. AFC must report no loaded lane. Turn bypass off and wait for fresh idle status. |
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
| `icon_style` | `auto`, `spool`, `toolhead` | `spool` | Card artwork style (`auto` uses toolhead icons for standalone heads and spools for MMU-fed lanes) |
| `high_contrast` | `true` / `false` | `false` | Pure black/white high-contrast accessibility palette |
| `animations` | `off`, `auto`, `on` | `off` | Slide transitions & spool feed motion (`auto` follows GTK `gtk-enable-animations`) |
| `auto_prompt_insert` | `true` / `false` | `true` | Auto-open picker when filament is inserted into an empty lane |
| `after_unload` | `keep`, `last`, `standby`, `off` | `keep` | [Manual unload cooling](#after-a-manual-unload). `keep` leaves AFC in control. |
| `standby_temp` | 50–200 °C | `150` | Nozzle target for `standby` |
| `macro_shortcuts` | Comma-separated names | `cut, brush, kick, purge, park` | Reorder these names or omit unwanted buttons in **Tools → Utilities**. Leave blank to hide all five. |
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
icon_style = spool
auto_prompt_insert = true
after_unload = keep
standby_temp = 150
macro_shortcuts = cut, brush, kick, purge, park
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

[Open the simulator](https://mysteriousrsa.github.io/KlipperScreen-AFC-Touch/preview/) or open [preview/index.html](preview/index.html) locally. Choose **Normal** to try Unload, **Unloaded** to try bypass, or **Physical bypass** to see the read-only sensor. Use **+ Insert Spool** and **− Remove Spool** to test the picker. Commands appear only in the simulator log.

To try custom toolchanger and multi-MMU setups, open [preview/index.html](preview/index.html) and choose **Toolchanger**, **Hybrid**, **Multi-MMU**, or **18-Lane** — or click **Pipe Builder** (add `?builder=1&topo=mega` to the URL) to drag and drop filament pipes between arbitrary MMU units (`1–8` lanes each) and toolheads. *(The live GitHub Pages link reflects `main` until `toolchanger` is merged.)*

Choose **Unloaded → ⚙ → Tools** to try the maintenance actions or **Printing** to see tool change progress. To open a tool directly, add `?scenario=unloaded&settings=tools&tool=lane` to the preview URL. The other tool names are `diagnostics`, `recovery` and `utilities`.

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

## Project credits

AFC Touch relies on the work of these developers, maintainers and contributors.

| Project | Contribution |
| --- | --- |
| [AFCProject and Armored Turtle](https://github.com/AFCProject/AFC-Klipper-Add-On) | AFC filament control, lane status, commands and [AFC documentation](https://www.afcproject.dev/). Armored Turtle's [KlipperScreen add-on](https://github.com/ArmoredTurtle/AFC-Klipper-Screen-Add-On) also provided a reference for installer migration. |
| [KlipperScreen maintainers and contributors](https://github.com/KlipperScreen/KlipperScreen/graphs/contributors) | The touchscreen application, panel framework, navigation, theming and printer connection. |
| [Klipper](https://github.com/Klipper3d/klipper) and [Moonraker](https://github.com/Arksine/moonraker) | Printer control, [status objects](https://www.klipper3d.org/Status_Reference.html) and the [printer API](https://moonraker.readthedocs.io/en/latest/external_api/printer/). |
| [Kalico](https://github.com/KalicoCrew/kalico) and [Spoolman](https://github.com/Donkie/Spoolman) | Optional toolhead sensor Smart Mode and spool inventory integration. |
| [GTK](https://www.gtk.org/), [PyGObject](https://pygobject.gnome.org/), [GLib](https://docs.gtk.org/glib/), [Pango](https://docs.gtk.org/Pango/) and [Cairo](https://www.cairographics.org/) | The widgets, Python bindings, event loop, text layout and drawing tools used by the panel. |
| [W3C Web Accessibility Initiative](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) | The WCAG contrast guidance used by the theme palette checks. |

## License

MIT — see [LICENSE](LICENSE).

---

I am not a developer, this isn't even vibe-coded, its full on cuck-coded.
Any and all help or feedback is appreciated
