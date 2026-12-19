"""BoxBender - a Fusion Add-In that folds a box into a U shape.

The user selects a planar face of a rectangular box and a straight edge of
that face. The edge direction defines the "length" of the box. Two cut planes,
perpendicular to the edge, split the box into three parts: a middle part of
the requested width (centered on the edge) and two equal outer parts.

The two outer parts are then rotated "upwards" (towards the outward normal of
the selected face) by the requested angle (0 < angle < 90 degrees). The
rotation axis of each part is the line where its cut plane meets the selected
face. At 90 degrees the result would be a U shape with the selected face on
the inside.

To keep the top-view length unchanged, each outer part is first stretched at
its far end from length a to a / cos(angle), so that after the rotation the
selected-face end of the part projects to the same position as before.

Everything is created as normal timeline features (construction planes, split
body, offset face, move) and grouped into a single "Box Bender" group.
"""

import json
import math
import os
import traceback

import adsk.core
import adsk.fusion

app = adsk.core.Application.get()
ui = app.userInterface

CMD_ID = 'boxBenderCmd'
CMD_NAME = 'Box Bender'
CMD_DESCRIPTION = (
    'Split a box into three parts and fold the two outer parts upwards '
    'about the cut lines on the selected face.'
)

WORKSPACE_ID = 'FusionSolidEnvironment'
PANEL_ID = 'SolidModifyPanel'

ADDIN_DIR = os.path.dirname(os.path.abspath(__file__))
RESOURCE_FOLDER = os.path.join(ADDIN_DIR, 'resources', 'BoxBender')
SETTINGS_FILE = os.path.join(ADDIN_DIR, 'BoxBenderSettings.json')

FACE_SELECT_ID = 'faceSelect'
EDGE_SELECT_ID = 'edgeSelect'
WIDTH_SLIDER_ID = 'widthSlider'
ANGLE_SLIDER_ID = 'angleSlider'
TARGET_SELECT_ID = 'targetSelect'
COMPONENTS_CHECK_ID = 'newComponents'

DEFAULT_SETTINGS = {
    'width_cm': 2.0,
    'angle_degrees': 45.0,
    'new_components': False,
}

# Fusion API lengths are in cm.
EPS = 1e-5
GEOM_TOL = 1e-4
MAX_ANGLE = math.radians(90.0)
MAX_ANGLE_SLIDER = math.radians(89.9)
MIN_WIDTH = 0.01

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
        # A corrupt settings file must not prevent the dialog from opening.
        pass
    return settings


def _save_settings(settings):
    try:
        with open(SETTINGS_FILE, 'w', encoding='utf-8') as fh:
            json.dump(settings, fh, indent=2)
    except Exception:
        # Persisting last-used values is a convenience only.
        pass


# ---------------------------------------------------------------------------
# Small vector helpers (plain tuples)
# ---------------------------------------------------------------------------

