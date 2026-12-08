from dataclasses import dataclass

from service import ApiError, identifier


@dataclass(frozen=True)
class TicketPayload:
    ticket_id: str
    paper: dict
    release: dict
    guide_routes: tuple = ()

    @property
    def paper_id(self):
        return self.paper['paper_id']

    @property
    def release_id(self):
        return self.release['release_id']

    def as_json(self):
        document = {'ticket_id': self.ticket_id, 'paper': self.paper, 'release': self.release}
        if self.guide_routes:
            document['guide_routes'] = [dict(route) for route in self.guide_routes]
        return document


def make_ticket_payload(ticket_id, paper, release, guide_routes=None):
    routes = tuple(guide_routes) if guide_routes else ()
    return TicketPayload(ticket_id, paper, release, routes)


def read_ticket_payload(body):
    if not isinstance(body, dict) or not {'ticket_id', 'paper', 'release'} <= body.keys():
        raise ApiError(400, 'invalid_ticket_payload')
    extra = body.keys() - {'ticket_id', 'paper', 'release', 'guide_routes'}
    if extra:
        raise ApiError(400, 'invalid_ticket_payload')
    paper, release = body['paper'], body['release']
    if not isinstance(paper, dict) or not isinstance(release, dict):
        raise ApiError(400, 'invalid_ticket_payload')
    identifier(paper, 'paper_id')
    identifier(release, 'release_id')
    if not isinstance(release.get('order'), list) or not isinstance(release.get('strokes'), list):
        raise ApiError(400, 'invalid_ticket_payload')
    routes = body.get('guide_routes', [])
    if not isinstance(routes, list):
        raise ApiError(400, 'invalid_ticket_payload')
    for route in routes:
        if not isinstance(route, dict) or not isinstance(route.get('route_id'), str) or not isinstance(route.get('cells'), list):
            raise ApiError(400, 'invalid_ticket_payload')
    return TicketPayload(identifier(body, 'ticket_id'), paper, release, tuple(routes))
