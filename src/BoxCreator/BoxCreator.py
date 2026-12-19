"""BoxCreator - a Fusion Add-In that builds a parametric hollow box.

The user supplies width, depth and height, each of which may be interpreted
as either the OUTER (overall footprint/height) or INNER (usable/interior)
dimension, plus a single wall thickness that is used both for the four
side walls and for the box floor. From those inputs the add-in creates
five separate components - one for each of the four side walls and one
for the floor:

  * The front/back walls each get their own sketch (on their own new
    component's XY construction plane) with a rectangle spanning the
    box's full outer width.
  * The left/right walls each get their own sketch with a rectangle
    spanning the box's full outer depth.
  * Because every wall rectangle runs the full outer length in its own
    direction, adjacent walls deliberately overlap each other by one
    wall-thickness square in each of the four corners (rather than a
    mitred/butt-jointed corner with no overlap).
  * The floor gets its own sketch with a rectangle matching the box's
    full outer footprint (not just the inner cavity), extruded up by the
    wall thickness, so it overlaps/intersects every wall along the
    entire outer perimeter rather than merely butting up against their
    inner faces.

Each of these five rectangles is extruded as a NewBodyFeatureOperation
inside its own new sub-component (created under a single parent "Box"
component), so the finished design contains five independent
components/bodies rather than one merged solid.

Optionally, the user can add any number of straight interior divider walls
using the "+" button next to the "Inner Walls" table in the dialog. All
dividers run in a single chosen direction (the "Inner Wall Direction"
dropdown): either parallel to the front/back walls (each divider spans the
box's full outer width and marches from the front wall towards the back
wall) or parallel to the left/right walls (each divider spans the full
outer depth and marches from the left wall towards the right wall). Each
row's value is the clearance distance between the previous wall (the
outer wall for the first row, or the previously added divider for later
rows) and this divider. Rows can be removed again (starting from the most
recently added one) with the "-" button. Every divider uses the same
"Wall Thickness" value as the outer walls, and the floor (which always
spans the full outer footprint) therefore also overlaps/intersects every
divider, not just the four outer walls.

All dividers share a single "Inner Wall Height" and "Inner Wall Height
Type" (Outer/Inner), independent of the box's own Height/Height Type. As
with the box's own height, "Outer" means the value is the divider's total
height measured from the very bottom of the box (z=0, the same reference
the four outer walls use), while "Inner" means the value is the clear
height above the floor, so the divider's actual height is
value + wall_thickness. Dividers are not required to match the box's own
height - they may be shorter or, if desired, taller (extending above the
box's rim).

Because the floor consumes one wall-thickness of the overall height,
"outer" height is the total exterior height of the box and "inner"
height is the clear usable height above the floor
(outer_height = inner_height + wall_thickness).

IMPORTANT - Part vs. Assembly documents: Fusion's newer "Part" design
type only allows a single component (the root component) and raises a
runtime error from Occurrences.addNewComponent if you try to add a
sub-component to one. Design.designIntent can be set from Part to
Assembly programmatically and Autodesk's own API docs describe this as
supported even when the part already contains bodies - but hands-on
testing against a real, previously-saved Part document with existing
timeline history showed that flipping designIntent this way can wipe
out the document's existing bodies/timeline entirely (confirmed via a
live Fusion session and only recoverable via multiple Undo calls). That
risk is unacceptable to take automatically on a user's real document, so
this add-in deliberately does NOT change design.designIntent itself.
Instead it detects a Part-type design up front and asks the user to
convert the document to an Assembly design themselves before continuing.
"""

import json
import os
import traceback

import adsk.core
import adsk.fusion

app = adsk.core.Application.get()
ui = app.userInterface

CMD_ID = 'boxCreatorCmd'
CMD_NAME = 'Box Creator'
CMD_DESCRIPTION = 'Create a parametric hollow box with walls and a floor.'
IS_PROMOTED = True

WORKSPACE_ID = 'FusionSolidEnvironment'
PANEL_ID = 'SolidCreatePanel'

