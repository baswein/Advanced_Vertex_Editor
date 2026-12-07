# -*- coding: utf-8 -*-
"""QGIS Plugin entry point for Advanced Vertex Editor."""


def classFactory(iface):
    """Instantiate the AdvancedVertexEditorPlugin class.

    :param iface: A QGIS interface instance.
    :type iface: QgisInterface
    """
    from .plugin import AdvancedVertexEditorPlugin

    return AdvancedVertexEditorPlugin(iface)
