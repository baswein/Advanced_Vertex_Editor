"""Compatibility helpers for PyQt5 (QGIS 3.x) and PyQt6 (QGIS 4.x)."""

import os

from qgis.core import QgsApplication
from qgis.PyQt import QtCore, QtGui, QtWidgets, sip

try:
    QAction = QtGui.QAction
except AttributeError:
    QAction = QtWidgets.QAction


def theme_icon(name: str) -> QtGui.QIcon:
    """Return a built-in QGIS theme icon by filename (e.g. 'mActionInvertSelection.svg')."""
    return QgsApplication.getThemeIcon(name)


_ICONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")


def plugin_icon(name: str) -> QtGui.QIcon:
    """Return a bundled plugin SVG/PNG icon from the plugin's icons directory."""
    path = os.path.join(_ICONS_DIR, name)
    if os.path.isfile(path):
        return QtGui.QIcon(path)
    return QtGui.QIcon()


def is_deleted(obj) -> bool:
    """Return True if a wrapped Qt/SIP C++ object has already been deleted."""
    if obj is None:
        return True
    try:
        return bool(sip.isdeleted(obj))
    except RuntimeError:
        return True
    except TypeError:
        return False


def event_pos(event) -> QtCore.QPoint:
    """Return a QPoint position from a mouse event in both PyQt5 and PyQt6."""
    if hasattr(event, "position"):
        return event.position().toPoint()
    return event.pos()


def exec_dialog(widget, *args):
    """Execute a QDialog or QMenu safely in both Qt5 and Qt6."""
    if hasattr(widget, "exec"):
        return widget.exec(*args)
    return widget.exec_(*args)


def qt_enum(owner, group_name, member_name):
    """Resolve a Qt enum across PyQt5 (unscoped) and PyQt6 (scoped).

    :param owner: Qt class or namespace owning the enum.
    :param group_name: Scoped enum group name in PyQt6.
    :param member_name: Enum member name.
    """
    group = getattr(owner, group_name, None)
    if group is not None and hasattr(group, member_name):
        return getattr(group, member_name)
    return getattr(owner, member_name)


_Qt = QtCore.Qt
_QAbstractItemView = QtWidgets.QAbstractItemView
_QHeaderView = QtWidgets.QHeaderView
_QFrame = QtWidgets.QFrame
_QSizePolicy = QtWidgets.QSizePolicy
_QMessageBox = QtWidgets.QMessageBox
_QDialog = QtWidgets.QDialog

# Frequently used enum values
DOCK_RIGHT = qt_enum(_Qt, "DockWidgetArea", "RightDockWidgetArea")

ITEM_ENABLED = qt_enum(_Qt, "ItemFlag", "ItemIsEnabled")
ITEM_SELECTABLE = qt_enum(_Qt, "ItemFlag", "ItemIsSelectable")
ITEM_EDITABLE = qt_enum(_Qt, "ItemFlag", "ItemIsEditable")

ROLE_DISPLAY = qt_enum(_Qt, "ItemDataRole", "DisplayRole")
ROLE_EDIT = qt_enum(_Qt, "ItemDataRole", "EditRole")
ROLE_BACKGROUND = qt_enum(_Qt, "ItemDataRole", "BackgroundRole")
ROLE_FOREGROUND = qt_enum(_Qt, "ItemDataRole", "ForegroundRole")
ROLE_ALIGNMENT = qt_enum(_Qt, "ItemDataRole", "TextAlignmentRole")
ROLE_TOOLTIP = qt_enum(_Qt, "ItemDataRole", "ToolTipRole")

ALIGN_RIGHT = qt_enum(_Qt, "AlignmentFlag", "AlignRight")
ALIGN_CENTER = qt_enum(_Qt, "AlignmentFlag", "AlignCenter")
ALIGN_VCENTER = qt_enum(_Qt, "AlignmentFlag", "AlignVCenter")

ORIENT_HORIZONTAL = qt_enum(_Qt, "Orientation", "Horizontal")
ORIENT_VERTICAL = qt_enum(_Qt, "Orientation", "Vertical")
CURSOR_CROSS = qt_enum(_Qt, "CursorShape", "CrossCursor")
FRAME_NO_FRAME = qt_enum(_QFrame, "Shape", "NoFrame")
FRAME_STYLED_PANEL = qt_enum(_QFrame, "Shape", "StyledPanel")
MOD_SHIFT = qt_enum(_Qt, "KeyboardModifier", "ShiftModifier")
MOD_CTRL = qt_enum(_Qt, "KeyboardModifier", "ControlModifier")
PEN_DASH = qt_enum(_Qt, "PenStyle", "DashLine")
LEFT_BUTTON = qt_enum(_Qt, "MouseButton", "LeftButton")
RIGHT_BUTTON = qt_enum(_Qt, "MouseButton", "RightButton")
EVENT_MOUSE_RELEASE = qt_enum(QtCore.QEvent, "Type", "MouseButtonRelease")
TOOLBUTTON_INSTANT_POPUP = qt_enum(QtWidgets.QToolButton, "ToolButtonPopupMode", "InstantPopup")
TOOLBUTTON_ICON_ONLY = qt_enum(_Qt, "ToolButtonStyle", "ToolButtonIconOnly")
TOOLBUTTON_TEXT_BESIDE_ICON = qt_enum(_Qt, "ToolButtonStyle", "ToolButtonTextBesideIcon")
TOOLBUTTON_TEXT_ONLY = qt_enum(_Qt, "ToolButtonStyle", "ToolButtonTextOnly")
COMBO_MIN_CONTENTS_WITH_ICON = qt_enum(QtWidgets.QComboBox, "SizeAdjustPolicy", "AdjustToMinimumContentsLengthWithIcon")
DIALOG_ACCEPTED = qt_enum(_QDialog, "DialogCode", "Accepted")
BTN_OK = qt_enum(QtWidgets.QDialogButtonBox, "StandardButton", "Ok")
BTN_CANCEL = qt_enum(QtWidgets.QDialogButtonBox, "StandardButton", "Cancel")
CTX_MENU_CUSTOM = qt_enum(_Qt, "ContextMenuPolicy", "CustomContextMenu")

SELECT_ROWS = qt_enum(_QAbstractItemView, "SelectionBehavior", "SelectRows")
EXTENDED_SELECTION = qt_enum(_QAbstractItemView, "SelectionMode", "ExtendedSelection")
EDIT_DOUBLE_CLICK = qt_enum(_QAbstractItemView, "EditTrigger", "DoubleClicked")
EDIT_KEY_PRESSED = qt_enum(_QAbstractItemView, "EditTrigger", "EditKeyPressed")

RESIZE_INTERACTIVE = qt_enum(_QHeaderView, "ResizeMode", "Interactive")

SIZE_EXPANDING = qt_enum(_QSizePolicy, "Policy", "Expanding")
SIZE_FIXED = qt_enum(_QSizePolicy, "Policy", "Fixed")

MSG_YES = qt_enum(_QMessageBox, "StandardButton", "Yes")
MSG_NO = qt_enum(_QMessageBox, "StandardButton", "No")
MSG_CANCEL = qt_enum(_QMessageBox, "StandardButton", "Cancel")
SEL_CLEAR_AND_SELECT = qt_enum(QtCore.QItemSelectionModel, "SelectionFlag", "ClearAndSelect")
