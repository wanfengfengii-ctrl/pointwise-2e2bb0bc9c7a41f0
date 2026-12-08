from uuid import uuid4

from guide.geometry import route_cell_map
from guide.ledger import (
    append_receipt, bump_revision, get_permit, get_stored_request,
    guide_state, list_receipts, require_registration, save_permit, store_request,
)
from guide.sync import fetch_active_strokes, push_snapshot
from issue.tickets import get_ticket
from service import ApiError, json_value


def _make_receipt(ticket_id, request_id, action, route_id):
    return {
        'receipt_id': 'guide-' + uuid4().hex,
        'ticket_id': ticket_id, 'request_id': request_id, 'action': action, 'route_id': route_id,
    }


def _replay_conflict(row, action, route_id):
    if row['action'] != action:
        raise ApiError(409, 'guide_request_parameters_conflict', request_id=row['request_id'])
    if action == 'start' and row['route_id'] != route_id:
        raise ApiError(409, 'guide_request_parameters_conflict', request_id=row['request_id'])
    return json_value(row['response'])


def _do_request(db, registration, peer_url, release):
    ticket_id = registration['ticket_id']
    if get_permit(db, ticket_id) is not None:
        raise ApiError(409, 'guide_permit_exists', ticket_id=ticket_id)
    blocked_cells = fetch_active_strokes(peer_url, ticket_id, release)
    if blocked_cells is None:
        raise ApiError(202, 'guide_conflict_pending', ticket_id=ticket_id)
    mapped = route_cell_map(registration['routes'])
    compatible = sorted(route_id for route_id, cells in mapped.items() if not (cells & blocked_cells))
    if not compatible:
        raise ApiError(202, 'guide_conflict_pending', ticket_id=ticket_id)
    save_permit(db, ticket_id, compatible)
    bump_revision(db, ticket_id)
    return {
        'ticket_id': ticket_id, 'state': 'requested', 'route_ids': compatible,
    }


def _do_start(db, ticket_id, route_id):
    permit = get_permit(db, ticket_id)
    if permit is None:
        raise ApiError(409, 'guide_without_permit', ticket_id=ticket_id)
    if route_id not in permit:
        raise ApiError(409, 'route_outside_permit', route_id=route_id)


def guide_action(db, ticket_id, request_id, action, route_id, peer_url):
    valid = ('request', 'start', 'finish', 'abandon')
    if action not in valid:
        raise ApiError(400, 'invalid_guide_action', action=action)
    registration = require_registration(db, ticket_id)
    stored = get_stored_request(db, ticket_id, request_id)
    if stored is not None:
        return _replay_conflict(stored, action, route_id)
    state = guide_state(db, ticket_id)
    if state == 'moving' and action != 'finish':
        raise ApiError(409, 'guide_move_in_progress', ticket_id=ticket_id)
    if state in ('finished', 'abandoned'):
        raise ApiError(409, 'guide_terminal_state', ticket_id=ticket_id)
    if action == 'request':
        ticket = get_ticket(db, ticket_id)
        response = _do_request(db, registration, peer_url, ticket.release)
        store_request(db, ticket_id, request_id, action, None, response)
    elif action == 'start':
        if not isinstance(route_id, str) or not route_id.strip() or '\x00' in route_id:
            raise ApiError(400, 'invalid_route_id')
        _do_start(db, ticket_id, route_id)
        receipt = _make_receipt(ticket_id, request_id, action, route_id)
        append_receipt(db, ticket_id, receipt)
        bump_revision(db, ticket_id)
        response = {
            'ticket_id': ticket_id, 'request_id': request_id, 'state': 'moving',
            'route_ids': [route_id], 'receipt': receipt,
        }
        store_request(db, ticket_id, request_id, action, route_id, response)
    else:
        receipt = _make_receipt(ticket_id, request_id, action, None)
        if action == 'finish':
            if state != 'moving':
                raise ApiError(409, 'guide_not_moving', ticket_id=ticket_id)
            receipt['route_id'] = list_receipts(db, ticket_id)[-1]['route_id']
            terminal_state = 'finished'
        else:
            terminal_state = 'abandoned'
        append_receipt(db, ticket_id, receipt)
        bump_revision(db, ticket_id)
        response = {
            'ticket_id': ticket_id, 'request_id': request_id, 'state': terminal_state,
            'route_ids': [], 'receipt': receipt,
        }
        store_request(db, ticket_id, request_id, action, None, response)
    push_snapshot(peer_url, db, ticket_id)
    return response
