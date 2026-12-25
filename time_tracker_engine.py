# -*- coding: utf-8 -*-
"""
Time Tracker Engine for Project Time Tracker QGIS Plugin.

Handles all time-tracking logic:
  - Starting / stopping / pausing / resuming tracking
  - Idle detection via a periodic check timer
  - Persisting accumulated time to QGIS project custom variables
  - Keeping the time missing from the project file in the QGIS settings
  - Emitting signals so the UI can stay in sync
"""

import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timedelta

from qgis.PyQt.QtCore import QLockFile, QObject, QTimer, pyqtSignal
from qgis.core import QgsApplication, QgsProject, QgsMessageLog, QgsSettings, Qgis

log = logging.getLogger(__name__)

# Keys used in QgsProject custom variables
VAR_TOTAL_MINUTES = 'time_tracker_total_minutes'
VAR_LAST_SAVE = 'time_tracker_last_save'
VAR_SESSION_COUNT = 'time_tracker_session_count'
VAR_CREATED_DATE = 'time_tracker_created_date'
TRACKED_VARIABLE_KEYS = (
    VAR_TOTAL_MINUTES,
    VAR_LAST_SAVE,
    VAR_SESSION_COUNT,
    VAR_CREATED_DATE,
)

# How often (ms) we increment the minute counter
UPDATE_INTERVAL_MS = 60_000   # 1 minute

# How often (ms) we check for idle state
IDLE_CHECK_INTERVAL_MS = 10_000  # 10 seconds

# Save to project every N increments (i.e. every N minutes)
AUTOSAVE_EVERY_N_MINUTES = 5

# Maximum believable single session (minutes) — guards against clock jumps
MAX_SESSION_MINUTES = 12 * 60  # 12 hours

# Settings group for the minutes that are not in the saved project file yet
UNSAVED_GROUP = 'time_tracker/unsaved/'


