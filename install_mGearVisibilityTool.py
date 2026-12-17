"""Drag-and-drop installer / uninstaller for mGear Visibility Tool.

Drag this file into Maya's viewport to install, reinstall, or uninstall.
Uses Maya's module (.mod) system -- does NOT modify userSetup.py -- and adds
a "Visibility Tool" entry to the mGear -> Shifter menu via an auto-load
plug-in, plus a shelf button on the active shelf.

Expected artwork in ``icons/`` (or beside this script):
- ``mGearVisibilityTool_splash.png``: installer banner splash image
- ``mGearVisibilityTool_Icon.png``: shelf button and menu icon
"""

from __future__ import annotations

import importlib
import inspect
import os
import shutil
import sys
import traceback

import maya.cmds as cmds
import maya.mel as mel

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    try:
        from PySide2 import QtCore, QtGui, QtWidgets
    except ImportError:
        cmds.error("Could not import PySide2 or PySide6. Please run this inside Maya.")
        raise

TOOL_NAME = "mGearVisibilityTool"
TOOL_TITLE = "mGear Visibility Tool"
TOOL_VERSION = "1.0"
MODULE_NAME = "mgear_visibility_tool"
PLUGIN_NAME = "mGearVisibilityTool_menu"
MENU_ITEM_NAME = "mGearVisibilityToolMenuItem"
MENU_LABEL = "Visibility Tool"
MENU_ICON = "mgear_eye.svg"
SHELF_LABEL = "mGear Visibility"
SHELF_SIGNATURE = "mgear_visibility_tool"

ICON_NAME = "mGearVisibilityTool_Icon.png"
SPLASH_NAME = "mGearVisibilityTool_splash.png"


def _find_asset(base_dir: str, filename: str) -> str:
    for folder in (os.path.join(base_dir, "icons"), base_dir):
        candidate = os.path.join(folder, filename)
        if os.path.isfile(candidate):
            return candidate
    return ""


def _exec_dialog(dlg) -> int:
    run = getattr(dlg, "exec", None) or getattr(dlg, "exec_", None)
    return run()


def _align_center():
    return getattr(QtCore.Qt, "AlignCenter", None) or QtCore.Qt.AlignmentFlag.AlignCenter


def _keep_aspect():
    return getattr(QtCore.Qt, "KeepAspectRatio", None) or QtCore.Qt.AspectRatioMode.KeepAspectRatio


def _smooth_transform():
    return getattr(QtCore.Qt, "SmoothTransformation", None) or QtCore.Qt.TransformationMode.SmoothTransformation


def _accepted_code():
    return getattr(QtWidgets.QDialog, "Accepted", None) or QtWidgets.QDialog.DialogCode.Accepted


def _rejected_code():
    return getattr(QtWidgets.QDialog, "Rejected", None) or QtWidgets.QDialog.DialogCode.Rejected


class InstalledDialog(QtWidgets.QDialog):
    """Dialog shown when the module is already installed."""

    def __init__(self, maya_version: str, splash_path: str, parent=None):
        super().__init__(parent)
        self.action = "reinstall"
        self.setWindowTitle(TOOL_TITLE)
        self.setMinimumWidth(560)

        layout = QtWidgets.QVBoxLayout(self)

        if splash_path and os.path.isfile(splash_path):
            splash_label = QtWidgets.QLabel()
            pixmap = QtGui.QPixmap(splash_path)
            if not pixmap.isNull():
                splash_label.setPixmap(
                    pixmap.scaled(560, 340, _keep_aspect(), _smooth_transform())
                )
                splash_label.setAlignment(_align_center())
                layout.addWidget(splash_label)

        title = QtWidgets.QLabel(
            f"<b style='font-size:16px; color:#69a47f;'>{TOOL_TITLE}</b>"
        )
        title.setAlignment(_align_center())
        layout.addWidget(title)

        message = QtWidgets.QLabel(
            f"Already installed in Maya {maya_version}.<br><br>What would you like to do?"
        )
        message.setAlignment(_align_center())
        layout.addWidget(message)

        button_layout = QtWidgets.QHBoxLayout()

        reinstall_btn = QtWidgets.QPushButton("Reinstall")
        reinstall_btn.setStyleSheet(
            "background-color: #69a47f; color: #000; font-weight: bold; padding: 8px;"
        )
        reinstall_btn.clicked.connect(self.reinstall)

        uninstall_btn = QtWidgets.QPushButton("Uninstall")
        uninstall_btn.setStyleSheet(
            "background-color: #d15e00; color: #fff; font-weight: bold; padding: 8px;"
        )
        uninstall_btn.clicked.connect(self.uninstall)

        cancel_btn = QtWidgets.QPushButton("Cancel")
        cancel_btn.setStyleSheet("padding: 8px;")
        cancel_btn.clicked.connect(self.reject)

        button_layout.addWidget(reinstall_btn)
        button_layout.addWidget(uninstall_btn)
        button_layout.addWidget(cancel_btn)

        layout.addLayout(button_layout)

    def reinstall(self):
        self.action = "reinstall"
        self.accept()

    def uninstall(self):
        self.action = "uninstall"
        self.accept()


