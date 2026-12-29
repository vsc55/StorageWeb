"""El XML de ``PROPFIND`` (web/multistatus.py): se escribe por partes, sin ocupar memoria con una carpeta enorme, y con
un límite de cuántas grandes a la vez. Lo que se contesta, en test_webdav.py."""
from __future__ import annotations

import threading
import time
import tracemalloc
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from storageweb.core import slots
from storageweb.core.backends import BackendError, Entry
from storageweb.core.backends.local import LocalBackend
from storageweb.web import multistatus
from storageweb.web.multistatus import EntryXml, props_of, response_xml
from tests.helpers import add_user, api_token, basic_auth, get_user

FOLDER = "/dav/home/muchos"
MANY = 30_000
ENTRIES = [Entry("informe.txt", False, 12, 1_700_000_000.75), Entry("sin tipo", False, 0, 0),
           Entry("a & b <c> \"d\" 100%.tar.gz", False, 5, 1_700_000_000), Entry("año ñu.TGZ", False, 5, 951_782_400),
           Entry("Fotos %(href)s", True, 0, 1_700_000_000), Entry(".oculto", True, 0, 86_399)]
LOCKED = {"supportedlock": "<d:lockentry/>", "lockdiscovery": "<d:activelock>100 %</d:activelock>"}
FREE = {**LOCKED, "lockdiscovery": ""}


@pytest.mark.parametrize("wanted", [
    None, [("DAV:", "getcontentlength"), ("DAV:", "getlastmodified"), ("DAV:", "resourcetype")],
    [("DAV:", "displayname"), ("DAV:", "lockdiscovery"), ("DAV:", "quota-used-bytes"), ("urn:otra", "cosa"), ("", "x")],
    [("urn:storageweb", "root-key"), ("DAV:", "getetag"), ("DAV:", "getcontenttype"), ("DAV:", "creationdate")]])
@pytest.mark.parametrize("own", [None, LOCKED, FREE])
def test_the_prepared_text_says_the_same(app, wanted, own):
    """Cada cosa, escrita con lo ya preparado, es igual que escrita entera."""
    quota = {"quota-used-bytes": "5"}
    write = EntryXml("/dav/Equipo%20A&B/", wanted, quota, lambda _rel: own or {}, own or {})
    for entry in ENTRIES:
        href = "/dav/Equipo%20A&B/sub/" + multistatus.urllib.parse.quote(entry.name) + ("/" if entry.is_dir else "")
        props = {**props_of(entry.name, entry.is_dir, entry.size, entry.mtime, entry),
                 **(quota if entry.is_dir else {}), **(own or {})}
        assert write(f"sub/{entry.name}", entry) == response_xml(href, props, wanted)


def test_dates_and_types():
    props = props_of("a & b.tar.gz", False, 5, 951_782_400, Entry("a", False, 5, 951_782_400))
    assert props["getlastmodified"] == "Tue, 29 Feb 2000 00:00:00 GMT"
    assert props["creationdate"] == "2000-02-29T00:00:00Z"
    assert props["getcontenttype"] == "application/x-tar" and props["displayname"] == "a &amp; b.tar.gz"
    assert props_of("x.PNG", False)["getcontenttype"] == "image/png"
    assert props_of("LÉEME", False)["getcontenttype"] == "application/octet-stream"


@pytest.fixture
def many(app, home, monkeypatch):
    """La carpeta «muchos» con :data:`MANY` archivos, que da el almacenamiento de uno en uno sin que
    estén en el disco."""
    add_user(app, "ana")
    (home / "muchos").mkdir(parents=True)
    (home / "pocos").mkdir()
    (home / "pocos" / "uno.txt").write_text("1")
    real = LocalBackend.each

    def each(self, rel):
        if rel != "muchos":
            return real(self, rel)
        return (Entry(f"informe {number:06d}.txt", False, number, 1_700_000_000 + number) for number in range(MANY))
    monkeypatch.setattr(LocalBackend, "each", each)
    monkeypatch.setattr(multistatus, "_big", {})
    client, who = app.test_client(), basic_auth("ana", api_token(app, "ana"))
    return lambda path=FOLDER: client.open(path, method="PROPFIND", headers={**who, "Depth": "1"})


def _files_left(app) -> list[Path]:
    return list(app.extensions["storageweb.receiving"].folder.iterdir())