class UnsavedTime:
    """Minutes counted since the project file was last saved.

    QGIS does not offer to save a project when only the counter changed, so
    these minutes are kept in the QGIS settings and are added when the project
    is opened again. Each QGIS window writes its own entry per project path:

      minutes  time missing from the project file
      stamp    'last save' variable of the project that already contains these
               minutes, empty if they are in no variable. A project file with
               the same stamp was saved with them, so they must not be added.
      closed   the window has closed the project. An open entry belongs to
               another window, unless that one crashed (its lock file is free).
    """

    def __init__(self):
        self.minutes: int = 0
        self.key: str = ''  # project the minutes belong to
        self._stamp: str = ''
        self._window_id: str = uuid.uuid4().hex
        self._lock = None

    @staticmethod
    def project_key() -> str:
        """Return the settings key of the open project ('' if it has no file)."""
        project = QgsProject.instance()
        path = project.absoluteFilePath() or project.fileName()
        if not path:
            return ''
        return hashlib.sha256(os.path.normcase(path).encode('utf-8')).hexdigest()[:32]

    @staticmethod
    def file_state():
        """Return what changes when the project file is written, None if it has no file."""
        path = QgsProject.instance().absoluteFilePath()
        if not path:
            return None
        try:
            stat = os.stat(path)
        except OSError:
            return ()
        return (stat.st_mtime_ns, stat.st_size)

    def add_minute(self):
        self.minutes += 1
        self._stamp = ''

    def store(self, stamp=None, closed: bool = False):
        """Write this window's entry; remove it if there is nothing to keep."""
        if stamp is not None:
            self._stamp = stamp
        if not self.key:
            return
        settings = QgsSettings()
        name = UNSAVED_GROUP + self.key + '/' + self._window_id
        if self.minutes > 0:
            if self._lock is None:
                self._lock = self._lock_file(self._window_id)
                self._lock.tryLock(0)
            settings.setValue(name, json.dumps(
                {'minutes': self.minutes, 'stamp': self._stamp, 'closed': closed}))
        else:
            settings.remove(name)
        settings.sync()

    def open_project(self, project_stamp: str, from_file: bool) -> int:
        """Take over the entries left behind for the open project.

        Returns the minutes missing from the project variables.
        """
        self.close_project()
        self.key = self.project_key()
        if not self.key:
            return 0
        missing = 0
        for entry in self._take_entries(self.key):
            minutes = entry['minutes']
            if not entry['stamp'] or entry['stamp'] != project_stamp:
                missing += minutes
                self.minutes += minutes
            elif not from_file and not self._saved_after(project_stamp):
                # The plugin was reloaded: in the variables, but not in the file
                self.minutes += minutes
        self.store(project_stamp)
        return missing

    def close_project(self):
        """Leave the entry for the next time the project is opened."""
        self.store(closed=True)
        self.minutes = 0
        self.key = ''
        self._stamp = ''
        if self._lock is not None:
            self._lock.unlock()
            self._lock = None

    def project_saved(self):
        """The open project's file contains all the minutes now."""
        key = self.project_key()
        if key != self.key:
            # Saved under another name, this may have replaced another project
            self.minutes = 0
            self.store()
            self.key = key
            self._take_entries(key)
        self.minutes = 0
        self.store()

    def _take_entries(self, key: str) -> list:
        """Remove and return the entries that no open window uses."""
        settings = QgsSettings()
        settings.sync()  # see what the other windows wrote
        settings.beginGroup(UNSAVED_GROUP + key)
        entries = []
        for window_id in settings.childKeys():
            try:
                entry = json.loads(settings.value(window_id, '', type=str))
                entry = {'minutes': max(0, int(entry['minutes'])),
                         'stamp': str(entry['stamp']), 'closed': bool(entry['closed'])}
            except (ValueError, TypeError, KeyError):
                continue
            if not entry['closed']:
                lock = self._lock_file(window_id)
                if not lock.tryLock(0):
                    continue
                lock.unlock()
            settings.remove(window_id)
            entries.append(entry)
        settings.endGroup()
        return entries

    @staticmethod
    def _lock_file(window_id: str) -> QLockFile:
        lock = QLockFile(os.path.join(
            QgsApplication.qgisSettingsDirPath(), f'time_tracker_{window_id}.lock'))
        lock.setStaleLockTime(0)  # only the end of the process frees it
        return lock

    @staticmethod
    def _saved_after(stamp: str) -> bool:
        saved = QgsProject.instance().lastSaveDateTime()
        try:
            return saved.isValid() and saved.toPyDateTime() > datetime.fromisoformat(stamp)
        except ValueError:
            return False


