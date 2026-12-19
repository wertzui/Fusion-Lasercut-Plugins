"""SlotCutter add-in for Autodesk Fusion.

Lets the user create a rounded-slot cutout in an existing solid body by:
  1. Selecting a planar face.
  2. Selecting a straight edge adjacent to (bordering) that face.
  3. Adjusting the slot's width, height, offset from the center of the
     edge, and a fillet radius.

Resulting shape
----------------
Conceptually the cutout tool is built from two shapes that are combined
and then cut from the selected body:
  * A box whose width/height lie in the plane of the selected face, whose
    top-front edge coincides with the selected edge, and whose depth runs
    all the way through the body (perpendicular to the face).
  * A cylinder, with diameter equal to the box's width, standing on the
    same axis as the box's depth. Its axis passes through the middle of
    the box's front-bottom edge, so it rounds off the bottom of the box.

This add-in builds that same combined shape as two separate cuts: a plain
rectangular sketch profile (the box) and a plain circular sketch profile
(the cylinder's cross-section), each independently extruded as a
one-sided, "through all" cut going into the body. This is mathematically
identical to building the box and cylinder as separate solids, unioning
them, and cutting the union out of the body, but it is far more robust: it
does not require measuring the body's thickness, and - because each sketch
contains exactly one simple, unambiguous closed profile - it avoids the
fragility of trying to build a single compound "rectangle + arc" profile
and then having to pick the correct one out of several candidate profiles
Fusion may report for that sketch.

Because the cylinder has the same radius as half of the box's width, it is
tangent to the box's sides, so the only sharp corners left after the cut
are where the box's two straight sides meet the face that is adjacent to
the selected edge (i.e. the "top-left" and "top-right" edges of the box,
using the naming convention where an edge is named by the two dimensions
at their extreme value; here both are at the "top" of the box, i.e. flush
with the selected edge, and vary along the box's depth). Those two edges
are located and filleted with the given radius.

Author: SlotCutter add-in
"""

import adsk.core
import adsk.fusion
import json
import math
import os
import traceback

_app = None
_ui = None

# Keep references to event handlers so they are not garbage collected while
# the command is active.
_handlers = []

CMD_ID = 'SlotCutterPluginCreateSlotCmd'
CMD_NAME = 'Create Slot Cutout'
CMD_DESCRIPTION = (
    'Create a rounded-slot cutout in a body from a face and an adjacent edge.'
)
PANEL_ID_CANDIDATES = ['SolidModifyPanel', 'SolidCreatePanel']
WORKSPACE_ID = 'FusionSolidEnvironment'
RESOURCE_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'resources')

_SETTINGS_FILE_NAME = 'SlotCutterSettings.json'

# Defaults (stored internally in cm, Fusion's internal length unit).
_DEFAULT_SETTINGS = {
    'width': 3.0,          # 30 mm
    'height': 5.0,         # 50 mm
    'offset': 0.0,         # 0 mm
    'filletRadius': 1.0,   # 10 mm
}


def _log_error(context_message):
    if _ui:
        _ui.messageBox('{}:\n{}'.format(context_message, traceback.format_exc()))


def _settings_file_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), _SETTINGS_FILE_NAME)


def _load_settings():
    settings = dict(_DEFAULT_SETTINGS)
    try:
        with open(_settings_file_path(), 'r') as settings_file:
            saved = json.load(settings_file)
        for key in _DEFAULT_SETTINGS:
            value = saved.get(key)
            if isinstance(value, (int, float)):
                settings[key] = float(value)
    except Exception:
        pass
    return settings


def _save_settings(settings):
    try:
        with open(_settings_file_path(), 'w') as settings_file:
            json.dump(settings, settings_file)
    except Exception:
        pass


def _offset_point(base_point, direction_vector, distance):
    """Return a new Point3D offset from base_point along direction_vector by distance."""
    point = base_point.copy()
    vec = direction_vector.copy()
    vec.scaleBy(distance)
    point.translateBy(vec)
    return point


def _get_selected_face(inputs):
    face_input = inputs.itemById('faceSelect')
    if face_input.selectionCount == 0:
        return None
    return adsk.fusion.BRepFace.cast(face_input.selection(0).entity)


def _get_selected_edge(inputs):
    edge_input = inputs.itemById('edgeSelect')
    if edge_input.selectionCount == 0:
        return None
    return adsk.fusion.BRepEdge.cast(edge_input.selection(0).entity)


