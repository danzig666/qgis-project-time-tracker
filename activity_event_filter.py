# -*- coding: utf-8 -*-
"""
Activity Event Filter for Project Time Tracker.

Installs a global event filter on QgsApplication to detect any user
interaction (mouse, keyboard, scroll wheel) and emit a signal so the
time tracking engine can reset its idle timer.
"""

from qgis.PyQt.QtCore import QObject, QEvent, pyqtSignal


class ActivityEventFilter(QObject):
    """Global event filter that detects user activity.

    Install on QgsApplication.instance() to catch all events before
    they reach their target widgets.  Returns False so every event is
    still delivered normally.
    """

    # Emitted whenever a qualifying user-activity event is detected.
    activity_detected = pyqtSignal()

    # Event types that count as "user activity"
    ACTIVITY_EVENTS = (
        QEvent.Type.MouseMove,
        QEvent.Type.MouseButtonPress,
        QEvent.Type.MouseButtonRelease,
        QEvent.Type.MouseButtonDblClick,
        QEvent.Type.KeyPress,
        QEvent.Type.Wheel,
        QEvent.Type.TabletMove,
        QEvent.Type.TabletPress,
    )

    def __init__(self, parent=None):
        super().__init__(parent)

    def eventFilter(self, obj, event):  # noqa: N802
        """Intercept events; emit activity_detected for qualifying ones."""
        if event.type() in self.ACTIVITY_EVENTS:
            self.activity_detected.emit()
        # Always return False so the event is passed through unchanged.
        return False
