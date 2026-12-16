# -*- coding: utf-8 -*-
"""Shared QgsApplication bootstrap for unit tests."""

import atexit
import os
from qgis.core import QgsApplication

_QGS_APP = None


def ensure_qgis():
    """Initialize QgsApplication once per test process."""
    global _QGS_APP
    if QgsApplication.instance() is None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _QGS_APP = QgsApplication([], False)
        _QGS_APP.initQgis()
        atexit.register(_QGS_APP.exitQgis)
    return QgsApplication.instance()
