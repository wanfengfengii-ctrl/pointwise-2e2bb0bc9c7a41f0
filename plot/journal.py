from plot.schema import decode_task
from service import ApiError


def get_task(db, task_id):
    row = db.execute('SELECT * FROM plot_tasks WHERE task_id = ?', (task_id,)).fetchone()
    if row is None:
        raise ApiError(404, 'unknown_task', task_id=task_id)
    return decode_task(row)


def get_task_by_ticket(db, ticket_id):
    return decode_task(db.execute('SELECT * FROM plot_tasks WHERE ticket_id = ?', (ticket_id,)).fetchone())


def get_attempt(db, attempt_id):
    return db.execute('SELECT * FROM attempts WHERE attempt_id = ?', (attempt_id,)).fetchone()


def get_in_flight_attempt(db, task_id):
    return db.execute('SELECT * FROM attempts WHERE task_id = ? AND outcome IS NULL', (task_id,)).fetchone()
