# -*- coding: utf-8 -*-
"""
Project Time Tracker QGIS Plugin
Entry point - classFactory is called by QGIS on plugin load.
"""


def classFactory(iface):
    """Load TimeTracker class from time_tracker module.

    :param iface: A QGIS interface instance.
    :type iface: QgsInterface
    """
    from .time_tracker import TimeTracker
    return TimeTracker(iface)
