"""mGear visibility option organizer for Autodesk Maya.

Run with:
    import mgear_visibility_tool
    mgear_visibility_tool.show()

The tool stores an editable ordered layout in JSON. Applying a layout creates
enum headings on the visibility host and one channel-box boolean per control.
Each boolean drives the control shape visibility, with matching L0/R0 controls
receiving separate toggles unless both are explicitly placed in one subcategory.
"""

from __future__ import print_function

import datetime
import json
import os
import re
import shutil
import webbrowser

import maya.cmds as cmds
import maya.OpenMayaUI as omui

try:
    from shiboken6 import wrapInstance
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    from shiboken2 import wrapInstance
    from PySide2 import QtCore, QtGui, QtWidgets


WINDOW_OBJECT = "mgearVisibilityToolWindow"
DEFAULT_HOST = "visibilityUI_C0_ctl"
PRESET_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "presets")
OWNED_ATTRS_ATTR = "mgearVisibilityOrganizerOwnedAttrs"


def _make_preset(category_names):
    rows = [
        {"type": "section", "name": "Geometry"},
        {"type": "section", "name": "Controls"},
    ]
    for name in category_names:
        rows.append({
            "type": "category",
            "name": name,
            "section": "Controls",
            "controls": [],
            "subcategories": [],
            "keyable": False,
        })
    return {
        "format": "mgear_visibility_options",
        "version": 5,
        "host": DEFAULT_HOST,
        "rows": rows,
    }


def _has_legacy_subcategory_placeholders(layout):
    def inspect_groups(groups):
        for group in groups or []:
            if any(control == "subcategory" for control in group.get("controls", [])):
                return True
            if inspect_groups(group.get("subcategories", [])):
                return True
        return False

    for row in layout.get("rows", []):
        if row.get("type") == "category" and inspect_groups(row.get("subcategories", [])):
            return True
    return False


BUILTIN_PRESETS = {
    "Biped": _make_preset([
        "Head", "Neck", "Spine", "Arms", "Hands", "Fingers", "Legs", "Feet", "Misc"
    ]),
    "Quadruped": _make_preset([
        "Head", "Neck", "Spine", "Front Legs", "Hind Legs", "Paws", "Tail", "Misc"
    ]),
    "Creature": _make_preset([
        "Head", "Neck", "Spine", "Arms", "Wings", "Legs", "Feet", "Tail", "Claws", "Misc"
    ]),
    "Facial": _make_preset([
        "Head", "Eyes", "Brows", "Ears", "Nose", "Cheeks", "Mouth", "Jaw", "Tongue", "Misc"
    ]),
    "Prop": _make_preset([
        "Main", "Secondary", "Moving Parts", "Doors", "Wheels", "Misc"
    ]),
}


def _customstep_root():
    """Resolve the mGear custom step root used by the rigging toolkit."""
    root = os.environ.get("MGEAR_SHIFTER_CUSTOMSTEP_PATH", "").strip().strip('"')
    if root:
        root = os.path.normpath(os.path.expandvars(os.path.expanduser(root)))
        if os.path.isdir(root):
            return root

    try:
        maya_version = str(cmds.about(version=True)).split()[0]
        profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        maya_env = os.path.join(profile, "Documents", "maya", maya_version, "Maya.env")
        if os.path.isfile(maya_env):
            with open(maya_env, "r") as stream:
                for line in stream:
                    line = line.strip()
                    if line.startswith("MGEAR_SHIFTER_CUSTOMSTEP_PATH="):
                        root = line.split("=", 1)[1].strip().strip('"')
                        root = os.path.normpath(os.path.expandvars(os.path.expanduser(root)))
                        if os.path.isdir(root):
                            return root
    except Exception:
        pass
    return None


def _working_folder():
    """Return the active Data Centric folder from the mGear toolkit optionVar."""
    active = ""
    try:
        if cmds.optionVar(exists="storedName"):
            active = str(cmds.optionVar(query="storedName") or "").strip()
    except Exception:
        pass

    if active:
        active = os.path.normpath(os.path.expandvars(os.path.expanduser(active)))
        if os.path.isdir(active):
            return active
        root = _customstep_root()
        if root and not os.path.isabs(active):
            candidate = os.path.normpath(os.path.join(root, active))
            if os.path.isdir(candidate):
                return candidate

    root = _customstep_root()
    if root:
        return root
    try:
        workspace = cmds.workspace(query=True, rootDirectory=True)
        if workspace and os.path.isdir(workspace):
            return workspace
    except Exception:
        pass
    return os.path.expanduser("~")


def _visibility_data_folder():
    """Return the rig's data/visibility folder, creating it when possible."""
    folder = os.path.join(_working_folder(), "data", "visibility")
    try:
        if not os.path.isdir(folder):
            os.makedirs(folder)
    except Exception as error:
        print("[mGear Visibility Tool] Could not create visibility data folder: {}".format(error))
    return folder if os.path.isdir(folder) else _working_folder()


def _maya_main_window():
    pointer = omui.MQtUtil.mainWindow()
    if pointer:
        return wrapInstance(int(pointer), QtWidgets.QWidget)
    return None


def _mgear_icon(filename):
    """Resolve an icon from Maya's XBMLANGPATH or mGear modules/icons."""
    search_dirs = [p for p in os.environ.get("XBMLANGPATH", "").split(os.pathsep) if p]
    try:
        search_dirs.append(os.path.join(cmds.internalVar(userAppDir=True), "modules", "icons"))
    except Exception:
        pass
    for folder in search_dirs:
        candidate = os.path.join(folder, filename)
        if os.path.isfile(candidate):
            return QtGui.QIcon(candidate)
    return QtGui.QIcon()


def _set_button_icon(button, filename, size=16, clear_text_if_found=False):
    icon = _mgear_icon(filename)
    if not icon.isNull():
        button.setIcon(icon)
        button.setIconSize(QtCore.QSize(size, size))
        if clear_text_if_found:
            button.setText("")
        else:
            text = button.text()
            if text:
                if button.layoutDirection() == QtCore.Qt.RightToLeft:
                    if not text.endswith(" "):
                        button.setText(text + " ")
                elif not text.startswith(" "):
                    button.setText(" " + text)