def _edge_touches_face(edge, face):
    for face_edge in face.edges:
        if face_edge == edge:
            return True
    return False


def _compute_slot_geometry(face, edge, width, height, offset):
    """Compute the world-space points/vectors needed to build the rounded
    slot profile.

    Raises ValueError if the edge isn't linear, the face normal can't be
    evaluated, or the slot (width/offset) doesn't fit within the length of
    the selected edge.
    """
    line = adsk.core.Line3D.cast(edge.geometry)
    if not line:
        raise ValueError('The selected edge must be a straight (linear) edge.')

    start_point = line.startPoint
    end_point = line.endPoint
    edge_vec = start_point.vectorTo(end_point)
    edge_length = edge_vec.length
    if edge_length <= 1e-7:
        raise ValueError('The selected edge is degenerate.')
    edge_vec.normalize()

    mid_point = adsk.core.Point3D.create(
        (start_point.x + end_point.x) / 2.0,
        (start_point.y + end_point.y) / 2.0,
        (start_point.z + end_point.z) / 2.0,
    )

    evaluator = face.evaluator
    (success, normal) = evaluator.getNormalAtPoint(mid_point)
    if not success:
        (success, param) = evaluator.getParameterAtPoint(face.pointOnFace)
        if not success:
            raise ValueError('Could not evaluate the normal of the selected face.')
        (success, normal) = evaluator.getNormalAtParameter(param)
        if not success:
            raise ValueError('Could not evaluate the normal of the selected face.')

    # "down" direction: perpendicular to the edge, lying in the face plane,
    # pointing from the edge into the interior of the face. This is the
    # direction the box's "height" is measured along.
    down_vec = edge_vec.crossProduct(normal)
    if down_vec.length <= 1e-7:
        raise ValueError('Could not determine a direction into the face.')
    down_vec.normalize()

    interior_point = face.pointOnFace
    to_interior = mid_point.vectorTo(interior_point)
    if down_vec.dotProduct(to_interior) < 0:
        down_vec.scaleBy(-1.0)

    center = _offset_point(mid_point, edge_vec, offset)

    half_width = width / 2.0

    top_left = _offset_point(center, edge_vec, -half_width)
    top_right = _offset_point(center, edge_vec, half_width)
    bottom_left = _offset_point(top_left, down_vec, height)
    bottom_right = _offset_point(top_right, down_vec, height)
    circle_center = _offset_point(center, down_vec, height)

    # The slot's top edge (top_left to top_right) must fit within the
    # length of the selected edge.
    start_param = edge_length / 2.0 + offset - half_width
    end_param = edge_length / 2.0 + offset + half_width
    tol = 1e-6
    if start_param < -tol or end_param > edge_length + tol:
        raise ValueError(
            'The slot (Width and Offset) must fit within the length of the '
            'selected edge. Reduce Width/Offset.')

    return {
        'top_left': top_left,
        'top_right': top_right,
        'bottom_left': bottom_left,
        'bottom_right': bottom_right,
        'circle_center': circle_center,
        'normal': normal,
    }


def _find_channel_edge(body, target_point, normal_vec, point_tol=1e-5, alignment_tol=0.5):
    """Find the straight edge of body that starts at target_point and runs
    into the body along normal_vec (either direction). This is the "newly
    created" edge where the cutout's straight side wall meets the face
    that is adjacent to the selected edge."""
    best_edge = None
    best_score = alignment_tol
    for candidate_edge in body.edges:
        line = adsk.core.Line3D.cast(candidate_edge.geometry)
        if not line:
            continue
        start = line.startPoint
        end = line.endPoint
        if start.distanceTo(target_point) <= point_tol:
            far_point = end
        elif end.distanceTo(target_point) <= point_tol:
            far_point = start
        else:
            continue

        direction = target_point.vectorTo(far_point)
        if direction.length <= 1e-9:
            continue
        direction.normalize()
        score = abs(direction.dotProduct(normal_vec))
        if score > best_score:
            best_score = score
            best_edge = candidate_edge
    return best_edge


