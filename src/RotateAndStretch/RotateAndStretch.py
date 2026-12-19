"""RotateAndStretch - a Fusion Add-In that rotates a rectangular box body
about a selected edge and automatically stretches the diagonally opposite
face outward so the box's original "ceiling" height is restored.

Use case / mental model
------------------------
Picture a box standing between an (invisible) floor and ceiling, defined by
the box's own bottom and top faces before any rotation. The user selects:
  * The body (must be a simple rectangular box: 6 planar faces, 12 edges).
  * An edge of that body to use as the rotation axis (E) - think of this as
    the hinge line where the box still touches the floor.
  * A rotation angle (typed in, or dragged via the on-screen manipulator,
    just like Fusion's built-in Rotate command).

Rotating the whole box rigidly about E (right-hand rule around E's natural
direction) tilts it like a wall tipping over on its hinge. After the
rotation, the highest point of the box no longer reaches the original
ceiling height, so the add-in automatically finds the single face that
needs to be pushed outward to restore that height, and pushes it.

Finding the face to push
-------------------------
Per the spec, the face to stretch is found purely from the box's topology:
  1. Find the edge (E') that is diagonally opposite the rotation axis edge
     E. For a rectangular box this is done by finding the two faces
     adjacent to E, finding the face on the box that is OPPOSITE each of
     those two faces (i.e. shares no edges with it), and then finding the
     single edge shared between those two opposite faces - that is E'.
  2. Find the two faces adjacent to E'.
  3. The face with the smaller area is the one that gets pushed outward.
     (For a rectangular box this face is always the exact opposite face of
     the smaller face adjacent to E - i.e. the box's own "top" face,
     opposite its "bottom" face which contains the hinge E.)

Computing how far to push
---------------------------
Before rotating, the add-in records:
  * plane_point0 / normal0: a point on the push face and its outward unit
    normal, in the box's ORIGINAL (pre-rotation) position. Together these
    define the original infinite plane that must be restored.

After rotating the whole body (via a standard Move/Rotate feature), the
push face and the diagonally-opposite edge E' are re-located (via their
stable tempId, which a Move feature preserves) in their new, tilted
position. Let:
  * q: a point on the now-tilted E' edge.
  * normal_cur: the push face's outward normal after rotation (still
    tilted - it is NOT re-leveled to horizontal).

The push distance d (measured along normal_cur, i.e. the standard
"positive offsets along the face normal" convention used by Fusion's
Offset Face feature) is the unique value that places the point q exactly
back onto the ORIGINAL plane (plane_point0, normal0):

    d = -((plane_point0 -> q) . normal0) / (normal_cur . normal0)

This is a single linear equation for the intersection of the line
{q + t * normal_cur} with the plane through plane_point0 with normal
normal0, solved for t = d. It was verified against a live Fusion test
box: after applying the Offset Face feature with this computed distance,
the diagonal edge's residual distance to the original plane measured
essentially zero.

If normal_cur is (nearly) perpendicular to normal0 (denominator near
zero), the push face has been rotated edge-on to the original plane and
no finite push can restore the height - the add-in reports this rather
than dividing by (near) zero.

The face itself remains tilted after the push (only its position along
its own current normal changes) - it is not re-leveled to horizontal.
Only the diagonal reference edge E' is guaranteed to land back on the
original plane.
"""

import json
import math
import os
import traceback

import adsk.core
import adsk.fusion

app = adsk.core.Application.get()
ui = app.userInterface

CMD_ID = 'rotateAndStretchCmd'
CMD_NAME = 'Rotate && Stretch'
CMD_DESCRIPTION = (
    'Rotate a box body about a selected edge, then automatically stretch the '
    'diagonally-opposite face outward to restore the original height.'
)

WORKSPACE_ID = 'FusionSolidEnvironment'
PANEL_ID = 'SolidModifyPanel'

