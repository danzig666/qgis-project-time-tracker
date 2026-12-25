# -*- coding: utf-8 -*-
"""
Project Time Tracker — Main Plugin Class.

Wires together the TimeTrackerEngine, ActivityEventFilter, and UI elements
(toolbar button, status-bar label, menu entry, settings dialog).
"""

from __future__ import annotations

from qgis.PyQt.QtWidgets import QLabel, QToolBar, QToolButton
from qgis.PyQt.QtGui import QIcon, QColor, QPainter, QPixmap

try:  # Qt6: QAction lives in QtGui
    from qgis.PyQt.QtGui import QAction
except ImportError:  # Qt5: QAction lives in QtWidgets
    from qgis.PyQt.QtWidgets import QAction
from qgis.PyQt.QtCore import Qt, QSize
from qgis.core import (
    QgsProject, QgsApplication, QgsSettings, QgsMessageLog, Qgis,
)

from .time_tracker_engine import TimeTrackerEngine
from .activity_event_filter import ActivityEventFilter
from .time_tracker_dialog import TimeTrackerDialog, SETTINGS_PREFIX
from .i18n import tr

PLUGIN_NAME = tr('plugin_name')


def _s() -> QgsSettings:
    return QgsSettings()


# --------------------------------------------------------------------------- #
# Tiny helper: build a coloured clock icon on the fly (no external file)       #
# --------------------------------------------------------------------------- #

def _make_icon(color: str = '#27ae60') -> QIcon:
    """Create a simple clock-face icon with the given fill colour."""
    size = 24
    px = QPixmap(size, size)
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Outer circle
    painter.setBrush(QColor(color))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(1, 1, size - 2, size - 2)

    # Clock hands (white)
    painter.setPen(QColor('white'))
    cx, cy = size // 2, size // 2
    # Hour hand (pointing ~10 o'clock)
    painter.drawLine(cx, cy, cx - 4, cy - 5)
    # Minute hand (pointing ~12 o'clock)
    painter.drawLine(cx, cy, cx, cy - 8)

    painter.end()
    return QIcon(px)


ICON_ACTIVE = _make_icon('#27ae60')   # green
ICON_IDLE = _make_icon('#f39c12')     # amber
ICON_STOPPED = _make_icon('#7f8c8d')  # grey


