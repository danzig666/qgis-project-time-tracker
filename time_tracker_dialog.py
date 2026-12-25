# -*- coding: utf-8 -*-
"""
Settings Dialog for Project Time Tracker QGIS Plugin.

Provides a configuration UI built programmatically (no .ui file needed):
  - Idle threshold (minutes)
  - Auto-start on project open
  - Show notifications
  - Time display format
  - Reset project time (with confirmation)
"""

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QSpinBox, QCheckBox, QComboBox,
    QPushButton, QDialogButtonBox, QGroupBox,
    QMessageBox, QFrame,
)
from qgis.PyQt.QtGui import QFont
from qgis.core import QgsSettings, QgsProject

from .time_tracker_engine import (
    VAR_TOTAL_MINUTES, VAR_LAST_SAVE, VAR_SESSION_COUNT, VAR_CREATED_DATE,
    TimeTrackerEngine,
)
from .i18n import tr

SETTINGS_PREFIX = 'time_tracker/'


def _s() -> QgsSettings:
    return QgsSettings()


class TimeTrackerDialog(QDialog):
    """Settings / info dialog for the Project Time Tracker plugin."""

    def __init__(self, engine: TimeTrackerEngine, parent=None):
        super().__init__(parent)
        self._engine = engine
        self.setWindowTitle(tr('settings_title'))
        self.setMinimumWidth(420)
        self._build_ui()
        self._load_settings()
        self._refresh_project_info()

    # ------------------------------------------------------------------ #
    # UI construction                                                      #
    # ------------------------------------------------------------------ #

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(12)

        # ── Project info ──────────────────────────────────────────────── #
        info_group = QGroupBox(tr('group_project_time'))
        info_layout = QFormLayout(info_group)

        self._lbl_total = QLabel("—")
        bold = QFont()
        bold.setBold(True)
        bold.setPointSize(14)
        self._lbl_total.setFont(bold)
        info_layout.addRow(tr('label_total'), self._lbl_total)

        self._lbl_sessions = QLabel("—")
        info_layout.addRow(tr('label_sessions'), self._lbl_sessions)

        self._lbl_created = QLabel("—")
        info_layout.addRow(tr('label_first_tracked'), self._lbl_created)

        self._lbl_last_save = QLabel("—")
        info_layout.addRow(tr('label_last_saved'), self._lbl_last_save)

        root.addWidget(info_group)

        # ── Separator ─────────────────────────────────────────────────── #
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        root.addWidget(line)

        # ── Tracking settings ─────────────────────────────────────────── #
        settings_group = QGroupBox(tr('group_settings'))
        form = QFormLayout(settings_group)

        self._spin_idle = QSpinBox()
        self._spin_idle.setRange(1, 30)
        self._spin_idle.setSuffix(tr('idle_suffix'))
        self._spin_idle.setToolTip(tr('idle_tooltip'))
        form.addRow(tr('label_idle_threshold'), self._spin_idle)

        self._chk_autostart = QCheckBox(tr('chk_autostart'))
        form.addRow("", self._chk_autostart)

        self._chk_notifications = QCheckBox(tr('chk_notifications'))
        form.addRow("", self._chk_notifications)

        self._combo_format = QComboBox()
        self._combo_format.addItem(tr('fmt_hm'), "hm")
        self._combo_format.addItem(tr('fmt_decimal'), "decimal")
        form.addRow(tr('label_display_format'), self._combo_format)

        root.addWidget(settings_group)

        # ── Reset button ──────────────────────────────────────────────── #
        reset_row = QHBoxLayout()
        reset_row.addStretch()
        self._btn_reset = QPushButton(tr('btn_reset'))
        self._btn_reset.setToolTip(tr('btn_reset_tooltip'))
        self._btn_reset.clicked.connect(self._on_reset_clicked)
        reset_row.addWidget(self._btn_reset)
        root.addLayout(reset_row)

        # ── Dialog buttons ────────────────────────────────────────────── #
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # ------------------------------------------------------------------ #
    # Settings persistence                                                 #
    # ------------------------------------------------------------------ #

    def _load_settings(self):
        s = _s()
        idle_min = s.value(SETTINGS_PREFIX + 'idle_threshold_minutes', 1, type=int)
        self._spin_idle.setValue(idle_min)

        autostart = s.value(SETTINGS_PREFIX + 'auto_start', True, type=bool)
        self._chk_autostart.setChecked(autostart)

        notifications = s.value(SETTINGS_PREFIX + 'show_notifications', True, type=bool)
        self._chk_notifications.setChecked(notifications)

        fmt = s.value(SETTINGS_PREFIX + 'display_format', 'hm', type=str)
        idx = self._combo_format.findData(fmt)
        if idx >= 0:
            self._combo_format.setCurrentIndex(idx)

    def _save_settings(self):
        s = _s()
        s.setValue(SETTINGS_PREFIX + 'idle_threshold_minutes', self._spin_idle.value())
        s.setValue(SETTINGS_PREFIX + 'auto_start', self._chk_autostart.isChecked())
        s.setValue(SETTINGS_PREFIX + 'show_notifications', self._chk_notifications.isChecked())
        s.setValue(SETTINGS_PREFIX + 'display_format', self._combo_format.currentData())

        # Apply idle threshold immediately to the running engine
        self._engine.idle_threshold = self._spin_idle.value() * 60

    # ------------------------------------------------------------------ #
    # Project info                                                         #
    # ------------------------------------------------------------------ #

    def _refresh_project_info(self):
        project = QgsProject.instance()
        if not project:
            return

        variables = project.customVariables()

        total_min = int(variables.get(VAR_TOTAL_MINUTES, 0) or 0)
        if self._engine.is_started:
            # The variable is only updated every few minutes
            total_min = self._engine.total_project_time
        self._lbl_total.setText(TimeTrackerEngine.format_time(total_min))

        sessions = variables.get(VAR_SESSION_COUNT, '—')
        self._lbl_sessions.setText(str(sessions))

        created = variables.get(VAR_CREATED_DATE, '—')
        self._lbl_created.setText(str(created))

        last_save = variables.get(VAR_LAST_SAVE, '—')
        # Trim microseconds for display
        if 'T' in str(last_save):
            last_save = str(last_save).split('.')[0].replace('T', ' ')
        self._lbl_last_save.setText(str(last_save))

        # Disable reset if no project is loaded or no time recorded
        has_project = bool(project.fileName())
        self._btn_reset.setEnabled(has_project and total_min > 0)

    # ------------------------------------------------------------------ #
    # Slots                                                                #
    # ------------------------------------------------------------------ #

    def _on_accept(self):
        self._save_settings()
        self.accept()

    def _on_reset_clicked(self):
        reply = QMessageBox.question(
            self,
            tr('reset_title'),
            tr('reset_question'),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        # Reset engine state
        self._engine.total_project_time = 0
        self._engine.discard_unsaved_time()

        # Clear project variables — read existing dict, remove our keys, write back
        project = QgsProject.instance()
        if project:
            variables = dict(project.customVariables())
            for key in (VAR_TOTAL_MINUTES, VAR_SESSION_COUNT,
                        VAR_CREATED_DATE, VAR_LAST_SAVE):
                variables.pop(key, None)
            project.setCustomVariables(variables)
            # The user asked for this change: let QGIS offer to save it, otherwise
            # the old time is back the next time the project is opened.
            project.setDirty(True)

        self._refresh_project_info()
        QMessageBox.information(self, tr('reset_done_title'), tr('reset_done_msg'))

