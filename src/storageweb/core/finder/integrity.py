"""Integridad, desde el índice de búsqueda (la parte que necesita ``search_files``: este paquete es su puerta). Las
reglas y los casos, en ``core/integrity.py``.

- :func:`_listed` (``index.on_listed``): lo que el índice vio cambiado al listar una carpeta que ya conocía y que
  StorageWeb no escribió (``index.written``; tras reiniciar, lo que dice la auditoría) es un cambio fuera de StorageWeb.
- :func:`_after_run` (``index.after_run``): tras cada vuelta, si hubo un cambio masivo y si algún archivo con un
  caso abierto ya vuelve a ser el de antes (:func:`settle_restored`).
- La tarea ``integrity_check`` (*Verificar integridad*): primero busca lo cambiado fuera (una vuelta de listado del
  índice, :func:`index.list_round`, salvo si la tarea del índice ya está en ello) y luego vuelve a leer los archivos que hace más de
  ``integrity.cycle_days`` que no se comprueban y compara su huella; si no coincide y el tamaño y la fecha sí, es un
  caso (``mismatch``).
- :func:`take_new_hash`: «Es correcto» de un ``mismatch``: la huella de ahora pasa a ser la buena."""
from __future__ import annotations

import time
from sqlite3 import Connection

from ...clock import iso_ago, now_iso
from ...db.repositories import search_index as repo
from ...i18n import N_, _l
from .. import audit, backends, integrity, maintenance, preview
from ..security import PathError
from . import index

_CHANGED: dict[str, list[dict]] = {}        # lo cambiado fuera en esta vuelta, por sitio (para el aviso masivo)


def _by_storageweb(conn: Connection, root: dict, place: str, rel: str, since: str | None) -> bool:
    """Si ese cambio lo hizo StorageWeb: lo que escribió este proceso o, si no lo sabe (tras reiniciar), si la
    auditoría tiene algo de esa ruta o de una carpeta que la contiene (copiar o subir una carpeta entera se apunta en
    la de arriba) desde la última vez que se listó."""
    if index.written(place, rel):
        return True
    if not since or since == "0":
        since = iso_ago(days=1)
    targets, path = [], rel
    while path:
        targets.append(f"{root['address']}:/{path}")
        path = backends.parent_rel(path)
    return audit.touched_since(conn, targets, since)


def _listed(conn: Connection, cfg: dict, root: dict, place: str, dir_rel: str, listed_before: str | None,
            found: list[dict]) -> None:
    if listed_before is None or not integrity.watching(cfg):          # la primera vez que se lista: todo es nuevo
        return
    for item in found:
        rel = item["rel"]
        if integrity.excluded(cfg, root, rel) or _by_storageweb(conn, root, place, rel, listed_before):
            continue
        old, new = item["old"], item["new"]
        if item["what"] == "removed" and integrity.has_open(conn, place, rel, "created"):
            continue           # apareció fuera y ya no está: nunca se aceptó; su caso lo cierra settle_gone
        digest = ""
        if item["what"] == "modified":
            if integrity.restored(conn, cfg, place, rel, size=new["size"], mtime=new["mtime"]):
                continue                                              # volvió a ser el de antes: su caso, cerrado
            # Su huella de ahora, ya (solo este archivo, si se puede al momento): para la auditoría (la de antes y la
            # de ahora) y para ver si lo recuperaron con otra fecha (sin esperar a que el índice la calcule)
            had = integrity.has_restorable(conn, place, rel)
            digest = _now_hash(conn, cfg, root, place, rel)
            if had and not integrity.has_restorable(conn, place, rel):
                continue                                              # su huella es la de antes: caso cerrado
        before = {"size": old["size"], "mtime": old["mtime"], "hash": old["hash"] if old["hash_kind"] == "sha256" else "",
                  "verified_at": old["verified_at"]} if old is not None else None
        after = {"size": new["size"], "mtime": new["mtime"], "hash": digest} if new is not None else None
        changed = new["mtime"] if new is not None else time.time()
        integrity.record_outside(conn, cfg, place, root, rel, item["what"], before, after, changed)
        _CHANGED.setdefault(place, []).append({"what": item["what"], "rel": rel,
                                               "ext": preview.extension(rel.rsplit("/", 1)[-1])})


def _now_hash(conn: Connection, cfg: dict, root: dict, place: str, rel: str) -> str:
    """La huella SHA-256 de ``rel`` calculada ya si se puede al momento (``index.fingerprint_now``: el disco del
    servidor, hasta ``index.NOW_MAX``; al calcularla, :func:`_hashed` cierra su caso si es la de antes). ``""`` si no."""
    if not index.fingerprint_now(conn, cfg, root, rel):
        return ""
    row = repo.file_at(conn, place, rel)
    return row["hash"] if row is not None and row["hash_kind"] == "sha256" else ""