ADDIN_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_FOLDER = os.path.join(ADDIN_DIR, 'resources', 'BoxCreator')
ADD_ICON_FOLDER = os.path.join(ADDIN_DIR, 'resources', 'Add')
REMOVE_ICON_FOLDER = os.path.join(ADDIN_DIR, 'resources', 'Remove')
SETTINGS_FILE = os.path.join(ADDIN_DIR, 'BoxCreatorSettings.json')

# Keep references to every event handler for the lifetime of the add-in so
# they are not garbage collected while Fusion still expects them to fire.
_handlers = []

INNER_WALLS_TABLE_ID = 'inner_walls_table'
ADD_INNER_WALL_BTN_ID = 'add_inner_wall_btn'
REMOVE_INNER_WALL_BTN_ID = 'remove_inner_wall_btn'
INNER_WALL_DIRECTION_ID = 'inner_wall_direction'
INNER_WALL_HEIGHT_TYPE_ID = 'inner_wall_height_type'
INNER_WALL_HEIGHT_VALUE_ID = 'inner_wall_height_value'
INNER_WALL_DIST_PREFIX = 'inner_wall_dist_'
DEFAULT_INNER_WALL_GAP_MM = 10.0

# Dropdown option names for INNER_WALL_DIRECTION_ID. Front-to-back dividers
# each span the full outer width and march from the front wall towards the
# back wall; left-to-right dividers each span the full outer depth and
# march from the left wall towards the right wall.
DIRECTION_FRONT_TO_BACK = 'Front to Back'
DIRECTION_LEFT_TO_RIGHT = 'Left to Right'

DEFAULT_SETTINGS = {
    'width_type': 'Outer',
    'width_mm': 100.0,
    'depth_type': 'Outer',
    'depth_mm': 80.0,
    'height_type': 'Outer',
    'height_mm': 50.0,
    'wall_mm': 3.0,
    'inner_wall_direction': DIRECTION_FRONT_TO_BACK,
    'inner_wall_height_type': 'Outer',
    'inner_wall_height_mm': 50.0,
    'inner_wall_gaps_mm': [],
}


def _load_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        if os.path.isfile(SETTINGS_FILE):
            with open(SETTINGS_FILE, 'r', encoding='utf-8') as fh:
                saved = json.load(fh)
            if isinstance(saved, dict):
                settings.update(saved)
    except Exception:
        # Corrupt or unreadable settings file: fall back to defaults rather
        # than failing to open the dialog.
        pass
    return settings


def _mm_expr(value_mm):
    # Plain fixed-point text; Fusion's expression parser rejects exponent notation.
    return '{:.4f} mm'.format(value_mm)


def _save_settings(settings):
    try:
        with open(SETTINGS_FILE, 'w', encoding='utf-8') as fh:
            json.dump(settings, fh, indent=2)
    except Exception:
        # Persisting last-used values is a convenience only; never let a
        # write failure surface as a command error.
        pass


def _read_inner_wall_gaps_mm(inputs, units_manager):
    """Read the "distance from previous wall" value (mm) out of each row of
    the Inner Walls table, in the order the rows appear (i.e. the order the
    user added them in)."""
    table = inputs.itemById(INNER_WALLS_TABLE_ID)
    gaps_mm = []
    if table is not None:
        for row in range(table.rowCount):
            value_input = table.getInputAtPosition(row, 0)
            gaps_mm.append(units_manager.evaluateExpression(value_input.expression, 'mm'))
    return gaps_mm


def _read_inputs(cmd, units_manager):
    inputs = cmd.commandInputs

    width_type = inputs.itemById('width_type').selectedItem.name
    depth_type = inputs.itemById('depth_type').selectedItem.name
    height_type = inputs.itemById('height_type').selectedItem.name

    width_mm = units_manager.evaluateExpression(inputs.itemById('width_value').expression, 'mm')
    depth_mm = units_manager.evaluateExpression(inputs.itemById('depth_value').expression, 'mm')
    height_mm = units_manager.evaluateExpression(inputs.itemById('height_value').expression, 'mm')
    wall_mm = units_manager.evaluateExpression(inputs.itemById('wall_value').expression, 'mm')

    inner_wall_direction = inputs.itemById(INNER_WALL_DIRECTION_ID).selectedItem.name
    inner_wall_height_type = inputs.itemById(INNER_WALL_HEIGHT_TYPE_ID).selectedItem.name
    inner_wall_height_mm = units_manager.evaluateExpression(
        inputs.itemById(INNER_WALL_HEIGHT_VALUE_ID).expression, 'mm'
    )
    inner_wall_gaps_mm = _read_inner_wall_gaps_mm(inputs, units_manager)

    return (width_type, width_mm, depth_type, depth_mm, height_type, height_mm, wall_mm,
            inner_wall_direction, inner_wall_height_type, inner_wall_height_mm, inner_wall_gaps_mm)