class WideNameDelegate(QtWidgets.QStyledItemDelegate):
    """Keep inline name editors on their row and widen the tool when needed."""

    def createEditor(self, parent, option, index):
        editor = QtWidgets.QLineEdit(parent)
        editor.setStyleSheet(
            "QLineEdit { padding: 0px 4px; border: 1px solid #5285a6; "
            "border-radius: 2px; background-color: #232323; color: #ffffff; }"
        )
        view = self.parent()
        window = view.window() if view else None
        if window and window is not view:
            editor._mgear_original_window_geometry = window.geometry()
            editor.setParent(window)
            editor.textChanged.connect(
                lambda _text, current_editor=editor, current_index=index:
                self._fit_editor(current_editor, current_index)
            )
        return editor

    def updateEditorGeometry(self, editor, option, index):
        self._fit_editor(editor, index, option.rect)

    def _fit_editor(self, editor, index, fallback_rect=None):
        view = self.parent()
        window = view.window() if view else None
        if not view or not window or window is view:
            if fallback_rect is not None:
                editor.setGeometry(fallback_rect)
            return
        rect = view.visualRect(index) if index.isValid() else fallback_rect
        if rect is None:
            return
        point = view.viewport().mapTo(window, rect.topLeft())
        font_metrics = editor.fontMetrics()
        text_width = (font_metrics.horizontalAdvance(editor.text())
                      if hasattr(font_metrics, "horizontalAdvance")
                      else font_metrics.width(editor.text()))
        wanted_window_width = max(window.width(), point.x() + text_width + 28)
        if wanted_window_width > window.width():
            screen = window.screen()
            if screen:
                available = screen.availableGeometry()
                right_space = available.right() - window.frameGeometry().left() - 8
                wanted_window_width = min(wanted_window_width, max(window.width(), right_space))
            window.resize(int(wanted_window_width), window.height())
        width = max(rect.width(), window.width() - point.x() - 8)
        height = max(rect.height(), font_metrics.height() + 6)
        y = point.y() - max(0, (height - rect.height()) // 2)
        editor.setGeometry(point.x(), y, width, height)
        editor.raise_()

    def destroyEditor(self, editor, index):
        view = self.parent()
        window = view.window() if view else None
        original_geometry = getattr(editor, "_mgear_original_window_geometry", None)
        if window and original_geometry is not None:
            window.setGeometry(original_geometry)
        super(WideNameDelegate, self).destroyEditor(editor, index)


def _clean_attr_name(label):
    value = re.sub(r"[^A-Za-z0-9_]", "_", label.strip())
    value = re.sub(r"_+", "_", value).strip("_") or "category"
    if value[0].isdigit():
        value = "vis_" + value
    return value


def _leaf_name(node):
    return node.rsplit("|", 1)[-1]


def _control_path(control):
    if isinstance(control, dict):
        return str(control.get("path", ""))
    return str(control)


def _control_label(control):
    if isinstance(control, dict):
        return str(control.get("label", "")).strip()
    return ""


def _control_keyable(control, default=False):
    if isinstance(control, dict):
        return bool(control.get("keyable", default))
    return bool(default)


def _control_default_on(control, default=True):
    if isinstance(control, dict):
        return bool(control.get("default_on", default))
    return bool(default)


def _guess_category_name(objects):
    """Guess a category from common mGear control-name prefixes and side."""
    prefixes = []
    suffixes = []
    object_sides = []
    side_token = re.compile(r"^(?:[LRC]\d+|[LR])$", re.IGNORECASE)
    side_label_token = re.compile(r"^([LR])(?:\d+)?$", re.IGNORECASE)
    role_token = re.compile(r"^(fk|ik|tweak|scl|tan|roll|upv|loc|npo|ori|rot)\d*$", re.IGNORECASE)
    for obj in objects:
        name = _leaf_name(obj).rsplit(":", 1)[-1]
        if name.endswith("_ctl"):
            name = name[:-4]
        tokens = [token for token in name.split("_") if token]
        marker_index = next((index for index, token in enumerate(tokens)
                             if side_token.match(token)), None)
        side_match = next((side_label_token.match(token) for token in tokens
                           if side_label_token.match(token)), None)
        object_sides.append(side_match.group(1).upper() if side_match else None)
        if marker_index is not None and marker_index > 0:
            prefixes.append(tokens[:marker_index])
            suffix = tokens[marker_index + 1:]
            while suffix and role_token.match(suffix[-1]):
                suffix.pop()
            suffixes.append(suffix)
        else:
            while tokens and role_token.match(tokens[-1]):
                tokens.pop()
            prefixes.append(tokens)
            suffixes.append([])
    if not prefixes:
        return "Selection"

    def common_tokens(candidates):
        common = []
        for tokens in zip(*candidates):
            if len(set(token.lower() for token in tokens)) != 1:
                break
            common.append(tokens[0])
        return common

    common = []
    if suffixes and all(suffixes):
        common = common_tokens(suffixes)
    if not common:
        common = common_tokens(prefixes) or prefixes[0]
    name = " ".join(token[:1].upper() + token[1:] for token in common)
    if object_sides and all(object_sides) and len(set(object_sides)) == 1:
        side_label = "Right" if object_sides[0] == "R" else "Left"
        if side_label.lower() not in name.lower().split():
            name = "{} {}".format(name, side_label).strip()
    return name or "Selection"


_ARM_LEG_LIMB_RE = re.compile(
    r"^(?:arm|leg|frontleg|hindleg|foreleg|backleg|quadleg|limb)\d*$",
    re.IGNORECASE,
)
_IK_FK_ROLE_RE = re.compile(r"^(?:fk|ik|ikcns|upv|tweak)\d*$", re.IGNORECASE)

_AUTO_CATEGORY_RULES = (
    (("Misc", "Main"), ("world", "global", "local", "visibilityui")),
    (("Fingers", "Claws"), ("finger", "thumb", "index", "middle", "ring", "pinky", "digit", "claw", "talon")),
    (("Hands",), ("hand", "palm", "metacarpal", "wrist")),
    (("Feet", "Paws"), ("foot", "feet", "toe", "heel", "ball", "paw", "hoof", "anklet")),
    (("Front Legs",), ("frontleg", "foreleg")),
    (("Hind Legs",), ("hindleg", "backleg")),
    (("Arms", "Front Legs"), ("arm", "clavicle", "shoulder", "elbow", "bicep", "forearm")),
    (("Legs", "Hind Legs"), ("leg", "thigh", "knee", "shin", "calf", "ankle")),
    (("Eyes", "Head"), ("eye", "eyelid", "lid", "pupil", "iris", "aim", "lookat")),
    (("Brows", "Head"), ("brow", "eyebrow")),
    (("Ears", "Head"), ("ear",)),
    (("Nose", "Head"), ("nose", "nostril", "snout")),
    (("Cheeks", "Head"), ("cheek", "zygoma", "squint")),
    (("Mouth", "Head"), ("mouth", "lip", "lips", "corner", "smile", "frown")),
    (("Jaw", "Head"), ("jaw", "chin")),
    (("Tongue", "Head"), ("tongue",)),
    (("Head",), ("head", "skull", "cranium", "face", "facial", "teeth", "tooth", "gums", "horn", "horns", "antler", "antlers")),
    (("Neck",), ("neck", "cervical")),
    (("Spine",), ("spine", "chest", "rib", "pelvis", "hip", "hips", "cog", "torso", "waist", "abdomen", "body")),
    (("Tail",), ("tail",)),
    (("Wings",), ("wing", "feather", "pinion")),
    (("Doors",), ("door", "hatch")),
    (("Wheels",), ("wheel", "tire", "axle")),
    (("Moving Parts",), ("move", "moving", "part", "pivot", "hinge", "flap")),
    (("Main",), ("main", "root", "master")),
    (("Secondary",), ("secondary", "sub", "detail", "tweak")),
)


def _control_tokens(control_path):
    name = _leaf_name(control_path).rsplit(":", 1)[-1]
    if name.lower().endswith("_ctl"):
        name = name[:-4]
    return [token.lower() for token in name.split("_") if token]


def _is_protected_ik_fk_control(control_path, host_name=None):
    """Return True if control is a tweak or an arm/leg FK, IK, or pole-vector control."""
    tokens = _control_tokens(control_path)
    if any(re.match(r"^tweak\d*$", token, re.IGNORECASE) for token in tokens) or "tweak" in "".join(tokens):
        return True
    has_limb = any(_ARM_LEG_LIMB_RE.match(token) for token in tokens)
    has_ik_fk = any(_IK_FK_ROLE_RE.match(token) for token in tokens)
    if has_limb and has_ik_fk:
        return True
    # Also catch camelCase/unsplit names like armFk0_ctl or legIk_ctl
    joined = "".join(tokens)
    if ("arm" in joined or "leg" in joined) and any(
        tag in tokens for tag in ("fk", "ik", "upv", "ikcns")
    ):
        return True
    return False


def _has_external_visibility_connection(control_path, host_name=None):
    """Return True if control transform or shape visibility/lodVisibility is driven by another node."""
    if not control_path or not cmds.objExists(control_path):
        return False
    host_leaf = _leaf_name(host_name or DEFAULT_HOST).rsplit(":", 1)[-1].lower()
    nodes = [control_path] + (
        cmds.listRelatives(control_path, shapes=True, fullPath=True) or []
    )
    for node in nodes:
        for attr in ("visibility", "lodVisibility"):
            plug = "{}.{}".format(node, attr)
            if not cmds.objExists(plug):
                continue
            sources = cmds.listConnections(plug, source=True, destination=False, plugs=False) or []
            for src in sources:
                src_leaf = _leaf_name(src).rsplit(":", 1)[-1].lower()
                if src_leaf != host_leaf:
                    return True
    return False


def _is_ui_control(tokens):
    """Return True for mGear UI host controls (armUI, legUI, spineUI, visibilityUI, *_ui_*)."""
    return any(
        token == "ui" or (len(token) > 2 and token.endswith("ui"))
        for token in tokens
    )


def _match_category_for_control(control_path, category_map):
    """Pick the best matching category QTreeWidgetItem from category_map (lower_name -> item)."""
    tokens = _control_tokens(control_path)
    joined = "_".join(tokens)
    for target_names, keywords in _AUTO_CATEGORY_RULES:
        matched_target = next(
            (category_map[name.lower()] for name in target_names if name.lower() in category_map),
            None,
        )
        if not matched_target:
            continue
        for kw in keywords:
            if any(token == kw or token.startswith(kw) for token in tokens) or kw in joined:
                return matched_target
    return category_map.get("misc")


_SIDE_TOKEN_RE = re.compile(r"^([LR])\d*$", re.IGNORECASE)
_FINGER_TOKENS = ("thumb", "index", "middle", "ring", "pinky")
_LIMB_EXTRAS_TOKENS = (
    "orbit", "knee", "elbow", "mid", "bend", "tweak", "twist",
    "roll", "soft", "stretch", "pin", "extra", "clavicle", "shoulder",
)
_SUBCAT_ROLE_RULES = (
    (re.compile(r"^fk\d*$", re.IGNORECASE), "FK"),
    (re.compile(r"^(?:ik\d*|ikcns)$", re.IGNORECASE), "IK"),
    (re.compile(r"^tweak\d*$", re.IGNORECASE), "Tweak"),
    (re.compile(r"^tan(?:gent)?\d*$", re.IGNORECASE), "Tangent"),
    (re.compile(r"^roll\d*$", re.IGNORECASE), "Roll"),
    (re.compile(r"^(?:aim|lookat)\d*$", re.IGNORECASE), "Aim"),
    (re.compile(r"^(?:eye)?lid\d*$", re.IGNORECASE), "Eyelid"),
)


_HEAD_SUBGROUP_RULES = (
    ("Horns", ("horn", "horns", "antler", "antlers")),
    ("Jaw", ("jaw", "chin")),
    ("Mouth", ("mouth", "lip", "lips", "corner", "smile", "frown")),
    ("Tongue", ("tongue",)),
    ("Teeth", ("teeth", "tooth", "gums")),
    ("Eyelids", ("eyelid", "lid")),
    ("Eyes", ("eye", "pupil", "iris")),
    ("Brows", ("brow", "eyebrow")),
    ("Cheeks", ("cheek", "zygoma", "squint")),
    ("Nose", ("nose", "nostril", "snout")),
    ("Ears", ("ear",)),
)


def _has_keyword(tokens, joined, keywords):
    return any(
        any(t == kw or t.startswith(kw) for t in tokens) or kw in joined
        for kw in keywords
    )


def _nice_control_label(control_path):
    """Strip mGear _C0/_L0/_R0 and _ctl boilerplate into a clean display label."""
    name = _leaf_name(control_path).rsplit(":", 1)[-1]
    if name.lower().endswith("_ctl"):
        name = name[:-4]
    raw_tokens = [token for token in name.split("_") if token]
    side_suffix = ""
    cleaned = []
    for token in raw_tokens:
        if re.match(r"^C\d*$", token, re.IGNORECASE):
            continue
        side_match = _SIDE_TOKEN_RE.match(token)
        if side_match:
            side_suffix = "Left" if side_match.group(1).upper() == "L" else "Right"
            continue
        low = token.lower()
        if low == "visibilityui":
            cleaned.append("Visibility")
        elif len(low) > 2 and low.endswith("ui"):
            prefix = token[:-2]
            cleaned.append("{} UI".format(prefix[:1].upper() + prefix[1:]))
        elif re.match(r"^(fk|ik)\d*$", low):
            cleaned.append(token.upper())
        else:
            cleaned.append(token[:1].upper() + token[1:])
    if side_suffix and side_suffix.lower() not in [t.lower() for t in cleaned]:
        cleaned.append(side_suffix)
    return " ".join(cleaned) or _leaf_name(control_path)


def _guess_subcategory_name(control_path, category_name):
    """Build a logical shared-toggle subcategory name (e.g. 'Neck FK', 'Eyes Aim', 'Legs Extras')."""
    tokens = _control_tokens(control_path)
    joined = "_".join(tokens)
    cat_low = category_name.strip().lower()

    # Keep all UI controls (Head UI, Spine UI, Arm UI, Visibility, etc.) and World/Global/Local
    # as individual attributes directly under their matched category.
    if _is_ui_control(tokens) or (
        cat_low in ("misc", "main")
        and _has_keyword(tokens, joined, ("world", "global", "local"))
    ):
        return None

    side_label = ""
    for token in tokens:
        match = _SIDE_TOKEN_RE.match(token)
        if match:
            side_label = "Left" if match.group(1).upper() == "L" else "Right"
            break

    role_label = ""
    for token in tokens:
        for pattern, label in _SUBCAT_ROLE_RULES:
            if pattern.match(token):
                role_label = label
                break
        if role_label:
            break
    if not role_label and ("aim" in joined or "lookat" in joined):
        role_label = "Aim"

    # Dedicated Eyes Aim rule (grouped together regardless of L/R/C)
    if role_label == "Aim" and (
        cat_low in ("eyes", "head") or _has_keyword(tokens, joined, ("eye", "lookat"))
    ):
        return "Eyes Aim"

    # Group limb extras (orbit, knees, elbows, mid, bend, twist, etc.) into Extras, separated by side
    if cat_low in ("legs", "arms", "front legs", "hind legs") and _has_keyword(
        tokens, joined, _LIMB_EXTRAS_TOKENS
    ):
        return "{} Extras {}".format(category_name, side_label).strip()

    # Group fingers cleanly by side so each finger joint doesn't become its own attribute
    if cat_low in ("fingers", "claws") or any(
        token == f or token.startswith(f) for token in tokens for f in _FINGER_TOKENS
    ):
        return "{} {}".format(category_name, side_label).strip()

    # Group feet/paws cleanly by side
    if cat_low in ("feet", "paws"):
        return "{} {}".format(category_name, side_label).strip()

    # Facial subgroups inside Head (Eyes kept together regardless of L/R)
    if cat_low == "head":
        for group_label, keywords in _HEAD_SUBGROUP_RULES:
            if _has_keyword(tokens, joined, keywords):
                if group_label in ("Eyelids", "Brows") and side_label:
                    return "{} {}".format(group_label, side_label)
                return group_label

    if role_label:
        parts = [category_name, role_label]
        if side_label and role_label not in ("FK", "IK"):
            parts.append(side_label)
        return " ".join(parts)

    if side_label:
        return "{} {}".format(category_name, side_label)

    return None


def _legacy_visibility_attributes(host):
    """Find attributes made by earlier tool versions before ownership tracking."""
    result = []
    for attr in cmds.listAttr(host, userDefined=True) or []:
        if attr == OWNED_ATTRS_ATTR:
            continue
        if not (attr == "ctlvisibility" or attr.startswith("ctlvisibility_")
                or attr.startswith("vis_")):
            continue
        try:
            attr_type = cmds.getAttr("{}.{}".format(host, attr), type=True)
        except Exception:
            continue
        if attr_type in ("bool", "enum"):
            result.append(attr)
    return result


def _clear_managed_visibility_attributes(host, report):
    """Disconnect and remove this tool's previous visibility attributes."""
    registry_plug = "{}.{}".format(host, OWNED_ATTRS_ATTR)
    registry_exists = cmds.attributeQuery(OWNED_ATTRS_ATTR, node=host, exists=True)
    managed = None
    if registry_exists:
        try:
            managed = json.loads(cmds.getAttr(registry_plug) or "[]")
            if not isinstance(managed, list):
                managed = None
        except Exception:
            managed = None
    if managed is None:
        managed = _legacy_visibility_attributes(host)

    remaining = []
    for attr in sorted(set(str(name) for name in managed)):
        if attr == OWNED_ATTRS_ATTR or not cmds.attributeQuery(attr, node=host, exists=True):
            continue
        plug = "{}.{}".format(host, attr)
        try:
            locked = cmds.getAttr(plug, lock=True)
            if locked:
                cmds.setAttr(plug, lock=False)
            incoming = cmds.listConnections(
                plug, source=True, destination=False, plugs=True
            ) or []
            outgoing = cmds.listConnections(
                plug, source=False, destination=True, plugs=True
            ) or []
            for source in incoming:
                if cmds.isConnected(source, plug):
                    cmds.disconnectAttr(source, plug)
            for destination in outgoing:
                if cmds.isConnected(plug, destination):
                    cmds.disconnectAttr(plug, destination)
            cmds.deleteAttr(plug)
            report.append("Removed previous visibility attribute {}".format(attr))
        except Exception as error:
            remaining.append(attr)
            report.append("Could not remove previous visibility attribute {}: {}".format(attr, error))
    return remaining


def _store_managed_visibility_attributes(host, baseline, remaining, report):
    """Persist the attributes created by this tool for precise future cleanup."""
    try:
        current = set(cmds.listAttr(host, userDefined=True) or [])
        created = current - set(baseline) - {OWNED_ATTRS_ATTR}
        managed = sorted(set(remaining) | created)
        plug = "{}.{}".format(host, OWNED_ATTRS_ATTR)
        if not cmds.attributeQuery(OWNED_ATTRS_ATTR, node=host, exists=True):
            cmds.addAttr(host, longName=OWNED_ATTRS_ATTR, dataType="string", hidden=True)
        cmds.setAttr(plug, json.dumps(managed), type="string")
    except Exception as error:
        report.append("Could not record managed visibility attributes: {}".format(error))


def _rig_models():
    """Return mGear rig model transforms, which are marked with is_rig."""
    return [node for node in (cmds.ls(type="transform", long=True) or [])
            if cmds.attributeQuery("is_rig", node=node, exists=True)]


def _controller_sets():
    """Find controller objectSets connected to mGear rig models."""
    sets = []
    for rig_model in _rig_models():
        rig_groups_plug = rig_model + ".rigGroups"
        if not cmds.objExists(rig_groups_plug):
            continue
        connected = cmds.listConnections(
            rig_groups_plug, source=True, destination=False, type="objectSet"
        ) or []
        for node in connected:
            if _leaf_name(node).endswith("_controllers_grp") and node not in sets:
                sets.append(node)
    return sets


def _set_members_recursive(set_node, visited=None):
    """Read a Maya objectSet and any nested sets it contains."""
    if visited is None:
        visited = set()
    if set_node in visited:
        return []
    visited.add(set_node)
    members = cmds.sets(set_node, query=True) or []
    result = []
    for member in members:
        if not cmds.objExists(member):
            continue
        if cmds.nodeType(member) == "objectSet":
            result.extend(_set_members_recursive(member, visited))
        else:
            result.append(member)
    return result


def _scene_controls():
    """Return curve controls in the controller sets attached to mGear rigs."""
    result = []
    seen = set()
    for controller_set in _controller_sets():
        for member in _set_members_recursive(controller_set):
            if cmds.nodeType(member) == "nurbsCurve":
                parents = cmds.listRelatives(member, parent=True, fullPath=True) or []
            elif cmds.nodeType(member) == "transform":
                parents = [cmds.ls(member, long=True)[0]] if cmds.listRelatives(
                    member, shapes=True, type="nurbsCurve"
                ) else []
            else:
                parents = []
            for parent in parents:
                if parent not in seen and cmds.objExists(parent):
                    seen.add(parent)
                    result.append(parent)
    return result


def _resolve_control(control):
    """Resolve an exact DAG path or a unique match after namespace changes."""
    scene_controls = _scene_controls()
    if control in scene_controls:
        return control
    if cmds.objExists(control):
        resolved = cmds.ls(control, long=True) or []
        for candidate in resolved:
            if candidate in scene_controls:
                return candidate
    wanted = _leaf_name(control).rsplit(":", 1)[-1]
    matches = []
    for candidate in scene_controls:
        if _leaf_name(candidate).rsplit(":", 1)[-1] == wanted:
            matches.append(candidate)
    return matches[0] if len(matches) == 1 else None


def _as_transform(node):
    """Normalize a transform, shape, or component selection to its transform."""
    node = str(node).split(".", 1)[0]
    if not cmds.objExists(node):
        return None
    try:
        node_type = cmds.nodeType(node)
    except Exception:
        return None
    if node_type == "transform":
        names = cmds.ls(node, long=True) or []
        return names[0] if names else node
    parents = cmds.listRelatives(node, parent=True, fullPath=True) or []
    if parents and cmds.nodeType(parents[0]) == "transform":
        return parents[0]
    return None


def _resolve_scene_object(node):
    """Resolve a stored transform path, allowing non-controller scene objects."""
    exact = _as_transform(node)
    if exact:
        return exact
    wanted = _leaf_name(str(node).split(".", 1)[0]).rsplit(":", 1)[-1]
    matches = []
    for candidate in cmds.ls(type="transform", long=True) or []:
        candidate_leaf = _leaf_name(candidate).rsplit(":", 1)[-1]
        if candidate_leaf == wanted:
            matches.append(candidate)
    return matches[0] if len(matches) == 1 else None


def _maya_selection_transforms():
    """Get unique transforms for the current Maya selection, including shapes."""
    selected = cmds.ls(selection=True, long=True, objectsOnly=True) or []
    result = []
    for node in selected:
        transform = _as_transform(node)
        if transform and transform not in result:
            result.append(transform)
    return result


def _mirror_side_token(name):
    """Swap Left/Right words or an _R/_L token, including mGear _R0/_L0."""
    word_match = re.search(r"(?<![A-Za-z])(Right|Left)(?![A-Za-z])", name, re.IGNORECASE)
    if word_match:
        word = word_match.group(1)
        opposite = "Left" if word.lower() == "right" else "Right"
        if word.isupper():
            opposite = opposite.upper()
        elif word.islower():
            opposite = opposite.lower()
        return name[:word_match.start(1)] + opposite + name[word_match.end(1):]

    match = re.search(r"_(R|L)(?=_|\d|$)", name)
    if not match:
        return None
    opposite = "L" if match.group(1) == "R" else "R"
    return name[:match.start(1)] + opposite + name[match.end(1):]


def _mirror_control_path(control):
    if not control:
        return None
    leaf = _leaf_name(control)
    opposite_leaf = _mirror_side_token(leaf)
    if not opposite_leaf:
        return None
    candidate = control[:-len(leaf)] + opposite_leaf
    return _resolve_scene_object(candidate)


class VisibilityOrganizer(QtWidgets.QDialog):
    def __init__(self, parent=_maya_main_window()):
        super(VisibilityOrganizer, self).__init__(parent)
        self.setObjectName(WINDOW_OBJECT)
        self.setWindowTitle("mGear Visibility Tool")
        self.resize(1000, 650)
        self.setMinimumSize(900, 580)
        window_flags = self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint
        self.setWindowFlags(window_flags | QtCore.Qt.WindowCloseButtonHint)
        self.setStyleSheet(self.load_styles())
        self._window_settings = QtCore.QSettings("mGear", "mGearVisibilityTool")
        self._last_dialog_dir = None
        self._selection_filter_paths = set()
        self._loading_layout = False
        self._expanded_items = self._read_expansion_state()
        self._layout_dirty = False
        self._autosave_save_pending = False
        self._build_ui()
        saved_geometry = self._window_settings.value("windowGeometry")
        if saved_geometry:
            self.restoreGeometry(saved_geometry)
        saved_splitter = self._window_settings.value("splitterState")
        if saved_splitter:
            self.main_splitter.restoreState(saved_splitter)
        self._autosave_timer = QtCore.QTimer(self)
        self._autosave_timer.setInterval(30000)
        self._autosave_timer.timeout.connect(self._autosave_if_dirty)
        self._autosave_timer.start()

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(9)

        header_row = QtWidgets.QHBoxLayout()
        header_spacer = QtWidgets.QWidget()
        header_spacer.setFixedWidth(72)
        title_box = QtWidgets.QHBoxLayout()
        title_box.setSpacing(8)
        title_box.addStretch(1)
        here = os.path.dirname(os.path.abspath(__file__))
        for icon_dir in (os.path.join(here, "icons"), os.path.join(os.path.dirname(here), "icons"), here):
            icon_file = os.path.join(icon_dir, "mGearVisibilityTool_Icon.png")
            if os.path.isfile(icon_file):
                pix = QtGui.QPixmap(icon_file)
                if not pix.isNull():
                    icon_lbl = QtWidgets.QLabel()
                    icon_lbl.setPixmap(
                        pix.scaled(26, 26, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
                    )
                    title_box.addWidget(icon_lbl)
                break
        title = QtWidgets.QLabel("mGear Visibility Tool")
        title.setObjectName("titleLabel")
        title.setAlignment(QtCore.Qt.AlignCenter)
        title_box.addWidget(title)
        title_box.addStretch(1)
        self.help_button = QtWidgets.QPushButton("Help")
        self.help_button.setFixedWidth(72)
        self.help_button.setToolTip("Open mGear Visibility Tool help documentation.")
        self.help_button.clicked.connect(self._open_help)
        _set_button_icon(self.help_button, "mgear_help-circle.svg", size=15)
        header_row.addWidget(header_spacer)
        header_row.addLayout(title_box, 1)
        header_row.addWidget(self.help_button)
        root.addLayout(header_row)

        host_row = QtWidgets.QHBoxLayout()
        host_row.addWidget(QtWidgets.QLabel("Visibility host"))
        self.host_edit = QtWidgets.QLineEdit(DEFAULT_HOST)
        self.host_edit.textChanged.connect(self._mark_layout_dirty)
        host_row.addWidget(self.host_edit, 1)
        self.use_selected_button = QtWidgets.QPushButton("Use Selected")
        self.use_selected_button.clicked.connect(self._use_selected_host)
        host_row.addWidget(self.use_selected_button)
        self.select_host_button = QtWidgets.QPushButton("Select Control")
        self.select_host_button.setToolTip("Select the visibility host node in Maya.")
        self.select_host_button.clicked.connect(self._select_visibility_host)
        host_row.addWidget(self.select_host_button)
        root.addLayout(host_row)

        self.main_splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.setHandleWidth(6)

        left_panel = QtWidgets.QWidget()
        left_panel.setMinimumWidth(220)
        available_col = QtWidgets.QVBoxLayout(left_panel)
        available_col.setContentsMargins(0, 0, 4, 0)
        available_col.addWidget(QtWidgets.QLabel("Scene controls"))
        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setPlaceholderText("Filter by control name…")
        self.search_edit.textChanged.connect(self._filter_available)
        search_row = QtWidgets.QHBoxLayout()
        search_row.addWidget(self.search_edit, 1)
        self.selection_filter_button = QtWidgets.QPushButton("Selection Only")
        self.selection_filter_button.setObjectName("selectionFilterButton")
        self.selection_filter_button.setCheckable(True)
        self.selection_filter_button.setToolTip(
            "Show only rig controls in the current Maya selection. Toggle off to show all controls."
        )
        self.selection_filter_button.toggled.connect(self._set_selection_filter)
        search_row.addWidget(self.selection_filter_button)
        self.clear_filter_button = QtWidgets.QPushButton("Clear")
        self.clear_filter_button.setToolTip("Clear the control-name filter.")
        self.clear_filter_button.clicked.connect(self.search_edit.clear)
        search_row.addWidget(self.clear_filter_button)
        available_col.addLayout(search_row)
        self.available_list = QtWidgets.QListWidget()
        self.available_list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.available_list.setAlternatingRowColors(True)
        available_col.addWidget(self.available_list, 1)
        scan_row = QtWidgets.QHBoxLayout()
        self.scan_button = QtWidgets.QPushButton("Scan Scene")
        self.scan_button.setObjectName("secondaryButton")
        self.scan_button.clicked.connect(self.scan_scene)
        _set_button_icon(self.scan_button, "mgear_search.svg", size=15)
        self.auto_populate_button = QtWidgets.QPushButton("Auto-Populate")
        self.auto_populate_button.setObjectName("categorySelectionButton")
        self.auto_populate_button.setToolTip(
            "Scan scene, load a preset if needed, and smartly draft controls into categories "
            "(skips arm/leg FK & IK controls to preserve IK/FK blending)."
        )
        self.auto_populate_button.clicked.connect(self.auto_populate_layout)
        _set_button_icon(self.auto_populate_button, "mgear_zap.svg", size=15)
        self.add_selected_button = QtWidgets.QPushButton("Add Selected →")
        self.add_selected_button.setObjectName("accentButton")
        self.add_selected_button.setToolTip("Add selected controls to the selected category or subcategory.")
        self.add_selected_button.clicked.connect(self.add_selected_controls)
        _set_button_icon(self.add_selected_button, "mgear_plus.svg", size=14)
        scan_row.addWidget(self.scan_button)
        scan_row.addWidget(self.auto_populate_button)
        scan_row.addWidget(self.add_selected_button)
        available_col.addLayout(scan_row)
        self.add_maya_selection_button = QtWidgets.QPushButton("Add Maya Selection →")
        self.add_maya_selection_button.setObjectName("mayaSelectionButton")
        self.add_maya_selection_button.setToolTip(
            "Add selected Maya transforms, including geometry, to the selected category or subcategory."
        )
        self.add_maya_selection_button.clicked.connect(self.add_maya_selection)
        _set_button_icon(self.add_maya_selection_button, "mgear_plus.svg", size=14)
        selection_action_row = QtWidgets.QHBoxLayout()
        self.category_from_selection_button = QtWidgets.QPushButton("Category from Selection")
        self.category_from_selection_button.setObjectName("categorySelectionButton")
        self.category_from_selection_button.setToolTip(
            "Create a guessed subcategory under the selected category or subcategory. "
            "Use Add Maya Selection to add directly into an existing category."
        )
        self.category_from_selection_button.clicked.connect(self.add_category_from_selection)
        _set_button_icon(self.category_from_selection_button, "mgear_plus.svg", size=14)
        selection_action_row.addWidget(self.add_maya_selection_button, 1)
        selection_action_row.addWidget(self.category_from_selection_button, 1)
        available_col.addLayout(selection_action_row)
        self.main_splitter.addWidget(left_panel)

        right_panel = QtWidgets.QWidget()
        right_panel.setMinimumWidth(380)
        layout_col = QtWidgets.QVBoxLayout(right_panel)
        layout_col.setContentsMargins(4, 0, 0, 0)
        layout_col.addWidget(QtWidgets.QLabel("Visibility layout (top to bottom)"))
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["Category / Control", "Keyable", "One Toggle", "Default On"])
        self.tree.headerItem().setToolTip(
            3, "Initial visibility state when Apply to Rig runs. Checked means visible."
        )
        self.tree.setColumnWidth(0, 200)
        self.tree.setColumnWidth(1, 58)
        self.tree.setColumnWidth(2, 72)
        self.tree.setColumnWidth(3, 74)
        try:
            self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        except AttributeError:
            self.tree.header().setResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.tree.setItemDelegateForColumn(0, WideNameDelegate(self.tree))
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.tree.setDragDropMode(QtWidgets.QAbstractItemView.InternalMove)
        self.tree.setDefaultDropAction(QtCore.Qt.MoveAction)
        self.tree.setAlternatingRowColors(True)
        self.tree.setIndentation(18)
        self.tree.setEditTriggers(
            QtWidgets.QAbstractItemView.DoubleClicked |
            QtWidgets.QAbstractItemView.EditKeyPressed
        )
        self.tree.itemExpanded.connect(self._on_tree_expansion_changed)
        self.tree.itemCollapsed.connect(self._on_tree_expansion_changed)
        self.tree.itemChanged.connect(self._on_layout_item_changed)
        tree_model = self.tree.model()
        tree_model.rowsInserted.connect(self._mark_layout_dirty)
        tree_model.rowsRemoved.connect(self._mark_layout_dirty)
        tree_model.rowsMoved.connect(self._mark_layout_dirty)
        tree_row = QtWidgets.QHBoxLayout()
        tree_row.setSpacing(6)
        tree_row.addWidget(self.tree, 1)

        sidebar_col = QtWidgets.QVBoxLayout()
        sidebar_col.setSpacing(6)
        self.up_button = QtWidgets.QPushButton("▲")
        self.up_button.setObjectName("iconToolButton")
        self.up_button.setFixedSize(32, 32)
        self.up_button.setToolTip("Move selected item up.")
        self.up_button.clicked.connect(lambda: self.move_selected(-1))
        _set_button_icon(self.up_button, "mgear_chevron-up.svg", size=18, clear_text_if_found=True)
        self.down_button = QtWidgets.QPushButton("▼")
        self.down_button.setObjectName("iconToolButton")
        self.down_button.setFixedSize(32, 32)
        self.down_button.setToolTip("Move selected item down.")
        self.down_button.clicked.connect(lambda: self.move_selected(1))
        _set_button_icon(self.down_button, "mgear_chevron-down.svg", size=18, clear_text_if_found=True)
        self.separator_button = QtWidgets.QPushButton("―")
        self.separator_button.setObjectName("separatorButton")
        self.separator_button.setFixedSize(32, 32)
        self.separator_button.setToolTip("Add a channel-box separator.")
        self.separator_button.clicked.connect(self.add_separator)
        _set_button_icon(self.separator_button, "mgear_minus.svg", size=18, clear_text_if_found=True)
        sidebar_col.addWidget(self.up_button)
        sidebar_col.addWidget(self.down_button)
        sidebar_col.addWidget(self.separator_button)
        sidebar_col.addStretch(1)
        tree_row.addLayout(sidebar_col)
        layout_col.addLayout(tree_row, 1)

        category_row = QtWidgets.QHBoxLayout()
        self.category_edit = QtWidgets.QLineEdit()
        self.category_edit.setPlaceholderText("Category name, e.g. Head")
        self.add_category_button = QtWidgets.QPushButton("Add Category")
        self.add_category_button.setObjectName("accentButton")
        self.add_category_button.clicked.connect(self.add_category)
        _set_button_icon(self.add_category_button, "mgear_plus.svg", size=14)
        self.subcategory_edit = QtWidgets.QLineEdit()
        self.subcategory_edit.setPlaceholderText("Subcategory, e.g. Jaw")
        self.add_subcategory_button = QtWidgets.QPushButton("Add Subcategory")
        self.add_subcategory_button.setObjectName("accentButton")
        self.add_subcategory_button.clicked.connect(self.add_subcategory)
        _set_button_icon(self.add_subcategory_button, "mgear_plus.svg", size=14)
        self.preset_button = QtWidgets.QPushButton("Preset Manager")
        self.preset_button.setObjectName("accentButton")
        self.preset_button.setToolTip("Load a built-in rig preset or manage saved custom presets.")
        self.preset_button.clicked.connect(self.open_preset_manager)
        _set_button_icon(self.preset_button, "mgear_layers.svg", size=15)
        category_row.addWidget(self.category_edit, 1)
        category_row.addWidget(self.add_category_button)
        category_row.addWidget(self.subcategory_edit, 1)
        category_row.addWidget(self.add_subcategory_button)
        category_row.addWidget(self.preset_button)
        layout_col.addLayout(category_row)

        edit_row = QtWidgets.QHBoxLayout()
        self.remove_button = QtWidgets.QPushButton("Remove Selected")
        self.remove_button.setObjectName("dangerButton")
        self.remove_button.clicked.connect(self.remove_selected)
        _set_button_icon(self.remove_button, "mgear_trash-2.svg", size=15)
        self.duplicate_symmetry_button = QtWidgets.QPushButton("Duplicate Symmetry")
        self.duplicate_symmetry_button.setObjectName("accentButton")
        self.duplicate_symmetry_button.setToolTip(
            "Duplicate the selected category or subcategory, swapping Left/Right labels and side-coded controls."
        )
        self.duplicate_symmetry_button.clicked.connect(self.duplicate_symmetry)
        _set_button_icon(self.duplicate_symmetry_button, "mgear_duplicate_sym.svg", size=15)
        self.clear_layout_button = QtWidgets.QPushButton("Clear Layout")
        self.clear_layout_button.setObjectName("dangerButton")
        self.clear_layout_button.setToolTip(
            "Remove all sections, categories, and controls to start from scratch."
        )
        self.clear_layout_button.clicked.connect(self.clear_layout)
        _set_button_icon(self.clear_layout_button, "mgear_x-circle.svg", size=15)
        edit_row.addWidget(self.duplicate_symmetry_button)
        edit_row.addWidget(self.remove_button)
        edit_row.addWidget(self.clear_layout_button)
        layout_col.addLayout(edit_row)
        self.main_splitter.addWidget(right_panel)
        self.main_splitter.setStretchFactor(0, 1)
        self.main_splitter.setStretchFactor(1, 2)
        self.main_splitter.setSizes([280, 700])
        root.addWidget(self.main_splitter, 1)

        actions = QtWidgets.QHBoxLayout()
        self.data_centric_checkbox = QtWidgets.QCheckBox("Data Centric")
        self.data_centric_checkbox.setToolTip(
            "When checked, Import JSON, Export JSON, and Export Custom Step use the active "
            "Data Centric folder automatically (and auto-load on open). "
            "When unchecked, they prompt for a file location."
        )
        data_centric_pref = str(
            self._window_settings.value("useDataCentric", "false")
        ).strip().lower() in ("true", "1", "yes")
        self.data_centric_checkbox.setChecked(data_centric_pref)
        self.data_centric_checkbox.toggled.connect(self._on_data_centric_toggled)
        self.import_button = QtWidgets.QPushButton("Import JSON")
        self.import_button.clicked.connect(self.import_json)
        _set_button_icon(self.import_button, "mgear_download.svg", size=15)
        self.export_button = QtWidgets.QPushButton("Export JSON")
        self.export_button.clicked.connect(self.export_json)
        _set_button_icon(self.export_button, "mgear_upload.svg", size=15)
        self.export_custom_step_button = QtWidgets.QPushButton("Export Custom Step")
        self.export_custom_step_button.setObjectName("accentButton")
        self.export_custom_step_button.setToolTip(
            "Write a self-contained mGear post custom step with this layout embedded."
        )
        self.export_custom_step_button.clicked.connect(self.export_standalone_custom_step)
        _set_button_icon(self.export_custom_step_button, "mgear_code.svg", size=15)
        self.apply_button = QtWidgets.QPushButton("Apply to Rig")
        self.apply_button.setObjectName("applyButton")
        self.apply_button.setToolTip(
            "Apply the selected one-toggle or per-object mode for each category and subcategory."
        )
        self.apply_button.clicked.connect(self.apply_to_rig)
        self.apply_button.setLayoutDirection(QtCore.Qt.RightToLeft)
        _set_button_icon(self.apply_button, "mgear_play.svg", size=15)

        json_sep = QtWidgets.QFrame()
        json_sep.setFrameShape(QtWidgets.QFrame.VLine)
        json_sep.setStyleSheet("color: #606060; background-color: #606060;")
        json_sep.setFixedWidth(1)
        json_sep.setFixedHeight(22)

        actions.addWidget(self.data_centric_checkbox)
        actions.addWidget(self.import_button)
        actions.addWidget(self.export_button)
        actions.addSpacing(4)
        actions.addWidget(json_sep)
        actions.addSpacing(4)
        actions.addWidget(self.export_custom_step_button)
        actions.addStretch(1)
        actions.addWidget(self.apply_button)
        root.addLayout(actions)
        self.scan_scene()
        if self.data_centric_checkbox.isChecked():
            self._import_json(report_missing=False)

    def _mark_layout_dirty(self, *unused):
        if self._loading_layout:
            return
        self._layout_dirty = True
        if not self._autosave_save_pending:
            self._autosave_save_pending = True
            QtCore.QTimer.singleShot(750, self._autosave_if_dirty)

    def _read_expansion_state(self):
        raw = self._window_settings.value("treeExpansion", "{}")
        try:
            return json.loads(str(raw))
        except (TypeError, ValueError):
            return {}

    def _expansion_key(self, item):
        tracked_kinds = ("section", "category", "subcategory")
        path = []
        current = item
        while current:
            kind = current.data(0, QtCore.Qt.UserRole)
            if kind in tracked_kinds:
                parent = current.parent()
                siblings = ([parent.child(index) for index in range(parent.childCount())]
                            if parent else [self.tree.topLevelItem(index)
                                            for index in range(self.tree.topLevelItemCount())])
                current_index = (parent.indexOfChild(current) if parent
                                 else self.tree.indexOfTopLevelItem(current))
                duplicate_index = 0
                for sibling in siblings[:current_index]:
                    if (sibling.data(0, QtCore.Qt.UserRole) == kind
                            and sibling.text(0) == current.text(0)):
                        duplicate_index += 1
                path.append({"type": kind, "name": current.text(0), "index": duplicate_index})
            current = current.parent()
        return json.dumps(list(reversed(path)), ensure_ascii=False, separators=(",", ":"))

    def _on_tree_expansion_changed(self, item):
        if self._loading_layout:
            return
        states = {}

        def collect(parent=None):
            count = parent.childCount() if parent else self.tree.topLevelItemCount()
            for index in range(count):
                child = parent.child(index) if parent else self.tree.topLevelItem(index)
                if child.data(0, QtCore.Qt.UserRole) in ("section", "category", "subcategory"):
                    states[self._expansion_key(child)] = child.isExpanded()
                collect(child)

        collect()
        self._expanded_items = states
        self._window_settings.setValue("treeExpansion", json.dumps(states, ensure_ascii=False))
        self._window_settings.sync()

    def _restore_tree_expansion(self):
        def apply(parent=None):
            count = parent.childCount() if parent else self.tree.topLevelItemCount()
            for index in range(count):
                child = parent.child(index) if parent else self.tree.topLevelItem(index)
                kind = child.data(0, QtCore.Qt.UserRole)
                if kind in ("section", "category", "subcategory"):
                    key = self._expansion_key(child)
                    child.setExpanded(bool(self._expanded_items.get(key, True)))
                apply(child)

        apply()

    def _autosave_if_dirty(self, *unused):
        self._autosave_save_pending = False
        if self._layout_dirty:
            self._write_layout_json(reason="Auto-saved")

    def _dialog_start_dir(self):
        if self._last_dialog_dir and os.path.isdir(self._last_dialog_dir):
            return self._last_dialog_dir
        try:
            workspace = cmds.workspace(query=True, rootDirectory=True)
            if workspace and os.path.isdir(workspace):
                return workspace
        except Exception:
            pass
        return os.path.expanduser("~")

    def _create_rotating_backup(self, path, max_backups=10):
        """Save a timestamped backup in backups/ when content differs from the latest backup."""
        if not os.path.isfile(path):
            return
        parent_dir = os.path.dirname(path)
        stem = os.path.splitext(os.path.basename(path))[0]
        backups_dir = os.path.join(parent_dir, "backups")
        if not os.path.isdir(backups_dir):
            os.makedirs(backups_dir)

        existing = sorted(
            (
                os.path.join(backups_dir, name)
                for name in os.listdir(backups_dir)
                if name.startswith(stem + "_") and name.endswith(".json")
            ),
            reverse=True,
        )
        if existing:
            try:
                with open(path, "rb") as cur, open(existing[0], "rb") as prev:
                    if cur.read() == prev.read():
                        return
            except OSError:
                pass

        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        stamped_path = os.path.join(backups_dir, "{}_{}.json".format(stem, stamp))
        counter = 1
        while os.path.exists(stamped_path):
            stamped_path = os.path.join(backups_dir, "{}_{}_{}.json".format(stem, stamp, counter))
            counter += 1
        shutil.copy2(path, stamped_path)

        all_backups = sorted(
            (
                os.path.join(backups_dir, name)
                for name in os.listdir(backups_dir)
                if name.startswith(stem + "_") and name.endswith(".json")
            ),
            reverse=True,
        )
        for old_path in all_backups[max_backups:]:
            try:
                os.remove(old_path)
            except OSError:
                pass

    def _write_layout_json(self, reason="Exported", force=False, path=None):
        if not force and not self._layout_dirty:
            return False
        if path is None:
            if not self.data_centric_checkbox.isChecked():
                return False
            path = os.path.join(_visibility_data_folder(), "visibility_options.json")
        layout_data = self._layout_data()
        if reason != "Exported" and not layout_data.get("rows") and os.path.isfile(path):
            self._layout_dirty = False
            print("[mGear Visibility Tool] Skipped {} of empty layout to preserve existing file.".format(reason.lower()))
            return False
        backup_path = path + ".bak"
        try:
            parent_dir = os.path.dirname(path)
            if parent_dir and not os.path.isdir(parent_dir):
                os.makedirs(parent_dir)
            if os.path.isfile(path):
                try:
                    shutil.copy2(path, backup_path)
                    self._create_rotating_backup(path, max_backups=10)
                except Exception as error:
                    print("[mGear Visibility Tool] Could not create JSON backup: {}".format(error))
            with open(path, "w") as stream:
                json.dump(layout_data, stream, indent=2)
            self._layout_dirty = False
            print("[mGear Visibility Tool] {} visibility layout: {}".format(reason, path))
            return True
        except Exception as error:
            print("[mGear Visibility Tool] Could not save visibility layout: {}".format(error))
            return False

    def closeEvent(self, event):
        if self.data_centric_checkbox.isChecked() and self._layout_dirty:
            self._write_layout_json(reason="Saved on close")
        self._window_settings.setValue("windowGeometry", self.saveGeometry())
        self._window_settings.setValue("splitterState", self.main_splitter.saveState())
        self._window_settings.sync()
        super(VisibilityOrganizer, self).closeEvent(event)

    def _on_layout_item_changed(self, item, column):
        """Propagate parent keyability or update direct-control grouping mode."""
        kind = item.data(0, QtCore.Qt.UserRole)
        if column == 1 and kind in ("section", "category"):
            state = item.checkState(1)
            for index in range(item.childCount()):
                child = item.child(index)
                if (child.data(0, QtCore.Qt.UserRole + 1) == "control"
                        and child.flags() & QtCore.Qt.ItemIsUserCheckable):
                    child.setCheckState(1, state)
        elif column == 3 and kind in ("section", "category"):
            if kind == "category" and item.checkState(2) == QtCore.Qt.Checked:
                return
            state = item.checkState(3)
            for index in range(item.childCount()):
                child = item.child(index)
                if (child.data(0, QtCore.Qt.UserRole + 1) == "control"
                        and child.flags() & QtCore.Qt.ItemIsUserCheckable):
                    child.setCheckState(3, state)
        elif column == 2 and kind == "category":
            self._set_category_control_mode(item)
        self._mark_layout_dirty()

    def _set_category_control_mode(self, category):
        """Show per-control keyability only when each object gets its own toggle."""
        grouped = category.checkState(2) == QtCore.Qt.Checked
        for index in range(category.childCount()):
            child = category.child(index)
            if child.data(0, QtCore.Qt.UserRole + 1) != "control":
                continue
            flags = child.flags()
            if grouped:
                child.setFlags(flags & ~QtCore.Qt.ItemIsUserCheckable)
            else:
                child.setFlags(flags | QtCore.Qt.ItemIsUserCheckable)
                child.setCheckState(1, category.checkState(1))
                child.setCheckState(3, category.checkState(3))

    @staticmethod
    def load_styles():
        """Maya native dark-gray palette (#444444) with Maya blue (#5285a6) and action accents."""
        return """
            QDialog, QWidget {
                background-color: #444444;
                color: #eeeeee;
                font-size: 12px;
            }
            QLabel {
                background: transparent;
                color: #eeeeee;
            }
            QLabel#titleLabel {
                color: #eeeeee;
                font-size: 17px;
                font-weight: bold;
                padding: 4px;
            }
            QLabel#helpLabel {
                color: #b8b8b8;
                padding: 2px 4px;
            }
            QLineEdit {
                background-color: #2b2b2b;
                color: #eeeeee;
                border: 1px solid #555555;
                border-radius: 4px;
                padding: 4px;
                selection-background-color: #5285a6;
                selection-color: #ffffff;
            }
            QListWidget, QTreeWidget {
                background-color: #2e2e2e;
                alternate-background-color: #202020;
                color: #eeeeee;
                border: 1px solid #555555;
                border-radius: 4px;
                padding: 2px;
                selection-background-color: #5285a6;
                selection-color: #ffffff;
            }
            QListWidget::item:hover, QTreeWidget::item:hover {
                background-color: #3a4652;
            }
            QListWidget::item:selected, QTreeWidget::item:selected {
                background-color: #5285a6;
                color: #ffffff;
            }
            QLineEdit:focus, QListWidget:focus, QTreeWidget:focus {
                border: 1px solid #5285a6;
            }
            QHeaderView::section {
                background-color: #373737;
                color: #eeeeee;
                border: none;
                border-bottom: 1px solid #2b2b2b;
                padding: 5px;
                font-weight: bold;
            }
            QPushButton {
                background-color: #5d5d5d;
                color: #eeeeee;
                border: 1px solid #333333;
                border-radius: 4px;
                padding: 6px 9px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #6a6a6a;
                border-color: #5285a6;
            }
            QPushButton:pressed {
                background-color: #484848;
            }
            QPushButton#accentButton {
                background-color: #5285a6;
                color: #ffffff;
                border-color: #3d6985;
            }
            QPushButton#accentButton:hover { background-color: #6197ba; }
            QPushButton#iconToolButton {
                padding: 0px;
                font-size: 13px;
            }
            QPushButton#separatorButton {
                background-color: #526a78;
                color: #ffffff;
                border-color: #3a4c57;
                padding: 0px;
                font-size: 14px;
            }
            QPushButton#separatorButton:hover { background-color: #627f90; }
            QPushButton#mayaSelectionButton {
                background-color: #397f99;
                color: #ffffff;
                border-color: #2a6175;
            }
            QPushButton#mayaSelectionButton:hover { background-color: #4a98b3; }
            QPushButton#categorySelectionButton {
                background-color: #6e9f93;
                color: #101815;
                border-color: #4f786e;
            }
            QPushButton#categorySelectionButton:hover { background-color: #80b3a6; }
            QPushButton#selectionFilterButton:checked {
                background-color: #5285a6;
                color: #ffffff;
                border-color: #6cc2e2;
            }
            QPushButton#applyButton {
                background-color: #4e9e35;
                color: #ffffff;
                border-color: #3a7826;
                padding-left: 18px;
                padding-right: 18px;
            }
            QPushButton#applyButton:hover { background-color: #5eb842; }
            QPushButton#dangerButton {
                background-color: #a83232;
                color: #ffffff;
                border-color: #7d2222;
            }
            QPushButton#dangerButton:hover { background-color: #c24242; }
            QCheckBox {
                spacing: 6px;
                background: transparent;
            }
            QCheckBox::indicator {
                width: 15px;
                height: 15px;
                border-radius: 2px;
            }
            QCheckBox::indicator:checked {
                background-color: #5285a6;
                border: 1px solid #6cc2e2;
            }
            QCheckBox::indicator:unchecked {
                background-color: #2b2b2b;
                border: 1px solid #666666;
            }
            QSplitter::handle {
                background-color: #373737;
                border-radius: 2px;
            }
            QSplitter::handle:hover {
                background-color: #5285a6;
            }
            QScrollBar:vertical, QScrollBar:horizontal {
                background: #373737;
                width: 10px;
                height: 10px;
                margin: 0;
            }
            QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
                background: #5d5d5d;
                min-height: 24px;
                min-width: 24px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {
                background: #5285a6;
            }
            QScrollBar::add-line, QScrollBar::sub-line {
                height: 0;
                width: 0;
            }
            QScrollBar::add-page, QScrollBar::sub-page {
                background: none;
            }
        """

    def _on_data_centric_toggled(self, checked):
        self._window_settings.setValue("useDataCentric", bool(checked))
        if checked:
            self._import_json(report_missing=False)

    def _open_help(self):
        here = os.path.dirname(os.path.abspath(__file__))
        for folder in (os.path.dirname(here), here):
            candidate = os.path.join(folder, "HELP.html")
            if os.path.isfile(candidate):
                webbrowser.open("file:///" + candidate.replace("\\", "/"))
                return
        print("[mGear Visibility Tool] Could not find HELP.html.")

    def _use_selected_host(self):
        selection = cmds.ls(selection=True, long=False) or []
        if selection:
            self.host_edit.setText(selection[0])

    def _select_visibility_host(self):
        host = self.host_edit.text().strip()
        if not host or not cmds.objExists(host):
            print("[mGear Visibility Tool] Visibility host does not exist: {}".format(host))
            return
        matches = cmds.ls(host, long=True) or [host]
        cmds.select(matches[0], replace=True)

    def scan_scene(self):
        self.available_list.clear()
        groups = _controller_sets()
        controls = _scene_controls()
        for control in controls:
            item = QtWidgets.QListWidgetItem(_leaf_name(control))
            item.setData(QtCore.Qt.UserRole, control)
            self.available_list.addItem(item)
        self._filter_available(self.search_edit.text())
        if not groups:
            self.available_list.setToolTip("No mGear controller set was found through a rig model's rigGroups attribute.")
            cmds.warning("mGear Visibility Tool: no controller set connected to an mGear rig model was found.")
        else:
            self.available_list.setToolTip("Scanned only from: " + ", ".join(_leaf_name(group) for group in groups))

    def auto_populate_layout(self):
        """Scan scene, ensure categories exist (via preset), and smartly draft controls."""
        self.scan_scene()
        controls = [
            self.available_list.item(i).data(QtCore.Qt.UserRole)
            for i in range(self.available_list.count())
        ]
        if not controls:
            QtWidgets.QMessageBox.information(
                self,
                "Auto-Populate",
                "No mGear scene controls were found to populate.",
            )
            return

        categories = self._category_items()
        if not categories:
            preset_names = list(BUILTIN_PRESETS.keys())
            preset_name, ok = QtWidgets.QInputDialog.getItem(
                self,
                "Auto-Populate Layout",
                "No categories exist yet. Choose a starting preset:",
                preset_names,
                0,
                False,
            )
            if not ok or not preset_name:
                return
            self._load_layout(BUILTIN_PRESETS[preset_name])
            categories = self._category_items()

        category_map = {item.text(0).strip().lower(): item for item in categories}
        host_name = self.host_edit.text().strip() or DEFAULT_HOST

        # Ensure Misc exists at the end of Controls if no Misc/Main category is present
        if "misc" not in category_map and "main" not in category_map:
            controls_section = None
            for i in range(self.tree.topLevelItemCount()):
                top = self.tree.topLevelItem(i)
                if (top.data(0, QtCore.Qt.UserRole) == "section"
                        and top.text(0).strip().lower() == "controls"):
                    controls_section = top
                    break
            misc_cat = self._create_category_item("Misc", controls_section, grouped=False)
            category_map["misc"] = misc_cat

        buckets = {}
        skipped_ik_fk = 0
        unmatched = 0

        for control in controls:
            if (_is_protected_ik_fk_control(control, host_name=host_name)
                    or _has_external_visibility_connection(control, host_name=host_name)):
                skipped_ik_fk += 1
                continue
            target_cat = _match_category_for_control(control, category_map)
            if target_cat is None:
                unmatched += 1
                continue
            sub_name = _guess_subcategory_name(control, target_cat.text(0).strip())
            buckets.setdefault((target_cat, sub_name), []).append(control)

        total_added = 0
        touched_categories = set()
        for (target_cat, sub_name), objs in buckets.items():
            if sub_name:
                existing_sub = None
                for idx in range(target_cat.childCount()):
                    child = target_cat.child(idx)
                    if (child.data(0, QtCore.Qt.UserRole) == "subcategory"
                            and child.text(0).strip().lower() == sub_name.lower()):
                        existing_sub = child
                        break
                target_item = existing_sub or self._create_subcategory_item(sub_name, target_cat)
                before = target_item.childCount()
                self._add_scene_objects(objs, target=target_item)
                added_here = max(0, target_item.childCount() - before)
                for idx in range(before, target_item.childCount()):
                    child_item = target_item.child(idx)
                    if child_item.data(0, QtCore.Qt.UserRole + 1) == "control":
                        child_item.setText(0, _nice_control_label(child_item.data(0, QtCore.Qt.UserRole)))
                if existing_sub is None and target_item.childCount() == 0:
                    target_cat.removeChild(target_item)
                else:
                    target_cat.setExpanded(True)
            else:
                before = target_cat.childCount()
                self._add_scene_objects(objs, target=target_cat)
                added_here = max(0, target_cat.childCount() - before)
                for idx in range(before, target_cat.childCount()):
                    child_item = target_cat.child(idx)
                    if child_item.data(0, QtCore.Qt.UserRole + 1) == "control":
                        child_item.setText(0, _nice_control_label(child_item.data(0, QtCore.Qt.UserRole)))
            if added_here:
                total_added += added_here
                touched_categories.add(target_cat)

        if total_added:
            self._mark_layout_dirty()

        summary = (
            "Drafted {} control(s) across {} category(s).\n"
            "Skipped {} mGear-driven control(s) (arm/leg FK/IK or already connected)."
        ).format(total_added, len(touched_categories), skipped_ik_fk)
        if unmatched:
            summary += "\n{} control(s) had no matching category.".format(unmatched)
        print("[mGear Visibility Tool] " + summary.replace("\n", " "))
        QtWidgets.QMessageBox.information(self, "Auto-Populate Complete", summary)

    def _filter_available(self, text):
        query = text.lower().strip()
        selection_only = self.selection_filter_button.isChecked()
        for index in range(self.available_list.count()):
            item = self.available_list.item(index)
            # Search the control's displayed leaf name only. Its full DAG path
            # often contains shared ancestors such as global_C0_root, which
            # would make a search for "global" match almost every control.
            matches_search = query in item.text().lower()
            matches_selection = (
                not selection_only
                or item.data(QtCore.Qt.UserRole) in self._selection_filter_paths
            )
            item.setHidden(not (matches_search and matches_selection))

    def _set_selection_filter(self, enabled):
        if enabled:
            self._selection_filter_paths = set(_maya_selection_transforms())
            if not self._selection_filter_paths:
                print("[mGear Visibility Tool] Maya selection has no transforms to filter.")
        else:
            self._selection_filter_paths.clear()
        self._filter_available(self.search_edit.text())

    def _category_items(self):
        result = []
        def collect(parent):
            for index in range(parent.childCount() if isinstance(parent, QtWidgets.QTreeWidgetItem)
                               else self.tree.topLevelItemCount()):
                item = parent.child(index) if isinstance(parent, QtWidgets.QTreeWidgetItem) else self.tree.topLevelItem(index)
                if item.data(0, QtCore.Qt.UserRole) == "category":
                    result.append(item)
                collect(item)
        collect(None)
        return result

    def _selected_category(self):
        item = self.tree.currentItem()
        while item and item.data(0, QtCore.Qt.UserRole) not in ("category", "section"):
            item = item.parent()
        if item and item.data(0, QtCore.Qt.UserRole) == "section":
            return None
        if item and item.data(0, QtCore.Qt.UserRole) == "category":
            return item
        categories = self._category_items()
        return categories[-1] if categories else None

    def _subcategory_items(self):
        result = []
        def collect(parent):
            for index in range(parent.childCount() if isinstance(parent, QtWidgets.QTreeWidgetItem)
                               else self.tree.topLevelItemCount()):
                item = parent.child(index) if isinstance(parent, QtWidgets.QTreeWidgetItem) else self.tree.topLevelItem(index)
                if item.data(0, QtCore.Qt.UserRole) == "subcategory":
                    result.append(item)
                collect(item)
        collect(None)
        return result

    def _selected_subcategory(self):
        item = self.tree.currentItem()
        if item and item.parent() and item.parent().data(0, QtCore.Qt.UserRole) == "subcategory":
            item = item.parent()
        if item and item.data(0, QtCore.Qt.UserRole) == "subcategory":
            return item
        category = self._selected_category()
        if category:
            for index in range(category.childCount() - 1, -1, -1):
                child = category.child(index)
                if child.data(0, QtCore.Qt.UserRole) == "subcategory":
                    return child
            return None
        subcategories = self._subcategory_items()
        return subcategories[-1] if subcategories else None

    def _category_parent_from_selection(self):
        current = self.tree.currentItem()
        if current and current.data(0, QtCore.Qt.UserRole) == "section":
            return current
        while current and current.data(0, QtCore.Qt.UserRole) != "category":
            current = current.parent()
        if current and current.parent() and current.parent().data(0, QtCore.Qt.UserRole) == "section":
            return current.parent()
        return None

    def _create_category_item(self, name, parent=None, grouped=None):
        item = QtWidgets.QTreeWidgetItem([name])
        item.setData(0, QtCore.Qt.UserRole, "category")
        item.setFlags(item.flags() | QtCore.Qt.ItemIsDropEnabled | QtCore.Qt.ItemIsEditable |
                      QtCore.Qt.ItemIsUserCheckable)
        item.setCheckState(1, QtCore.Qt.Unchecked)
        item.setCheckState(3, QtCore.Qt.Checked)
        item.setExpanded(True)
        if parent:
            parent.addChild(item)
        else:
            self.tree.addTopLevelItem(item)
        if grouped is None:
            grouped = bool(parent and parent.data(0, QtCore.Qt.UserRole) == "section"
                           and parent.text(0).strip().lower() == "geometry")
        item.setCheckState(2, QtCore.Qt.Checked if grouped else QtCore.Qt.Unchecked)
        item.setToolTip(2, "Checked: one toggle for all objects. Unchecked: one toggle per object.")
        if parent:
            parent.setExpanded(True)
        return item

    def add_category(self):
        name = self.category_edit.text().strip()
        if not name:
            name, accepted = QtWidgets.QInputDialog.getText(self, "Add Category", "Category name:")
            if not accepted:
                return
            name = name.strip()
        if not name:
            return
        item = self._create_category_item(name, self._category_parent_from_selection())
        self.tree.setCurrentItem(item)
        self.category_edit.clear()

    def add_category_from_selection(self):
        objects = _maya_selection_transforms()
        if not objects:
            print("[mGear Visibility Tool] Select Maya objects before creating a category from selection.")
            return
        target = self.tree.currentItem()
        while target and target.data(0, QtCore.Qt.UserRole) not in (
                "category", "subcategory", "section"):
            target = target.parent()
        target_kind = target.data(0, QtCore.Qt.UserRole) if target else None

        if target_kind in ("category", "subcategory"):
            name = self.subcategory_edit.text().strip() or _guess_category_name(objects)
            subcategory = self._create_subcategory_item(name, target)
            self.tree.setCurrentItem(subcategory)
            self.subcategory_edit.clear()
            self._add_scene_objects(objects, move_existing=True, target=subcategory)
            if subcategory.childCount() == 0:
                target.removeChild(subcategory)
                print("[mGear Visibility Tool] No new objects were added; they may already be assigned.")
                return
            print("[mGear Visibility Tool] Created subcategory '{}' under '{}' from {} selected object(s).".format(
                name, target.text(0), subcategory.childCount()
            ))
            return

        name = self.category_edit.text().strip() or _guess_category_name(objects)
        item = self._create_category_item(
            name, self._category_parent_from_selection(), grouped=True
        )
        self.tree.setCurrentItem(item)
        self.category_edit.clear()
        self._add_scene_objects(objects, move_existing=True, target=item)
        if item.childCount() == 0:
            parent = item.parent()
            if parent:
                parent.removeChild(item)
            else:
                index = self.tree.indexOfTopLevelItem(item)
                if index >= 0:
                    self.tree.takeTopLevelItem(index)
            print("[mGear Visibility Tool] No new objects were added; they may already be assigned.")
            return
        print("[mGear Visibility Tool] Created category '{}' from {} selected object(s).".format(
            name, item.childCount()
        ))

    def add_subcategory(self):
        name = self.subcategory_edit.text().strip()
        if not name:
            print("[mGear Visibility Tool] Enter a subcategory name first.")
            return
        parent = self.tree.currentItem()
        if parent and parent.data(0, QtCore.Qt.UserRole) == "section":
            print("[mGear Visibility Tool] Select a category under the section before adding a subcategory.")
            return
        if parent and parent.data(0, QtCore.Qt.UserRole) not in ("category", "subcategory"):
            if parent.parent() and parent.parent().data(0, QtCore.Qt.UserRole) in ("category", "subcategory"):
                parent = parent.parent()
            else:
                parent = None
        if not parent or parent.data(0, QtCore.Qt.UserRole) not in ("category", "subcategory"):
            parent = self._selected_category()
        if not parent:
            print("[mGear Visibility Tool] Select a category or subcategory before adding a subcategory.")
            return
        subcategory = self._create_subcategory_item(name, parent)
        self.tree.setCurrentItem(subcategory)
        self.subcategory_edit.clear()

    def _create_subcategory_item(self, name, parent):
        subcategory = QtWidgets.QTreeWidgetItem([name])
        subcategory.setData(0, QtCore.Qt.UserRole, "subcategory")
        subcategory.setFlags(subcategory.flags() | QtCore.Qt.ItemIsDropEnabled |
                             QtCore.Qt.ItemIsEditable | QtCore.Qt.ItemIsUserCheckable)
        subcategory.setCheckState(1, QtCore.Qt.Unchecked)
        subcategory.setCheckState(3, QtCore.Qt.Checked)
        parent.addChild(subcategory)
        parent.setExpanded(True)
        subcategory.setExpanded(True)
        return subcategory

    def open_preset_manager(self):
        dialog = PresetManagerDialog(self)
        if hasattr(dialog, "exec"):
            dialog.exec()
        else:
            dialog.exec_()

    def add_separator(self):
        item = QtWidgets.QTreeWidgetItem(["────────────"])
        item.setData(0, QtCore.Qt.UserRole, "separator")
        item.setFlags((item.flags() | QtCore.Qt.ItemIsDragEnabled) & ~QtCore.Qt.ItemIsDropEnabled)
        target = self.tree.currentItem()
        while target and target.data(0, QtCore.Qt.UserRole) not in ("section", "category", "separator"):
            target = target.parent()
        if target is None:
            self.tree.addTopLevelItem(item)
        else:
            parent = target.parent()
            if parent is not None:
                index = parent.indexOfChild(target)
                parent.insertChild(index + 1, item)
            else:
                index = self.tree.indexOfTopLevelItem(target)
                self.tree.insertTopLevelItem(index + 1, item)
        self.tree.setCurrentItem(item)

    def add_selected_controls(self):
        self._add_scene_objects([
            item.data(QtCore.Qt.UserRole) for item in self.available_list.selectedItems()
        ])

    def add_maya_selection(self):
        objects = _maya_selection_transforms()
        if not objects:
            print("[mGear Visibility Tool] Select Maya transforms or geometry before adding them.")
            return
        self._add_scene_objects(objects)

    def _add_scene_objects(self, objects, move_existing=False, target=None):
        if target is None:
            target = self.tree.currentItem()
            while target and target.data(0, QtCore.Qt.UserRole) not in (
                    "section", "category", "subcategory"):
                target = target.parent()
        if not target:
            print("[mGear Visibility Tool] Select a Geometry/Controls section, category, or subcategory before adding objects.")
            return
        present = set()
        for section_index in range(self.tree.topLevelItemCount()):
            section = self.tree.topLevelItem(section_index)
            if section.data(0, QtCore.Qt.UserRole) == "section":
                for child_index in range(section.childCount()):
                    child = section.child(child_index)
                    if child.data(0, QtCore.Qt.UserRole + 1) == "control":
                        present.add(child.data(0, QtCore.Qt.UserRole))
        for parent in self._subcategory_items():
            for index in range(parent.childCount()):
                present.add(parent.child(index).data(0, QtCore.Qt.UserRole))
        # Preserve legacy controls directly under a category when importing an
        # older layout, so they are not added twice.
        for parent in self._category_items():
            for index in range(parent.childCount()):
                child = parent.child(index)
                if child.data(0, QtCore.Qt.UserRole) != "subcategory":
                    present.add(child.data(0, QtCore.Qt.UserRole))
        added = 0
        grouped_category = (
            target.data(0, QtCore.Qt.UserRole) == "category"
            and target.checkState(2) == QtCore.Qt.Checked
        )
        for original in objects:
            obj = _resolve_scene_object(original)
            if not obj:
                print("[mGear Visibility Tool] Could not resolve selected object: {}".format(original))
                continue
            if move_existing and obj in present:
                target_contains_object = any(
                    target.child(index).data(0, QtCore.Qt.UserRole + 1) == "control"
                    and _resolve_scene_object(target.child(index).data(0, QtCore.Qt.UserRole)) == obj
                    for index in range(target.childCount())
                )
                if target_contains_object:
                    continue

                def remove_existing(parent):
                    for child_index in range(parent.childCount() - 1, -1, -1):
                        child = parent.child(child_index)
                        if child.data(0, QtCore.Qt.UserRole + 1) == "control":
                            child_obj = _resolve_scene_object(child.data(0, QtCore.Qt.UserRole))
                            if child_obj == obj:
                                parent.takeChild(child_index)
                        else:
                            remove_existing(child)

                for root_index in range(self.tree.topLevelItemCount()):
                    remove_existing(self.tree.topLevelItem(root_index))
                present.discard(obj)
            if obj in present:
                continue
            item = QtWidgets.QTreeWidgetItem([_leaf_name(obj)])
            item.setData(0, QtCore.Qt.UserRole, obj)
            item.setData(0, QtCore.Qt.UserRole + 1, "control")
            flags = item.flags() | QtCore.Qt.ItemIsDragEnabled | QtCore.Qt.ItemIsEditable
            if target.data(0, QtCore.Qt.UserRole) == "section" or (
                    target.data(0, QtCore.Qt.UserRole) == "category" and not grouped_category):
                flags |= QtCore.Qt.ItemIsUserCheckable
                item.setCheckState(1, target.checkState(1))
                item.setCheckState(3, target.checkState(3))
            item.setFlags(flags & ~QtCore.Qt.ItemIsDropEnabled)
            target.addChild(item)
            present.add(obj)
            added += 1
        target.setExpanded(True)
        print("[mGear Visibility Tool] Added {} object(s) to {}.".format(added, target.text(0)))

    def clear_layout(self):
        if self.tree.topLevelItemCount() == 0:
            return
        reply = QtWidgets.QMessageBox.question(
            self,
            "Clear Layout",
            "Clear all sections, categories, and controls from the layout?",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if reply != QtWidgets.QMessageBox.Yes:
            return
        self.tree.clear()
        self._expanded_items.clear()
        self._mark_layout_dirty()
        print("[mGear Visibility Tool] Cleared visibility layout.")

    def remove_selected(self):
        for item in self.tree.selectedItems():
            parent = item.parent()
            if parent:
                parent.removeChild(item)
            else:
                index = self.tree.indexOfTopLevelItem(item)
                if index >= 0:
                    self.tree.takeTopLevelItem(index)

    def move_selected(self, direction):
        selected = self.tree.selectedItems()
        if not selected:
            return
        item = selected[0]
        parent = item.parent()
        if parent:
            index = parent.indexOfChild(item)
            new_index = max(0, min(parent.childCount() - 1, index + direction))
            if index != new_index:
                item = parent.takeChild(index)
                parent.insertChild(new_index, item)
        else:
            index = self.tree.indexOfTopLevelItem(item)
            new_index = max(0, min(self.tree.topLevelItemCount() - 1, index + direction))
            if index != new_index:
                item = self.tree.takeTopLevelItem(index)
                self.tree.insertTopLevelItem(new_index, item)
        self.tree.setCurrentItem(item)

    def duplicate_symmetry(self):
        item = self.tree.currentItem()
        if not item or item.data(0, QtCore.Qt.UserRole) not in ("category", "subcategory"):
            print("[mGear Visibility Tool] Select a category or subcategory to duplicate symmetrically.")
            return
        mirrored_name = _mirror_side_token(item.text(0))
        if not mirrored_name:
            print("[mGear Visibility Tool] The selected name needs an _R or _L side token.")
            return
        parent = item.parent()
        sibling_count = parent.childCount() if parent else self.tree.topLevelItemCount()
        siblings = [parent.child(i) if parent else self.tree.topLevelItem(i)
                    for i in range(sibling_count)]
        if any(sibling is not item and sibling.text(0).lower() == mirrored_name.lower()
               for sibling in siblings):
            print("[mGear Visibility Tool] The mirrored item '{}' already exists.".format(mirrored_name))
            return
        messages = []
        duplicate = self._mirror_tree_item(item, messages, root_name=mirrored_name)
        index = parent.indexOfChild(item) if parent else self.tree.indexOfTopLevelItem(item)
        if parent:
            parent.insertChild(index + 1, duplicate)
            parent.setExpanded(True)
        else:
            self.tree.insertTopLevelItem(index + 1, duplicate)
        duplicate.setExpanded(True)
        self.tree.setCurrentItem(duplicate)
        print("[mGear Visibility Tool] Duplicated '{}' as '{}' with {} mirrored controls.".format(
            item.text(0), mirrored_name, self._count_control_items(duplicate)
        ))
        for message in messages:
            print("[mGear Visibility Tool] " + message)

    def _mirror_tree_item(self, source, messages, root_name=None):
        kind = source.data(0, QtCore.Qt.UserRole)
        name = root_name if root_name is not None else (_mirror_side_token(source.text(0)) or source.text(0))
        clone = QtWidgets.QTreeWidgetItem([name])
        clone.setData(0, QtCore.Qt.UserRole, kind)
        if kind == "category":
            grouped_controls = source.checkState(2) == QtCore.Qt.Checked
            clone.setFlags(clone.flags() | QtCore.Qt.ItemIsDropEnabled | QtCore.Qt.ItemIsEditable |
                           QtCore.Qt.ItemIsUserCheckable)
            clone.setCheckState(1, source.checkState(1))
            clone.setCheckState(2, source.checkState(2))
            clone.setCheckState(3, source.checkState(3))
            clone.setToolTip(2, "Checked: one toggle for all objects. Unchecked: one toggle per object.")
        elif kind == "subcategory":
            clone.setFlags(clone.flags() | QtCore.Qt.ItemIsDropEnabled |
                           QtCore.Qt.ItemIsEditable | QtCore.Qt.ItemIsUserCheckable)
            clone.setCheckState(1, source.checkState(1))
            clone.setCheckState(3, source.checkState(3))
        for child_index in range(source.childCount()):
            child = source.child(child_index)
            child_kind = child.data(0, QtCore.Qt.UserRole)
            if child_kind in ("category", "subcategory"):
                clone.addChild(self._mirror_tree_item(child, messages))
                continue
            original_control = child.data(0, QtCore.Qt.UserRole)
            mirrored_control = _mirror_control_path(original_control)
            if not mirrored_control:
                messages.append("No matching opposite control for {}".format(_leaf_name(original_control)))
                continue
            display_name = _mirror_side_token(child.text(0)) or child.text(0)
            mirrored_item = QtWidgets.QTreeWidgetItem([display_name])
            mirrored_item.setData(0, QtCore.Qt.UserRole, mirrored_control)
            mirrored_item.setData(0, QtCore.Qt.UserRole + 1, "control")
            mirrored_flags = mirrored_item.flags() | QtCore.Qt.ItemIsDragEnabled | QtCore.Qt.ItemIsEditable
            if kind == "category" and not grouped_controls:
                mirrored_flags |= QtCore.Qt.ItemIsUserCheckable
                mirrored_item.setCheckState(1, child.checkState(1))
                mirrored_item.setCheckState(3, child.checkState(3))
            mirrored_item.setFlags(mirrored_flags & ~QtCore.Qt.ItemIsDropEnabled)
            clone.addChild(mirrored_item)
        return clone

    @staticmethod
    def _count_control_items(item):
        count = 0
        for index in range(item.childCount()):
            child = item.child(index)
            if child.data(0, QtCore.Qt.UserRole) in ("category", "subcategory"):
                count += VisibilityOrganizer._count_control_items(child)
            else:
                count += 1
        return count

    def _layout_data(self):
        rows = []

        def serialize_subcategory(item):
            controls = []
            subcategories = []
            for child_index in range(item.childCount()):
                child = item.child(child_index)
                if child.data(0, QtCore.Qt.UserRole) == "subcategory":
                    subcategories.append(serialize_subcategory(child))
                else:
                    controls.append({
                        "path": child.data(0, QtCore.Qt.UserRole),
                        "label": child.text(0),
                    })
            return {
                "type": "subcategory",
                "name": item.text(0),
                "controls": controls,
                "subcategories": subcategories,
                "keyable": item.checkState(1) == QtCore.Qt.Checked,
                "default_on": item.checkState(3) == QtCore.Qt.Checked,
            }

        def append_item(item, section_name=None):
            kind = item.data(0, QtCore.Qt.UserRole)
            if kind == "separator":
                rows.append({"type": "separator"})
            elif kind == "section":
                section_row = {
                    "type": "section",
                    "name": item.text(0),
                    "keyable": item.checkState(1) == QtCore.Qt.Checked,
                    "default_on": item.checkState(3) == QtCore.Qt.Checked,
                }
                section_controls = []
                for child_index in range(item.childCount()):
                    child = item.child(child_index)
                    if child.data(0, QtCore.Qt.UserRole + 1) == "control":
                        section_controls.append({
                            "path": child.data(0, QtCore.Qt.UserRole),
                            "label": child.text(0),
                            "keyable": child.checkState(1) == QtCore.Qt.Checked,
                            "default_on": child.checkState(3) == QtCore.Qt.Checked,
                        })
                if section_controls:
                    section_row["controls"] = section_controls
                rows.append(section_row)
                for child_index in range(item.childCount()):
                    child = item.child(child_index)
                    if child.data(0, QtCore.Qt.UserRole + 1) != "control":
                        append_item(child, item.text(0))
            elif kind == "category":
                controls = []
                subcategories = []
                grouped_controls = item.checkState(2) == QtCore.Qt.Checked
                for child_index in range(item.childCount()):
                    child = item.child(child_index)
                    if child.data(0, QtCore.Qt.UserRole) == "subcategory":
                        subcategories.append(serialize_subcategory(child))
                    else:
                        control_record = {
                            "path": child.data(0, QtCore.Qt.UserRole),
                            "label": child.text(0),
                        }
                        if not grouped_controls and child.flags() & QtCore.Qt.ItemIsUserCheckable:
                            control_record["keyable"] = child.checkState(1) == QtCore.Qt.Checked
                            control_record["default_on"] = child.checkState(3) == QtCore.Qt.Checked
                        controls.append(control_record)
                row = {
                    "type": "category",
                    "name": item.text(0),
                    "controls": controls,
                    "subcategories": subcategories,
                    "keyable": item.checkState(1) == QtCore.Qt.Checked,
                    "group_controls": grouped_controls,
                    "default_on": item.checkState(3) == QtCore.Qt.Checked,
                }
                if section_name:
                    row["section"] = section_name
                rows.append(row)

        for index in range(self.tree.topLevelItemCount()):
            append_item(self.tree.topLevelItem(index))
        return {
            "format": "mgear_visibility_options",
            "version": 5,
            "host": self.host_edit.text().strip() or DEFAULT_HOST,
            "rows": rows,
        }

    def export_json(self, *unused):
        if self.data_centric_checkbox.isChecked():
            self._write_layout_json(reason="Exported", force=True)
            return
        default_path = os.path.join(self._dialog_start_dir(), "visibility_options.json")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Visibility Layout", default_path, "JSON Files (*.json)"
        )
        if not path:
            return
        self._last_dialog_dir = os.path.dirname(path)
        self._write_layout_json(reason="Exported", force=True, path=path)

    def export_standalone_custom_step(self, *unused):
        """Write a post custom step that embeds this layout and needs no tool import."""
        if self.data_centric_checkbox.isChecked():
            rig_folder = _working_folder()
            custom_step_folder = os.path.join(rig_folder, "scripts", "post")
            path = os.path.join(custom_step_folder, "importVisibilityOptions.py")
        else:
            default_path = os.path.join(self._dialog_start_dir(), "importVisibilityOptions.py")
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Export Standalone Custom Step", default_path, "Python Files (*.py)"
            )
            if not path:
                return
            self._last_dialog_dir = os.path.dirname(path)
            custom_step_folder = os.path.dirname(path)

        template_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "standalone_visibility_template.txt",
        )
        try:
            if not os.path.isfile(template_path):
                raise IOError("Standalone custom-step template is missing: {}".format(template_path))
            if custom_step_folder and not os.path.isdir(custom_step_folder):
                os.makedirs(custom_step_folder)
            if os.path.isfile(path):
                shutil.copy2(path, path + ".bak")
            with open(template_path, "r") as stream:
                source = stream.read()
            source = source.replace("__LAYOUT_DATA__", repr(self._layout_data()))
            with open(path, "w") as stream:
                stream.write(source)
            print("[mGear Visibility Tool] Exported standalone custom step: {}".format(path))
        except Exception as error:
            print("[mGear Visibility Tool] Could not export standalone custom step: {}".format(error))

    def import_json(self, *unused):
        if self.data_centric_checkbox.isChecked():
            self._import_json(report_missing=True)
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Import Visibility Layout", self._dialog_start_dir(), "JSON Files (*.json)"
        )
        if not path:
            return
        self._last_dialog_dir = os.path.dirname(path)
        self._import_json(report_missing=True, path=path)

    def _import_json(self, report_missing=True, path=None):
        if path is None:
            path = os.path.join(_visibility_data_folder(), "visibility_options.json")
        if not os.path.isfile(path):
            if report_missing:
                print("[mGear Visibility Tool] No saved visibility layout found: {}".format(path))
            return False
        try:
            with open(path, "r") as stream:
                data = json.load(stream)
            if data.get("format") != "mgear_visibility_options" or not isinstance(data.get("rows"), list):
                raise ValueError("This is not a supported visibility layout JSON file.")
            self._load_layout(data)
            if _has_legacy_subcategory_placeholders(data):
                print(
                    "[mGear Visibility Tool] This JSON has legacy placeholder subcategories. "
                    "Their nested names and controls were not saved; rebuild those assignments and export again."
                )
            print("[mGear Visibility Tool] Imported visibility layout: {}".format(path))
            return True
        except Exception as error:
            print("[mGear Visibility Tool] Could not import visibility layout from {}: {}".format(path, error))
            return False

    def _load_layout(self, data):
        was_loading = self._loading_layout
        self._loading_layout = True
        try:
            self._populate_layout(data)
        finally:
            self._loading_layout = was_loading

    def _populate_layout(self, data):
        self.tree.clear()
        self.host_edit.setText(data.get("host") or DEFAULT_HOST)
        sections = {}
        for row in data["rows"]:
            if row.get("type") == "separator":
                self.add_separator()
            elif row.get("type") == "section":
                name = str(row.get("name", "Section"))
                section = QtWidgets.QTreeWidgetItem([name])
                section.setData(0, QtCore.Qt.UserRole, "section")
                section.setFlags(section.flags() | QtCore.Qt.ItemIsDropEnabled |
                                  QtCore.Qt.ItemIsEditable | QtCore.Qt.ItemIsUserCheckable)
                section.setCheckState(1, QtCore.Qt.Checked if row.get("keyable", False)
                                      else QtCore.Qt.Unchecked)
                section.setCheckState(3, QtCore.Qt.Checked if row.get("default_on", True)
                                      else QtCore.Qt.Unchecked)
                self.tree.addTopLevelItem(section)
                sections[name] = section
                for control in row.get("controls", []):
                    control_path = _control_path(control)
                    label = _control_label(control) or _leaf_name(control_path)
                    child = QtWidgets.QTreeWidgetItem([label])
                    child.setData(0, QtCore.Qt.UserRole, control_path)
                    child.setData(0, QtCore.Qt.UserRole + 1, "control")
                    child.setFlags((child.flags() | QtCore.Qt.ItemIsDragEnabled |
                                    QtCore.Qt.ItemIsEditable | QtCore.Qt.ItemIsUserCheckable) &
                                   ~QtCore.Qt.ItemIsDropEnabled)
                    child.setCheckState(1, QtCore.Qt.Checked if _control_keyable(control, row.get("keyable", False))
                                        else QtCore.Qt.Unchecked)
                    child.setCheckState(3, QtCore.Qt.Checked if _control_default_on(
                        control, row.get("default_on", True)
                    ) else QtCore.Qt.Unchecked)
                    section.addChild(child)
            elif row.get("type") == "category":
                category = QtWidgets.QTreeWidgetItem([str(row.get("name", "Category"))])
                category.setData(0, QtCore.Qt.UserRole, "category")
                category.setFlags(category.flags() | QtCore.Qt.ItemIsDropEnabled | QtCore.Qt.ItemIsEditable |
                                  QtCore.Qt.ItemIsUserCheckable)
                keyable = bool(row.get("keyable", data.get("keyable", False)))
                category.setCheckState(1, QtCore.Qt.Checked if keyable else QtCore.Qt.Unchecked)
                category.setCheckState(3, QtCore.Qt.Checked if row.get("default_on", True)
                                       else QtCore.Qt.Unchecked)
                section_name = row.get("section")
                parent = sections.get(section_name)
                grouped_controls = bool(row.get(
                    "group_controls",
                    str(section_name or "").strip().lower() == "geometry",
                ))
                category.setCheckState(2, QtCore.Qt.Checked if grouped_controls else QtCore.Qt.Unchecked)
                category.setToolTip(2, "Checked: one toggle for all objects. Unchecked: one toggle per object.")
                if parent:
                    parent.addChild(category)
                else:
                    self.tree.addTopLevelItem(category)
                for control in row.get("controls", []):
                    control_path = _control_path(control)
                    label = _control_label(control) or _leaf_name(control_path)
                    child = QtWidgets.QTreeWidgetItem([label])
                    child.setData(0, QtCore.Qt.UserRole, control_path)
                    child.setData(0, QtCore.Qt.UserRole + 1, "control")
                    flags = child.flags() | QtCore.Qt.ItemIsDragEnabled | QtCore.Qt.ItemIsEditable
                    if not grouped_controls:
                        flags |= QtCore.Qt.ItemIsUserCheckable
                    child.setFlags(flags & ~QtCore.Qt.ItemIsDropEnabled)
                    if not grouped_controls:
                        child.setCheckState(1, QtCore.Qt.Checked if _control_keyable(control, keyable)
                                            else QtCore.Qt.Unchecked)
                        child.setCheckState(3, QtCore.Qt.Checked if _control_default_on(
                            control, row.get("default_on", True)
                        ) else QtCore.Qt.Unchecked)
                    category.addChild(child)
                for subcategory_data in row.get("subcategories", []):
                    self._load_subcategory_item(category, subcategory_data)
                category.setExpanded(True)
                if parent:
                    parent.setExpanded(True)
        self._restore_tree_expansion()

    def _load_subcategory_item(self, parent, data):
        subcategory = QtWidgets.QTreeWidgetItem([str(data.get("name", "Subcategory"))])
        subcategory.setData(0, QtCore.Qt.UserRole, "subcategory")
        subcategory.setFlags(subcategory.flags() | QtCore.Qt.ItemIsDropEnabled |
                             QtCore.Qt.ItemIsEditable | QtCore.Qt.ItemIsUserCheckable)
        keyable = bool(data.get("keyable", False))
        subcategory.setCheckState(1, QtCore.Qt.Checked if keyable else QtCore.Qt.Unchecked)
        subcategory.setCheckState(3, QtCore.Qt.Checked if data.get("default_on", True)
                                  else QtCore.Qt.Unchecked)
        parent.addChild(subcategory)
        for control in data.get("controls", []):
            # Ignore records produced by the earlier nested-subcategory export
            # bug; they are labels, not Maya object paths.
            if control == "subcategory":
                continue
            control_path = _control_path(control)
            label = _control_label(control) or _leaf_name(control_path)
            child = QtWidgets.QTreeWidgetItem([label])
            child.setData(0, QtCore.Qt.UserRole, control_path)
            child.setData(0, QtCore.Qt.UserRole + 1, "control")
            child.setFlags((child.flags() | QtCore.Qt.ItemIsDragEnabled |
                            QtCore.Qt.ItemIsEditable) & ~QtCore.Qt.ItemIsDropEnabled)
            subcategory.addChild(child)
        for nested_data in data.get("subcategories", []):
            self._load_subcategory_item(subcategory, nested_data)
        subcategory.setExpanded(True)

    def apply_to_rig(self):
        result = apply_layout(self._layout_data())
        if result.get("ok"):
            self._select_visibility_host()

    @staticmethod
    def _next_attribute_name(host, base, used):
        attr = base
        suffix = 2
        while attr in used or cmds.attributeQuery(attr, node=host, exists=True):
            attr = "{}_{}".format(base, suffix)
            suffix += 1
        used.add(attr)
        return attr

    @staticmethod
    def _ensure_enum_header(host, attr, nice_name, enum_label, report):
        plug = "{}.{}".format(host, attr)
        if not cmds.attributeQuery(attr, node=host, exists=True):
            cmds.addAttr(host, longName=attr, niceName=nice_name,
                         attributeType="enum", enumName=enum_label)
            report.append("Created channel-box heading {}".format(nice_name))
        elif cmds.getAttr(plug, type=True) != "enum":
            report.append("Skipped heading {}: existing attribute is not an enum".format(attr))
            return
        else:
            try:
                cmds.addAttr(host, edit=True, longName=attr,
                             niceName=nice_name, enumName=enum_label)
            except Exception as error:
                report.append("Could not update channel-box heading {}: {}".format(attr, error))
        cmds.setAttr(plug, keyable=False, channelBox=True)

    @staticmethod
    def _ensure_shared_visibility_attribute(host, attr, nice_name, keyable, default_on, report):
        plug = "{}.{}".format(host, attr)
        if not cmds.attributeQuery(attr, node=host, exists=True):
            cmds.addAttr(host, longName=attr, niceName=nice_name,
                         attributeType="bool", defaultValue=bool(default_on), keyable=keyable)
            cmds.setAttr(plug, bool(default_on))
            cmds.setAttr(plug, keyable=keyable, channelBox=not keyable)
            report.append("Created visibility toggle {}".format(nice_name))
        elif cmds.getAttr(plug, type=True) != "bool":
            report.append("Skipped {}: existing attribute is not boolean".format(attr))
            return False
        else:
            try:
                cmds.addAttr(host, edit=True, longName=attr, niceName=nice_name)
            except Exception:
                pass
            cmds.setAttr(plug, bool(default_on))
            cmds.setAttr(plug, keyable=keyable, channelBox=not keyable)
        return True

    @staticmethod
    def _connect_shape_visibility(source, control, report):
        shapes = cmds.listRelatives(control, shapes=True, fullPath=True) or []
        if not shapes:
            shapes = cmds.listRelatives(
                control, allDescendents=True, shapes=True, fullPath=True
            ) or []
        destinations = ["{}.visibility".format(shape) for shape in shapes]
        if not destinations:
            destinations = ["{}.visibility".format(control)]
        for destination in destinations:
            if not cmds.objExists(destination) or cmds.isConnected(source, destination):
                continue
            incoming = cmds.listConnections(destination, source=True, destination=False, plugs=True) or []
            try:
                cmds.connectAttr(source, destination, force=True)
                if incoming:
                    report.append("Replaced {} input on {}".format(", ".join(incoming), destination))
                else:
                    report.append("Connected {} → {}".format(source, destination))
            except Exception as error:
                report.append("Could not connect {}: {}".format(destination, error))