def _moved(conn: Connection, place: str, rel: str, new_rel: str) -> None:
    integrity.moved(conn, place, rel, new_rel)


def _hashed(conn: Connection, cfg: dict, place: str, rel: str, digest: str) -> None:
    integrity.restored(conn, cfg, place, rel, digest=digest)       # recuperado con otra fecha: su huella lo dice


def settle_restored(conn: Connection, cfg: dict, roots: dict[str, dict]) -> int:
    """Los casos abiertos cuyo archivo ya vuelve a ser el de antes: por la huella que el índice tiene ahora o, si no la
    tiene, la que se calcula ya (:func:`_now_hash`); si no se puede, por su tamaño y fecha. Se cierran. Recoge lo
    recuperado cuya huella se calculó por otro camino (y lo de antes de que existiera el cierre automático)."""
    closed = 0
    for place, rel in integrity.restorable(conn):
        row = repo.file_at(conn, place, rel)
        if row is None or row["is_dir"]:
            continue
        digest = row["hash"] if row["hash_kind"] == "sha256" and row["hash"] else ""
        if not digest and place in roots:
            digest = _now_hash(conn, cfg, roots[place], place, rel)
            if digest and not integrity.has_restorable(conn, place, rel):
                closed += 1                                   # al calcularla, _hashed ya lo cerró
                continue
        if digest:
            closed += integrity.restored(conn, cfg, place, rel, digest=digest)
        else:
            closed += integrity.restored(conn, cfg, place, rel, size=row["size"], mtime=row["mtime"])
    return closed


def settle_gone(conn: Connection, cfg: dict, roots: dict[str, dict]) -> int:
    """Los casos abiertos cuyo archivo ya no está (lo borraron fuera, o la carpeta entera): se cierran. Solo si el
    índice no lo tiene **y** el almacenamiento dice que no existe (un índice recién vaciado no los cierra todos); de
    un sitio que no está a mano o que no responde, nada."""
    gone = []
    for row in integrity.open_files(conn):
        root = roots.get(row["place"])
        if root is None or repo.file_at(conn, row["place"], row["rel"]) is not None:
            continue
        try:
            if root["backend"].stat(row["rel"]) is not None:
                continue
        except (backends.BackendError, PathError, OSError):
            continue
        gone.append(row)
    return integrity.gone(conn, cfg, gone)


def review_folder(conn: Connection, cfg: dict, place: str, root: dict, rel: str, user, ip: str | None = None) -> int:
    """«Poner en revisión una carpeta» (Seguridad → Integridad): lo que el índice tiene en ``rel`` y dentro pasa a
    revisión (:func:`integrity.put_in_review`). Devuelve cuántos (0: vacía, excluida, ya en revisión o aún sin
    listar)."""
    added = integrity.put_in_review(conn, cfg, place, root, rel, repo.files_under(conn, place, rel), user, ip)
    conn.commit()
    return added


def settle(conn: Connection, cfg: dict, roots: dict[str, dict]) -> None:
    """Tras cada vuelta del índice y en *Comprobar ahora*: lo que vuelve a ser el de antes y lo que ya no está."""
    settle_restored(conn, cfg, roots)
    settle_gone(conn, cfg, roots)


def _after_run(conn: Connection, cfg: dict, roots: dict[str, dict]) -> None:
    try:
        integrity.check_mass(conn, cfg, roots, _CHANGED)
        settle(conn, cfg, roots)
        conn.commit()
    finally:
        _CHANGED.clear()


index.on_listed(_listed)
index.on_moved(_moved)
index.on_hashed(_hashed)
index.after_run(_after_run)


def verify_places(cfg: dict, roots: dict[str, dict]) -> list[str]:
    """Los sitios que se verifican: los que tienen huellas nuestras (el disco del servidor; una ubicación, con
    «Dentro y huella»)."""
    return [p for p, r in roots.items() if index.hash_allowed(cfg, r)]


def stats(conn: Connection, cfg: dict, roots: dict[str, dict] | None = None) -> dict:
    """Para la página: archivos vigilados, con huella y comprobados en esta vuelta (``percent``), y lo pendiente.
    ``roots``: los sitios del índice, si quien lo pide ya los tiene (``index.index_roots``)."""
    roots = index.index_roots(conn, cfg) if roots is None else roots
    places = verify_places(cfg, roots)
    days = int(integrity.settings_of(cfg).get("cycle_days") or 30)
    got = repo.verify_stats(conn, places, iso_ago(days=days))
    percent = 100 if not got["total"] else int(got["done"] * 100 / got["total"])
    return {**got, "percent": percent, "folders": len(roots)}


