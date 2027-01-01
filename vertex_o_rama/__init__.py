"""QGIS Plugin entry point for Vertex-o-Rama."""


def classFactory(iface):
    """Instantiate the VertexORamaPlugin class.

    :param iface: A QGIS interface instance.
    :type iface: QgisInterface
    """
    from .plugin import VertexORamaPlugin

    return VertexORamaPlugin(iface)