def _create_cutout(face, edge, values):
    """Build the sketch profiles, cut them through the body, and fillet the
    two newly-created straight edges. Raises ValueError with a
    user-friendly message on invalid input.

    The combined "rectangle + rounded bottom" shape is built as two
    separate, simple sketches (a plain rectangle and a plain circle) that
    are each cut through the body independently, rather than as a single
    compound sketch profile (rectangle + arc). Each of those two sketches
    contains exactly one *intentional* closed profile, which avoids the
    fragility of a single compound sketch with an arc, which can produce
    extra/self-intersecting candidate profiles depending on how the arc is
    interpreted (this previously caused the wrong, triangular/V-shaped
    region to be cut).

    However, because each sketch is created directly on the selected face
    (via component.sketches.add(face)), Fusion always adds that face's own
    outer boundary as an *additional* profile alongside whatever is drawn
    (this is documented Fusion API behavior, not a bug) - so even a sketch
    containing just one simple rectangle or circle can report two
    candidate profiles: the small shape actually wanted, and the much
    larger "rest of the face" region. The relative order of these two
    profiles in sketch.profiles is not guaranteed to be stable across
    different Width/Height values, so a fixed index (e.g. always item(0)
    or always item(1)) picks the wrong one for some combinations - either
    cutting the wrong, huge region, or (if that profile doesn't overlap
    the body as expected) effectively cutting nothing. Picking by
    smallest area is *also* unreliable once the intended cutout is no
    longer smaller than the remaining face area (e.g. a very large
    cutout) - it would then wrongly pick the "rest of the face" region
    instead.

    The reliable fix used here - the same technique used by Autodesk's own
    published "Dado-Rabbet" sample add-in for this exact kind of
    face-hosted-sketch profile ambiguity - is to pick the profile whose
    *area* matches the shape's known, independently-computed expected area
    (width * height for the rectangle, pi * radius^2 for the circle)
    within a tight tolerance. This is a size-independent, absolute check
    (not a relative "smallest" or "matches these curve objects" check), so
    it keeps working correctly regardless of how large the cutout is
    relative to the rest of the face.
    """
    width, height, offset, fillet_radius = values

    if width <= 1e-7:
        raise ValueError('Width must be greater than zero.')
    if height <= 1e-7:
        raise ValueError('Height must be greater than zero.')
    if fillet_radius < 0:
        raise ValueError('Fillet radius cannot be negative.')

    # Faces/edges picked inside a component occurrence are proxies whose
    # geometry is in assembly (root) space, while sketches, features and
    # modelToSketchSpace work in the owning component's own space. Using
    # the native objects keeps all coordinates in that component space, so
    # the sketch lands on the face even if the occurrence is moved.
    face = face.nativeObject or face
    edge = edge.nativeObject or edge

    geo = _compute_slot_geometry(face, edge, width, height, offset)
    radius = width / 2.0

    body = face.body
    component = body.parentComponent

    extrudes = component.features.extrudeFeatures

    def _cut_profile(profile):
        extrude_input = extrudes.createInput(profile, adsk.fusion.FeatureOperations.CutFeatureOperation)
        extrude_input.participantBodies = [body]
        # Through-all, cutting into the body: the profile sits exactly on
        # the face, so material only needs to be removed on the side going
        # into the body (opposite of the face's outward normal, i.e. the
        # sketch plane's negative direction). This avoids having to
        # measure/guess the body's thickness. (Two-sided through-all
        # extents are also unreliable via the API, so a single-sided
        # extent is used deliberately.)
        extrude_input.setOneSideExtent(
            adsk.fusion.ThroughAllExtentDefinition.create(),
            adsk.fusion.ExtentDirections.NegativeExtentDirection)
        return extrudes.add(extrude_input)

    def _profile_matching_area(sketch, expected_area):
        # Pick the profile whose area matches the known, independently
        # computed expected area within a small relative tolerance. See
        # the docstring above for why this (rather than "smallest area" or
        # matching curve identities) is the robust choice here.
        tolerance = max(expected_area * 1e-4, 1e-9)
        best_profile = None
        best_diff = tolerance
        for index in range(sketch.profiles.count):
            candidate = sketch.profiles.item(index)
            diff = abs(candidate.areaProperties().area - expected_area)
            if diff <= best_diff:
                best_diff = diff
                best_profile = candidate
        return best_profile

    # Both sketches are created on the original (not-yet-modified) face
    # before either cut is performed, so a stale face reference is never
    # used after the body has been changed by the first cut.

    # --- Rectangle: width x height, top side on the selected edge. ---
    rect_sketch = component.sketches.add(face)
    rect_sketch.name = 'Slot Cutout Sketch (Rectangle)'
    # The first timeline item created for this cutout, used below to group
    # everything this function creates into a single timeline entry.
    first_timeline_index = rect_sketch.timelineObject.index

    sp_top_left = rect_sketch.modelToSketchSpace(geo['top_left'])
    sp_top_right = rect_sketch.modelToSketchSpace(geo['top_right'])
    sp_bottom_left = rect_sketch.modelToSketchSpace(geo['bottom_left'])
    sp_bottom_right = rect_sketch.modelToSketchSpace(geo['bottom_right'])

    rect_lines = rect_sketch.sketchCurves.sketchLines
    top_line = rect_lines.addByTwoPoints(sp_top_left, sp_top_right)
    right_line = rect_lines.addByTwoPoints(top_line.endSketchPoint, sp_bottom_right)
    bottom_line = rect_lines.addByTwoPoints(right_line.endSketchPoint, sp_bottom_left)
    rect_lines.addByTwoPoints(bottom_line.endSketchPoint, top_line.startSketchPoint)

    # --- Circle: rounds off the bottom of the rectangle (radius = width/2,
    # centered on the rectangle's bottom edge, so it is tangent to both
    # side walls). ---
    circle_sketch = component.sketches.add(face)
    circle_sketch.name = 'Slot Cutout Sketch (Rounded Bottom)'

    sp_circle_center = circle_sketch.modelToSketchSpace(geo['circle_center'])
    circle_sketch.sketchCurves.sketchCircles.addByCenterRadius(sp_circle_center, radius)

    # Resolve BOTH profiles now, before either cut is performed. The
    # rectangle and circle sketches deliberately overlap (the circle's
    # upper half coincides with the rectangle's lower portion, since its
    # diameter equals the rectangle's width and it's centered on the
    # rectangle's bottom edge) - cutting one first changes the shared
    # face's boundary, which was found to make profile lookups for the
    # *other*, not-yet-cut sketch unreliable. Looking both profiles up
    # while the body is still in its original, unmodified state avoids
    # that entirely.
    rect_profile = _profile_matching_area(rect_sketch, width * height)
    if rect_profile is None:
        raise ValueError('Failed to build a valid closed profile for the cutout.')

    circle_profile = _profile_matching_area(circle_sketch, math.pi * radius * radius)
    if circle_profile is None:
        raise ValueError('Failed to build a valid circular profile for the cutout.')

    last_feature = _cut_profile(rect_profile)
    rect_sketch.isVisible = False

    last_feature = _cut_profile(circle_profile)
    circle_sketch.isVisible = False

    if fillet_radius > 1e-7:
        left_edge = _find_channel_edge(body, geo['top_left'], geo['normal'])
        right_edge = _find_channel_edge(body, geo['top_right'], geo['normal'])

        edge_collection = adsk.core.ObjectCollection.create()
        if left_edge:
            edge_collection.add(left_edge)
        if right_edge:
            edge_collection.add(right_edge)

        if edge_collection.count == 0:
            raise ValueError(
                'The cutout was created, but the edges to fillet could not '
                'be located. Try again with a different Fillet Radius.')

        fillets = component.features.filletFeatures
        fillet_input = fillets.createInput()
        fillet_input.edgeSetInputs.addConstantRadiusEdgeSet(
            edge_collection, adsk.core.ValueInput.createByReal(fillet_radius), False)
        last_feature = fillets.add(fillet_input)

    # Collapse everything this function created (both sketches, both cut
    # extrudes, and the fillet if any) into a single, named group in the
    # timeline, so the whole cutout appears/collapses as one entry instead
    # of several. This is purely cosmetic (grouping doesn't change what
    # was built) and is deliberately best-effort: if it fails for any
    # reason the cutout itself is still valid and complete, so a failure
    # here must not raise and undo/hide that.
    try:
        design = adsk.fusion.Design.cast(component.parentDesign)
        if design:
            last_timeline_index = last_feature.timelineObject.index
            group = design.timeline.timelineGroups.add(first_timeline_index, last_timeline_index)
            if group:
                group.name = 'Slot Cutout'
    except Exception:
        pass


class CommandCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def __init__(self):
        super().__init__()

    def notify(self, args):
        try:
            cmd = args.command
            inputs = cmd.commandInputs

            settings = _load_settings()

            face_input = inputs.addSelectionInput('faceSelect', 'Face', 'Select a planar face')
            face_input.addSelectionFilter('PlanarFaces')
            face_input.setSelectionLimits(1, 1)

            edge_input = inputs.addSelectionInput('edgeSelect', 'Edge', 'Select a straight edge adjacent to the face')
            edge_input.addSelectionFilter('LinearEdges')
            edge_input.setSelectionLimits(1, 1)

            inputs.addValueInput(
                'width', 'Width', 'mm',
                adsk.core.ValueInput.createByReal(settings['width']))
            inputs.addValueInput(
                'height', 'Height', 'mm',
                adsk.core.ValueInput.createByReal(settings['height']))
            inputs.addValueInput(
                'offset', 'Offset from Center', 'mm',
                adsk.core.ValueInput.createByReal(settings['offset']))
            inputs.addValueInput(
                'filletRadius', 'Fillet Radius', 'mm',
                adsk.core.ValueInput.createByReal(settings['filletRadius']))

            on_execute = CommandExecuteHandler()
            cmd.execute.add(on_execute)
            _handlers.append(on_execute)

            on_preview = CommandExecutePreviewHandler()
            cmd.executePreview.add(on_preview)
            _handlers.append(on_preview)

            on_input_changed = CommandInputChangedHandler()
            cmd.inputChanged.add(on_input_changed)
            _handlers.append(on_input_changed)

            on_validate = CommandValidateInputsHandler()
            cmd.validateInputs.add(on_validate)
            _handlers.append(on_validate)

            on_destroy = CommandDestroyHandler()
            cmd.destroy.add(on_destroy)
            _handlers.append(on_destroy)
        except Exception:
            _log_error('Failed to create command inputs')


