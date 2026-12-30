"""Shared QgsApplication bootstrap for unit tests."""

import atexit
import os

from qgis.core import QgsApplication

_QGS_APP = None


def _shutdown_qgis():
    if _QGS_APP is not None:
        _QGS_APP.processEvents()
        _QGS_APP.exitQgis()


def ensure_qgis():
    """Initialize QgsApplication once per test process."""
    global _QGS_APP
    if QgsApplication.instance() is None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _QGS_APP = QgsApplication([], False)
        _QGS_APP.initQgis()
        atexit.register(_shutdown_qgis)
    return QgsApplication.instance()