def _compute_outer_dims(width_type, width_mm, depth_type, depth_mm, height_type, height_mm, wall_mm):
    """Resolve the user's outer/inner selections down to concrete outer
    width/depth/height values (mm), validating the result along the way.

    Raises ValueError with a user-friendly message if the combination of
    values and wall thickness cannot produce a valid box.
    """
    if wall_mm <= 0:
        raise ValueError('Wall thickness must be greater than zero.')

    outer_width = width_mm if width_type == 'Outer' else width_mm + 2 * wall_mm
    outer_depth = depth_mm if depth_type == 'Outer' else depth_mm + 2 * wall_mm
    # The floor consumes one wall thickness of the overall height.
    outer_height = height_mm if height_type == 'Outer' else height_mm + wall_mm

    inner_width = outer_width - 2 * wall_mm
    inner_depth = outer_depth - 2 * wall_mm
    inner_height = outer_height - wall_mm

    if outer_width <= 0 or inner_width <= 0:
        raise ValueError('Width is too small for the given wall thickness.')
    if outer_depth <= 0 or inner_depth <= 0:
        raise ValueError('Depth is too small for the given wall thickness.')
    if outer_height <= 0 or inner_height <= 0:
        raise ValueError('Height is too small for the given wall thickness.')

    return outer_width, outer_depth, outer_height


def _compute_inner_wall_height(height_type, height_mm, wall_mm):
    """Resolve the inner wall (divider) height-type selection down to a
    concrete absolute height (mm), measured from the very bottom of the box
    (z=0, the same reference the four outer walls and floor use).

    "Outer" means height_mm already is that absolute height. "Inner" means
    height_mm is the clear height above the floor, so the floor's thickness
    (wall_mm) is added on top of it, mirroring _compute_outer_dims's own
    height_type handling for the box as a whole.

    Raises ValueError with a user-friendly message if the resulting height
    is not positive.
    """
    height = height_mm if height_type == 'Outer' else height_mm + wall_mm
    if height <= 0:
        raise ValueError('Inner wall height must be greater than zero.')
    return height


def _compute_divider_walls(outer_width_mm, outer_depth_mm, wall_mm, direction, gaps_mm):
    """Resolve each divider wall's position along the chosen direction (mm),
    validating along the way.

    Every divider spans the box's full length in the OTHER axis (e.g. a
    front-to-back divider spans the full outer width, exactly like the
    outer front/back walls do) and is `wall_mm` thick along the chosen
    direction's axis. Dividers march from one outer wall's inner face
    towards the opposite outer wall: each row's value is the clearance
    distance between the previous wall (the outer wall for the first row,
    or the previously added divider for later rows) and this divider.

    Raises ValueError with a user-friendly message if a distance is not
    positive or if a divider would land outside the box's footprint.

    Returns a list of (label, axis_min_mm, axis_max_mm) tuples, one per
    divider, in the order they were added. axis_min_mm/axis_max_mm are
    measured along the chosen direction's axis, centered on 0 (i.e. in the
    same coordinate space as half_width_mm/half_depth_mm).
    """
    if direction == DIRECTION_FRONT_TO_BACK:
        axis_extent_mm = outer_depth_mm
    elif direction == DIRECTION_LEFT_TO_RIGHT:
        axis_extent_mm = outer_width_mm
    else:
        raise ValueError('Unknown inner wall direction: {}'.format(direction))

    half_axis_mm = axis_extent_mm / 2.0
    # Start at the near outer wall's inner face and march towards the far
    # outer wall.
    cursor_mm = -half_axis_mm + wall_mm

    dividers = []
    for index, gap_mm in enumerate(gaps_mm, start=1):
        if gap_mm <= 0:
            raise ValueError('Inner wall {} distance must be greater than zero.'.format(index))

        axis_min_mm = cursor_mm + gap_mm
        axis_max_mm = axis_min_mm + wall_mm

        if axis_max_mm > half_axis_mm:
            raise ValueError(
                'Inner wall {} goes beyond the box; reduce the wall thickness, the distance '
                'values, or remove some inner walls.'.format(index)
            )

        dividers.append(('Inner Wall {}'.format(index), axis_min_mm, axis_max_mm))
        cursor_mm = axis_max_mm

    return dividers


