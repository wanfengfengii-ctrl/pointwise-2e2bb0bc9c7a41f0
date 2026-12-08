import argparse
from contextlib import closing
from pathlib import Path

from issue.payload import read_ticket_payload
from plot.advance import start_stroke
from plot.guide_view import ensure_guide_view_schema, read_guide_view, read_stroke_evidence, upsert_snapshot
from plot.intake import accept_pickup, read_pickup_result
from plot.journal import get_task_by_ticket
from plot.outcomes import record_outcome
from plot.receipts import ensure_receipt_schema, read_ticket_receipts
from plot.schema import ensure_plot_schema
from service import ApiError, JsonHandler, JsonServer, connect, identifier, request_json, run_server, transaction


class PlotterHandler(JsonHandler):
    def dispatch(self, db, method, path, body):
        match method, path:
            case 'POST', ('pickups',):
                return self._pickup(db, body)
            case 'POST', ('strokes',):
                return start_stroke(db, identifier(body, 'task_id'), identifier(body, 'attempt_id'),
                                    identifier(body, 'stroke_id'), self.server.peer_url)
            case 'POST', ('outcomes',):
                return record_outcome(db, identifier(body, 'attempt_id'), body.get('outcome'))
            case 'GET', ('tasks', task_id):
                return read_pickup_result(db, task_id)
            case 'GET', ('guide', ticket_id):
                return read_guide_view(db, ticket_id)
            case 'GET', ('internal', 'tickets', ticket_id, 'receipts'):
                return read_ticket_receipts(db, ticket_id)
            case 'GET', ('internal', 'tickets', ticket_id, 'guide-evidence'):
                return self._guide_evidence(db, ticket_id)
            case 'POST', ('internal', 'guide', 'sync'):
                return upsert_snapshot(db, body)
            case 'POST', ('internal', 'guide', 'active-strokes'):
                return self._active_strokes(db, body)
        raise ApiError(404, 'unknown_route')

    def _guide_evidence(self, db, ticket_id):
        task = get_task_by_ticket(db, ticket_id)
        if task is None:
            raise ApiError(404, 'plot_ticket_unclaimed', ticket_id=ticket_id)
        return {'ticket_id': ticket_id, 'stroke_evidence': read_stroke_evidence(db, task['task_id'])}

    def _pickup(self, db, body):
        mounted_paper = identifier(body, 'paper_id')
        presented = read_ticket_payload(body.get('ticket'))
        signed = request_json(self.server.peer_url, '/internal/pickup-payload', data={'ticket': presented.as_json()})
        ticket = read_ticket_payload(signed)
        task_id = accept_pickup(db, ticket, mounted_paper)
        request_json(self.server.peer_url, '/internal/pickup-confirm', data={
            'ticket_id': ticket.ticket_id, 'task_id': task_id,
            'paper_id': ticket.paper_id, 'release_id': ticket.release_id,
        })
        return read_pickup_result(db, task_id)

    def _active_strokes(self, db, body):
        ticket_id = identifier(body, 'ticket_id')
        task = get_task_by_ticket(db, ticket_id)
        if task is None:
            raise ApiError(404, 'plot_ticket_unclaimed', ticket_id=ticket_id)
        rows = db.execute(
            'SELECT stroke_id FROM attempts WHERE task_id = ? AND outcome IS NULL', (task['task_id'],),
        )
        return {'ticket_id': ticket_id, 'active_stroke_ids': [row['stroke_id'] for row in rows]}


def open_plot_database(path):
    db = connect(path)
    try:
        with transaction(db):
            ensure_plot_schema(db)
            ensure_receipt_schema(db)
            ensure_guide_view_schema(db)
    except Exception:
        db.close()
        raise
    return db


def make_plot_server(db_path, port, teacher_url, *, verbose=False):
    with closing(open_plot_database(db_path)):
        server = JsonServer(port, PlotterHandler, db_path, teacher_url)
    server.verbose = verbose
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description='Classroom plotter service')
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--db', required=True, type=Path)
    serve.add_argument('--port', type=int, default=8041)
    serve.add_argument('--teacher-url', default='http://127.0.0.1:8040')
    args = parser.parse_args(argv)
    return run_server(make_plot_server(args.db, args.port, args.teacher_url, verbose=True))


if __name__ == '__main__':
    raise SystemExit(main())