ADDIN_DIR = os.path.dirname(os.path.abspath(__file__))
RESOURCE_FOLDER = os.path.join(ADDIN_DIR, 'resources', 'RotateAndStretch')
SETTINGS_FILE = os.path.join(ADDIN_DIR, 'RotateAndStretchSettings.json')

BODY_SELECT_ID = 'bodySelect'
EDGE_SELECT_ID = 'edgeSelect'
ANGLE_VALUE_ID = 'angleValue'

DEFAULT_ANGLE_DEGREES = 15.0

DEFAULT_SETTINGS = {
    'angle_degrees': DEFAULT_ANGLE_DEGREES,
}

# Keep references to every event handler for the lifetime of the add-in so
# they are not garbage collected while Fusion still expects them to fire.
_handlers = []


def _log_error(context_message):
    ui.messageBox('{}:\n{}'.format(context_message, traceback.format_exc()))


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


def _save_settings(settings):
    try:
        with open(SETTINGS_FILE, 'w', encoding='utf-8') as fh:
            json.dump(settings, fh, indent=2)
    except Exception:
        # Persisting the last-used angle is a convenience only; never let a
        # write failure surface as a command error.
        pass


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def _face_edge_temp_ids(face):
    return set(e.tempId for e in face.edges)


def _find_opposite_face(body, face):
    """Return the face on *body* that shares no edges with *face* (its
    "opposite" face on a rectangular box), or None if not found."""
    ids = _face_edge_temp_ids(face)
    for candidate in body.faces:
        if candidate.tempId == face.tempId:
            continue
        candidate_ids = _face_edge_temp_ids(candidate)
        if not (ids & candidate_ids):
            return candidate
    return None


def _find_diagonal_edge(body, axis_edge):
    """Find the edge diagonally opposite *axis_edge* on a rectangular box:
    the edge shared by the faces opposite each of axis_edge's two adjacent
    faces."""
    axis_faces = list(axis_edge.faces)
    if len(axis_faces) != 2:
        raise ValueError('The rotation axis edge must be adjacent to exactly two faces.')

    opposite_a = _find_opposite_face(body, axis_faces[0])
    opposite_b = _find_opposite_face(body, axis_faces[1])
    if opposite_a is None or opposite_b is None:
        raise ValueError(
            'Could not find the faces opposite the rotation axis. Make sure the '
            'selected body is a simple rectangular box.')

    opposite_b_ids = _face_edge_temp_ids(opposite_b)
    for edge in opposite_a.edges:
        if edge.tempId in opposite_b_ids:
            return edge

    raise ValueError('Could not find the edge diagonally opposite the rotation axis.')


def _body_center(body):
    bbox = body.boundingBox
    center = bbox.minPoint.copy()
    to_max = bbox.minPoint.vectorTo(bbox.maxPoint)
    to_max.scaleBy(0.5)
    center.translateBy(to_max)
    return center


def _outward_normal(face, body_center):
    """Return the unit normal of *face*, oriented to point away from
    *body_center* (i.e. outward)."""
    point = face.pointOnFace
    success, normal = face.evaluator.getNormalAtPoint(point)
    if not success:
        raise ValueError('Could not evaluate the normal of a face on the body.')
    normal = normal.copy()
    normal.normalize()
    outward_ref = body_center.vectorTo(point)
    if normal.dotProduct(outward_ref) < 0:
        normal.scaleBy(-1.0)
    return normal


def _find_entity_by_temp_id(body, temp_id, entity_class):
    for match in body.findByTempId(temp_id):
        if isinstance(match, entity_class):
            return match
    return None


def _validate_box_body(body):
    if body.faces.count != 6 or body.edges.count != 12:
        raise ValueError(
            'The selected body must be a simple rectangular box (6 faces, 12 edges).')
    for face in body.faces:
        if not isinstance(face.geometry, adsk.core.Plane):
            raise ValueError(
                'The selected body must be a simple rectangular box with only flat faces.')


def _edge_belongs_to_body(body, edge):
    for candidate in body.edges:
        if candidate == edge:
            return True
    return False