class CommandInputChangedHandler(adsk.core.InputChangedEventHandler):
    """Advances keyboard/selection focus from one selection input to the
    next once its selection requirement is satisfied, so the user isn't
    left in "select a face" mode after already picking one - Fusion does
    not do this automatically for SelectionCommandInputs."""

    def __init__(self):
        super().__init__()

    def notify(self, args):
        try:
            changed_input = args.input
            inputs = args.inputs

            if changed_input.id == 'faceSelect':
                face_input = inputs.itemById('faceSelect')
                edge_input = inputs.itemById('edgeSelect')
                if face_input.selectionCount >= 1:
                    edge_input.hasFocus = True
        except Exception:
            _log_error('Input changed handler failed')


class CommandValidateInputsHandler(adsk.core.ValidateInputsEventHandler):
    """Gates the OK button.

    Deliberately keeps this check lightweight and does NOT re-derive
    geometry from the selected face/edge (e.g. via _edge_touches_face or
    _compute_slot_geometry). Both of those inspect the actual BRepFace's
    topology (its edges, its evaluator, a point on the face), and our own
    preview handler legitimately cuts through that exact face while
    building the live preview. While the preview's real (uncommitted)
    features are still in place - which was found to be the case whenever
    validateInputs runs - those same geometry queries return stale/wrong
    results for the now-modified face, which was incorrectly graying out
    the OK button precisely when the preview succeeded (and enabling it
    whenever the preview failed to update, since a failed preview leaves
    the face untouched). Checking only the UI-level selection state here
    (not the geometry it points to) avoids that dependency. The full
    geometry validation still happens - just in _create_cutout (called by
    both the preview and execute handlers), which already raises a
    friendly ValueError if the edge doesn't border the face or the slot
    doesn't fit; execute reports that to the user directly if OK is
    clicked in that state.
    """

    def __init__(self):
        super().__init__()

    def notify(self, args):
        try:
            inputs = args.inputs
            face_input = inputs.itemById('faceSelect')
            edge_input = inputs.itemById('edgeSelect')

            if face_input.selectionCount == 0 or edge_input.selectionCount == 0:
                args.areInputsValid = False
                return

            width = inputs.itemById('width').value
            height = inputs.itemById('height').value
            fillet_radius = inputs.itemById('filletRadius').value

            if width <= 1e-7 or height <= 1e-7 or fillet_radius < 0:
                args.areInputsValid = False
                return

            args.areInputsValid = True
        except Exception:
            _log_error('Validate inputs handler failed')
            args.areInputsValid = False


def _gather_input_values(inputs):
    width = inputs.itemById('width').value
    height = inputs.itemById('height').value
    offset = inputs.itemById('offset').value
    fillet_radius = inputs.itemById('filletRadius').value
    return (width, height, offset, fillet_radius)


