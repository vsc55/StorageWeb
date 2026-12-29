"""Lo que está en marcha en el proceso (``workload.py``): esperarlo para restaurar y para parar."""
from __future__ import annotations

import threading
import time

import pytest

from storageweb import workload


@pytest.fixture(autouse=True)
def fresh():
    workload.clear_cache()
    yield
    workload.clear_cache()


def _thread(run) -> threading.Thread:
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def test_a_pause_waits_for_what_was_running_and_holds_the_rest():
    seen, go = [], threading.Event()

    def before():
        with workload.doing("before"):
            started.set()
            go.wait(5)
            seen.append("before")
    started = threading.Event()
    first = _thread(before)
    assert started.wait(5)
    threading.Timer(0.1, go.set).start()

    def after():
        with workload.doing("after"):
            seen.append("after")
    with workload.paused(5):
        assert seen == ["before"]
        second = _thread(after)
        time.sleep(0.1)
        assert seen == ["before"], "mientras tanto, nada empieza"
        seen.append("restored")
    first.join(5)
    second.join(5)
    assert seen == ["before", "restored", "after"]


def test_what_can_be_cancelled_is_cancelled():
    stop = threading.Event()
    work = workload.begin("job", stop.set, elsewhere=True)       # apuntado antes de que exista su hilo

    def run():
        work.mine()
        stop.wait(5)
        workload.end(work)
    _thread(run)
    with workload.paused(5):
        assert workload.names() == []


def test_what_does_not_end_is_not_run_over():
    work = workload.begin("job", elsewhere=True)
    with pytest.raises(workload.StillRunningError) as caught, workload.paused(0.05):
        pytest.fail("no se llega aquí")
    assert caught.value.names == ["job"]
    workload.end(work)
    with workload.doing("next"):                                 # y todo sigue como estaba
        assert not workload.stopping()


def test_its_own_request_and_the_downloads_do_not_count():
    mine = workload.begin(workload.REQUEST)
    done, reading = threading.Event(), threading.Event()

    def download():
        work = workload.begin(workload.REQUEST)
        workload.only_reads()
        reading.set()
        done.wait(5)
        workload.end(work)
    thread = _thread(download)
    assert reading.wait(5)
    with workload.paused(0.5), workload.doing("inside"):         # lo de dentro es suyo: no se espera a sí mismo
        assert sorted(workload.names()) == ["inside", "request", "request"]
    done.set()
    thread.join(5)
    workload.end(mine)


def test_nothing_starts_once_it_closes():
    workload.close()
    with pytest.raises(workload.ClosingError), workload.doing("round"):
        pytest.fail("no se llega aquí")
    assert workload.stopping()
