# -*- coding: utf-8 -*-
"""Compatibility helpers for PyQt5 (QGIS 3.x) and PyQt6 (QGIS 4.x)."""

import os

from qgis.PyQt import QtCore, QtGui, QtWidgets
from qgis.core import QgsApplication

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


Qt = QtCore.Qt
QAbstractItemView = QtWidgets.QAbstractItemView
QHeaderView = QtWidgets.QHeaderView
QFrame = QtWidgets.QFrame
QSizePolicy = QtWidgets.QSizePolicy
QMessageBox = QtWidgets.QMessageBox
QDialog = QtWidgets.QDialog

# Frequently used enum values
DOCK_RIGHT = qt_enum(Qt, "DockWidgetArea", "RightDockWidgetArea")
DOCK_LEFT = qt_enum(Qt, "DockWidgetArea", "LeftDockWidgetArea")
ALL_DOCK_AREAS = qt_enum(Qt, "DockWidgetArea", "AllDockWidgetAreas")

ITEM_ENABLED = qt_enum(Qt, "ItemFlag", "ItemIsEnabled")
ITEM_SELECTABLE = qt_enum(Qt, "ItemFlag", "ItemIsSelectable")
ITEM_EDITABLE = qt_enum(Qt, "ItemFlag", "ItemIsEditable")

ROLE_DISPLAY = qt_enum(Qt, "ItemDataRole", "DisplayRole")
ROLE_EDIT = qt_enum(Qt, "ItemDataRole", "EditRole")
ROLE_BACKGROUND = qt_enum(Qt, "ItemDataRole", "BackgroundRole")
ROLE_FOREGROUND = qt_enum(Qt, "ItemDataRole", "ForegroundRole")
ROLE_ALIGNMENT = qt_enum(Qt, "ItemDataRole", "TextAlignmentRole")
ROLE_TOOLTIP = qt_enum(Qt, "ItemDataRole", "ToolTipRole")
ROLE_FONT = qt_enum(Qt, "ItemDataRole", "FontRole")

ALIGN_RIGHT = qt_enum(Qt, "AlignmentFlag", "AlignRight")
ALIGN_LEFT = qt_enum(Qt, "AlignmentFlag", "AlignLeft")
ALIGN_CENTER = qt_enum(Qt, "AlignmentFlag", "AlignCenter")
ALIGN_VCENTER = qt_enum(Qt, "AlignmentFlag", "AlignVCenter")

ORIENT_HORIZONTAL = qt_enum(Qt, "Orientation", "Horizontal")
ORIENT_VERTICAL = qt_enum(Qt, "Orientation", "Vertical")
CURSOR_CROSS = qt_enum(Qt, "CursorShape", "CrossCursor")
FRAME_NO_FRAME = qt_enum(QFrame, "Shape", "NoFrame")
FRAME_STYLED_PANEL = qt_enum(QFrame, "Shape", "StyledPanel")
MOD_SHIFT = qt_enum(Qt, "KeyboardModifier", "ShiftModifier")
MOD_CTRL = qt_enum(Qt, "KeyboardModifier", "ControlModifier")
PEN_DASH = qt_enum(Qt, "PenStyle", "DashLine")
LEFT_BUTTON = qt_enum(Qt, "MouseButton", "LeftButton")
RIGHT_BUTTON = qt_enum(Qt, "MouseButton", "RightButton")
EVENT_MOUSE_RELEASE = qt_enum(QtCore.QEvent, "Type", "MouseButtonRelease")
TOOLBUTTON_INSTANT_POPUP = qt_enum(
    QtWidgets.QToolButton, "ToolButtonPopupMode", "InstantPopup"
)
TOOLBUTTON_ICON_ONLY = qt_enum(Qt, "ToolButtonStyle", "ToolButtonIconOnly")
TOOLBUTTON_TEXT_BESIDE_ICON = qt_enum(Qt, "ToolButtonStyle", "ToolButtonTextBesideIcon")
TOOLBUTTON_TEXT_ONLY = qt_enum(Qt, "ToolButtonStyle", "ToolButtonTextOnly")
ARROW_DOWN = qt_enum(Qt, "ArrowType", "DownArrow")
ARROW_RIGHT = qt_enum(Qt, "ArrowType", "RightArrow")
COMBO_MIN_CONTENTS_WITH_ICON = qt_enum(
    QtWidgets.QComboBox, "SizeAdjustPolicy", "AdjustToMinimumContentsLengthWithIcon"
)
DIALOG_ACCEPTED = qt_enum(QDialog, "DialogCode", "Accepted")
BTN_OK = qt_enum(QtWidgets.QDialogButtonBox, "StandardButton", "Ok")
BTN_CANCEL = qt_enum(QtWidgets.QDialogButtonBox, "StandardButton", "Cancel")
CTX_MENU_CUSTOM = qt_enum(Qt, "ContextMenuPolicy", "CustomContextMenu")

SELECT_ROWS = qt_enum(QAbstractItemView, "SelectionBehavior", "SelectRows")
EXTENDED_SELECTION = qt_enum(QAbstractItemView, "SelectionMode", "ExtendedSelection")
EDIT_DOUBLE_CLICK = qt_enum(QAbstractItemView, "EditTrigger", "DoubleClicked")
EDIT_KEY_PRESSED = qt_enum(QAbstractItemView, "EditTrigger", "EditKeyPressed")

RESIZE_INTERACTIVE = qt_enum(QHeaderView, "ResizeMode", "Interactive")
RESIZE_TO_CONTENTS = qt_enum(QHeaderView, "ResizeMode", "ResizeToContents")
RESIZE_STRETCH = qt_enum(QHeaderView, "ResizeMode", "Stretch")

SIZE_EXPANDING = qt_enum(QSizePolicy, "Policy", "Expanding")
SIZE_FIXED = qt_enum(QSizePolicy, "Policy", "Fixed")
SIZE_PREFERRED = qt_enum(QSizePolicy, "Policy", "Preferred")

MSG_YES = qt_enum(QMessageBox, "StandardButton", "Yes")
MSG_NO = qt_enum(QMessageBox, "StandardButton", "No")
SEL_CLEAR_AND_SELECT = qt_enum(
    QtCore.QItemSelectionModel, "SelectionFlag", "ClearAndSelect"
)
