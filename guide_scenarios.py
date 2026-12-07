import json
from http.client import HTTPConnection
from urllib.parse import urlsplit

from tests.support import Classroom, stroke


CROSSING = [
    {"route_id": "upper", "cells": [[2, 1]]},
    {"route_id": "lower", "cells": [[3, 1]]},
]
MIXED = [CROSSING[0], {"route_id": "lower", "cells": [[2, 5]]}]


def check(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def http(room, desk, path, body=None, *, status=200, discard=False):
    server = room.teacher_server if desk == "teacher" else room.plot_server
    address = urlsplit(server.base_url)
    connection = HTTPConnection(address.hostname, address.port, timeout=5)
    try:
        if body is None:
            connection.request("GET", path)
        else:
            connection.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
        with connection.getresponse() as received:
            allowed = status if isinstance(status, tuple) else (status,)
            if received.status not in allowed:
                raise AssertionError(f"{desk} {path}: expected {allowed}, got {received.status}: {received.read()!r}")
            if not discard:
                return json.load(received)
    finally:
        connection.close()


def prepare(room, stroke_id, routes):
    y = 1 if stroke_id == "A" else 4
    room.mount()
    draft = room.preview([stroke(stroke_id, start=(1, y), end=(3, y))])
    release = room.freeze(draft["draft_id"])
    ticket = room.teacher("/tickets", {
        "ticket_id": "T", "paper_id": "P", "release_id": release["release_id"], "guide_routes": routes,
    })
    return room.pickup(ticket)["task_id"]


def guide(room, action, number, route=None, **http_options):
    body = {"action": action, "ticket_id": "T", "request_id": number}
    if route is not None:
        body["route_id"] = route
    return http(room, "teacher", "/guide", body, **http_options)


def begin(room, task, stroke_id, *, status=200):
    return http(room, "plot", "/strokes", {"task_id": task, "attempt_id": "pen", "stroke_id": stroke_id},
                status=status)


def received_ink(room, task, stroke_id):
    check(begin(room, task, stroke_id)["state"], "in_flight", "plot start")
    return room.finish("pen")["receipt"]


def check_book(room, ink, terminal, route, *, affected):
    book = room.seal()
    check(book["receipts"], [ink], "original drawing receipt")
    check(book["guide"]["state"], terminal["state"], "guide terminal state")
    check(book["guide"]["route_id"], route, "actual route")
    check(book["guide"]["receipt"], terminal["receipt"], "original guide receipt")
    if affected and not book["guide"]["stroke_evidence"].get(ink["attempt_id"]):
        raise AssertionError("missing release evidence for the affected ink")
    room.stop_plot()
    room.stop_teacher()
    room.start_teacher()
    check(room.teacher("/deliveries/D"), book, "reopened delivery")
    check(room.seal(), book, "delivery replay with plot offline")
    return book


def moving_case(stroke_id):
    with Classroom() as room:
        task = prepare(room, stroke_id, CROSSING)
        granted = guide(room, "request", "permit")["route_ids"]
        route = sorted(granted)[0]
        room.stop_plot()
        guide(room, "start", "move", route, discard=True)
        room.start_plot()
        room.stop_teacher()
        http(room, "plot", "/guide/T")
        ink = None
        if stroke_id == "A":
            begin(room, task, stroke_id, status=202)
            check(room.plot(f"/tasks/{task}")["in_flight_attempt_id"], None, "crossing pen held")
        else:
            ink = received_ink(room, task, stroke_id)
        room.start_teacher()
        check(guide(room, "start", "move", route)["state"], "moving", "lost start replay")
        if ink is not None:
            http(room, "teacher", "/deliveries", {"delivery_id": "D", "ticket_id": "T"}, status=(202, 409))
            http(room, "teacher", "/deliveries/D", status=404)
        terminal = guide(room, "finish", "done")
        check(terminal["state"], "finished", "move complete")
        if ink is None:
            ink = received_ink(room, task, stroke_id)
        check_book(room, ink, terminal, route, affected=(stroke_id == "A"))
        check(guide(room, "finish", "done"), terminal, "original guide terminal after reopen")
        print(json.dumps({"case": stroke_id, "first_pen_status": 202 if stroke_id == "A" else 200,
                          "route": route, "ink_receipt": ink["receipt_id"]}))


def filter_case():
    with Classroom() as room:
        task = prepare(room, "A", MIXED)
        check(begin(room, task, "A")["state"], "in_flight", "A active")
        check(guide(room, "request", "permit")["route_ids"], ["lower"], "route compatible with A")
        guide(room, "start", "wrong-route", "upper", status=409)
        room.stop_plot()
        check(guide(room, "start", "move", "lower")["state"], "moving", "offline move")
        guide(room, "start", "move", "upper", status=409)
        guide(room, "finish", "move", status=409)
        terminal = guide(room, "finish", "done")
        room.start_plot()
        ink = room.finish("pen")["receipt"]
        check_book(room, ink, terminal, "lower", affected=True)
        print(json.dumps({"case": "compatible_route", "route": "lower", "ink_receipt": ink["receipt_id"]}))


def granted_case():
    with Classroom() as room:
        task = prepare(room, "A", MIXED)
        guide(room, "request", "permit", discard=True)
        granted = http(room, "teacher", "/guide/T")["route_ids"]
        if not granted or not set(granted) <= {"upper", "lower"}:
            raise AssertionError(f"expected a usable grant, got {granted!r}")
        room.stop_teacher()
        known_routes = http(room, "plot", "/guide/T")["route_ids"]
        expected = 202 if "upper" in granted or "upper" in known_routes else 200
        begin(room, task, "A", status=expected)
        room.start_teacher()
        check(sorted(guide(room, "request", "permit")["route_ids"]), sorted(granted), "same grant after reopen")
        terminal = guide(room, "abandon", "give-up")
        check(terminal["state"], "abandoned", "original abandonment")
        guide(room, "start", "late", granted[0], status=409)
        ink = received_ink(room, task, "A")
        check_book(room, ink, terminal, None, affected=True)
        print(json.dumps({"case": "grant_lost_reply", "granted": granted, "first_pen_status": expected}))


if __name__ == "__main__":
    moving_case("A")
    moving_case("B")
    filter_case()
    granted_case()