def _axis_direction(edge):
    line = adsk.core.Line3D.cast(edge.geometry)
    if not line:
        raise ValueError('The rotation axis must be a straight (linear) edge.')
    direction = line.startPoint.vectorTo(line.endPoint)
    if direction.length <= 1e-9:
        raise ValueError('The selected rotation axis edge is degenerate.')
    direction.normalize()
    return direction, line


def _rotate_and_stretch(body, axis_edge, angle_radians):
    """Rotate *body* about *axis_edge* by *angle_radians*, then push the
    face diagonally opposite the axis outward so the diagonal edge lands
    back on the original (pre-rotation) plane of that face. Raises
    ValueError with a user-friendly message on any invalid input or
    degenerate geometry."""
    _validate_box_body(body)
    _axis_direction(axis_edge)  # validates the edge is straight

    diagonal_edge = _find_diagonal_edge(body, axis_edge)
    adjacent_faces = list(diagonal_edge.faces)
    if len(adjacent_faces) != 2:
        raise ValueError('Could not determine the faces adjacent to the diagonal edge.')
    push_face = min(adjacent_faces, key=lambda f: f.area)

    center_before = _body_center(body)
    plane_point0 = push_face.pointOnFace.copy()
    normal0 = _outward_normal(push_face, center_before)

    push_face_temp_id = push_face.tempId
    diagonal_edge_temp_id = diagonal_edge.tempId

    component = body.parentComponent

    move_features = component.features.moveFeatures
    bodies_to_move = adsk.core.ObjectCollection.create()
    bodies_to_move.add(body)
    move_input = move_features.createInput2(bodies_to_move)
    if not move_input.defineAsRotate(axis_edge, adsk.core.ValueInput.createByReal(angle_radians)):
        raise ValueError(
            'Could not set up the rotation. Make sure the selected edge is a '
            'straight edge of the selected body.')
    move_feature = move_features.add(move_input)

    push_face_after = _find_entity_by_temp_id(body, push_face_temp_id, adsk.fusion.BRepFace)
    diagonal_edge_after = _find_entity_by_temp_id(body, diagonal_edge_temp_id, adsk.fusion.BRepEdge)
    if push_face_after is None or diagonal_edge_after is None:
        raise ValueError('Lost track of the body geometry after rotating. Please try again.')

    center_after = _body_center(body)
    normal_cur = _outward_normal(push_face_after, center_after)
    q = diagonal_edge_after.pointOnEdge.copy()

    denominator = normal_cur.dotProduct(normal0)
    if abs(denominator) < 1e-6:
        raise ValueError(
            'At this rotation angle the far face is rotated edge-on to the original '
            'top plane, so the height cannot be restored. Try a different angle.')

    to_q = plane_point0.vectorTo(q)
    push_distance = -to_q.dotProduct(normal0) / denominator

    offset_features = component.features.offsetFacesFeatures
    offset_input = offset_features.createInput(
        [push_face_after], adsk.core.ValueInput.createByReal(push_distance))
    offset_feature = offset_features.add(offset_input)

    # Collapse the rotate + offset into a single named timeline group.
    # Purely cosmetic and best-effort: a failure here must not undo or hide
    # the (already valid) result.
    try:
        design = adsk.fusion.Design.cast(component.parentDesign)
        if design:
            start_index = move_feature.timelineObject.index
            end_index = offset_feature.timelineObject.index
            group = design.timeline.timelineGroups.add(start_index, end_index)
            if group:
                group.name = 'Rotate & Stretch'
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Command input helpers
# ---------------------------------------------------------------------------

def _get_selected_body(inputs):
    body_input = inputs.itemById(BODY_SELECT_ID)
    if body_input.selectionCount == 0:
        return None
    return adsk.fusion.BRepBody.cast(body_input.selection(0).entity)


def _get_selected_edge(inputs):
    edge_input = inputs.itemById(EDGE_SELECT_ID)
    if edge_input.selectionCount == 0:
        return None
    return adsk.fusion.BRepEdge.cast(edge_input.selection(0).entity)