class PresetManagerDialog(QtWidgets.QDialog):
    """Browse built-in layouts and save/load/delete custom presets."""
    def __init__(self, organizer):
        super(PresetManagerDialog, self).__init__(organizer)
        self.organizer = organizer
        self.setWindowTitle("mGear Visibility Presets")
        self.setMinimumSize(420, 430)
        self.setStyleSheet(organizer.load_styles())

        layout = QtWidgets.QVBoxLayout(self)
        title = QtWidgets.QLabel("Visibility Presets")
        title.setObjectName("titleLabel")
        title.setAlignment(QtCore.Qt.AlignCenter)
        layout.addWidget(title)
        description = QtWidgets.QLabel(
            "Load a rig layout, save the current layout as a custom preset, or manage saved presets."
        )
        description.setWordWrap(True)
        description.setObjectName("helpLabel")
        layout.addWidget(description)

        self.preset_list = QtWidgets.QListWidget()
        self.preset_list.setAlternatingRowColors(True)
        layout.addWidget(self.preset_list, 1)

        row_a = QtWidgets.QHBoxLayout()
        self.load_button = QtWidgets.QPushButton("Load Selected")
        self.load_button.setObjectName("applyButton")
        self.load_button.clicked.connect(self.load_selected)
        self.save_button = QtWidgets.QPushButton("Save Current")
        self.save_button.setObjectName("accentButton")
        self.save_button.clicked.connect(self.save_current)
        row_a.addWidget(self.load_button)
        row_a.addWidget(self.save_button)
        layout.addLayout(row_a)

        row_b = QtWidgets.QHBoxLayout()
        self.import_button = QtWidgets.QPushButton("Import JSON")
        self.import_button.clicked.connect(self.import_preset)
        self.export_button = QtWidgets.QPushButton("Export Selected")
        self.export_button.clicked.connect(self.export_selected)
        self.delete_button = QtWidgets.QPushButton("Delete Custom")
        self.delete_button.clicked.connect(self.delete_selected)
        self.close_button = QtWidgets.QPushButton("Close")
        self.close_button.clicked.connect(self.close)
        row_b.addWidget(self.import_button)
        row_b.addWidget(self.export_button)
        row_b.addWidget(self.delete_button)
        row_b.addWidget(self.close_button)
        layout.addLayout(row_b)
        self.preset_list.currentItemChanged.connect(self._update_buttons)
        self.refresh()

    def refresh(self):
        self.preset_list.clear()
        for name in BUILTIN_PRESETS:
            item = QtWidgets.QListWidgetItem("Built-in  |  " + name)
            item.setData(QtCore.Qt.UserRole, "builtin")
            item.setData(QtCore.Qt.UserRole + 1, name)
            self.preset_list.addItem(item)
        if os.path.isdir(PRESET_FOLDER):
            for filename in sorted(os.listdir(PRESET_FOLDER)):
                if not filename.lower().endswith(".json"):
                    continue
                path = os.path.join(PRESET_FOLDER, filename)
                try:
                    with open(path, "r") as stream:
                        data = json.load(stream)
                    if data.get("format") != "mgear_visibility_options":
                        continue
                    name = data.get("preset_name") or os.path.splitext(filename)[0]
                    item = QtWidgets.QListWidgetItem("Custom  |  " + name)
                    item.setData(QtCore.Qt.UserRole, "custom")
                    item.setData(QtCore.Qt.UserRole + 1, path)
                    self.preset_list.addItem(item)
                except Exception as error:
                    print("[mGear Visibility Tool] Skipped invalid preset {}: {}".format(filename, error))
        if self.preset_list.count():
            self.preset_list.setCurrentRow(0)
        self._update_buttons()

    def _selected_preset(self):
        item = self.preset_list.currentItem()
        if not item:
            return None, None
        kind = item.data(QtCore.Qt.UserRole)
        value = item.data(QtCore.Qt.UserRole + 1)
        if kind == "builtin":
            return kind, BUILTIN_PRESETS.get(value)
        try:
            with open(value, "r") as stream:
                return kind, json.load(stream)
        except Exception as error:
            print("[mGear Visibility Tool] Could not read preset: {}".format(error))
            return None, None

    def _update_buttons(self, *unused):
        item = self.preset_list.currentItem()
        kind = item.data(QtCore.Qt.UserRole) if item else None
        self.delete_button.setEnabled(kind == "custom")
        self.export_button.setEnabled(item is not None)

    def load_selected(self):
        kind, data = self._selected_preset()
        if not data:
            return
        if self.organizer._layout_data().get("rows"):
            answer = QtWidgets.QMessageBox.question(
                self,
                "Replace current layout?",
                "Loading this preset replaces the current layout in the organizer.",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No,
            )
            if answer != QtWidgets.QMessageBox.Yes:
                return
        data = json.loads(json.dumps(data))
        data["host"] = self.organizer.host_edit.text().strip() or DEFAULT_HOST
        self.organizer._load_layout(data)
        self.organizer._mark_layout_dirty()
        print("[mGear Visibility Tool] Loaded {} preset.".format(kind))
        self.accept()

    @staticmethod
    def _preset_path(name):
        filename = _clean_attr_name(name).strip("_").lower()
        if not filename:
            raise ValueError("Preset name must contain letters or numbers.")
        return os.path.join(PRESET_FOLDER, filename + ".json")

    def save_current(self):
        name, accepted = QtWidgets.QInputDialog.getText(self, "Save Preset", "Preset name:")
        name = name.strip()
        if not accepted or not name:
            return
        try:
            path = self._preset_path(name)
            if os.path.exists(path):
                answer = QtWidgets.QMessageBox.question(
                    self, "Overwrite preset?", "A preset with this name exists. Overwrite it?",
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                    QtWidgets.QMessageBox.No,
                )
                if answer != QtWidgets.QMessageBox.Yes:
                    return
            if not os.path.isdir(PRESET_FOLDER):
                os.makedirs(PRESET_FOLDER)
            data = self.organizer._layout_data()
            data["preset_name"] = name
            with open(path, "w") as stream:
                json.dump(data, stream, indent=2)
            print("[mGear Visibility Tool] Saved custom preset: {}".format(name))
            self.refresh()
        except Exception as error:
            print("[mGear Visibility Tool] Could not save preset: {}".format(error))

    def delete_selected(self):
        kind, data = self._selected_preset()
        item = self.preset_list.currentItem()
        if kind != "custom" or not item:
            return
        path = item.data(QtCore.Qt.UserRole + 1)
        answer = QtWidgets.QMessageBox.question(
            self, "Delete preset?", "Delete custom preset '{}' ?".format(data.get("preset_name", "")),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if answer != QtWidgets.QMessageBox.Yes:
            return
        try:
            os.remove(path)
            print("[mGear Visibility Tool] Deleted custom preset.")
            self.refresh()
        except Exception as error:
            print("[mGear Visibility Tool] Could not delete preset: {}".format(error))

    def import_preset(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Import Preset JSON", _visibility_data_folder(), "JSON (*.json)"
        )
        if not path:
            return
        try:
            with open(path, "r") as stream:
                data = json.load(stream)
            if data.get("format") != "mgear_visibility_options" or not isinstance(data.get("rows"), list):
                raise ValueError("Unsupported preset format.")
            name = data.get("preset_name") or os.path.splitext(os.path.basename(path))[0]
            target = self._preset_path(name)
            if os.path.exists(target):
                answer = QtWidgets.QMessageBox.question(
                    self, "Overwrite preset?", "A custom preset with this name exists. Overwrite it?",
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                    QtWidgets.QMessageBox.No,
                )
                if answer != QtWidgets.QMessageBox.Yes:
                    return
            if not os.path.isdir(PRESET_FOLDER):
                os.makedirs(PRESET_FOLDER)
            data["preset_name"] = name
            with open(target, "w") as stream:
                json.dump(data, stream, indent=2)
            print("[mGear Visibility Tool] Imported custom preset: {}".format(name))
            self.refresh()
        except Exception as error:
            print("[mGear Visibility Tool] Could not import preset: {}".format(error))

    def export_selected(self):
        kind, data = self._selected_preset()
        if not data:
            return
        name = data.get("preset_name") or self.preset_list.currentItem().text().split("|", 1)[-1].strip()
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Preset JSON",
            os.path.join(_visibility_data_folder(), name + ".json"),
            "JSON (*.json)",
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            data = json.loads(json.dumps(data))
            data["preset_name"] = name
            with open(path, "w") as stream:
                json.dump(data, stream, indent=2)
            print("[mGear Visibility Tool] Exported preset: {}".format(name))
        except Exception as error:
            print("[mGear Visibility Tool] Could not export preset: {}".format(error))


def apply_layout(layout, host=None):
    """Apply a layout dictionary or JSON file without opening any UI.

    Example from Maya's Python tab or a shelf command::

        import mgear_visibility_tool
        mgear_visibility_tool.apply_layout_from_json(r"D:/rig/visibility.json")

    Args:
        layout: Layout dictionary or path to an exported JSON file.
        host: Optional override for the visibility host node.

    Returns:
        A summary dictionary containing counts and detailed messages.
    """
    if isinstance(layout, str):
        try:
            with open(layout, "r") as stream:
                data = json.load(stream)
        except Exception as error:
            message = "Could not read visibility layout: {}".format(error)
            print("[mGear Visibility Tool] " + message)
            return {"ok": False, "message": message, "details": []}
    elif isinstance(layout, dict):
        data = layout
    else:
        message = "Expected a layout dictionary or a JSON file path."
        print("[mGear Visibility Tool] " + message)
        return {"ok": False, "message": message, "details": []}

    if data.get("format") != "mgear_visibility_options" or not isinstance(data.get("rows"), list):
        message = "Unsupported visibility layout format."
        print("[mGear Visibility Tool] " + message)
        return {"ok": False, "message": message, "details": []}

    target_host = host or data.get("host") or DEFAULT_HOST
    if not cmds.objExists(target_host):
        message = "Visibility host does not exist: {}".format(target_host)
        print("[mGear Visibility Tool] " + message)
        return {"ok": False, "message": message, "details": []}

    category_rows = [row for row in data["rows"] if row.get("type") == "category"]
    has_section_controls = any(
        row.get("type") == "section" and row.get("controls")
        for row in data["rows"]
    )
    if not category_rows and not has_section_controls:
        message = "No categories in layout."
        print("[mGear Visibility Tool] " + message)
        return {"ok": False, "message": message, "details": []}

    report = []
    remaining_managed_attrs = _clear_managed_visibility_attributes(target_host, report)
    baseline_attrs = set(cmds.listAttr(target_host, userDefined=True) or [])
    used_attrs = set()
    assigned_controls = set()
    toggle_count = 0
    separator_index = 0

    for row in data["rows"]:
        if row.get("type") == "separator":
            separator_index += 1
            attr = "ctlvisibility_{:02d}".format(separator_index)
            VisibilityOrganizer._ensure_enum_header(
                target_host, attr, "____________", "____________", report
            )
            continue
        if row.get("type") == "section":
            section_name = row.get("name", "Section")
            section_attr = VisibilityOrganizer._next_attribute_name(
                target_host,
                "vis_section_" + _clean_attr_name(section_name).lower(),
                used_attrs,
            )
            VisibilityOrganizer._ensure_enum_header(
                target_host,
                section_attr,
                "_{}_".format(_clean_attr_name(section_name).upper()),
                section_name,
                report,
            )
            # Geometry and Controls sections can also contain direct members.
            # Those get individual toggles controlled by the section's Keyable checkbox.
            for original_control in row.get("controls", []):
                control_path = _control_path(original_control)
                control = _resolve_scene_object(control_path)
                if not control:
                    report.append("Missing or ambiguous control: {}".format(control_path))
                    continue
                if control in assigned_controls:
                    continue
                label = _control_label(original_control) or _control_visibility_label(control)
                base_attr = "vis_" + _clean_attr_name(
                    _leaf_name(control).rsplit(":", 1)[-1].replace("_ctl", "")
                )
                toggle_count += _apply_visibility_group(
                    target_host,
                    label,
                    base_attr,
                    [control],
                    _control_keyable(original_control, row.get("keyable", False)),
                    used_attrs,
                    assigned_controls,
                    report,
                    default_on=_control_default_on(
                        original_control, row.get("default_on", True)
                    ),
                )
            continue
        if row.get("type") != "category":
            continue

        grouped_controls = bool(row.get(
            "group_controls",
            str(row.get("section", "")).strip().lower() == "geometry",
        ))
        geometry_group_toggle = (
            str(row.get("section", "")).strip().lower() == "geometry"
            and grouped_controls
            and bool(row.get("controls"))
        )
        # In Geometry, the shared boolean already displays the category name.
        # A separate enum heading would duplicate it (for example _SKIRT_ + Skirt).
        if not geometry_group_toggle:
            category_attr = VisibilityOrganizer._next_attribute_name(
                target_host,
                "vis_category_" + _clean_attr_name(row.get("name", "Category")).lower(),
                used_attrs,
            )
            VisibilityOrganizer._ensure_enum_header(
                target_host,
                category_attr,
                "_{}_".format(_clean_attr_name(row.get("name", "Category")).upper()),
                "____________",
                report,
            )
        if row.get("controls"):
            if grouped_controls:
                category_name = row.get("name", "Category")
                group_attr = "vis_" + _clean_attr_name(category_name).lower()
                created = _apply_visibility_group(
                    target_host,
                    category_name,
                    group_attr,
                    row["controls"],
                    bool(row.get("keyable", data.get("keyable", False))),
                    used_attrs,
                    assigned_controls,
                    report,
                    default_on=bool(row.get("default_on", True)),
                )
                toggle_count += created
            else:
                for original_control in row["controls"]:
                    control_path = _control_path(original_control)
                    control = _resolve_scene_object(control_path)
                    if not control:
                        report.append("Missing or ambiguous control: {}".format(control_path))
                        continue
                    if control in assigned_controls:
                        continue
                    label = _control_label(original_control) or _control_visibility_label(control)
                    base_attr = "vis_" + _clean_attr_name(
                        _leaf_name(control).rsplit(":", 1)[-1].replace("_ctl", "")
                    )
                    toggle_count += _apply_visibility_group(
                        target_host,
                        label,
                        base_attr,
                        [control],
                        _control_keyable(original_control, row.get("keyable", data.get("keyable", False))),
                        used_attrs,
                        assigned_controls,
                        report,
                        default_on=_control_default_on(
                            original_control, row.get("default_on", True)
                        ),
                    )
        for subcategory in row.get("subcategories", []):
            toggle_count += _apply_subcategory_layout(
                target_host,
                row.get("name", "Category"),
                subcategory,
                used_attrs,
                assigned_controls,
                report,
            )

    _store_managed_visibility_attributes(
        target_host, baseline_attrs, remaining_managed_attrs, report
    )
    categories = len(category_rows)
    connections = sum(message.startswith("Connected ") for message in report)
    replaced = sum(message.startswith("Replaced ") for message in report)
    issues = [message for message in report if message.startswith((
        "Missing", "No shapes", "No shape", "Skipped", "Could not"
    ))]
    summary = (
        "Applied {} categories; processed {} toggles; connected {} shapes; "
        "replaced {} existing inputs; {} issues."
    ).format(categories, toggle_count, connections, replaced, len(issues))
    print("[mGear Visibility Tool] " + summary)
    return {
        "ok": True,
        "message": summary,
        "categories": categories,
        "toggles_processed": toggle_count,
        "shape_connections": connections,
        "inputs_replaced": replaced,
        "issues": issues,
        "details": report,
    }


def _apply_subcategory_layout(host, category_name, subcategory, used_attrs,
                              assigned_controls, report, parent_names=None):
    """Recursively apply nested subcategories and their visibility groups."""
    if parent_names is None:
        parent_names = [category_name]
    name = subcategory.get("name", "Subcategory")
    names = parent_names + [name]
    controls = subcategory.get("controls", [])
    children = subcategory.get("subcategories", [])

    if children:
        header_base = "vis_header_" + _clean_attr_name("_".join(names)).lower()
        header_attr = VisibilityOrganizer._next_attribute_name(host, header_base, used_attrs)
        VisibilityOrganizer._ensure_enum_header(
            host,
            header_attr,
            "_{}_".format(_clean_attr_name(name).upper()),
            "____________",
            report,
        )
        toggle_count = 0
        if controls:
            group_label = "{} Controls".format(name)
            group_attr = "vis_" + _clean_attr_name("_".join(names + ["controls"]))
            toggle_count += _apply_visibility_group(
                host,
                group_label,
                group_attr,
                controls,
                bool(subcategory.get("keyable", False)),
                used_attrs,
                assigned_controls,
                report,
                default_on=bool(subcategory.get("default_on", True)),
            )
        for child in children:
            toggle_count += _apply_subcategory_layout(
                host,
                category_name,
                child,
                used_attrs,
                assigned_controls,
                report,
                parent_names=names,
            )
        return toggle_count

    group_attr = "vis_" + _clean_attr_name("_".join(names))
    return _apply_visibility_group(
        host,
        name,
        group_attr,
        controls,
        bool(subcategory.get("keyable", False)),
        used_attrs,
        assigned_controls,
        report,
        default_on=bool(subcategory.get("default_on", True)),
    )


def _apply_visibility_group(host, label, base_attr, controls, keyable,
                            used_attrs, assigned_controls, report, default_on=True):
    """Create one shared visibility boolean for a subcategory's controls."""
    objects = []
    for original in controls:
        control_path = _control_path(original)
        control = _resolve_scene_object(control_path)
        if not control:
            report.append("Missing or ambiguous control: {}".format(control_path))
            continue
        if control not in objects:
            objects.append(control)

    objects = [obj for obj in objects if obj not in assigned_controls]
    attr = VisibilityOrganizer._next_attribute_name(host, base_attr, used_attrs)
    if not VisibilityOrganizer._ensure_shared_visibility_attribute(
            host, attr, label, keyable, default_on, report):
        return 0
    source = "{}.{}".format(host, attr)
    for obj in objects:
        VisibilityOrganizer._connect_shape_visibility(source, obj, report)
        assigned_controls.add(obj)
    return 1


def _control_visibility_label(control):
    """Turn a rig control name into a compact readable channel-box label."""
    name = _leaf_name(control).rsplit(":", 1)[-1]
    if name.endswith("_ctl"):
        name = name[:-4]
    tokens = []
    for token in name.split("_"):
        if not token:
            continue
        if re.match(r"^L\d+$", token):
            tokens.append("Left")
        elif re.match(r"^R\d+$", token):
            tokens.append("Right")
        elif re.match(r"^C\d+$", token):
            continue
        else:
            tokens.append(token)
    if not tokens:
        tokens = [name]
    return " ".join(token[:1].upper() + token[1:] for token in tokens)


def apply_layout_from_json(path, host=None):
    """Apply an exported JSON layout without showing the organizer window."""
    return apply_layout(path, host=host)


_WINDOW = None


def show():
    """Show the visibility organizer window, ensuring only one instance exists."""
    global _WINDOW
    try:
        if _WINDOW is not None and _WINDOW.isVisible():
            _WINDOW.showNormal()
            _WINDOW.raise_()
            _WINDOW.activateWindow()
            return _WINDOW
    except RuntimeError:
        _WINDOW = None

    app = QtWidgets.QApplication.instance()
    if app is not None:
        for widget in app.topLevelWidgets():
            if widget.objectName() == WINDOW_OBJECT:
                try:
                    widget.close()
                    widget.deleteLater()
                except Exception:
                    pass

    _WINDOW = VisibilityOrganizer()
    _WINDOW.show()
    _WINDOW.raise_()
    _WINDOW.activateWindow()
    return _WINDOW