class TimeTracker:
    """Main QGIS plugin class for Project Time Tracker."""

    def __init__(self, iface):
        self.iface = iface
        self._engine: TimeTrackerEngine | None = None
        self._event_filter: ActivityEventFilter | None = None

        # UI elements (created in initGui)
        self._toolbar_btn: QToolButton | None = None
        self._status_label: QLabel | None = None
        self._action_toggle: QAction | None = None
        self._action_settings: QAction | None = None
        self._toolbar = None

    # ------------------------------------------------------------------ #
    # QGIS plugin lifecycle                                                #
    # ------------------------------------------------------------------ #

    def initGui(self):  # noqa: N802
        """Called by QGIS when the plugin is enabled."""
        # Create engine
        self._engine = TimeTrackerEngine()

        # Apply saved settings
        self._apply_settings_to_engine()

        # Create event filter and install it
        self._event_filter = ActivityEventFilter()
        self._event_filter.activity_detected.connect(
            self._engine.reset_activity_timestamp
        )
        QgsApplication.instance().installEventFilter(self._event_filter)

        # Connect engine signals to UI updater
        self._engine.tracking_started.connect(self._on_tracking_started)
        self._engine.tracking_paused.connect(self._on_tracking_paused)
        self._engine.tracking_resumed.connect(self._on_tracking_resumed)
        self._engine.time_updated.connect(self._update_ui)

        # Build toolbar
        self._build_toolbar()

        # Build status bar label
        self._build_status_label()

        # Connect QGIS project signals
        proj = QgsProject.instance()
        proj.readProject.connect(self._on_project_opened)     # existing project loaded
        proj.writeProject.connect(self._on_project_write)     # before the file is written
        proj.projectSaved.connect(self._on_project_saved)     # after the file is written
        proj.cleared.connect(self._on_project_cleared)        # project wiped (close/new)
        self.iface.newProjectCreated.connect(self._on_new_project)  # blank new project
        QgsApplication.instance().aboutToQuit.connect(self._on_about_to_quit)

        # If a project is already open when the plugin loads, start tracking
        if QgsProject.instance().fileName():
            self._start_tracking_for_project(load_existing=True, from_file=False)

        self._log("Plugin initialized.")

    def unload(self):
        """Called by QGIS when the plugin is disabled."""
        # Disconnect project signals
        try:
            proj = QgsProject.instance()
            proj.readProject.disconnect(self._on_project_opened)
            proj.writeProject.disconnect(self._on_project_write)
            proj.projectSaved.disconnect(self._on_project_saved)
            proj.cleared.disconnect(self._on_project_cleared)
            self.iface.newProjectCreated.disconnect(self._on_new_project)
            QgsApplication.instance().aboutToQuit.disconnect(self._on_about_to_quit)
        except Exception:
            pass

        # Stop tracking and save
        if self._engine:
            self._engine.stop_tracking()
            self._engine.close_project()

        # Remove event filter
        if self._event_filter:
            QgsApplication.instance().removeEventFilter(self._event_filter)
            self._event_filter = None

        # Remove toolbar
        if self._toolbar:
            self.iface.mainWindow().removeToolBar(self._toolbar)
            self._toolbar.deleteLater()
            self._toolbar = None

        # Remove status bar label
        if self._status_label:
            self.iface.statusBarIface().removeWidget(self._status_label)
            self._status_label.deleteLater()
            self._status_label = None

        # Remove menu actions
        self.iface.removePluginMenu(PLUGIN_NAME, self._action_toggle)
        self.iface.removePluginMenu(PLUGIN_NAME, self._action_settings)
        self._action_toggle.deleteLater()
        self._action_settings.deleteLater()

        self._log("Plugin unloaded.")

    # ------------------------------------------------------------------ #
    # UI construction                                                      #
    # ------------------------------------------------------------------ #

    def _build_toolbar(self):
        """Create a dedicated toolbar with toggle and settings buttons."""
        self._toolbar = QToolBar(PLUGIN_NAME, self.iface.mainWindow())
        self._toolbar.setObjectName('TimeTrackerToolbar')
        self._toolbar.setIconSize(QSize(24, 24))
        self.iface.mainWindow().addToolBar(self._toolbar)

        # Toggle action
        self._action_toggle = QAction(ICON_STOPPED, tr('start_tracking'), self.iface.mainWindow())
        self._action_toggle.setCheckable(True)
        self._action_toggle.setToolTip(tr('toolbar_toggle_tooltip'))
        self._action_toggle.triggered.connect(self.toggle_tracking)
        self._toolbar.addAction(self._action_toggle)

        # Settings action
        self._action_settings = QAction(
            QgsApplication.getThemeIcon('/mActionOptions.svg'),
            tr('settings_btn'),
            self.iface.mainWindow(),
        )
        self._action_settings.setToolTip(tr('toolbar_settings_tooltip'))
        self._action_settings.triggered.connect(self.open_settings)
        self._toolbar.addAction(self._action_settings)

        # Also add to Plugins menu
        self.iface.addPluginToMenu(PLUGIN_NAME, self._action_toggle)
        self.iface.addPluginToMenu(PLUGIN_NAME, self._action_settings)

    def _build_status_label(self):
        """Add a persistent label to the QGIS status bar."""
        self._status_label = QLabel(tr('status_no_project'))
        self._status_label.setToolTip(tr('status_label_tooltip'))
        self._status_label.setStyleSheet("QLabel { padding: 0 6px; color: #7f8c8d; }")
        self.iface.statusBarIface().addPermanentWidget(self._status_label)

    # ------------------------------------------------------------------ #
    # Public slots                                                         #
    # ------------------------------------------------------------------ #

    def toggle_tracking(self):
        """Manually start or stop tracking via the toolbar button."""
        if not self._engine:
            return

        if self._engine.is_started:
            self._engine.stop_tracking()
            self._set_ui_state('stopped')
        else:
            self._engine.start_tracking()
            # UI will update via tracking_started signal

    def open_settings(self):
        """Show the settings dialog."""
        if not self._engine:
            return
        dlg = TimeTrackerDialog(self._engine, self.iface.mainWindow())
        dlg.exec()
        # Re-apply any changed settings
        self._apply_settings_to_engine()

    # ------------------------------------------------------------------ #
    # Project signal handlers                                              #
    # ------------------------------------------------------------------ #

    def _on_project_opened(self):
        """Called when an existing project file is loaded (readProject signal)."""
        self._start_tracking_for_project(load_existing=True)

    def _on_new_project(self):
        """Called when a blank new project is created (newProjectCreated signal)."""
        self._start_tracking_for_project(load_existing=False)

    def _start_tracking_for_project(self, load_existing: bool, from_file: bool = True):
        """Start tracking for an opened project or a brand-new blank one."""
        if not self._engine:
            return

        # Keep project transitions idempotent and avoid persisting the old
        # session into a freshly cleared blank project.
        self._engine.stop_tracking(persist=False)
        self._engine.close_project()
        self._engine.total_project_time = 0

        if load_existing:
            self._engine.open_project(from_file)
        else:
            self._engine.clear_project_time_data()

        auto_start = _s().value(SETTINGS_PREFIX + 'auto_start', True, type=bool)
        if auto_start:
            self._engine.start_tracking(load_existing=load_existing)
        else:
            # The time was loaded above for display even if not auto-starting.
            self._update_ui(self._engine.total_project_time)
            self._set_ui_state('stopped')

    def _on_project_cleared(self):
        """Called when QgsProject is cleared during close/new/open transitions."""
        if self._engine:
            # Persisting here can leak the previous project's tracked total into
            # the newly cleared blank project shown by QGIS during Project -> New.
            self._engine.stop_tracking(persist=False)
            # The unsaved minutes are kept outside the project instead.
            self._engine.close_project()
        self._set_ui_state('stopped')
        if self._status_label:
            self._status_label.setText("⏱ —")

    def _on_project_write(self, *_args):
        """Called while the project is being saved — persist time variables.

        projectSaved would be too late: the file is already written by then, so
        the minutes counted since the last periodic save would be missing from it.
        """
        if self._engine:
            self._engine.project_about_to_be_saved()
            if self._engine.is_started:
                self._engine.save_time_to_project()

    def _on_project_saved(self):
        """Called after the project file has been written."""
        if self._engine:
            self._engine.project_saved()

    def _on_about_to_quit(self):
        """Emergency save before QGIS exits."""
        if self._engine:
            self._engine.stop_tracking()
            self._engine.close_project()

    # ------------------------------------------------------------------ #
    # Engine signal handlers                                               #
    # ------------------------------------------------------------------ #

    def _on_tracking_started(self):
        self._set_ui_state('active')
        self._show_notification(tr('notif_started'), Qgis.MessageLevel.Info)

    def _on_tracking_paused(self):
        self._set_ui_state('idle')
        show = _s().value(SETTINGS_PREFIX + 'show_notifications', True, type=bool)
        if show:
            self._show_notification(tr('notif_idle'), Qgis.MessageLevel.Warning)

    def _on_tracking_resumed(self):
        self._set_ui_state('active')
        show = _s().value(SETTINGS_PREFIX + 'show_notifications', True, type=bool)
        if show:
            self._show_notification(tr('notif_resumed'), Qgis.MessageLevel.Info)

    # ------------------------------------------------------------------ #
    # UI update helpers                                                    #
    # ------------------------------------------------------------------ #

    def _update_ui(self, total_minutes: int):
        """Refresh status label and toolbar tooltip with current time."""
        fmt = _s().value(SETTINGS_PREFIX + 'display_format', 'hm', type=str)
        if fmt == 'decimal':
            text = TimeTrackerEngine.format_time_decimal(total_minutes)
        else:
            text = TimeTrackerEngine.format_time(total_minutes)

        if self._status_label:
            self._status_label.setText(f"⏱ {text}")

        if self._action_toggle:
            toggle_text = tr('click_stop') if (self._engine and self._engine.is_started) else tr('click_start')
            self._action_toggle.setToolTip(
                f"{tr('plugin_name')} — {text} {tr('accumulated')}\n{toggle_text}"
            )

    def _set_ui_state(self, state: str):
        """Update icon and colour coding: 'active', 'idle', or 'stopped'."""
        if state == 'active':
            icon = ICON_ACTIVE
            color = '#27ae60'   # green
            checked = True
        elif state == 'idle':
            icon = ICON_IDLE
            color = '#f39c12'   # amber
            checked = True
        else:  # stopped
            icon = ICON_STOPPED
            color = '#7f8c8d'   # grey
            checked = False

        if self._action_toggle:
            self._action_toggle.setIcon(icon)
            self._action_toggle.setChecked(checked)

        if self._status_label:
            self._status_label.setStyleSheet(
                f"QLabel {{ padding: 0 6px; color: {color}; font-weight: bold; }}"
            )

    def _show_notification(self, message: str, level=Qgis.MessageLevel.Info):
        """Push a message to the QGIS message bar."""
        self.iface.messageBar().pushMessage(PLUGIN_NAME, message, level=level, duration=4)

    # ------------------------------------------------------------------ #
    # Settings helpers                                                     #
    # ------------------------------------------------------------------ #

    def _apply_settings_to_engine(self):
        """Read QgsSettings and apply them to the running engine."""
        if not self._engine:
            return
        idle_min = _s().value(SETTINGS_PREFIX + 'idle_threshold_minutes', 1, type=int)
        self._engine.idle_threshold = idle_min * 60

    # ------------------------------------------------------------------ #
    # Logging                                                              #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _log(message: str):
        QgsMessageLog.logMessage(message, PLUGIN_NAME, Qgis.MessageLevel.Info)