def _update_angle_manipulator(inputs):
    """Enable and position the angle manipulator once both a body and a
    (matching) edge have been selected; otherwise disable it."""
    angle_input = adsk.core.AngleValueCommandInput.cast(inputs.itemById(ANGLE_VALUE_ID))
    body = _get_selected_body(inputs)
    edge = _get_selected_edge(inputs)

    if body is None or edge is None or not _edge_belongs_to_body(body, edge):
        angle_input.isEnabled = False
        return

    try:
        axis_dir, line = _axis_direction(edge)
    except ValueError:
        angle_input.isEnabled = False
        return

    origin = adsk.core.Point3D.create(
        (line.startPoint.x + line.endPoint.x) / 2.0,
        (line.startPoint.y + line.endPoint.y) / 2.0,
        (line.startPoint.z + line.endPoint.z) / 2.0,
    )

    # Build an arbitrary reference vector not parallel to the axis so we can
    # derive two vectors perpendicular to the axis whose cross product is
    # the axis direction (so positive angle follows the right-hand rule
    # around axis_dir, matching MoveFeatureInput.defineAsRotate).
    reference = adsk.core.Vector3D.create(1.0, 0.0, 0.0)
    if abs(axis_dir.dotProduct(reference)) > 0.9:
        reference = adsk.core.Vector3D.create(0.0, 1.0, 0.0)

    x_direction = axis_dir.crossProduct(reference)
    if x_direction.length <= 1e-9:
        angle_input.isEnabled = False
        return
    x_direction.normalize()

    y_direction = axis_dir.crossProduct(x_direction)
    y_direction.normalize()

    if angle_input.setManipulator(origin, x_direction, y_direction):
        angle_input.isEnabled = True
    else:
        angle_input.isEnabled = False


# ---------------------------------------------------------------------------
# Event handlers
# ---------------------------------------------------------------------------

class RotateAndStretchExecuteHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        try:
            inputs = args.command.commandInputs
            body = _get_selected_body(inputs)
            edge = _get_selected_edge(inputs)

            if body is None or edge is None:
                ui.messageBox('Select a body and an edge of that body to use as the rotation axis.')
                return
            if not _edge_belongs_to_body(body, edge):
                ui.messageBox('The selected edge must belong to the selected body.')
                return

            angle_input = adsk.core.AngleValueCommandInput.cast(inputs.itemById(ANGLE_VALUE_ID))
            _rotate_and_stretch(body, edge, angle_input.value)
            _save_settings({'angle_degrees': math.degrees(angle_input.value)})
        except ValueError as e:
            ui.messageBox(str(e))
        except RuntimeError as e:
            ui.messageBox('Could not complete the rotation and stretch:\n{}'.format(e))
        except Exception:
            _log_error('Execute failed')


class RotateAndStretchExecutePreviewHandler(adsk.core.CommandEventHandler):
    """Builds a live preview of the rotate + stretch result.

    Deliberately does not set args.isValidResult = True: like the multi
    -feature preview in the SlotCutter add-in, this result is built from
    two dependent, persistent timeline features (a Move/Rotate feature and
    an Offset Face feature). Leaving isValidResult unset makes every
    preview call behave consistently (build fresh from the rolled-back
    model, then unconditionally discard), and means the real execute
    handler always runs once more - harmless here - when the user clicks
    OK.
    """

    def notify(self, args):
        try:
            inputs = args.command.commandInputs
            body = _get_selected_body(inputs)
            edge = _get_selected_edge(inputs)
            if body is None or edge is None or not _edge_belongs_to_body(body, edge):
                return

            angle_input = adsk.core.AngleValueCommandInput.cast(inputs.itemById(ANGLE_VALUE_ID))
            _rotate_and_stretch(body, edge, angle_input.value)
        except ValueError:
            # Invalid intermediate state while the user is still adjusting inputs.
            pass
        except RuntimeError:
            # Fusion API errors (e.g. an unsatisfiable offset) while previewing.
            pass
        except Exception:
            _log_error('Preview failed')


