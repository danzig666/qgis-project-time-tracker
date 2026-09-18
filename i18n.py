# -*- coding: utf-8 -*-
"""
Internationalization (i18n) helper for Project Time Tracker.

Detects the QGIS UI locale and returns translated strings.
Currently supported: English (default), Hungarian (hu).
"""

from qgis.PyQt.QtCore import QLocale
from qgis.core import QgsSettings

# ── Translation tables ─────────────────────────────────────────────────── #

_STRINGS = {
    # key: (english, hungarian)
    'plugin_name':              ("Project Time Tracker",          "Projekt Időmérő"),
    'start_tracking':           ("Start Tracking",                "Mérés indítása"),
    'stop_tracking':            ("Stop Tracking",                 "Mérés leállítása"),
    'settings_title':           ("Project Time Tracker — Settings", "Projekt Időmérő — Beállítások"),
    'group_project_time':       ("Current Project Time",          "Jelenlegi projekt idő"),
    'label_total':              ("Total time:",                   "Összesen:"),
    'label_sessions':           ("Sessions:",                     "Munkamenetek:"),
    'label_first_tracked':      ("First tracked:",               "Első mérés:"),
    'label_last_saved':         ("Last saved:",                   "Utolsó mentés:"),
    'group_settings':           ("Tracking Settings",             "Mérési beállítások"),
    'label_idle_threshold':     ("Idle threshold:",               "Tétlenségi küszöb:"),
    'idle_suffix':              (" min",                          " perc"),
    'idle_tooltip':             ("Stop counting time after this many minutes of inactivity.",
                                 "Ennyi perc tétlenség után szünetel az időmérés."),
    'chk_autostart':            ("Auto-start tracking when a project opens",
                                 "Automatikus indítás projekt megnyitásakor"),
    'chk_notifications':        ("Show idle / resume notifications in message bar",
                                 "Értesítések megjelenítése az üzenetsávban"),
    'label_display_format':     ("Display format:",              "Megjelenítési formátum:"),
    'fmt_hm':                   ("Hours and minutes  (2h 35m)",  "Óra és perc  (2ó 35p)"),
    'fmt_decimal':              ("Decimal hours  (2.58 h)",      "Tizedes óra  (2,58 ó)"),
    'btn_reset':                ("Reset Project Time…",          "Projekt idő törlése…"),
    'btn_reset_tooltip':        ("Clear all tracked time for the current project.",
                                 "Az aktuális projekt összes mért idejének törlése."),
    'reset_title':              ("Reset Project Time",           "Projekt idő törlése"),
    'reset_question':           ("Are you sure you want to reset the tracked time for this project?\n\nThis cannot be undone.",
                                 "Biztosan törli az aktuális projekt mért idejét?\n\nEz a művelet nem vonható vissza."),
    'reset_done_title':         ("Reset Complete",               "Törlés kész"),
    'reset_done_msg':           ("Project time has been reset to zero.",
                                 "A projekt ideje nullára lett állítva."),
    'toolbar_toggle_tooltip':   ("Start / Stop time tracking for this project",
                                 "Időmérés indítása / leállítása ennél a projektnél"),
    'toolbar_settings_tooltip': ("Open Project Time Tracker settings",
                                 "Projekt Időmérő beállítások megnyitása"),
    'status_label_tooltip':     ("Project Time Tracker — accumulated work time",
                                 "Projekt Időmérő — felhalmozott munkaidő"),
    'notif_started':            ("Time tracking started.",       "Időmérés elindult."),
    'notif_idle':               ("Idle detected — time tracking paused.",
                                 "Tétlenség észlelve — időmérés szünetel."),
    'notif_resumed':            ("Activity detected — time tracking resumed.",
                                 "Aktivitás észlelve — időmérés folytatódik."),
    'status_no_project':        ("⏱ —",                         "⏱ —"),
    'click_stop':               ("Click to stop tracking",       "Kattints a leállításhoz"),
    'click_start':              ("Click to start tracking",      "Kattints az indításhoz"),
    'accumulated':              ("accumulated",                  "összesen"),
    'settings_btn':             ("Time Tracker Settings…",       "Projekt Időmérő beállítások…"),
}


def _is_hungarian() -> bool:
    """Return True if the QGIS UI locale is Hungarian."""
    # QgsSettings stores the override locale; fall back to system locale.
    s = QgsSettings()
    override = s.value('locale/userLocale', '', type=str)
    if override:
        return override.startswith('hu')
    return QLocale.system().language() == QLocale.Language.Hungarian


def tr(key: str) -> str:
    """Return the translated string for *key* based on the current QGIS locale."""
    pair = _STRINGS.get(key)
    if pair is None:
        return key  # fallback: return the key itself
    english, hungarian = pair
    return hungarian if _is_hungarian() else english