def _p(point):
    return (point.x, point.y, point.z)


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _scale(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _length(a):
    return math.sqrt(_dot(a, a))


def _unit(a):
    n = _length(a)
    if n <= 1e-12:
        raise ValueError('Degenerate direction encountered.')
    return _scale(a, 1.0 / n)


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def _body_vertices(body):
    return [_p(v.geometry) for v in body.vertices]


def _centroid(body):
    verts = _body_vertices(body)
    return tuple(sum(v[i] for v in verts) / len(verts) for i in range(3))


def _body_center(body):
    bbox = body.boundingBox
    return tuple((_p(bbox.minPoint)[i] + _p(bbox.maxPoint)[i]) / 2.0 for i in range(3))


def _outward_normal(face, body_center):
    """Unit normal of *face*, oriented away from *body_center*."""
    point = face.pointOnFace
    success, normal = face.evaluator.getNormalAtPoint(point)
    if not success:
        raise ValueError('Could not evaluate the normal of a face on the body.')
    n = _unit(_p(normal))
    if _dot(n, _sub(_p(point), body_center)) < 0:
        n = _scale(n, -1.0)
    return n


def _edge_on_face(edge, face):
    face = face.nativeObject or face
    edge = edge.nativeObject or edge
    return any(f.entityToken == face.entityToken for f in edge.faces)


def _is_near_zero_or_one(value):
    return abs(value) < 1e-4 or abs(abs(value) - 1.0) < 1e-4


def _analyze(face, edge, width):
    """Validate the selection and gather all geometry needed for bending."""
    # Selections inside occurrences are assembly-context proxies; features and
    # entity tokens must work on the native objects in the component's space.
    context = face.assemblyContext
    to_world = context.transform2 if context else adsk.core.Matrix3D.create()
    face = face.nativeObject or face
    edge = edge.nativeObject or edge
    if not isinstance(face.geometry, adsk.core.Plane):
        raise ValueError('The selected face must be planar.')
    if not adsk.core.Line3D.cast(edge.geometry):
        raise ValueError('The selected edge must be a straight edge.')
    if not _edge_on_face(edge, face):
        raise ValueError('The selected edge must belong to the selected face.')

    body = face.body
    if body.faces.count != 6 or body.edges.count != 12:
        raise ValueError('The body must be a simple rectangular box (6 faces, 12 edges).')

    center = _body_center(body)
    n = _outward_normal(face, center)
    start = _p(edge.startVertex.geometry)
    end = _p(edge.endVertex.geometry)
    e = _unit(_sub(end, start))
    mid = _scale((start[0] + end[0], start[1] + end[1], start[2] + end[2]), 0.5)

    plus_face = None
    minus_face = None
    for f in body.faces:
        if not isinstance(f.geometry, adsk.core.Plane):
            raise ValueError('The body must only have flat faces.')
        nf = _outward_normal(f, center)
        if not (_is_near_zero_or_one(_dot(nf, n)) and _is_near_zero_or_one(_dot(nf, e))):
            raise ValueError('The body must be an orthogonal rectangular box.')
        de = _dot(nf, e)
        if de > 0.999:
            plus_face = f
        elif de < -0.999:
            minus_face = f
    if plus_face is None or minus_face is None:
        raise ValueError('Could not find the two end faces of the box along the selected edge.')

    box_length = _dot(_sub(_p(plus_face.pointOnFace), _p(minus_face.pointOnFace)), e)
    if width <= EPS or width >= box_length - EPS:
        raise ValueError(
            'The middle width must be larger than 0 and smaller than the box length '
            '({:.3f} cm).'.format(box_length))

    heights = [_dot(_sub(v, _p(face.pointOnFace)), n) for v in _body_vertices(body)]

    return {
        'body': body,
        'component': body.parentComponent,
        'to_world': to_world,
        'n': n,
        'e': e,
        'mid': mid,
        'hinge_dir': _cross(e, n),
        'face_point': _p(face.pointOnFace),
        'plus_face': plus_face,
        'minus_face': minus_face,
        'length': box_length,
        'thickness': max(heights) - min(heights),
        'width': width,
    }


def _x(ctx, point):
    """Coordinate of *point* along the edge direction, 0 at the box center."""
    return _dot(_sub(point, ctx['mid']), ctx['e'])


def _get_parts(ctx, pre_tokens):
    """Bodies resulting from the original body, sorted along the edge."""
    comp = ctx['component']
    parts = [b for b in comp.bRepBodies if b.entityToken not in pre_tokens]
    parts.sort(key=lambda b: _x(ctx, _centroid(b)))
    return parts


# ---------------------------------------------------------------------------
# Feature builders
# ---------------------------------------------------------------------------

def _make_cut_plane(ctx, end_face, target_x):
    """Construction plane perpendicular to the edge at coordinate *target_x*,
    created as an offset of *end_face* (sign verified, flipped if needed)."""
    planes = ctx['component'].constructionPlanes
    distance = (ctx['length'] - ctx['width']) / 2.0
    for offset in (-distance, distance):
        plane_input = planes.createInput()
        plane_input.setByOffset(end_face, adsk.core.ValueInput.createByReal(offset))
        plane = planes.add(plane_input)
        x = _x(ctx, _p(plane.geometry.origin))
        if abs(x - target_x) < GEOM_TOL:
            try:
                plane.isLightBulbOn = False
            except Exception:
                pass
            return plane
        plane.deleteMe()
    raise ValueError('Could not create the cut planes.')


def _split_at(ctx, pre_tokens, plane, cut_x):
    target = None
    ranges = []
    for part in _get_parts(ctx, pre_tokens):
        xs = [_x(ctx, v) for v in _body_vertices(part)]
        ranges.append('[{:.4f}, {:.4f}]'.format(min(xs), max(xs)))
        if min(xs) < cut_x - GEOM_TOL and max(xs) > cut_x + GEOM_TOL:
            target = part
            break
    if target is None:
        raise ValueError(
            'Could not find a body to split at the cut plane (x = {:.4f}). '
            'Body ranges along the edge: {}.'.format(cut_x, ', '.join(ranges) or 'none'))
    splits = ctx['component'].features.splitBodyFeatures
    split_input = splits.createInput(target, plane, True)
    return splits.add(split_input)


def _stretch_part(ctx, pre_tokens, side, theta):
    """Change the length of the outer part on *side* (+1/-1) at its far end so
    that, after rotating, its farthest point projects exactly onto the
    original end of the box.

    The hinge is on the selected face. After rotating by theta, the lower
    outer corner (a distance t = thickness below the face) reaches
    a' * cos(theta) + t * sin(theta) from the hinge, which must equal the
    original length a. So a' = (a - t * sin(theta)) / cos(theta), which can be
    shorter or longer than a."""
    a = (ctx['length'] - ctx['width']) / 2.0
    new_length = (a - ctx['thickness'] * math.sin(theta)) / math.cos(theta)
    if new_length <= EPS:
        raise ValueError(
            'The outer parts are too short for this angle: after rotating, the '
            'part thickness alone would exceed their length.')
    delta = new_length - a
    if abs(delta) < EPS:
        return None
    parts = _get_parts(ctx, pre_tokens)
    part = parts[-1] if side > 0 else parts[0]
    center = _body_center(part)
    direction = _scale(ctx['e'], side)
    far_face = None
    for f in part.faces:
        if _dot(_outward_normal(f, center), direction) > 0.999:
            far_face = f
            break
    if far_face is None:
        raise ValueError('Could not find the far end face of an outer part.')

    expected = ctx['width'] / 2.0 + new_length
    offsets = ctx['component'].features.offsetFacesFeatures
    feature = None
    for distance in (delta, -delta):
        offset_input = offsets.createInput(
            [far_face], adsk.core.ValueInput.createByReal(distance))
        feature = offsets.add(offset_input)
        parts = _get_parts(ctx, pre_tokens)
        part = parts[-1] if side > 0 else parts[0]
        extent = max(side * _x(ctx, v) for v in _body_vertices(part))
        if abs(extent - expected) < GEOM_TOL:
            return feature
        feature.deleteMe()
        # The deleted feature invalidates the face reference; look it up again.
        parts = _get_parts(ctx, pre_tokens)
        part = parts[-1] if side > 0 else parts[0]
        center = _body_center(part)
        far_face = next(f for f in part.faces
                        if _dot(_outward_normal(f, center), direction) > 0.999)
    raise ValueError('Could not stretch an outer part.')


def _height(ctx, part):
    return _dot(_sub(_centroid(part), ctx['face_point']), ctx['n'])


def _rotate_part_up(ctx, pre_tokens, side, theta):
    """Rotate the outer part on *side* about the line where its cut plane
    meets the selected face, so that it moves towards the face normal.

    A free-move transform is used instead of an edge-based rotation because
    edge axes are rejected for bodies inside components."""
    parts = _get_parts(ctx, pre_tokens)
    part = parts[-1] if side > 0 else parts[0]
    height_before = _height(ctx, part)

    # (e x n) x e = n, so a positive rotation about e x n lifts points at +e.
    pivot = tuple(ctx['mid'][i] + ctx['e'][i] * side * ctx['width'] / 2.0 for i in range(3))
    # The move transform is expressed in world space, the geometry in
    # component space.
    pivot_world = adsk.core.Point3D.create(*pivot)
    pivot_world.transformBy(ctx['to_world'])
    axis_world = adsk.core.Vector3D.create(*ctx['hinge_dir'])
    axis_world.transformBy(ctx['to_world'])
    matrix = adsk.core.Matrix3D.create()
    matrix.setToRotation(side * theta, axis_world, pivot_world)

    bodies = adsk.core.ObjectCollection.create()
    bodies.add(part)
    moves = ctx['component'].features.moveFeatures
    move_input = moves.createInput2(bodies)
    move_input.defineAsFreeMove(matrix)
    feature = moves.add(move_input)

    parts = _get_parts(ctx, pre_tokens)
    part = parts[-1] if side > 0 else parts[0]
    if _height(ctx, part) <= height_before:
        raise ValueError('Could not rotate an outer part upwards.')
    return feature


def _angle_for_height(a, t, height):
    """Angle at which the outer top corner of a folded part reaches *height*
    above the selected face.

    With the hinge at the origin, the outer part spans a' along the part and t
    below the face. After rotating by theta and stretching to a' =
    (a - t sin(theta)) / cos(theta), the outer top corner is at height
    a' sin(theta) = (a - t sin(theta)) tan(theta). The first angle where this
    reaches *height* is returned."""
    if height <= EPS:
        return 0.0

    limit = MAX_ANGLE - EPS
    if t > a:
        limit = min(limit, math.asin(max(0.0, min(1.0, (a - EPS) / t))))

    def reach(theta):
        return (a - t * math.sin(theta)) * math.tan(theta)

    steps = 720
    previous = 0.0
    for i in range(1, steps + 1):
        current = limit * i / steps
        if reach(current) >= height:
            low, high = previous, current
            for _ in range(60):
                mid = (low + high) / 2.0
                if reach(mid) >= height:
                    high = mid
                else:
                    low = mid
            return high
        previous = current
    raise ValueError('The target face is too high to be reached by the folded parts.')


def _angle_for_target(face, edge, width, target):
    """Angle that makes the outer top edge of the folded parts touch the plane
    of *target*, a face parallel to the selected face and above it."""
    ctx = _analyze(face, edge, width)
    to_world = ctx['to_world']

    normal_world = adsk.core.Vector3D.create(*ctx['n'])
    normal_world.transformBy(to_world)
    normal_world.normalize()
    origin_world = adsk.core.Point3D.create(*ctx['face_point'])
    origin_world.transformBy(to_world)

    success, target_normal = target.evaluator.getNormalAtPoint(target.pointOnFace)
    if not success:
        raise ValueError('Could not evaluate the normal of the target face.')
    target_normal.normalize()
    if abs(normal_world.dotProduct(target_normal)) < 1.0 - 1e-4:
        raise ValueError('The target face must be parallel to the selected face.')

    height = origin_world.vectorTo(target.pointOnFace).dotProduct(normal_world)
    if height < -GEOM_TOL:
        raise ValueError('The target face must be above the selected face.')

    a = (ctx['length'] - ctx['width']) / 2.0
    return _angle_for_height(a, ctx['thickness'], height)


def _move_parts_to_new_components(ctx, pre_tokens):
    """Move each of the three resulting bodies into its own new component."""
    for part in _get_parts(ctx, pre_tokens):
        name = part.name
        moved = part.createComponent()
        if moved is None:
            raise ValueError('Could not create a component for body "{}".'.format(name))
        moved.parentComponent.name = name


def _bend_box(face, edge, width, theta, group=True, new_components=False):
    """Split the box of *face* into three parts and fold the outer ones,
    optionally moving each part into its own new component.
    The timeline group is skipped for previews, which are discarded."""
    if not (0.0 <= theta < MAX_ANGLE - EPS):
        raise ValueError('The angle must be at least 0 and less than 90 degrees.')

    ctx = _analyze(face, edge, width)
    body = ctx['body']
    comp = ctx['component']
    half = width / 2.0
    pre_tokens = set(b.entityToken for b in comp.bRepBodies
                     if b.entityToken != body.entityToken)

    plane_plus = _make_cut_plane(ctx, ctx['plus_face'], half)
    plane_minus = _make_cut_plane(ctx, ctx['minus_face'], -half)
    first_feature = plane_plus
    _split_at(ctx, pre_tokens, plane_plus, half)
    last_feature = _split_at(ctx, pre_tokens, plane_minus, -half)

    if len(_get_parts(ctx, pre_tokens)) != 3:
        raise ValueError('Splitting the body did not produce three parts.')

    for side in (1, -1):
        feature = _stretch_part(ctx, pre_tokens, side, theta)
        if feature:
            last_feature = feature
    if theta > EPS:
        for side in (1, -1):
            last_feature = _rotate_part_up(ctx, pre_tokens, side, theta)

    design = adsk.fusion.Design.cast(comp.parentDesign)
    last_index = last_feature.timelineObject.index
    if new_components:
        _move_parts_to_new_components(ctx, pre_tokens)
        if design:
            last_index = design.timeline.markerPosition - 1

    if not group:
        return

    # Cosmetic and best-effort: failing to group must not hide the result.
    try:
        if design:
            group = design.timeline.timelineGroups.add(
                first_feature.timelineObject.index, last_index)
            if group:
                group.name = 'Box Bender'
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Command input helpers
# ---------------------------------------------------------------------------

def _get_selected_face(inputs):
    face_input = inputs.itemById(FACE_SELECT_ID)
    if face_input.selectionCount == 0:
        return None
    return adsk.fusion.BRepFace.cast(face_input.selection(0).entity)


def _get_selected_edge(inputs):
    edge_input = inputs.itemById(EDGE_SELECT_ID)
    if edge_input.selectionCount == 0:
        return None
    return adsk.fusion.BRepEdge.cast(edge_input.selection(0).entity)


def _get_target_face(inputs):
    target_input = inputs.itemById(TARGET_SELECT_ID)
    if target_input.selectionCount == 0:
        return None
    return adsk.fusion.BRepFace.cast(target_input.selection(0).entity)


def _wants_new_components(inputs):
    return adsk.core.BoolValueCommandInput.cast(inputs.itemById(COMPONENTS_CHECK_ID)).value


def _read_inputs(inputs):
    """Returns (face, edge, width, angle) or None if face or edge are missing.
    With a target face selected the angle is calculated from it, which can
    raise ValueError."""
    face = _get_selected_face(inputs)
    edge = _get_selected_edge(inputs)
    if face is None or edge is None:
        return None
    width = adsk.core.FloatSliderCommandInput.cast(inputs.itemById(WIDTH_SLIDER_ID)).valueOne
    target = _get_target_face(inputs)
    if target is not None:
        angle = _angle_for_target(face, edge, width, target)
    else:
        angle = adsk.core.FloatSliderCommandInput.cast(inputs.itemById(ANGLE_SLIDER_ID)).valueOne
    return face, edge, width, angle

# ---------------------------------------------------------------------------
# Event handlers
# ---------------------------------------------------------------------------

class BoxBenderExecuteHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        try:
            try:
                values = _read_inputs(args.command.commandInputs)
                if values is None:
                    ui.messageBox('Select a face and an edge of that face, and enter valid values.')
                    return
                face, edge, width, theta = values
                new_components = _wants_new_components(args.command.commandInputs)
                _bend_box(face, edge, width, theta, new_components=new_components)
            except (ValueError, RuntimeError) as e:
                try:
                    args.executeFailed = True
                except Exception:
                    pass
                ui.messageBox('Could not bend the box:\n{}'.format(e))
                return
            _save_settings({
                'width_cm': width,
                'angle_degrees': math.degrees(theta),
                'new_components': new_components,
            })
        except Exception:
            _log_error('Execute failed')


class BoxBenderExecutePreviewHandler(adsk.core.CommandEventHandler):
    """Builds a live preview of the result.

    Deliberately does not set args.isValidResult = True: the result consists
    of many dependent timeline features, so every preview is built fresh on
    the rolled-back model and then discarded; the execute handler rebuilds
    it once when the user clicks OK.
    """

    def notify(self, args):
        try:
            values = _read_inputs(args.command.commandInputs)
            if values is None:
                return
            face, edge, width, theta = values
            _sync_sliders(args.command.commandInputs, face, edge, theta)
            _bend_box(face, edge, width, theta, group=False,
                      new_components=_wants_new_components(args.command.commandInputs))
        except (ValueError, RuntimeError):
            # Invalid intermediate state while the user is still adjusting inputs.
            pass
        except Exception:
            _log_error('Preview failed')

def _sync_sliders(inputs, face, edge, angle):
    """Fit the width slider to the box length and show the angle calculated
    from the target face.

    This runs from the preview handler: the face and edge selections only
    resolve to valid entities there, after Fusion has rolled back the previous
    preview. Inside inputChanged they come back empty."""
    length = _analyze(face, edge, 2 * EPS)['length']
    width_slider = adsk.core.FloatSliderCommandInput.cast(inputs.itemById(WIDTH_SLIDER_ID))
    maximum = length - 2 * EPS
    if abs(width_slider.maximumValue - maximum) > GEOM_TOL:
        width_slider.maximumValue = maximum
        width_slider.valueOne = min(width_slider.valueOne, maximum)

    if _get_target_face(inputs) is not None:
        angle_slider = adsk.core.FloatSliderCommandInput.cast(inputs.itemById(ANGLE_SLIDER_ID))
        angle_slider.valueOne = min(max(angle, angle_slider.minimumValue),
                                    angle_slider.maximumValue)

class BoxBenderInputChangedHandler(adsk.core.InputChangedEventHandler):
    def notify(self, args):
        try:
            inputs = args.inputs
            changed = args.input

            if changed.id == TARGET_SELECT_ID:
                angle_slider = adsk.core.FloatSliderCommandInput.cast(
                    inputs.itemById(ANGLE_SLIDER_ID))
                angle_slider.isEnabled = inputs.itemById(TARGET_SELECT_ID).selectionCount == 0

            if changed.id == EDGE_SELECT_ID:
                target_input = adsk.core.SelectionCommandInput.cast(
                    inputs.itemById(TARGET_SELECT_ID))
                if (inputs.itemById(EDGE_SELECT_ID).selectionCount > 0
                        and target_input.selectionCount == 0):
                    target_input.hasFocus = True

            if changed.id == FACE_SELECT_ID:
                face = _get_selected_face(inputs)
                edge_input = adsk.core.SelectionCommandInput.cast(inputs.itemById(EDGE_SELECT_ID))
                edge = _get_selected_edge(inputs)
                if edge is not None and (face is None or not _edge_on_face(edge, face)):
                    edge_input.clearSelection()
                if face is not None and edge_input.selectionCount == 0:
                    edge_input.hasFocus = True
        except Exception:
            _log_error('Input changed handler failed')

class BoxBenderValidateInputsHandler(adsk.core.ValidateInputsEventHandler):
    """Cheap checks only: this runs on every input change and, if it reports
    invalid, Fusion skips the preview. Geometry checks happen in the preview
    and execute handlers."""

    def notify(self, args):
        try:
            inputs = args.inputs
            width = adsk.core.FloatSliderCommandInput.cast(inputs.itemById(WIDTH_SLIDER_ID)).valueOne
            angle = adsk.core.FloatSliderCommandInput.cast(inputs.itemById(ANGLE_SLIDER_ID)).valueOne
            has_target = inputs.itemById(TARGET_SELECT_ID).selectionCount == 1
            args.areInputsValid = (
                inputs.itemById(FACE_SELECT_ID).selectionCount == 1
                and inputs.itemById(EDGE_SELECT_ID).selectionCount == 1
                and width > EPS
                and (has_target or 0.0 <= angle < MAX_ANGLE - EPS)
            )
        except Exception:
            args.areInputsValid = False

class BoxBenderDestroyHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        # Must not call adsk.terminate(): this is an Add-In command.
        pass


class BoxBenderCommandCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        try:
            cmd = args.command
            inputs = cmd.commandInputs
            settings = _load_settings()

            face_input = inputs.addSelectionInput(
                FACE_SELECT_ID, 'Face', 'Select a planar face of the box')
            face_input.addSelectionFilter('PlanarFaces')
            face_input.setSelectionLimits(1, 1)

            edge_input = inputs.addSelectionInput(
                EDGE_SELECT_ID, 'Edge', 'Select an edge along the face')
            edge_input.addSelectionFilter('LinearEdges')
            edge_input.setSelectionLimits(1, 1)

            length_units = app.activeProduct.unitsManager.defaultLengthUnits
            width_slider = inputs.addFloatSliderCommandInput(
                WIDTH_SLIDER_ID, 'Middle width', length_units,
                MIN_WIDTH, max(settings['width_cm'] * 2, 10.0))
            width_slider.valueOne = settings['width_cm']

            angle_slider = inputs.addFloatSliderCommandInput(
                ANGLE_SLIDER_ID, 'Angle (0 - <90)', 'deg', 0.0, MAX_ANGLE_SLIDER)
            angle_slider.valueOne = math.radians(settings['angle_degrees'])

            target_input = inputs.addSelectionInput(
                TARGET_SELECT_ID, 'Target face (optional)',
                'Select a parallel face above the selected face; the angle is calculated '
                'so the outer top edge of the folded parts touches it')
            target_input.addSelectionFilter('PlanarFaces')
            target_input.setSelectionLimits(0, 1)

            inputs.addBoolValueInput(
                COMPONENTS_CHECK_ID, 'Create new components', True, '',
                bool(settings['new_components']))

            for event, handler in (
                (cmd.execute, BoxBenderExecuteHandler()),
                (cmd.executePreview, BoxBenderExecutePreviewHandler()),
                (cmd.inputChanged, BoxBenderInputChangedHandler()),
                (cmd.validateInputs, BoxBenderValidateInputsHandler()),
                (cmd.destroy, BoxBenderDestroyHandler()),
            ):
                event.add(handler)
                _handlers.append(handler)
        except Exception:
            _log_error('Failed to create Box Bender dialog')


def run(context):
    try:
        existing_cmd_def = ui.commandDefinitions.itemById(CMD_ID)
        if existing_cmd_def:
            existing_cmd_def.deleteMe()

        cmd_def = ui.commandDefinitions.addButtonDefinition(
            CMD_ID, CMD_NAME, CMD_DESCRIPTION, RESOURCE_FOLDER)

        on_created = BoxBenderCommandCreatedHandler()
        cmd_def.commandCreated.add(on_created)
        _handlers.append(on_created)

        workspace = ui.workspaces.itemById(WORKSPACE_ID)
        panel = workspace.toolbarPanels.itemById(PANEL_ID)
        if panel and not panel.controls.itemById(CMD_ID):
            panel.controls.addCommand(cmd_def)
    except Exception:
        _log_error('BoxBender failed to start')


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
        _log_error('BoxBender failed to stop cleanly')