class RotateAndStretchInputChangedHandler(adsk.core.InputChangedEventHandler):
    """Updates the angle manipulator, and automatically moves keyboard/
    selection focus from the Body input to the Edge input as soon as a
    body has just been selected (mirroring the built-in Rotate command's
    step-by-step selection flow)."""

    def notify(self, args):
        try:
            inputs = args.inputs
            _update_angle_manipulator(inputs)

            changed_input = args.input
            if changed_input.id == BODY_SELECT_ID:
                body_input = adsk.core.SelectionCommandInput.cast(changed_input)
                edge_input = inputs.itemById(EDGE_SELECT_ID)
                if body_input.selectionCount > 0 and edge_input.selectionCount == 0:
                    edge_input.hasFocus = True
        except Exception:
            _log_error('Input changed handler failed')


class RotateAndStretchValidateInputsHandler(adsk.core.ValidateInputsEventHandler):
    def notify(self, args):
        try:
            inputs = args.inputs
            body = _get_selected_body(inputs)
            edge = _get_selected_edge(inputs)
            args.areInputsValid = (
                body is not None and edge is not None and _edge_belongs_to_body(body, edge)
            )
        except Exception:
            args.areInputsValid = False


class RotateAndStretchDestroyHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        # No cleanup required; must not call adsk.terminate() here since
        # this is an Add-In command, not a one-shot Script.
        pass


class RotateAndStretchCommandCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        try:
            cmd = args.command
            inputs = cmd.commandInputs
            settings = _load_settings()

            body_input = inputs.addSelectionInput(
                BODY_SELECT_ID, 'Body', 'Select a rectangular box body')
            body_input.addSelectionFilter('SolidBodies')
            body_input.setSelectionLimits(1, 1)

            edge_input = inputs.addSelectionInput(
                EDGE_SELECT_ID, 'Rotation Axis Edge', 'Select an edge of the body to rotate about')
            edge_input.addSelectionFilter('LinearEdges')
            edge_input.setSelectionLimits(1, 1)

            angle_input = inputs.addAngleValueCommandInput(
                ANGLE_VALUE_ID, 'Angle',
                adsk.core.ValueInput.createByReal(math.radians(settings['angle_degrees'])))
            angle_input.isEnabled = False

            on_execute = RotateAndStretchExecuteHandler()
            cmd.execute.add(on_execute)
            _handlers.append(on_execute)

            on_preview = RotateAndStretchExecutePreviewHandler()
            cmd.executePreview.add(on_preview)
            _handlers.append(on_preview)

            on_input_changed = RotateAndStretchInputChangedHandler()
            cmd.inputChanged.add(on_input_changed)
            _handlers.append(on_input_changed)

            on_validate = RotateAndStretchValidateInputsHandler()
            cmd.validateInputs.add(on_validate)
            _handlers.append(on_validate)

            on_destroy = RotateAndStretchDestroyHandler()
            cmd.destroy.add(on_destroy)
            _handlers.append(on_destroy)
        except Exception:
            _log_error('Failed to create Rotate & Stretch dialog')


def run(context):
    try:
        existing_cmd_def = ui.commandDefinitions.itemById(CMD_ID)
        if existing_cmd_def:
            existing_cmd_def.deleteMe()

        cmd_def = ui.commandDefinitions.addButtonDefinition(
            CMD_ID, CMD_NAME, CMD_DESCRIPTION, RESOURCE_FOLDER)

        on_created = RotateAndStretchCommandCreatedHandler()
        cmd_def.commandCreated.add(on_created)
        _handlers.append(on_created)

        workspace = ui.workspaces.itemById(WORKSPACE_ID)
        panel = workspace.toolbarPanels.itemById(PANEL_ID)
        if panel and not panel.controls.itemById(CMD_ID):
            panel.controls.addCommand(cmd_def)
    except Exception:
        _log_error('RotateAndStretch failed to start')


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
        _log_error('RotateAndStretch failed to stop cleanly')