class CompletionDialog(QtWidgets.QDialog):
    """Dialog shown after install or uninstall completes."""

    def __init__(self, title: str, message_lines: list[str], splash_path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(560)

        layout = QtWidgets.QVBoxLayout(self)

        if splash_path and os.path.isfile(splash_path):
            splash_label = QtWidgets.QLabel()
            pixmap = QtGui.QPixmap(splash_path)
            if not pixmap.isNull():
                splash_label.setPixmap(
                    pixmap.scaled(560, 340, _keep_aspect(), _smooth_transform())
                )
                splash_label.setAlignment(_align_center())
                layout.addWidget(splash_label)

        title_label = QtWidgets.QLabel(
            f"<b style='font-size:16px; color:#69a47f;'>{TOOL_TITLE}</b>"
        )
        title_label.setAlignment(_align_center())
        layout.addWidget(title_label)

        for line in message_lines:
            label = QtWidgets.QLabel(line)
            label.setAlignment(_align_center())
            layout.addWidget(label)

        ok_btn = QtWidgets.QPushButton("OK")
        ok_btn.setStyleSheet(
            "background-color: #69a47f; color: #000; font-weight: bold; padding: 10px; min-width: 100px;"
        )
        ok_btn.clicked.connect(self.accept)

        btn_layout = QtWidgets.QHBoxLayout()
        btn_layout.addStretch()
        btn_layout.addWidget(ok_btn)
        btn_layout.addStretch()

        layout.addLayout(btn_layout)


_PLUGIN_SOURCE = f'''# mGear Visibility Tool - Auto Menu Plugin
import maya.cmds as cmds
import maya.api.OpenMaya as om

PLUGIN_NAME = "{PLUGIN_NAME}"
PLUGIN_VERSION = "{TOOL_VERSION}"
PLUGIN_VENDOR = "Milio Serrano"


def maya_useNewAPI():
    pass


def find_mgear_submenu(label):
    """Find mGear submenu by label name."""
    try:
        import mgear
        if mgear.menu_id is None:
            return None
        items = cmds.menu(mgear.menu_id, query=True, itemArray=True) or []
        for item in items:
            if cmds.menuItem(item, query=True, label=True) == label:
                return item
    except Exception:
        pass
    return None


def create_mgear_visibility_menu():
    """Add Visibility Tool to mGear -> Shifter menu."""
    try:
        import mgear
        if mgear.menu_id is None:
            return False

        shifter_menu = find_mgear_submenu("Shifter")
        if not shifter_menu:
            return False

        if cmds.menuItem("{MENU_ITEM_NAME}", exists=True):
            return True

        cmds.setParent(shifter_menu, menu=True)
        kwargs = {{
            "label": "{MENU_LABEL}",
            "parent": shifter_menu,
            "image": "{MENU_ICON}",
            "command": "import {MODULE_NAME}; {MODULE_NAME}.show()",
        }}
        if cmds.menuItem("mGearRiggingToolkitMenuItem", exists=True):
            kwargs["insertAfter"] = "mGearRiggingToolkitMenuItem"
        cmds.menuItem("{MENU_ITEM_NAME}", **kwargs)
        return True
    except ImportError:
        return False


_retry_count = 0


def deferred_menu_install():
    """Try to install menu, retry if mGear is not ready yet."""
    global _retry_count
    if not create_mgear_visibility_menu():
        _retry_count += 1
        if _retry_count < 10:
            cmds.evalDeferred(deferred_menu_install, lowestPriority=True)


def initializePlugin(plugin):
    """Called when plugin loads."""
    om.MFnPlugin(plugin, PLUGIN_VENDOR, PLUGIN_VERSION)
    global _retry_count
    _retry_count = 0
    cmds.evalDeferred(deferred_menu_install, lowestPriority=True)


def uninitializePlugin(plugin):
    """Called when plugin unloads."""
    if cmds.menuItem("{MENU_ITEM_NAME}", exists=True):
        cmds.deleteUI("{MENU_ITEM_NAME}")
'''


def _install_menu_now() -> bool:
    try:
        import mgear

        if mgear.menu_id is None:
            cmds.warning("mGear menu not found")
            return False

        shifter_menu = None
        items = cmds.menu(mgear.menu_id, query=True, itemArray=True) or []
        for item in items:
            if cmds.menuItem(item, query=True, label=True) == "Shifter":
                shifter_menu = item
                break

        if not shifter_menu:
            cmds.warning("Shifter menu not found")
            return False

        if cmds.menuItem(MENU_ITEM_NAME, exists=True):
            cmds.deleteUI(MENU_ITEM_NAME)

        cmds.setParent(shifter_menu, menu=True)
        kwargs = {
            "label": MENU_LABEL,
            "parent": shifter_menu,
            "image": MENU_ICON,
            "command": f"import {MODULE_NAME}; {MODULE_NAME}.show()",
        }
        if cmds.menuItem("mGearRiggingToolkitMenuItem", exists=True):
            kwargs["insertAfter"] = "mGearRiggingToolkitMenuItem"
        cmds.menuItem(MENU_ITEM_NAME, **kwargs)
        print("Created menu in mGear -> Shifter submenu")
        return True
    except ImportError:
        cmds.warning("mGear not found - menu not created")
        return False


def _add_or_update_shelf_button() -> str:
    shelf_top = mel.eval("$_VisibilityToolTop = $gShelfTopLevel")
    current_shelf = mel.eval("tabLayout -q -selectTab $gShelfTopLevel;")
    icon_path = MENU_ICON
    shelf_command = (
        f"import importlib, {MODULE_NAME}; "
        f"importlib.reload({MODULE_NAME}); "
        f"{MODULE_NAME}.show()"
    )

    existing_button = None
    all_shelves = cmds.tabLayout(shelf_top, query=True, childArray=True) or []
    for shelf in all_shelves:
        if not cmds.shelfLayout(shelf, exists=True):
            continue
        for child in cmds.shelfLayout(shelf, query=True, childArray=True) or []:
            if not cmds.shelfButton(child, exists=True):
                continue
            btn_label = cmds.shelfButton(child, query=True, label=True) or ""
            btn_annot = cmds.shelfButton(child, query=True, annotation=True) or ""
            btn_cmd = cmds.shelfButton(child, query=True, command=True) or ""
            if SHELF_SIGNATURE in btn_cmd or btn_label == SHELF_LABEL or btn_annot == TOOL_TITLE:
                existing_button = child
                break
        if existing_button:
            break

    settings = {
        "image": icon_path,
        "image1": icon_path,
        "imageOverlayLabel": "",
        "label": SHELF_LABEL,
        "command": shelf_command,
        "sourceType": "python",
        "annotation": TOOL_TITLE,
    }

    if existing_button:
        cmds.shelfButton(existing_button, edit=True, **settings)
        status = "Shelf button updated"
    else:
        cmds.shelfButton(parent=current_shelf, **settings)
        status = "Shelf button added"

    mel.eval(f'saveAllShelves "{shelf_top}"')
    return status


def _remove_shelf_buttons() -> int:
    removed = 0
    try:
        shelf_top = mel.eval("$_VisibilityToolTop = $gShelfTopLevel")
        if not shelf_top or not cmds.tabLayout(shelf_top, query=True, exists=True):
            return 0
        for shelf in cmds.tabLayout(shelf_top, query=True, childArray=True) or []:
            if not cmds.shelfLayout(shelf, query=True, exists=True):
                continue
            for child in cmds.shelfLayout(shelf, query=True, childArray=True) or []:
                try:
                    btn_cmd = cmds.shelfButton(child, query=True, command=True) or ""
                    btn_label = cmds.shelfButton(child, query=True, label=True) or ""
                    btn_annot = cmds.shelfButton(child, query=True, annotation=True) or ""
                except Exception:
                    continue
                if SHELF_SIGNATURE in btn_cmd or btn_label == SHELF_LABEL or btn_annot == TOOL_TITLE:
                    cmds.deleteUI(child)
                    removed += 1
        if removed:
            mel.eval(f'saveAllShelves "{shelf_top}"')
    except Exception:
        pass
    return removed


def install_tool(
    maya_modules_dir: str,
    tool_module_path: str,
    mod_file_path: str,
    maya_version: str,
    original_installer_dir: str,
):
    """Install mGear Visibility Tool using the Maya module (.mod) system."""
    tool_script = f"{MODULE_NAME}.py"
    tool_script_source = os.path.join(original_installer_dir, tool_script)
    if not os.path.isfile(tool_script_source):
        cmds.warning(f"Could not find {tool_script} in {original_installer_dir}")
        return

    print("=" * 60)
    print("INSTALLING MGEAR VISIBILITY TOOL (Module System)")
    print("=" * 60)

    scripts_dir = os.path.join(tool_module_path, "scripts")
    icons_dir = os.path.join(tool_module_path, "icons")
    plugin_dir = os.path.join(tool_module_path, "plug-ins")
    presets_dest = os.path.join(scripts_dir, "presets")

    for folder in (maya_modules_dir, tool_module_path, scripts_dir, icons_dir, plugin_dir, presets_dest):
        if not os.path.isdir(folder):
            os.makedirs(folder)
            print(f"Created folder: {folder}")

    # Copy core files into scripts/ and HELP.html into module root (beside icons/)
    for filename in (tool_script, "standalone_visibility_template.txt"):
        src = os.path.join(original_installer_dir, filename)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(scripts_dir, filename))
            print(f"Copied: {filename}")
    help_src = os.path.join(original_installer_dir, "HELP.html")
    if os.path.isfile(help_src):
        shutil.copy2(help_src, os.path.join(tool_module_path, "HELP.html"))
        print("Copied: HELP.html")

    # Copy presets without deleting user-saved custom presets already in presets_dest
    presets_src = os.path.join(original_installer_dir, "presets")
    if os.path.isdir(presets_src):
        for entry in os.listdir(presets_src):
            if entry.lower() == "reptilian.json":
                continue
            src_item = os.path.join(presets_src, entry)
            if os.path.isfile(src_item):
                shutil.copy2(src_item, os.path.join(presets_dest, entry))

    # Copy icon & splash into icons/
    icon_source = _find_asset(original_installer_dir, ICON_NAME)
    splash_source = _find_asset(original_installer_dir, SPLASH_NAME)
    if icon_source:
        shutil.copy2(icon_source, os.path.join(icons_dir, ICON_NAME))
        print(f"Copied: {ICON_NAME}")
    if splash_source:
        shutil.copy2(splash_source, os.path.join(icons_dir, SPLASH_NAME))
        print(f"Copied: {SPLASH_NAME}")

    # Write auto-load menu plugin
    plugin_full_path = os.path.join(plugin_dir, f"{PLUGIN_NAME}.py")
    with open(plugin_full_path, "w") as f:
        f.write(_PLUGIN_SOURCE)
    print(f"Created: {PLUGIN_NAME}.py (plug-in)")

    # Write .mod file
    module_path_for_mod = tool_module_path.replace("\\", "/")
    mod_content = (
        f"+ {TOOL_NAME} {TOOL_VERSION} {module_path_for_mod}\n"
        "icons: icons\n"
        "plug-ins: plug-ins\n"
        "scripts: scripts\n"
    )
    with open(mod_file_path, "w") as f:
        f.write(mod_content)
    print(f"Created: {TOOL_NAME}.mod")

    # Load and enable auto-load for the plugin
    cmds.loadPlugin(plugin_full_path, quiet=True)
    cmds.pluginInfo(plugin_full_path, edit=True, autoload=True)
    print(f"Loaded and enabled auto-load for plugin: {PLUGIN_NAME}")

    # Make importable in current Maya session immediately
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)

    menu_ok = _install_menu_now()
    shelf_status = _add_or_update_shelf_button()

    try:
        mod = importlib.import_module(MODULE_NAME)
        importlib.reload(mod)
        mod.show()
    except Exception:
        traceback.print_exc()

    print("=" * 60)
    print("INSTALLATION COMPLETE")
    print("=" * 60)

    splash_dest = os.path.join(icons_dir, SPLASH_NAME)
    final_splash = splash_dest if os.path.isfile(splash_dest) else splash_source
    menu_line = (
        "<span style='color:#69a47f;'>&#10003;</span> Menu added to mGear &gt; Shifter<br>"
        if menu_ok
        else "<span style='color:#d15e00;'>!</span> mGear not loaded yet (menu will load on startup)<br>"
    )

    message_lines = [
        f"<br>Successfully installed to Maya {maya_version}!<br>",
        f"<span style='color:#888; font-size:10px;'>Location: {tool_module_path}</span><br>",
        "<span style='color:#69a47f;'>&#10003;</span> Created .mod &amp; module folders",
        "<span style='color:#69a47f;'>&#10003;</span> Created auto-load plug-in",
        "<span style='color:#69a47f;'>&#10003;</span> Tool files &amp; presets copied",
        f"<span style='color:#69a47f;'>&#10003;</span> {shelf_status}",
        menu_line,
    ]
    dialog = CompletionDialog("Installation Complete", message_lines, final_splash)
    _exec_dialog(dialog)