def _require_assembly_design(design):
    """Raise a friendly ValueError if the active design cannot hold multiple
    components.

    Fusion's "Part" design type only ever allows a single component (the
    root component); Occurrences.addNewComponent raises a raw RuntimeError
    for it. Design.designIntent can be switched from Part to Assembly in
    code, but hands-on testing showed that doing so on a real, previously
    saved Part document can silently wipe out its existing bodies/timeline
    history - so this add-in never performs that conversion itself. Instead
    it asks the user to convert the document via Fusion's UI first.
    """
    if design.designIntent == adsk.fusion.DesignIntentTypes.PartDesignIntentType:
        raise ValueError(
            'Box Creator needs to create 5 separate components (4 walls + 1 floor), '
            'but this design is currently a "Part" design, which only supports a single '
            'component.\n\nPlease convert this design to an "Assembly" or "Hybrid" design (or start a '
            'new Assembly design) and run Box Creator again.'
        )


def _build_box(design, outer_width_mm, outer_depth_mm, outer_height_mm, wall_mm,
                inner_wall_direction=None, inner_wall_gaps_mm=None, inner_wall_height_mm=None):
    """Create the box geometry: 4 outer wall components, 1 floor component,
    and 1 more component for every divider wall the user has added - all
    nested under a single new "Box" component, which is returned.

    Each outer wall's rectangle spans the box's full outer length in its
    own direction (front/back span the full width, left/right span the
    full depth), so adjacent outer walls deliberately overlap by one
    wall-thickness square in each of the four corners rather than meeting
    with a mitred, non-overlapping joint. The floor's rectangle spans the
    full outer footprint (not just the inner cavity), so it
    overlaps/intersects every wall - outer and divider alike - rather than
    merely butting up against their inner faces. Every divider wall spans
    the box's full length in the OTHER axis from its direction (so it also
    overlaps the two outer walls it runs between), and is positioned along
    its axis per _compute_divider_walls. Dividers are extruded up to
    inner_wall_height_mm (already resolved from the Inner Wall Height /
    Inner Wall Height Type inputs), independently of outer_height_mm, so
    they may be shorter or taller than the box's own outer walls.
    """
    _require_assembly_design(design)

    inner_wall_direction = inner_wall_direction or DIRECTION_FRONT_TO_BACK
    inner_wall_gaps_mm = inner_wall_gaps_mm or []
    if inner_wall_height_mm is None:
        inner_wall_height_mm = outer_height_mm
    dividers_mm = _compute_divider_walls(outer_width_mm, outer_depth_mm, wall_mm,
                                          inner_wall_direction, inner_wall_gaps_mm)

    root_comp = design.rootComponent

    half_w = (outer_width_mm) / 2.0
    half_d = (outer_depth_mm) / 2.0
    outer_height = outer_height_mm
    divider_height = inner_wall_height_mm
    wall = wall_mm

    # name, (x_min, y_min), (x_max, y_max), extrude height (all in Fusion's
    # internal length unit, as already returned by unitsManager.evaluateExpression)
    parts = [
        ('Wall Front', (-half_w, -half_d), (half_w, -half_d + wall), outer_height),
        ('Wall Back', (-half_w, half_d - wall), (half_w, half_d), outer_height),
        ('Wall Left', (-half_w, -half_d), (-half_w + wall, half_d), outer_height),
        ('Wall Right', (half_w - wall, -half_d), (half_w, half_d), outer_height),
        ('Floor', (-half_w, -half_d), (half_w, half_d), wall),
    ]

    for label, axis_min_mm, axis_max_mm in dividers_mm:
        axis_min = axis_min_mm
        axis_max = axis_max_mm
        if inner_wall_direction == DIRECTION_FRONT_TO_BACK:
            # Thin along Y, spans the full outer width along X.
            parts.append((label, (-half_w, axis_min), (half_w, axis_max), divider_height))
        else:
            # DIRECTION_LEFT_TO_RIGHT: thin along X, spans the full outer depth along Y.
            parts.append((label, (axis_min, -half_d), (axis_max, half_d), divider_height))

    identity = adsk.core.Matrix3D.create()
    box_occurrence = root_comp.occurrences.addNewComponent(identity)
    box_comp = box_occurrence.component
    box_comp.name = 'Box'

    # Track where this command's timeline entries start so they can be
    # grouped together once every feature has been created.
    first_timeline_index = None
    try:
        first_timeline_index = box_occurrence.timelineObject.index
    except Exception:
        pass

    last_feature = None
    for name, (x_min, y_min), (x_max, y_max), height in parts:
        part_occurrence = box_comp.occurrences.addNewComponent(identity)
        part_comp = part_occurrence.component
        part_comp.name = name

        sketch = part_comp.sketches.add(part_comp.xYConstructionPlane)
        sketch.name = '{} Profile'.format(name)
        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
            adsk.core.Point3D.create(x_min, y_min, 0),
            adsk.core.Point3D.create(x_max, y_max, 0),
        )
        # A construction-plane sketch containing a single rectangle produces
        # exactly one profile (unlike sketching directly on a face, which
        # would also add the face's own boundary as a second profile).
        profile = sketch.profiles.item(0)

        extrude_input = part_comp.features.extrudeFeatures.createInput(
            profile, adsk.fusion.FeatureOperations.NewBodyFeatureOperation
        )
        extrude_input.setDistanceExtent(False, adsk.core.ValueInput.createByReal(height))
        last_feature = part_comp.features.extrudeFeatures.add(extrude_input)
        body = last_feature.bodies.item(0)
        body.name = name

    try:
        if first_timeline_index is not None and last_feature is not None:
            last_index = last_feature.timelineObject.index
            if last_index > first_timeline_index:
                group = design.timeline.timelineGroups.add(first_timeline_index, last_index)
                group.name = CMD_NAME
    except Exception:
        # Grouping is cosmetic only; never let it invalidate the feature work.
        pass

    return box_comp


class BoxCreatorCommandExecuteHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        try:
            cmd = args.command
            design = adsk.fusion.Design.cast(app.activeProduct)
            if design is None:
                ui.messageBox('A Fusion design must be active to create a box.')
                return

            (width_type, width_mm, depth_type, depth_mm, height_type, height_mm, wall_mm,
             inner_wall_direction, inner_wall_height_type, inner_wall_height_mm,
             inner_wall_gaps_mm) = _read_inputs(cmd, design.unitsManager)
            outer_width, outer_depth, outer_height = _compute_outer_dims(
                width_type, width_mm, depth_type, depth_mm, height_type, height_mm, wall_mm
            )
            inner_wall_height = _compute_inner_wall_height(inner_wall_height_type, inner_wall_height_mm, wall_mm)

            _build_box(design, outer_width, outer_depth, outer_height, wall_mm,
                       inner_wall_direction, inner_wall_gaps_mm, inner_wall_height)

            # evaluateExpression returns internal units (cm); the settings
            # file stores real mm, so convert (otherwise values shrink 10x per run).
            _save_settings({
                'width_type': width_type,
                'width_mm': round(width_mm * 10, 4),
                'depth_type': depth_type,
                'depth_mm': round(depth_mm * 10, 4),
                'height_type': height_type,
                'height_mm': round(height_mm * 10, 4),
                'wall_mm': round(wall_mm * 10, 4),
                'inner_wall_direction': inner_wall_direction,
                'inner_wall_height_type': inner_wall_height_type,
                'inner_wall_height_mm': round(inner_wall_height_mm * 10, 4),
                'inner_wall_gaps_mm': [round(g * 10, 4) for g in inner_wall_gaps_mm],
            })
        except ValueError as e:
            ui.messageBox(str(e))
        except Exception:
            ui.messageBox('Failed to create box:\n{}'.format(traceback.format_exc()))


class BoxCreatorCommandExecutePreviewHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        try:
            cmd = args.command
            design = adsk.fusion.Design.cast(app.activeProduct)
            if design is None:
                return

            (width_type, width_mm, depth_type, depth_mm, height_type, height_mm, wall_mm,
             inner_wall_direction, inner_wall_height_type, inner_wall_height_mm,
             inner_wall_gaps_mm) = _read_inputs(cmd, design.unitsManager)
            outer_width, outer_depth, outer_height = _compute_outer_dims(
                width_type, width_mm, depth_type, depth_mm, height_type, height_mm, wall_mm
            )
            inner_wall_height = _compute_inner_wall_height(inner_wall_height_type, inner_wall_height_mm, wall_mm)

            _build_box(design, outer_width, outer_depth, outer_height, wall_mm,
                       inner_wall_direction, inner_wall_gaps_mm, inner_wall_height)
            # Deliberately do NOT set args.isValidResult here: this command
            # builds several dependent features (sketch + two extrudes), and
            # always letting Fusion roll back and rebuild on execute keeps
            # every preview call behaving identically.
        except (ValueError, RuntimeError):
            # Invalid intermediate values while the user is still typing;
            # validateInputs already keeps OK disabled for these cases.
            pass
        except Exception:
            app.log('BoxCreator preview failed:\n{}'.format(traceback.format_exc()))


def _add_inner_wall_row(inputs, table, initial_mm=None):
    """Append one new row to the Inner Walls table containing a distance
    (mm) value input, and return that input.

    Row ids are derived from the row's index (the current row count before
    adding), which is always a fresh id when appending and is automatically
    freed again when that row is later removed via _remove_last_inner_wall_row,
    so ids never collide.
    """
    if initial_mm is None:
        initial_mm = DEFAULT_INNER_WALL_GAP_MM

    row_index = table.rowCount
    dist_input = inputs.addValueInput(
        '{}{}'.format(INNER_WALL_DIST_PREFIX, row_index),
        'Inner Wall {} Distance'.format(row_index + 1),
        'mm',
        adsk.core.ValueInput.createByString(_mm_expr(initial_mm)),
    )
    table.addCommandInput(dist_input, row_index, 0)
    return dist_input


def _remove_last_inner_wall_row(table):
    if table.rowCount > 0:
        table.deleteRow(table.rowCount - 1)


class BoxCreatorInputChangedHandler(adsk.core.InputChangedEventHandler):
    def notify(self, args):
        try:
            changed_input = args.input
            inputs = args.inputs
            table = inputs.itemById(INNER_WALLS_TABLE_ID)
            if table is None:
                return

            if changed_input.id == ADD_INNER_WALL_BTN_ID:
                _add_inner_wall_row(inputs, table)
                # This is a momentary "click" button, not a persistent
                # toggle; reset it so it can be clicked again next time.
                changed_input.value = False
            elif changed_input.id == REMOVE_INNER_WALL_BTN_ID:
                _remove_last_inner_wall_row(table)
                changed_input.value = False
        except Exception:
            app.log('BoxCreator inputChanged failed:\n{}'.format(traceback.format_exc()))


class BoxCreatorValidateInputsHandler(adsk.core.ValidateInputsEventHandler):
    def notify(self, args):
        try:
            inputs = args.inputs
            design = adsk.fusion.Design.cast(app.activeProduct)
            if design is None:
                args.areInputsValid = False
                return

            um = design.unitsManager
            width_type = inputs.itemById('width_type').selectedItem.name
            depth_type = inputs.itemById('depth_type').selectedItem.name
            height_type = inputs.itemById('height_type').selectedItem.name
            width_mm = um.evaluateExpression(inputs.itemById('width_value').expression, 'mm')
            depth_mm = um.evaluateExpression(inputs.itemById('depth_value').expression, 'mm')
            height_mm = um.evaluateExpression(inputs.itemById('height_value').expression, 'mm')
            wall_mm = um.evaluateExpression(inputs.itemById('wall_value').expression, 'mm')
            inner_wall_direction = inputs.itemById(INNER_WALL_DIRECTION_ID).selectedItem.name
            inner_wall_height_type = inputs.itemById(INNER_WALL_HEIGHT_TYPE_ID).selectedItem.name
            inner_wall_height_mm = um.evaluateExpression(
                inputs.itemById(INNER_WALL_HEIGHT_VALUE_ID).expression, 'mm'
            )
            inner_wall_gaps_mm = _read_inner_wall_gaps_mm(inputs, um)

            outer_width, outer_depth, _outer_height = _compute_outer_dims(
                width_type, width_mm, depth_type, depth_mm, height_type, height_mm, wall_mm
            )
            _compute_inner_wall_height(inner_wall_height_type, inner_wall_height_mm, wall_mm)
            _compute_divider_walls(outer_width, outer_depth, wall_mm, inner_wall_direction, inner_wall_gaps_mm)
            args.areInputsValid = True
        except Exception:
            args.areInputsValid = False


class BoxCreatorCommandDestroyHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        # No cleanup required; must not call adsk.terminate() here since
        # this is an Add-In command, not a one-shot Script.
        pass


class BoxCreatorCommandCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        try:
            cmd = args.command
            inputs = cmd.commandInputs
            settings = _load_settings()

            design = adsk.fusion.Design.cast(app.activeProduct)
            if design is not None:
                try:
                    _require_assembly_design(design)
                except ValueError as e:
                    # Warn immediately rather than waiting for the user to
                    # fill in every field and click OK. The dialog is still
                    # shown (harmless) so the user can simply cancel it.
                    ui.messageBox(str(e))

            width_type_input = inputs.addDropDownCommandInput(
                'width_type', 'Width Type', adsk.core.DropDownStyles.TextListDropDownStyle
            )
            width_type_input.listItems.add('Outer', settings['width_type'] == 'Outer')
            width_type_input.listItems.add('Inner', settings['width_type'] == 'Inner')

            inputs.addValueInput(
                'width_value', 'Width', 'mm',
                adsk.core.ValueInput.createByString(_mm_expr(settings['width_mm']))
            )

            depth_type_input = inputs.addDropDownCommandInput(
                'depth_type', 'Depth Type', adsk.core.DropDownStyles.TextListDropDownStyle
            )
            depth_type_input.listItems.add('Outer', settings['depth_type'] == 'Outer')
            depth_type_input.listItems.add('Inner', settings['depth_type'] == 'Inner')

            inputs.addValueInput(
                'depth_value', 'Depth', 'mm',
                adsk.core.ValueInput.createByString(_mm_expr(settings['depth_mm']))
            )

            height_type_input = inputs.addDropDownCommandInput(
                'height_type', 'Height Type', adsk.core.DropDownStyles.TextListDropDownStyle
            )
            height_type_input.listItems.add('Outer', settings['height_type'] == 'Outer')
            height_type_input.listItems.add('Inner', settings['height_type'] == 'Inner')

            inputs.addValueInput(
                'height_value', 'Height', 'mm',
                adsk.core.ValueInput.createByString(_mm_expr(settings['height_mm']))
            )

            inputs.addValueInput(
                'wall_value', 'Wall Thickness', 'mm',
                adsk.core.ValueInput.createByString(_mm_expr(settings['wall_mm']))
            )

            # Dividers all run in a single chosen direction. Front-to-back
            # dividers span the full outer width and march from the front
            # wall towards the back wall; left-to-right dividers span the
            # full outer depth and march from the left wall towards the
            # right wall.
            direction_input = inputs.addDropDownCommandInput(
                INNER_WALL_DIRECTION_ID, 'Inner Wall Direction', adsk.core.DropDownStyles.TextListDropDownStyle
            )
            direction_input.listItems.add(
                DIRECTION_FRONT_TO_BACK, settings['inner_wall_direction'] == DIRECTION_FRONT_TO_BACK
            )
            direction_input.listItems.add(
                DIRECTION_LEFT_TO_RIGHT, settings['inner_wall_direction'] == DIRECTION_LEFT_TO_RIGHT
            )

            # All inner walls share one height, independent of the box's
            # own Height/Height Type. "Outer" measures from the very
            # bottom of the box (z=0); "Inner" measures the clear height
            # above the floor (wall thickness is added on top of it).
            inner_wall_height_type_input = inputs.addDropDownCommandInput(
                INNER_WALL_HEIGHT_TYPE_ID, 'Inner Wall Height Type', adsk.core.DropDownStyles.TextListDropDownStyle
            )
            inner_wall_height_type_input.listItems.add(
                'Outer', settings['inner_wall_height_type'] == 'Outer'
            )
            inner_wall_height_type_input.listItems.add(
                'Inner', settings['inner_wall_height_type'] == 'Inner'
            )

            inputs.addValueInput(
                INNER_WALL_HEIGHT_VALUE_ID, 'Inner Wall Height', 'mm',
                adsk.core.ValueInput.createByString(_mm_expr(settings['inner_wall_height_mm']))
            )

            # "Inner Walls" table: each row is one more divider wall, set
            # back from the previous wall (the outer wall, or the
            # previously added divider) by that row's distance. A "+"
            # toolbar button appends a new row; a "-" button removes the
            # most recently added one.
            inner_walls_table = inputs.addTableCommandInput(INNER_WALLS_TABLE_ID, 'Inner Walls', 1, '1')
            inner_walls_table.minimumVisibleRows = 2
            inner_walls_table.maximumVisibleRows = 5

            add_btn = inputs.addBoolValueInput(ADD_INNER_WALL_BTN_ID, 'Add Inner Wall', False, ADD_ICON_FOLDER, False)
            add_btn.text = 'Add Inner Wall'
            inner_walls_table.addToolbarCommandInput(add_btn)

            remove_btn = inputs.addBoolValueInput(
                REMOVE_INNER_WALL_BTN_ID, 'Remove Last Inner Wall', False, REMOVE_ICON_FOLDER, False
            )
            remove_btn.text = 'Remove Last'
            inner_walls_table.addToolbarCommandInput(remove_btn)

            for saved_gap_mm in settings['inner_wall_gaps_mm']:
                _add_inner_wall_row(inputs, inner_walls_table, saved_gap_mm)

            on_execute = BoxCreatorCommandExecuteHandler()
            cmd.execute.add(on_execute)
            _handlers.append(on_execute)

            on_preview = BoxCreatorCommandExecutePreviewHandler()
            cmd.executePreview.add(on_preview)
            _handlers.append(on_preview)

            on_input_changed = BoxCreatorInputChangedHandler()
            cmd.inputChanged.add(on_input_changed)
            _handlers.append(on_input_changed)

            on_validate = BoxCreatorValidateInputsHandler()
            cmd.validateInputs.add(on_validate)
            _handlers.append(on_validate)

            on_destroy = BoxCreatorCommandDestroyHandler()
            cmd.destroy.add(on_destroy)
            _handlers.append(on_destroy)
        except Exception:
            ui.messageBox('Failed to create Box Creator dialog:\n{}'.format(traceback.format_exc()))


