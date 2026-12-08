from service import json_value


def ensure_plot_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS plot_tasks (
            task_id TEXT PRIMARY KEY,
            ticket_id TEXT NOT NULL UNIQUE,
            paper_id TEXT NOT NULL UNIQUE,
            payload TEXT NOT NULL,
            ink_count INTEGER NOT NULL DEFAULT 0 CHECK (ink_count >= 0)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS attempts (
            attempt_id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL REFERENCES plot_tasks(task_id),
            stroke_id TEXT NOT NULL,
            outcome TEXT CHECK (outcome IN ('inked', 'empty'))
        )
    ''')
    db.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS one_in_flight_per_task
        ON attempts(task_id) WHERE outcome IS NULL
    ''')


def decode_task(row):
    if row is None:
        return None
    from issue.payload import read_ticket_payload
    return {
        'task_id': row['task_id'], 'ink_count': row['ink_count'],
        'ticket': read_ticket_payload(json_value(row['payload'])),
    }