def test_a_huge_folder_does_not_fill_the_memory(app, many):
    many("/dav/home/pocos").close()                       # lo que se carga la primera vez no cuenta
    tracemalloc.start()
    try:
        answer = many()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert answer.status_code == 207 and peak < 5 * 1024 * 1024
    tree = ET.fromstring(answer.data)
    assert len(tree) == MANY + 1 and answer.content_length == len(answer.data)
    assert tree[-1].findtext("{DAV:}href") == f"{FOLDER}/informe%20{MANY - 1:06d}.txt"
    answer.close()
    assert not _files_left(app) and not slots.LISTINGS.taken


def test_only_some_big_ones_at_once(app, many, monkeypatch):
    """Con el sitio ocupado, una carpeta grande dice cuándo volver sin haberla listado; una pequeña no lo pide."""
    monkeypatch.setattr(multistatus, "WAIT_SECONDS", 0.05)
    many().close()                                        # la primera vez no se sabe que es grande
    listed = []
    real = LocalBackend.each
    monkeypatch.setattr(LocalBackend, "each", lambda self, rel: listed.append(rel) or real(self, rel))
    slots.LISTINGS.configure(1)
    place = slots.LISTINGS.take("otra persona")
    answer = many()
    assert answer.status_code == 503 and answer.headers["Retry-After"] == str(multistatus.RETRY_SECONDS)
    assert listed == []
    assert many("/dav/home/pocos").status_code == 207 and not _files_left(app)
    place.release()
    assert many().status_code == 207


def test_a_folder_of_unknown_size_asks_when_it_is_seen_to_be_big(app, many, monkeypatch):
    monkeypatch.setattr(multistatus, "WAIT_SECONDS", 0.05)
    slots.LISTINGS.configure(1)
    place = slots.LISTINGS.take("otra persona")
    assert many().status_code == 503 and not _files_left(app)
    place.release()
    assert many().status_code == 207 and not slots.LISTINGS.taken


def test_which_folders_were_big_is_kept_up_to_date(app, many, monkeypatch):
    monkeypatch.setattr(multistatus, "_MOST_KNOWN", 1)
    many().close()
    many("/dav/home/pocos").close()
    assert [rel for _where, rel in multistatus._big] == ["muchos"]
    multistatus._remember("otra", True)                   # solo se recuerdan las últimas
    assert list(multistatus._big) == ["otra"]
    many().close()
    monkeypatch.setattr(LocalBackend, "each", lambda self, rel: iter(ENTRIES))
    many().close()                                        # ya no lo es
    assert not multistatus._big
    with app.test_request_context():                      # sin decir cuál es, no se recuerda nada
        monkeypatch.setattr(multistatus, "_take_place", lambda: slots.LISTINGS.take("ana"))
        multistatus.multistatus("x" for _number in range(multistatus.BIG_ENTRIES + 1)).close()
    assert not multistatus._big


def test_a_place_is_waited_for_a_moment(app):
    slots.configure({"threads": 4, "slow_threads": 1, "listing_threads": 1})
    first = slots.LISTINGS.take("ana")
    threading.Timer(0.1, first.release).start()
    slots.LISTINGS.take("luis", wait=20).release()


def test_waiting_always_leaves_a_thread_free(app):
    """Con dos hilos, lo que está en marcha ya ocupa el único que se puede ocupar: no se espera."""
    slots.configure({"threads": 2, "slow_threads": 1, "listing_threads": 1})
    first = slots.LISTINGS.take("ana")
    started = time.monotonic()
    with pytest.raises(slots.NoSlotError):
        slots.LISTINGS.take("luis", wait=20)
    assert time.monotonic() - started < 5
    first.release()


def test_a_failure_halfway_is_an_error_and_not_half_a_list(app, many, monkeypatch):
    def broken(self, rel):
        for number in range(multistatus.BIG_ENTRIES + 1000):
            yield Entry(f"{number}.txt", False)
        raise BackendError("se ha ido")
    monkeypatch.setattr(LocalBackend, "each", broken)
    assert many().status_code == 502
    assert not _files_left(app) and not slots.LISTINGS.taken


def test_one_person_does_not_keep_every_place(app):
    add_user(app, "ana")
    slots.LISTINGS.configure(2)
    mine = slots.LISTINGS.take(f"user {get_user(app)['id']}")
    with pytest.raises(slots.NoSlotError):
        slots.LISTINGS.take(f"user {get_user(app)['id']}")
    slots.LISTINGS.take("otra persona").release()
    mine.release()


@pytest.mark.parametrize("threads,asked,limit", [(8, 0, 2), (2, 0, 1), (1, 0, 1), (8, 5, 5), (4, 9, 3)])
def test_how_many_places(threads, asked, limit):
    assert slots.listing_limit({"threads": threads, "listing_threads": asked}) == limit