class TimeTrackerEngine(QObject):
    """Core time-tracking engine.

    Signals
    -------
    tracking_started()
        Emitted when tracking begins (fresh start or resume after idle).
    tracking_paused()
        Emitted when idle is detected and tracking pauses.
    tracking_resumed()
        Emitted when activity is detected after an idle pause.
    time_updated(int)
        Emitted every minute (and on resume) with the new total minutes.
    """

    tracking_started = pyqtSignal()
    tracking_paused = pyqtSignal()
    tracking_resumed = pyqtSignal()
    time_updated = pyqtSignal(int)

    # ------------------------------------------------------------------ #
    # Construction / destruction                                           #
    # ------------------------------------------------------------------ #

    def __init__(self, parent=None):
        super().__init__(parent)

        # Accumulated minutes stored in the project
        self.total_project_time: int = 0

        # Whether the engine is actively counting (not idle, not stopped)
        self.is_tracking: bool = False

        # Whether the engine has been started at all for this project
        self.is_started: bool = False

        # Timestamp of the last detected user activity
        self.last_activity_time: datetime = datetime.now()

        # Idle threshold in seconds (configurable via settings)
        self.idle_threshold: int = 60  # 1 minute default

        # How many minutes have elapsed since the last project save
        self._minutes_since_save: int = 0

        # Minutes that are missing from the project file
        self._unsaved = UnsavedTime()
        self._file_state = None

        # Whether the running session is already included in the session count
        self._session_counted: bool = False

        # Timer: fires every minute to increment the counter
        self._update_timer = QTimer(self)
        self._update_timer.setInterval(UPDATE_INTERVAL_MS)
        self._update_timer.timeout.connect(self._on_update_timer)

        # Timer: fires every 10 s to check idle state
        self._idle_check_timer = QTimer(self)
        self._idle_check_timer.setInterval(IDLE_CHECK_INTERVAL_MS)
        self._idle_check_timer.timeout.connect(self._check_idle_status)

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    def open_project(self, from_file: bool = True):
        """Load the time of the project and add what was not saved last time.

        *from_file* is False if the project was already open before the plugin.
        """
        self.load_time_from_project()
        stamp = str(QgsProject.instance().customVariables().get(VAR_LAST_SAVE, ''))
        missing = self._unsaved.open_project(stamp, from_file)
        if missing:
            self.total_project_time += missing
            self.save_time_to_project(count_session=False)
            self._log(f"Added {missing} min that were not saved with the project.")

    def close_project(self):
        """Keep the unsaved time of the project that is being closed."""
        self._unsaved.close_project()

    def project_about_to_be_saved(self):
        """Called before the project file is written."""
        self._file_state = self._unsaved.file_state()

    def project_saved(self):
        """Called when QGIS reports the project as saved."""
        saved_key = self._unsaved.project_key()
        original_key = self._unsaved.key
        old_state = self._file_state

        def check():
            if (self._unsaved.key == original_key
                    and self._unsaved.project_key() == saved_key
                    and (old_state is None or self._unsaved.file_state() != old_state)):
                self._unsaved.project_saved()

        # Check later: the signal comes before the .qgz file is really replaced,
        # and a tool that only writes a copy restores the original file name.
        # If the project is closed until then, the stamp of the entry is enough.
        QTimer.singleShot(0, check)

    def discard_unsaved_time(self):
        """Forget the unsaved time after the user has reset the project time."""
        self._unsaved.minutes = 0
        self._unsaved.store()

    def start_tracking(self, load_existing: bool = True):
        """Start tracking for the current project session.

        Loads existing time from the project, then starts both timers.
        Safe to call even if already started (idempotent).
        """
        if self.is_started:
            return

        if load_existing:
            self.load_time_from_project()
        else:
            self.total_project_time = 0
        self.last_activity_time = datetime.now()
        self.is_tracking = True
        self.is_started = True
        self._minutes_since_save = 0
        self._session_counted = False

        self._update_timer.start()
        self._idle_check_timer.start()

        self._log(f"Tracking started. Total so far: {self.total_project_time} min")
        self.tracking_started.emit()
        self.time_updated.emit(self.total_project_time)

    def stop_tracking(self, persist: bool = True):
        """Stop tracking and persist time to the project.

        Safe to call even if not started (idempotent).
        """
        if not self.is_started:
            return

        self._update_timer.stop()
        self._idle_check_timer.stop()

        self.is_tracking = False
        self.is_started = False

        if persist:
            self.save_time_to_project()
        self._minutes_since_save = 0
        self._log(
            f"Tracking stopped. Total: {self.total_project_time} min"
            f" (persisted={persist})"
        )

    def pause_tracking(self):
        """Pause time accumulation (idle detected).

        Timers keep running so we can detect when the user returns.
        """
        if not self.is_tracking:
            return

        self.is_tracking = False
        self.save_time_to_project()
        self._log("Tracking paused (idle).")
        self.tracking_paused.emit()

    def resume_tracking(self):
        """Resume time accumulation after an idle pause."""
        if self.is_tracking or not self.is_started:
            return

        self.last_activity_time = datetime.now()
        self.is_tracking = True
        self._log("Tracking resumed.")
        self.tracking_resumed.emit()
        self.time_updated.emit(self.total_project_time)

    def reset_activity_timestamp(self):
        """Called by the event filter whenever user activity is detected."""
        self.last_activity_time = datetime.now()
        if self.is_started and not self.is_tracking:
            self.resume_tracking()

    # ------------------------------------------------------------------ #
    # Persistence                                                          #
    # ------------------------------------------------------------------ #

    def save_time_to_project(self, count_session: bool = True):
        """Write accumulated time to QgsProject custom variables.

        QgsProject has no setCustomVariable() (singular).  The correct API is
        setCustomVariables() which replaces the *entire* dict, so we read the
        existing variables first and merge our keys in.
        """
        project = QgsProject.instance()
        if not project:
            return

        # Capture original dirty state
        was_dirty = project.isDirty()

        # Guard: never write negative values
        minutes = max(0, self.total_project_time)

        # Read existing variables so we don't clobber unrelated keys
        variables = dict(project.customVariables())

        # Count every session once, however often it is saved
        count = int(variables.get(VAR_SESSION_COUNT, 0))
        if count_session and (
                not self._session_counted or VAR_SESSION_COUNT not in variables):
            count += 1
            self._session_counted = True

        # Record creation date on first save
        if VAR_CREATED_DATE not in variables:
            variables[VAR_CREATED_DATE] = datetime.now().date().isoformat()

        variables[VAR_TOTAL_MINUTES] = str(minutes)
        variables[VAR_LAST_SAVE] = datetime.now().isoformat()
        variables[VAR_SESSION_COUNT] = str(count)

        project.setCustomVariables(variables)

        # Restore dirty state — setting variables always marks project as dirty
        if not was_dirty:
            project.setDirty(False)

        self._unsaved.store(variables[VAR_LAST_SAVE])

        self._minutes_since_save = 0
        self._log(f"Saved {minutes} min (dirty={was_dirty}).")

    def clear_project_time_data(self):
        """Remove this plugin's custom variables from the current project."""
        project = QgsProject.instance()
        if not project:
            return

        was_dirty = project.isDirty()
        variables = dict(project.customVariables())

        for key in TRACKED_VARIABLE_KEYS:
            variables.pop(key, None)

        project.setCustomVariables(variables)

        if not was_dirty:
            project.setDirty(False)

        self._log("Cleared tracked time variables from current project.")

    def load_time_from_project(self):
        """Read accumulated time from QgsProject custom variables."""
        project = QgsProject.instance()
        if not project:
            self.total_project_time = 0
            return

        variables = project.customVariables()
        raw = variables.get(VAR_TOTAL_MINUTES, '0')

        try:
            minutes = int(raw)
            # Sanity check: cap at a reasonable maximum
            self.total_project_time = max(0, min(minutes, MAX_SESSION_MINUTES * 365))
        except (ValueError, TypeError):
            self.total_project_time = 0

        self._log(f"Loaded {self.total_project_time} min from project variables.")

    # ------------------------------------------------------------------ #
    # Timer callbacks (private)                                            #
    # ------------------------------------------------------------------ #

    def _on_update_timer(self):
        """Called every minute. Increments counter if actively tracking."""
        if not self.is_tracking:
            return

        # Guard against clock jumps: if last activity was unrealistically
        # long ago, don't count this minute.
        idle_seconds = (datetime.now() - self.last_activity_time).total_seconds()
        if idle_seconds > self.idle_threshold + UPDATE_INTERVAL_MS / 1000:
            return

        self.total_project_time += 1
        self._unsaved.add_minute()
        self._minutes_since_save += 1

        self._log(f"Tick → {self.total_project_time} min total.")
        self.time_updated.emit(self.total_project_time)

        # Periodic project save
        if self._minutes_since_save >= AUTOSAVE_EVERY_N_MINUTES:
            self.save_time_to_project()

    def _check_idle_status(self):
        """Called every 10 s. Pauses tracking when idle threshold exceeded."""
        if not self.is_started:
            return

        idle_seconds = (datetime.now() - self.last_activity_time).total_seconds()

        if self.is_tracking and idle_seconds >= self.idle_threshold:
            self._log(f"Idle for {idle_seconds:.0f}s — pausing.")
            self.pause_tracking()

    # ------------------------------------------------------------------ #
    # Helpers                                                              #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _log(message: str):
        QgsMessageLog.logMessage(message, 'Project Time Tracker', Qgis.MessageLevel.Info)

    @staticmethod
    def format_time(total_minutes: int) -> str:
        """Return a human-readable string like '2h 35m' or '45m'."""
        total_minutes = max(0, total_minutes)
        hours, mins = divmod(total_minutes, 60)
        if hours:
            return f"{hours}h {mins:02d}m"
        return f"{mins}m"

    @staticmethod
    def format_time_decimal(total_minutes: int) -> str:
        """Return decimal hours like '2.58 h'."""
        return f"{total_minutes / 60:.2f} h"