def uninstall_tool(
    tool_module_path: str,
    mod_file_path: str,
    maya_version: str,
    splash_path: str,
):
    """Uninstall mGear Visibility Tool."""
    print("=" * 60)
    print("UNINSTALLING MGEAR VISIBILITY TOOL")
    print("=" * 60)

    plugin_full_path = os.path.join(tool_module_path, "plug-ins", f"{PLUGIN_NAME}.py")
    for target in (PLUGIN_NAME, plugin_full_path):
        try:
            if cmds.pluginInfo(target, query=True, loaded=True):
                cmds.pluginInfo(target, edit=True, autoload=False)
                cmds.unloadPlugin(target)
                print(f"Unloaded plugin: {target}")
        except Exception:
            pass

    if cmds.menuItem(MENU_ITEM_NAME, exists=True):
        cmds.deleteUI(MENU_ITEM_NAME)
        print("Removed menu item")

    removed_shelf = _remove_shelf_buttons()

    if os.path.isfile(mod_file_path):
        try:
            os.remove(mod_file_path)
            print(f"Deleted: {mod_file_path}")
        except Exception as error:
            print(f"Could not delete .mod file: {error}")

    if os.path.isdir(tool_module_path):
        try:
            shutil.rmtree(tool_module_path)
            print(f"Deleted folder: {tool_module_path}")
        except Exception as error:
            print(f"Could not delete folder: {error}")

    print("=" * 60)
    print("UNINSTALL COMPLETE")
    print("=" * 60)

    message_lines = [
        f"<br>Successfully uninstalled from Maya {maya_version}!<br>",
        "<span style='color:#69a47f;'>&#10003;</span> Plugin unloaded",
        "<span style='color:#69a47f;'>&#10003;</span> Module folder &amp; .mod file removed",
        "<span style='color:#69a47f;'>&#10003;</span> Menu removed",
        f"<span style='color:#69a47f;'>&#10003;</span> Removed {removed_shelf} shelf button(s)<br>",
    ]
    dialog = CompletionDialog("Uninstall Complete", message_lines, splash_path)
    _exec_dialog(dialog)


