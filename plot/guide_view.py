from guide.geometry import route_cell_map, stroke_cells
from service import ApiError, json_text, json_value, request_json


def ensure_guide_view_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS plot_guide_views (
            ticket_id TEXT PRIMARY KEY,
            revision INTEGER NOT NULL,
            document TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS stroke_evidence (
            attempt_id TEXT PRIMARY KEY REFERENCES attempts(attempt_id),
            task_id TEXT NOT NULL REFERENCES plot_tasks(task_id),
            ticket_id TEXT NOT NULL,
            stroke_id TEXT NOT NULL,
            document TEXT NOT NULL
        )
    ''')


def _read_view_row(db, ticket_id):
    row = db.execute('SELECT document FROM plot_guide_views WHERE ticket_id = ?', (ticket_id,)).fetchone()
    return None if row is None else json_value(row['document'])


def upsert_snapshot(db, snapshot):
    required = ('ticket_id', 'revision', 'state', 'routes', 'permit_route_ids',
                'counting_route_ids', 'actual_route_id', 'receipts', 'registered')
    if not isinstance(snapshot, dict) or any(field not in snapshot for field in required):
        raise ApiError(502, 'invalid_peer_response')
    ticket_id = snapshot['ticket_id']
    previous = _read_view_row(db, ticket_id)
    if previous is not None and previous['revision'] > snapshot['revision']:
        return previous
    document = json_text(snapshot)
    db.execute('''
        INSERT INTO plot_guide_views (ticket_id, revision, document) VALUES (?, ?, ?)
        ON CONFLICT(ticket_id) DO UPDATE SET revision = excluded.revision, document = excluded.document
    ''', (ticket_id, snapshot['revision'], document))
    return json_value(document)


def refresh_from_teacher(db, peer_url, ticket_id):
    """Best effort pull; offline teacher leaves the locally verified view in place."""
    if not peer_url:
        return _read_view_row(db, ticket_id)
    try:
        snapshot = request_json(peer_url, f'/internal/guide/{ticket_id}')
    except ApiError as exc:
        if exc.status == 503:
            return _read_view_row(db, ticket_id)
        raise
    return upsert_snapshot(db, snapshot)


def read_guide_view(db, ticket_id):
    view = _read_view_row(db, ticket_id)
    if view is None:
        return {
            'ticket_id': ticket_id, 'state': 'idle', 'permit': None,
            'route_ids': [], 'receipts': [],
        }
    return {
        'ticket_id': ticket_id, 'state': view['state'],
        'permit': ({'route_ids': list(view['permit_route_ids'])} if view['permit_route_ids'] else None),
        'route_ids': list(view['counting_route_ids']),
        'receipts': list(view['receipts']),
    }


def seed_baseline(db, ticket):
    """Register the routes carried by the ticket before any teacher snapshot arrives."""
    routes = [dict(route) for route in ticket.guide_routes]
    if not routes:
        return None
    snapshot = {
        'ticket_id': ticket.ticket_id, 'registered': True, 'revision': 0, 'state': 'idle',
        'routes': routes, 'permit_route_ids': [], 'counting_route_ids':
            [route['route_id'] for route in routes],
        'actual_route_id': None, 'receipts': [],
    }
    if _read_view_row(db, ticket.ticket_id) is None:
        db.execute('INSERT INTO plot_guide_views (ticket_id, revision, document) VALUES (?, 0, ?)', (
            ticket.ticket_id, json_text(snapshot),
        ))
        return snapshot
    return _read_view_row(db, ticket.ticket_id)


def _counting_routes(view):
    """Routes that must still be counted against a new pen, using only this desk's knowledge."""
    if view is None or not view.get('registered'):
        return []
    state = view['state']
    if state in ('finished', 'abandoned', 'idle'):
        return []
    if state == 'moving':
        return [view['actual_route_id']] if view['actual_route_id'] else list(view['counting_route_ids'])
    if state == 'requested':
        return list(view['counting_route_ids'])
    permit = list(view['permit_route_ids'])
    return permit if permit else [route['route_id'] for route in view['routes']]


def evaluate_stroke(db, task, stroke_id, *, peer_url=None, refresh=True):
    """Return blocking route ids for a stroke that has not opened an attempt yet."""
    ticket_id = task['ticket'].ticket_id
    if refresh:
        refresh_from_teacher(db, peer_url or '', ticket_id)
    view = _read_view_row(db, ticket_id)
    if view is None or not view.get('registered'):
        return [], None
    stroke = next(item for item in task['ticket'].release['strokes'] if item['stroke_id'] == stroke_id)
    cells = stroke_cells(stroke)
    mapped = route_cell_map(view['routes'])
    blocking = sorted(
        route_id for route_id in _counting_routes(view)
        if route_id in mapped and mapped[route_id] & cells
    )
    return blocking, view


def record_start_evidence(db, task, attempt_id, stroke_id, view, blocking):
    ticket = task['ticket']
    stroke = next(item for item in ticket.release['strokes'] if item['stroke_id'] == stroke_id)
    if view is None or not view.get('registered'):
        basis = 'no_guide_registered'
        counted = []
    elif blocking:
        basis = 'guide_conflict_pending'
        counted = blocking
    else:
        basis = 'routes_clear_at_open'
        counted = _counting_routes(view)
    evidence = {
        'attempt_id': attempt_id,
        'ticket_id': ticket.ticket_id,
        'task_id': task['task_id'],
        'stroke_id': stroke_id,
        'stroke_cells': sorted(stroke_cells(stroke)),
        'guide_state_at_open': view['state'] if view is not None else 'idle',
        'counted_route_ids': counted,
        'intersecting_route_ids': sorted(
            route_id for route_id, cells in route_cell_map(view['routes']).items()
            if cells & stroke_cells(stroke)
        ) if view is not None and view.get('registered') else [],
        'basis': basis,
        'revision': view['revision'] if view is not None else 0,
    }
    db.execute('INSERT INTO stroke_evidence VALUES (?, ?, ?, ?, ?)', (
        attempt_id, task['task_id'], ticket.ticket_id, stroke_id, json_text(evidence),
    ))
    return evidence


def read_stroke_evidence(db, task_id):
    rows = db.execute(
        'SELECT document FROM stroke_evidence WHERE task_id = ? ORDER BY rowid', (task_id,),
    )
    return {json_value(row['document'])['attempt_id']: json_value(row['document']) for row in rows}
