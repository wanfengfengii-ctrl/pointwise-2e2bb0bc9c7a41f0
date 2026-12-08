from service import ApiError, json_text, json_value


def ensure_guide_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS guide_registrations (
            ticket_id TEXT PRIMARY KEY REFERENCES tickets(ticket_id),
            revision INTEGER NOT NULL CHECK (revision >= 0),
            routes TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS guide_permits (
            ticket_id TEXT PRIMARY KEY REFERENCES guide_registrations(ticket_id),
            route_ids TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS guide_requests (
            ticket_id TEXT NOT NULL REFERENCES guide_registrations(ticket_id),
            request_id TEXT NOT NULL,
            action TEXT NOT NULL,
            route_id TEXT,
            response TEXT NOT NULL,
            PRIMARY KEY (ticket_id, request_id)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS guide_receipts (
            ticket_id TEXT NOT NULL REFERENCES guide_registrations(ticket_id),
            receipt_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL,
            action TEXT NOT NULL,
            route_id TEXT,
            document TEXT NOT NULL
        )
    ''')


def get_registration(db, ticket_id):
    row = db.execute('SELECT * FROM guide_registrations WHERE ticket_id = ?', (ticket_id,)).fetchone()
    if row is None:
        return None
    return {'ticket_id': ticket_id, 'revision': row['revision'], 'routes': json_value(row['routes'])}


def require_registration(db, ticket_id):
    registration = get_registration(db, ticket_id)
    if registration is None:
        raise ApiError(409, 'guide_not_registered', ticket_id=ticket_id)
    return registration


def save_registration(db, ticket_id, routes):
    document = json_text(routes)
    db.execute('INSERT INTO guide_registrations (ticket_id, revision, routes) VALUES (?, 0, ?)', (
        ticket_id, document,
    ))


def get_permit(db, ticket_id):
    row = db.execute('SELECT route_ids FROM guide_permits WHERE ticket_id = ?', (ticket_id,)).fetchone()
    if row is None:
        return None
    return json_value(row['route_ids'])


def save_permit(db, ticket_id, route_ids):
    db.execute('''
        INSERT INTO guide_permits (ticket_id, route_ids) VALUES (?, ?)
        ON CONFLICT(ticket_id) DO UPDATE SET route_ids = excluded.route_ids
    ''', (ticket_id, json_text(route_ids)))


def get_stored_request(db, ticket_id, request_id):
    return db.execute('SELECT * FROM guide_requests WHERE ticket_id = ? AND request_id = ?', (
        ticket_id, request_id,
    )).fetchone()


def store_request(db, ticket_id, request_id, action, route_id, response):
    db.execute('INSERT INTO guide_requests VALUES (?, ?, ?, ?, ?)', (
        ticket_id, request_id, action, route_id, json_text(response),
    ))


def list_receipts(db, ticket_id):
    rows = db.execute('SELECT document FROM guide_receipts WHERE ticket_id = ? ORDER BY rowid', (ticket_id,))
    return [json_value(row['document']) for row in rows]


def get_receipt_by_request(db, ticket_id, request_id):
    row = db.execute('''
        SELECT document FROM guide_receipts WHERE ticket_id = ? AND request_id = ?
    ''', (ticket_id, request_id)).fetchone()
    return None if row is None else json_value(row['document'])


def append_receipt(db, ticket_id, receipt):
    db.execute('INSERT INTO guide_receipts VALUES (?, ?, ?, ?, ?, ?)', (
        ticket_id, receipt['receipt_id'], receipt['request_id'], receipt['action'],
        receipt.get('route_id'), json_text(receipt),
    ))


def bump_revision(db, ticket_id):
    db.execute('UPDATE guide_registrations SET revision = revision + 1 WHERE ticket_id = ?', (ticket_id,))
    return db.execute('SELECT revision FROM guide_registrations WHERE ticket_id = ?', (ticket_id,)).fetchone()['revision']


def guide_state(db, ticket_id):
    registration = get_registration(db, ticket_id)
    if registration is None:
        return 'idle'
    receipts = list_receipts(db, ticket_id)
    if receipts:
        action = receipts[-1]['action']
        return {'start': 'moving', 'finish': 'finished', 'abandon': 'abandoned'}[action]
    if get_permit(db, ticket_id) is not None:
        return 'requested'
    return 'idle'


def counting_route_ids(db, registration):
    state = guide_state(db, registration['ticket_id'])
    if state in ('finished', 'abandoned'):
        return []
    if state == 'moving':
        actual = list_receipts(db, registration['ticket_id'])[-1]['route_id']
        return [actual]
    if state == 'requested':
        return sorted(get_permit(db, registration['ticket_id']))
    return sorted(route['route_id'] for route in registration['routes'])