def run(context):
    try:
        existing_cmd_def = ui.commandDefinitions.itemById(CMD_ID)
        if existing_cmd_def:
            existing_cmd_def.deleteMe()

        cmd_def = ui.commandDefinitions.addButtonDefinition(CMD_ID, CMD_NAME, CMD_DESCRIPTION, ICON_FOLDER)

        on_created = BoxCreatorCommandCreatedHandler()
        cmd_def.commandCreated.add(on_created)
        _handlers.append(on_created)

        workspace = ui.workspaces.itemById(WORKSPACE_ID)
        panel = workspace.toolbarPanels.itemById(PANEL_ID)
        control = panel.controls.addCommand(cmd_def)
        control.isPromoted = IS_PROMOTED
    except Exception:
        ui.messageBox('BoxCreator failed to start:\n{}'.format(traceback.format_exc()))


def stop(context):
    try:
        workspace = ui.workspaces.itemById(WORKSPACE_ID)
        panel = workspace.toolbarPanels.itemById(PANEL_ID)

        command_control = panel.controls.itemById(CMD_ID)
        if command_control:
            command_control.deleteMe()

        command_def = ui.commandDefinitions.itemById(CMD_ID)
        if command_def:
            command_def.deleteMe()

        _handlers.clear()
    except Exception:
        ui.messageBox('BoxCreator failed to stop cleanly:\n{}'.format(traceback.format_exc()))
