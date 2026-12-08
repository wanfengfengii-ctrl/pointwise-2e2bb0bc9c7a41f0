from delivery.coverage import check_coverage
from delivery.intake import fetch_guide_evidence, fetch_plot_evidence
from delivery.lookup import read_delivery_by_id, read_delivery_by_paper
from guide.geometry import release_stroke_cells
from guide.ledger import get_registration, guide_state, list_receipts
from issue.pickup import confirmed_task
from issue.tickets import get_ticket
from service import ApiError, json_text
from sheet.session import mark_paper_delivered


def ensure_delivery_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS deliveries (
            delivery_id TEXT PRIMARY KEY,
            paper_id TEXT NOT NULL UNIQUE REFERENCES papers(paper_id),
            ticket_id TEXT NOT NULL UNIQUE REFERENCES tickets(ticket_id),
            release_id TEXT NOT NULL REFERENCES releases(release_id),
            document TEXT NOT NULL
        )
    ''')


def _already_delivered(db, delivery_id, ticket):
    existing = read_delivery_by_id(db, delivery_id, missing_ok=True)
    if existing is not None:
        if existing['ticket_id'] != ticket.ticket_id:
            raise ApiError(409, 'delivery_number_conflict', delivery_id=delivery_id)
        return existing
    sealed = read_delivery_by_paper(db, ticket.paper_id, missing_ok=True)
    if sealed is not None:
        raise ApiError(409, 'paper_already_delivered', delivery_id=sealed['delivery_id'])
    return None


def _guide_section(db, ticket, receipts, plot_url):
    registration = get_registration(db, ticket.ticket_id)
    if registration is None:
        return None
    state = guide_state(db, ticket.ticket_id)
    if state not in ('finished', 'abandoned'):
        raise ApiError(409, 'guide_not_terminal', ticket_id=ticket.ticket_id, state=state)
    terminal_receipt = list_receipts(db, ticket.ticket_id)[-1]
    actual_route_id = terminal_receipt['route_id'] if state == 'finished' else None
    evidence_doc = fetch_guide_evidence(plot_url, ticket.ticket_id)
    if evidence_doc is None:
        raise ApiError(409, 'guide_evidence_unavailable', ticket_id=ticket.ticket_id)
    stored_evidence = evidence_doc['stroke_evidence']
    stroke_cells = release_stroke_cells(ticket.release['strokes'])
    route_cells = set()
    for route in registration['routes']:
        route_cells |= {tuple(cell) for cell in route['cells']}
    stroke_evidence = {}
    for receipt in receipts:
        attempt_id = receipt['attempt_id']
        if not (stroke_cells.get(receipt['stroke_id'], set()) & route_cells):
            continue
        evidence = stored_evidence.get(attempt_id)
        if not isinstance(evidence, dict):
            raise ApiError(409, 'missing_stroke_release_evidence', attempt_id=attempt_id)
        if not evidence.get('intersecting_route_ids') or evidence.get('basis') != 'routes_clear_at_open':
            raise ApiError(409, 'invalid_stroke_release_evidence', attempt_id=attempt_id)
        stroke_evidence[attempt_id] = evidence
    return {
        'state': state,
        'route_id': actual_route_id,
        'receipt': terminal_receipt,
        'stroke_evidence': stroke_evidence,
    }


def seal_delivery(db, delivery_id, ticket_id, plot_url):
    previous = read_delivery_by_id(db, delivery_id, missing_ok=True)
    if previous is not None:
        if previous['ticket_id'] != ticket_id:
            raise ApiError(409, 'delivery_number_conflict', delivery_id=delivery_id)
        return previous
    ticket = get_ticket(db, ticket_id)
    if _already_delivered(db, delivery_id, ticket) is not None:
        return read_delivery_by_id(db, delivery_id, missing_ok=True)
    evidence = fetch_plot_evidence(plot_url, ticket_id)
    receipts = check_coverage(ticket, evidence)
    guide = _guide_section(db, ticket, receipts, plot_url)
    if _already_delivered(db, delivery_id, ticket) is not None:
        return read_delivery_by_id(db, delivery_id, missing_ok=True)
    if confirmed_task(db, ticket_id) != evidence['task_id']:
        raise ApiError(409, 'delivery_pickup_unconfirmed', ticket_id=ticket_id)
    document = {
        'delivery_id': delivery_id, 'paper_id': ticket.paper_id, 'ticket_id': ticket_id,
        'release_id': ticket.release_id, 'receipts': receipts,
    }
    if guide is not None:
        document['guide'] = guide
    db.execute('INSERT INTO deliveries VALUES (?, ?, ?, ?, ?)', (
        delivery_id, ticket.paper_id, ticket_id, ticket.release_id, json_text(document),
    ))
    mark_paper_delivered(db, ticket.paper_id, ticket_id, delivery_id)
    return document
