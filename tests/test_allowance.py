"""One client per task, one allowance per token."""
import threading
import time

import pytest

from conftest import BASE, make_response
from painter.canvas.client import Canvas
from painter.errors import Cancelled
from painter.events import RecordingReporter, watch


@pytest.fixture
def slow(monkeypatch):
    """Requests that take a moment; .most is how many were in the air at once."""
    class Slow:
        now = most = 0
    lock, state = threading.Lock(), Slow()

    def request(session, method, url, **kw):
        with lock:
            state.now += 1
            state.most = max(state.most, state.now)
        time.sleep(0.02)
        with lock:
            state.now -= 1
        return make_response(url, 200, [])
    monkeypatch.setattr("requests.Session.request", request)
    return state


def hammer(clients, n=4, **kw):
    threads = [threading.Thread(target=lambda c=c: c._request("GET", f"{BASE}/x", **kw))
               for c in clients for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)


def test_the_limit_is_over_every_task_together(slow):
    main = Canvas(BASE, "t")
    main.allowance.set_limit(2)
    hammer([main, main.clone(), main.clone().clone()])
    assert slow.most == 2


def test_signed_file_links_do_not_take_a_place(slow):
    c = Canvas(BASE, "t")
    c.allowance.set_limit(1)
    hammer([c], 6, auth=False)
    assert slow.most > 1


def test_a_place_is_given_back_when_a_request_fails(monkeypatch):
    c = Canvas(BASE, "t")
    c.allowance.set_limit(1)

    def no(*a, **k):
        raise ValueError
    monkeypatch.setattr("requests.Session.request", no)
    for _ in range(3):
        with pytest.raises(ValueError):
            c._request("POST", f"{BASE}/x")


def test_stop_works_while_waiting_for_a_place():
    c = Canvas(BASE, "t")
    c.allowance.set_limit(1)
    c.should_stop = lambda: True
    with c.allowance.request():
        with pytest.raises(Cancelled):
            c._request("GET", f"{BASE}/x")


def test_one_task_told_to_slow_down_holds_the_others():
    a = Canvas(BASE, "t")
    b = a.clone()
    a.clock = b.clock = lambda: 100.0
    a._hold_off(5)
    seen = []
    b.sleep = seen.append
    t = threading.Thread(target=b._await_gate)
    t.start()
    t.join(5)
    assert seen == [5.0]


def test_stopping_one_task_leaves_the_others_going():
    """On a shared client, two watches ending out of order left the stopped
    task's should_stop in place, and the next task stopped at once."""
    main = Canvas(BASE, "t")
    one, two = main.clone(), main.clone()
    w1, w2 = watch(one, RecordingReporter(cancel_after=0)), watch(two, RecordingReporter())
    w1.__enter__()
    w2.__enter__()
    w1.__exit__(None, None, None)
    assert one.should_stop is None and two.should_stop() is False
    w2.__exit__(None, None, None)
    assert main.should_stop is None and two.should_stop is None
    assert one.stats is not two.stats
