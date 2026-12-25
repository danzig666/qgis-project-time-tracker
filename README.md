<p align="center">
  <img src="icon.png" width="96" alt="Project Time Tracker icon">
</p>

<h1 align="center">Project Time Tracker for QGIS</h1>

<p align="center">
  Tracks how long you actually spend working on each QGIS project. Idle time is skipped, and the total is saved inside the <code>.qgz</code> file.
</p>

<p align="center">
  <img alt="QGIS 3.16+" src="https://img.shields.io/badge/QGIS-3.16%2B-589632?logo=qgis&logoColor=white">
  <img alt="QGIS 4" src="https://img.shields.io/badge/QGIS-4.x-589632?logo=qgis&logoColor=white">
  <img alt="Qt5 and Qt6" src="https://img.shields.io/badge/Qt-5%20%7C%206-41CD52?logo=qt&logoColor=white">
  <img alt="License GPL-2.0+" src="https://img.shields.io/badge/license-GPL--2.0%2B-blue">
</p>

---

## Why

A QGIS window that stays open all day doesn't mean a day of work. This plugin counts only the minutes when you are actually using QGIS: moving the mouse, clicking, typing, scrolling, or using a tablet pen. When you stop, it pauses. When you come back, it picks up again. The running total is saved inside the project, so it stays with the file when you move it, share it, or open it on another machine.

It works for billing clients by the hour, filling in timesheets, or checking how long a mapping job took.

## Features

- **Tracking starts on its own.** It begins when you open or create a project. You can turn this off.
- **Idle detection.** After a set time with no input (1–30 min, default 1 min), tracking pauses. Any mouse or keyboard input resumes it.
- **Time is saved in the project.** The total is stored as project variables. It needs no database or sidecar file, and it moves with the `.qgz`.
- **Crash-safe.** The total is saved every 5 minutes, whenever tracking pauses for idle, when you save the project, and when QGIS closes.
- **Unsaved time isn't lost.** If you close a project without saving it, the time since the last save is kept in your QGIS settings and added when you open the project again from the same place.
- **Doesn't mark the project as changed.** Updating the time counter won't make QGIS ask you to save a project you haven't touched.
- **Status bar readout.** A permanent `⏱ 2h 35m` label is colour-coded:
  - 🟢 **green**: tracking
  - 🟠 **amber**: paused, idle
  - ⚪ **grey**: stopped
- **Toolbar and menu.** A start/stop button and a settings button, also under *Plugins → Project Time Tracker*.
- **Project statistics.** Total time, number of sessions, date first tracked, and last save time.
- **Two display formats.** `2h 35m` or decimal `2.58 h`, which is easy to paste into invoices.
- **Reset.** Clears a project's tracked time after asking you to confirm.
- **Languages.** English and Hungarian, picked from the QGIS locale.

## Compatibility

| QGIS | Qt | Status |
|---|---|---|
| 3.16 – 3.44 | Qt 5 | ✅ Supported (tested on 3.44.9 / Qt 5.15) |
| 4.x | Qt 6 | ✅ Supported (tested on 4.2.2 / Qt 6.11) |

The same code runs on both. It uses the `qgis.PyQt` shim and fully scoped enums, and `metadata.txt` declares `supportsQt6=True`.

## Installation

### From ZIP

1. Download this repository as a ZIP: **Code → Download ZIP**.
2. In QGIS, open **Plugins → Manage and Install Plugins… → Install from ZIP**.
3. Select the ZIP and click **Install Plugin**.

### Manually

Copy (or `git clone`) this folder into your QGIS profile's plugin directory, then enable **Project Time Tracker** in the Plugin Manager:

| OS | Path |
|---|---|
| Windows | `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\` |
| Linux | `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/` |
| macOS | `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/` |

> On QGIS 4 the profile folder is `QGIS4` instead of `QGIS3`.

```bash
git clone https://github.com/danzig666/qgis-project-time-tracker.git project_time_tracker
```

## Usage

1. Open or create a project. Tracking starts on its own, and the status bar shows `⏱ 0m` in green.
2. Work as usual. The counter goes up by one for every minute you are active.
3. Step away. After the idle threshold passes, the label turns amber and the counter stops. Move the mouse and it continues.
4. Save the project. The total is stored in the project file.
5. Click the **clock button** to stop or start tracking by hand. Click the **gear button** to see statistics and change settings.

### Settings

| Setting | Default | Description |
|---|---|---|
| Idle threshold | 1 min | Minutes without input before tracking pauses (1–30). |
| Auto-start | On | Start tracking when a project is opened or created. |
| Notifications | On | Show idle and resume messages in the QGIS message bar. |
| Display format | `2h 35m` | Hours and minutes, or decimal hours. |

Settings are per user and stored under `time_tracker/` in the QGIS settings.

### Reading the data

Tracked time is saved as ordinary **project variables**. You can see them under *Project → Properties → Variables*, and you can use them in expressions, labels, or print layouts:

| Variable | Example | Meaning |
|---|---|---|
| `time_tracker_total_minutes` | `155` | Total active minutes |
| `time_tracker_session_count` | `12` | Number of times the total has been saved |
| `time_tracker_created_date` | `2026-09-18` | Date tracking first started on this project |
| `time_tracker_last_save` | `2026-09-18T14:02:11` | Last time the counter was saved |

For example, to put the hours worked on a print layout:

```
format_number(to_int(@time_tracker_total_minutes) / 60, 2) || ' h'
```

## How it works

```
QgsApplication ──(global event filter)──▶ ActivityEventFilter
                                               │ activity_detected
                                               ▼
   QTimer 60 s ──▶ TimeTrackerEngine ◀── QTimer 10 s (idle check)
                        │  time_updated / paused / resumed
                        ▼
              TimeTracker (toolbar, status bar, dialog)
                        │
                        ▼
          QgsProject custom variables (saved in .qgz)
```

| File | Role |
|---|---|
| `time_tracker.py` | Plugin entry point. Handles the UI and reacts to projects opening, closing, and saving. |
| `time_tracker_engine.py` | Timers, idle detection, and saving the total to the project. |
| `activity_event_filter.py` | Global Qt event filter that spots user input. |
| `time_tracker_dialog.py` | Settings and statistics dialog. |
| `i18n.py` | English and Hungarian strings. |

Time is counted in whole minutes. A minute counts only if you were active during it. As a guard against system clock jumps, a single project's total is capped.

## Contributing

Issues and pull requests are welcome. New translations are especially welcome: add a column to `_STRINGS` in `i18n.py`.

## License

[GNU General Public License v2.0 or later](LICENSE), the same as QGIS.
