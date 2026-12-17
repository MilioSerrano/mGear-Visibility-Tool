<p align="center">
  <img src="icons/mGearVisibilityTool_splash.png" alt="mGear Visibility Tool" width="440">
</p>

# mGear Visibility Tool

A Maya utility for arranging mGear rig controls and geometry into ordered visibility categories, saving layouts as JSON, and applying toggles to a rig as a post-process.

## Install & Launch

1. Drag `install_mGearVisibilityTool.py` into Maya's viewport from any folder.
2. The installer sets up a Maya module (`modules/mGearVisibilityTool.mod`) with an auto-load plug-in (`mGearVisibilityTool_menu.py`), adds **Visibility Tool** under **mGear > Shifter**, creates a **mGear Visibility** shelf button, and opens the organizer without modifying `userSetup.py`.
3. Drag `install_mGearVisibilityTool.py` into Maya again anytime to **Reinstall** or **Uninstall**.

You can also run it directly from any folder without installing by adding it to `sys.path` in Maya's Script Editor:

```python
import importlib
import sys

tool_folder = r"path\to\VisibilityTool"
if tool_folder not in sys.path:
    sys.path.insert(0, tool_folder)

mgear_visibility_tool = importlib.import_module("mgear_visibility_tool")
importlib.reload(mgear_visibility_tool)
mgear_visibility_tool.show()
```

> Supports Maya 2022+ (`PySide2` and `PySide6`) with no external packages. Custom presets in `presets/` are preserved across reinstalls. Keep `standalone_visibility_template.txt` beside `mgear_visibility_tool.py` so **Export Custom Step** can generate standalone scripts.

## Workflow

1. **Set Visibility Host** — Confirm the host is `visibilityUI_C0_ctl`, or select the desired node in Maya and click **Use Selected**.
2. **Scan Scene & Auto-Populate** — Click **Scan Scene** to find controls in `*_controllers_grp` object sets connected through an mGear rig's `rigGroups` attribute (nested control sets included; unrelated NURBS ignored). Click **Auto-Populate** to scan the scene, load a starting preset if no categories exist yet, and smartly draft controls into shared-toggle subcategories (`Neck FK`, `Neck IK`, `Eyes Aim`, `Legs Extras Left`/`Right`, `Fingers Left`/`Right`, and `Head` subgroups like `Horns`, `Jaw`, `Mouth`, and `Eyes`). UI controls (`Head UI`, `Spine UI`, `Arm UI`, etc.) are placed in their matching categories as individual attributes, and `World`/`Global`/`Local`/`Visibility` go into `Misc`. Arm/leg FK, IK, and pole-vector (`upv`) controls, `tweak` controls, and any controls whose visibility is already driven by mGear are skipped automatically. Select geometry or other scene nodes in Maya and click **Add Maya Selection** to include them. Toggle **Selection Only** beside the filter to show only controls currently selected in Maya, or click **Clear** to restore the full list.
3. **Presets** — Click **Preset Manager** to load built-in layouts (`Biped`, `Quadruped`, `Creature`, `Facial`, `Prop`), save custom presets, import/export preset JSON, or delete custom presets. Loading replaces the current layout after confirmation.
4. **Organize Sections, Categories & Subcategories** —
   - Select a section (such as **Geometry** or **Controls**) to add scene objects directly for individual toggles, or add categories and nested subcategories beneath it.
   - Select an existing subcategory before clicking **Add Selected** (from the list) or **Add Maya Selection** (from the viewport) to place items inside it.
   - Double-click a control row in the layout to edit its display label without renaming the Maya node.
   - Click **Category from Selection** to create a guessed subcategory (when a category is selected), add to a selected subcategory, or create a one-toggle category under a selected section. Use the name field to override the guessed name.
   - Select a category or subcategory labeled with `Right` or `Left` and click **Duplicate Symmetry** to mirror the label and swap side tokens (e.g. `arm_R0_fk0_ctl` ↔ `arm_L0_fk0_ctl`) against the rig.
   - Click **Clear Layout** to wipe all sections, categories, and controls (after confirmation) and start from scratch.
