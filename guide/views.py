from guide.ledger import get_permit, get_registration, guide_state, list_receipts, counting_route_ids


def read_guide_view(db, ticket_id):
    registration = get_registration(db, ticket_id)
    if registration is None:
        return {
            'ticket_id': ticket_id, 'state': 'idle', 'permit': None,
            'route_ids': [], 'receipts': [],
        }
    permit = get_permit(db, ticket_id)
    state = guide_state(db, ticket_id)
    permit_view = {'route_ids': list(permit)} if permit is not None and state not in ('finished', 'abandoned') else None
    return {
        'ticket_id': ticket_id, 'state': state, 'permit': permit_view,
        'route_ids': counting_route_ids(db, registration),
        'receipts': list_receipts(db, ticket_id),
    }
