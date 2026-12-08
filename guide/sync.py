from service import ApiError, request_json
from guide.geometry import release_stroke_cells
from guide.ledger import get_permit, get_registration, guide_state, list_receipts, counting_route_ids


def build_snapshot(db, ticket_id):
    registration = get_registration(db, ticket_id)
    if registration is None:
        return {
            'ticket_id': ticket_id, 'registered': False, 'revision': 0, 'state': 'idle',
            'routes': [], 'permit_route_ids': [], 'counting_route_ids': [],
            'actual_route_id': None, 'receipts': [],
        }
    state = guide_state(db, ticket_id)
    permit = get_permit(db, ticket_id) or []
    actual = None
    if state == 'moving':
        actual = list_receipts(db, ticket_id)[-1]['route_id']
    return {
        'ticket_id': ticket_id, 'registered': True, 'revision': registration['revision'],
        'state': state, 'routes': registration['routes'], 'permit_route_ids': list(permit),
        'counting_route_ids': counting_route_ids(db, registration),
        'actual_route_id': actual, 'receipts': list_receipts(db, ticket_id),
    }


def push_snapshot(peer_url, db, ticket_id):
    """Best effort: the recorded local action stays valid even when the plotter is offline."""
    try:
        request_json(peer_url, '/internal/guide/sync', data=build_snapshot(db, ticket_id))
    except ApiError as exc:
        if exc.status == 503:
            return False
        raise
    return True


def fetch_active_strokes(peer_url, ticket_id, release):
    """Return stroke ids with an open attempt on the plotter; an offline peer means nothing is known."""
    try:
        report = request_json(peer_url, '/internal/guide/active-strokes', data={'ticket_id': ticket_id})
    except ApiError as exc:
        if exc.status == 503:
            return None
        raise
    stroke_cells = release_stroke_cells(release['strokes'])
    blocked_cells = set()
    for stroke_id in report.get('active_stroke_ids', []):
        blocked_cells |= stroke_cells.get(stroke_id, set())
    return blocked_cells
