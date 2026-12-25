# -*- coding: utf-8 -*-
"""
Time Tracker Engine for Project Time Tracker QGIS Plugin.

Handles all time-tracking logic:
  - Starting / stopping / pausing / resuming tracking
  - Idle detection via a periodic check timer
  - Persisting accumulated time to QGIS project custom variables
  - Emitting signals so the UI can stay in sync
"""

import logging
from datetime import datetime, timedelta

from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal
from qgis.core import QgsProject, QgsMessageLog, Qgis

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

    def save_time_to_project(self):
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
        if not self._session_counted or VAR_SESSION_COUNT not in variables:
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
