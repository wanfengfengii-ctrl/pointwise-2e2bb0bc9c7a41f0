from service import ApiError
from sheet.bounds import contains_point


def is_int_pair(value):
    return isinstance(value, (list, tuple)) and len(value) == 2 and type(value[0]) is int and type(value[1]) is int


def stroke_cells(stroke):
    """Integer grid points covered by a horizontal/vertical straight stroke (endpoints included)."""
    start, end = stroke['start'], stroke['end']
    x1, y1 = start
    x2, y2 = end
    if x1 == x2 and y1 == y2:
        return {(x1, y1)}
    if x1 == x2:
        low, high = sorted((y1, y2))
        return {(x1, y) for y in range(low, high + 1)}
    if y1 == y2:
        low, high = sorted((x1, x2))
        return {(x, y1) for x in range(low, high + 1)}
    raise ApiError(422, 'diagonal_stroke_not_supported', stroke_ids=[stroke['stroke_id']])


def release_stroke_cells(strokes):
    cells = {}
    diagonal = []
    for stroke in strokes:
        try:
            cells[stroke['stroke_id']] = stroke_cells(stroke)
        except ApiError as exc:
            if exc.response.get('error') == 'diagonal_stroke_not_supported':
                diagonal.append(stroke['stroke_id'])
            else:
                raise
    if diagonal:
        raise ApiError(422, 'diagonal_stroke_not_supported', stroke_ids=diagonal)
    return cells


def normalize_route_cells(raw, bounds):
    if not isinstance(raw, list) or not raw:
        raise ApiError(400, 'invalid_route_cells')
    cells = []
    seen = set()
    for cell in raw:
        if not is_int_pair(cell) or not contains_point(bounds, cell):
            raise ApiError(422, 'invalid_route_cell', cell=cell)
        point = (int(cell[0]), int(cell[1]))
        if point not in seen:
            seen.add(point)
            cells.append(list(point))
    return cells


def validate_guide_routes(raw, bounds):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 2:
        raise ApiError(400, 'invalid_guide_routes')
    routes = []
    seen_ids = set()
    for entry in raw:
        if not isinstance(entry, dict):
            raise ApiError(400, 'invalid_guide_routes')
        route_id = entry.get('route_id')
        if not isinstance(route_id, str) or not route_id.strip() or '\x00' in route_id:
            raise ApiError(400, 'invalid_route_id')
        if route_id in seen_ids:
            raise ApiError(400, 'duplicate_route_id', route_id=route_id)
        seen_ids.add(route_id)
        routes.append({'route_id': route_id, 'cells': normalize_route_cells(entry.get('cells'), bounds)})
    return routes


def route_cell_map(routes):
    return {route['route_id']: {tuple(cell) for cell in route['cells']} for route in routes}


def intersecting_routes(routes, cells):
    mapped = route_cell_map(routes)
    return sorted(route_id for route_id, route_cells in mapped.items() if route_cells & cells)