class CommandExecutePreviewHandler(adsk.core.CommandEventHandler):
    """Builds a live visual preview of the cutout.

    Deliberately does NOT set args.isValidResult = True. That property
    tells Fusion the just-built preview features can be reused directly as
    the final result when OK is clicked, instead of rolling them back and
    rebuilding via the execute handler. Doing so was found to make every
    other preview update silently fail (and, since our cutout is built
    from several dependent features - two cut extrudes plus an optional
    fillet - "silently fail" means the *entire* result disappears, not
    just part of it): marking a preview valid appears to make Fusion take
    a different, apparently unreliable code path when discarding that
    preview's real timeline features before the next one is built,
    compared to a preview that was never marked valid. Leaving
    isValidResult unset makes every preview call behave the same way
    (build fresh, then unconditionally discard before the next one), and
    means the real execute handler always runs one more time - harmless
    here - when the user clicks OK.
    """

    def __init__(self):
        super().__init__()

    def notify(self, args):
        try:
            inputs = args.command.commandInputs
            face = _get_selected_face(inputs)
            edge = _get_selected_edge(inputs)
            if not face or not edge or not _edge_touches_face(edge, face):
                return

            values = _gather_input_values(inputs)
            _create_cutout(face, edge, values)
        except ValueError:
            # Invalid intermediate state while the user is still adjusting inputs.
            pass
        except RuntimeError:
            # Fusion API errors (e.g. an unsatisfiable fillet) while previewing.
            pass
        except Exception:
            _log_error('Preview failed')


class CommandExecuteHandler(adsk.core.CommandEventHandler):
    def __init__(self):
        super().__init__()

    def notify(self, args):
        try:
            inputs = args.command.commandInputs
            face = _get_selected_face(inputs)
            edge = _get_selected_edge(inputs)

            if not face or not edge:
                _ui.messageBox('Select a face and an adjacent edge.')
                return
            if not _edge_touches_face(edge, face):
                _ui.messageBox('The selected edge must be adjacent to (border) the selected face.')
                return

            values = _gather_input_values(inputs)
            _create_cutout(face, edge, values)

            width, height, offset, fillet_radius = values
            _save_settings({
                'width': width,
                'height': height,
                'offset': offset,
                'filletRadius': fillet_radius,
            })
        except ValueError as ve:
            _ui.messageBox(str(ve))
        except RuntimeError as re:
            _ui.messageBox('Could not create the cutout:\n{}'.format(re))
        except Exception:
            _log_error('Execute failed')


class CommandDestroyHandler(adsk.core.CommandEventHandler):
    """No-op destroy handler.

    Note: unlike a one-shot Script, a persistent Add-In must NOT call
    adsk.terminate() here - that call is only for terminating a Script's
    Python process. Calling it in an Add-In would break the add-in after
    the first time the command dialog is closed. Handlers are released in
    stop() instead.
    """

    def __init__(self):
        super().__init__()

    def notify(self, args):
        pass


def _find_target_panel(ui):
    workspace = ui.workspaces.itemById(WORKSPACE_ID)
    if not workspace:
        return None
    for panel_id in PANEL_ID_CANDIDATES:
        panel = workspace.toolbarPanels.itemById(panel_id)
        if panel:
            return panel
    return None


def run(context):
    global _app, _ui
    try:
        _app = adsk.core.Application.get()
        _ui = _app.userInterface

        existing_cmd_def = _ui.commandDefinitions.itemById(CMD_ID)
        if existing_cmd_def:
            existing_cmd_def.deleteMe()

        cmd_def = _ui.commandDefinitions.addButtonDefinition(
            CMD_ID, CMD_NAME, CMD_DESCRIPTION, RESOURCE_FOLDER)

        on_command_created = CommandCreatedHandler()
        cmd_def.commandCreated.add(on_command_created)
        _handlers.append(on_command_created)

        panel = _find_target_panel(_ui)
        if panel and not panel.controls.itemById(CMD_ID):
            panel.controls.addCommand(cmd_def)
    except Exception:
        _log_error('Failed to start SlotCutter add-in')


def stop(context):
    try:
        ui = _ui
        if not ui:
            return

        panel = _find_target_panel(ui)
        if panel:
            control = panel.controls.itemById(CMD_ID)
            if control:
                control.deleteMe()

        cmd_def = ui.commandDefinitions.itemById(CMD_ID)
        if cmd_def:
            cmd_def.deleteMe()

        _handlers.clear()
    except Exception:
        _log_error('Failed to stop SlotCutter add-in')