5. **Save & Data Centric** — The tool starts empty by default. When **Data Centric** is unchecked (default), **Import JSON**, **Export JSON**, and **Export Custom Step** prompt you to choose a file location. When **Data Centric** is checked, they connect to the active Data Centric rig folder configured by the **mGear Rigging Toolkit** (`storedName` / `MGEAR_SHIFTER_CUSTOMSTEP_PATH`, falling back to your Maya project workspace if the toolkit isn't used), automatically reading/writing `data/visibility/visibility_options.json` and `scripts/post/importVisibilityOptions.py`, auto-loading on open, and autosaving on edits and close. Existing files are backed up with `.bak` before overwriting.
6. **Apply to Rig** — Click **Apply to Rig** to create channel-box enum headings for sections, categories, nested parent subcategories, and separators, along with boolean visibility attributes connected to each control's shape visibility.

## Toggle Options

- **One Toggle**: On a category, chooses between one shared boolean for all direct objects or individual booleans per object. Geometry categories default to one shared attribute. Leaf subcategories always get one shared boolean (even when empty).
- **Keyable**: Controls whether toggles are keyable or display-only in the Channel Box. Set at the section, category, subcategory, or individual direct-object level.
- **Default On**: Sets each visibility toggle's initial boolean value (on by default). Grouped toggles use the category/subcategory checkbox; individual toggles use their control-row checkbox.
- **Symmetry Handling**: Left and right controls remain separate unless both are explicitly placed into the same subcategory. Individual toggle names display `Left` or `Right`.

> Each **Apply to Rig** run disconnects and rebuilds the visibility attributes tracked by the tool's hidden registry on the host (and cleans up legacy `ctlvisibility*` / `vis_*` attributes on first upgrade). Replaced incoming shape-visibility connections and missing controls are reported in the Script Editor.

## Apply from a Script & Custom Steps

Apply an exported layout in an mGear post custom step or batch script without opening the UI:

```python
import importlib
import sys

tool_folder = r"path\to\VisibilityTool"
if tool_folder not in sys.path:
    sys.path.insert(0, tool_folder)

import mgear_visibility_tool
importlib.reload(mgear_visibility_tool)

result = mgear_visibility_tool.apply_layout_from_json(
    r"A:/mGear/Build/Reptilian v2.0/data/visibility/visibility_options.json"
)
if not result.get("ok"):
    raise RuntimeError(result.get("message", "Visibility layout failed."))
```

You can also pass a dictionary directly with `apply_layout(layout_dict, host=None)`, setting `keyable: true` or `keyable: false` on any category or subcategory.

To rebuild visibility on machines without this tool installed, click **Export Custom Step**. When **Data Centric** is checked, it writes a self-contained `scripts/post/importVisibilityOptions.py` in the active rig folder (backing up any existing file as `.bak`); when unchecked, it prompts where to save the `.py` file. The generated script imports only `maya.cmds` and embeds the full layout.

## JSON Format & Storage

| Item | Details |
| :--- | :--- |
| **Layout Path** | When **Data Centric** is unchecked, you choose the JSON/Python path via file dialog. When **Data Centric** is checked, the active Data Centric rig folder is supplied by the **mGear Rigging Toolkit** (via Maya's `storedName` optionVar and `MGEAR_SHIFTER_CUSTOMSTEP_PATH`, with a fallback to the current Maya project workspace), storing layouts at `<working folder>/data/visibility/visibility_options.json`. |
| **Structure** | Stores `host` and an ordered `rows` list of sections, categories (with recursively nested subcategories), and separators. |
| **Control Records** | Stores Maya full DAG path and display label separately. Older plain-path JSON files are still supported, and changed DAG paths resolve automatically to a unique matching transform. |