def take_new_hash(conn: Connection, place: str, rel: str, value: str) -> None:
    """La huella de ahora pasa a ser la buena (y queda comprobado)."""
    row = repo.file_at(conn, place, rel)
    if row is not None and value:
        repo.set_hash(conn, row["id"], "", value, now_iso())


@maintenance.task("integrity_check", minutes=1440, order=66, cancellable=True, icon="shield", topic="monitoring",
                  details="integrity", page="integrity", needs=integrity.verifying,
                  audit_links={"outside": "integrity_changed", "mismatch": "integrity_mismatch"},
                  label=_l("Verify integrity"),
                  hint=_l("Looks for what changed, appeared or disappeared outside StorageWeb, then reads the files "
                          "again and compares them with their saved fingerprint: finds what changed without changing its "
                          "size or date (a fault of the disk, a manipulation). A part on each run, the oldest checked "
                          "first, until the full round (Security → Integrity)."))
def _verify_task(conn: Connection, cfg: dict, run: maintenance.Run) -> None:
    roots = index.prepare(conn, cfg)
    places = verify_places(cfg, roots)
    st = integrity.settings_of(cfg)
    before = iso_ago(days=int(st.get("cycle_days") or 30))
    deadline = time.monotonic() + 60 * int(st.get("run_minutes") or 20)
    found = (0, 0, 0, 0)
    cases_before = integrity.count(conn, state="open")
    if integrity.watching(cfg) and index._LISTING.acquire(blocking=False):     # (si el índice ya lista, lo verá él)
        try:
            found = index.list_round(conn, cfg, roots, deadline, run)
            conn.commit()
            index.after_round(conn, cfg, roots)
        finally:
            index._LISTING.release()
    settle(conn, cfg, roots)
    conn.commit()
    outside = max(0, integrity.count(conn, state="open") - cases_before)
    checked = mismatched = skipped = 0
    while time.monotonic() < deadline and not run.cancel:
        rows = repo.due_for_verify(conn, places, before, 50)
        if not rows:
            break
        for row in rows:
            if time.monotonic() >= deadline or run.cancel:
                break
            root = roots[row["place"]]
            run.step(current=row["rel"])
            now = now_iso()
            if integrity.excluded(cfg, root, row["rel"]):
                repo.set_verified(conn, row["id"], now)          # no se vigila: no vuelve a salir en esta vuelta
                continue
            try:
                entry = root["backend"].stat(row["rel"])
                if entry is None or entry.size != row["size"] or (row["mtime"] and abs(entry.mtime - row["mtime"]) > 1):
                    repo.dirty(conn, row["place"], row["parent"])    # cambió por otro lado: lo ve el índice
                    repo.set_verified(conn, row["id"], now)
                    skipped += 1
                    continue
                got = index._digest(root["backend"], row["rel"], row["size"], True, lambda: run.cancel)
            except (backends.BackendError, PathError, OSError):
                skipped += 1
                repo.set_verified(conn, row["id"], now)          # no se pudo leer: en la vuelta siguiente
                continue
            if got is None:                                       # se paró a medias
                break
            if got[1] == row["hash"]:
                integrity.count_activity(conn, row["place"], "verified")
                integrity.restored(conn, cfg, row["place"], row["rel"], digest=got[1])   # un «no coincide» que se arregló
            else:
                integrity.record_mismatch(conn, cfg, row["place"], root, row["rel"],
                                          {"size": row["size"], "mtime": row["mtime"], "hash": row["hash"],
                                           "verified_at": row["verified_at"]},
                                          {"size": entry.size, "mtime": entry.mtime, "hash": got[1]})
                mismatched += 1
            repo.set_verified(conn, row["id"], now)
            conn.commit()
            checked += 1
    integrity.purge(conn, cfg)
    conn.commit()
    pending = len(repo.due_for_verify(conn, places, before, 1000))
    run.figure("listed", found[0], N_("Folders looked at"))
    run.figure("outside", outside, N_("Changed, appeared or disappeared outside StorageWeb (to review)"),
               "warn" if outside else "info")
    run.figure("checked", checked, N_("Files checked"))
    run.figure("mismatch", mismatched, N_("Do not match their fingerprint"), "bad" if mismatched else "info")
    run.figure("skipped", skipped, N_("Changed or could not be read (next round)"))
    run.figure("pending", pending, N_("Still to check in this round (up to 1000)"))