def _resolve_installer_dir(args) -> str:
    """Locate the folder containing this installer across Maya drag-and-drop variants."""
    candidates = []
    if args and isinstance(args[0], str) and args[0].strip():
        candidates.append(args[0].strip())
    file_var = globals().get("__file__", "")
    if isinstance(file_var, str) and file_var.strip():
        candidates.append(file_var.strip())
    try:
        inspected = inspect.getfile(onMayaDroppedPythonFile)
        if inspected and os.path.exists(inspected):
            candidates.append(inspected)
    except Exception:
        pass

    for raw in candidates:
        full = os.path.abspath(raw)
        folder = full if os.path.isdir(full) else os.path.dirname(full)
        if os.path.isfile(os.path.join(folder, f"{MODULE_NAME}.py")):
            return folder

    if candidates:
        full = os.path.abspath(candidates[0])
        return full if os.path.isdir(full) else os.path.dirname(full)
    return os.getcwd()


def onMayaDroppedPythonFile(*args, **kwargs):
    """Entry point invoked when this file is dragged onto Maya's viewport."""
    original_installer_dir = _resolve_installer_dir(args)

    maya_app_dir = cmds.internalVar(userAppDir=True)
    maya_modules_dir = os.path.join(maya_app_dir, "modules")
    tool_module_path = os.path.join(maya_modules_dir, TOOL_NAME)
    mod_file_path = os.path.join(maya_modules_dir, f"{TOOL_NAME}.mod")

    tool_installed = os.path.exists(tool_module_path) or os.path.exists(mod_file_path)
    maya_version = cmds.about(version=True)
    splash_path = _find_asset(original_installer_dir, SPLASH_NAME) or _find_asset(
        tool_module_path, SPLASH_NAME
    )

    if tool_installed:
        dialog = InstalledDialog(maya_version, splash_path)
        result = _exec_dialog(dialog)
        if result == _rejected_code():
            return
        if dialog.action == "uninstall":
            uninstall_tool(tool_module_path, mod_file_path, maya_version, splash_path)
            return

    install_tool(
        maya_modules_dir,
        tool_module_path,
        mod_file_path,
        maya_version,
        original_installer_dir,
    )
