"""Dos que mueven el mismo archivo a la vez (dos personas, dos pestañas, la papelera de cada una): uno lo consigue y el
otro falla. En Windows, sin el cerrojo de Backend.move, los dos renombrados se daban por buenos y el archivo saltaba
de un destino a otro (el segundo lo arrastraba desde donde lo dejó el primero)."""
from __future__ import annotations

import threading

from storageweb.core.backends.local import LocalBackend


def test_only_one_of_two_concurrent_moves_wins(tmp_path):
    base = tmp_path / "raiz"
    base.mkdir()
    for i in range(200):
        (base / f"f{i}.txt").write_text(str(i))
        (base / f"a{i}").mkdir()
        (base / f"b{i}").mkdir()
        won: list[str] = []
        barrier = threading.Barrier(2)

        def move(dest: str, i=i) -> None:
            backend = LocalBackend(base, tmp_path / "staging")   # cada petición crea el suyo
            barrier.wait()
            try:
                backend.move(f"f{i}.txt", f"{dest}{i}/f{i}.txt")
                won.append(dest)
            except (FileNotFoundError, OSError):
                pass

        workers = [threading.Thread(target=move, args=(d,)) for d in ("a", "b")]
        for w in workers:
            w.start()
        for w in workers:
            w.join(10)
        assert len(won) == 1, (i, won)
        assert (base / f"{won[0]}{i}" / f"f{i}.txt").read_text() == str(i)
        loser = "b" if won[0] == "a" else "a"
        assert not any((base / f"{loser}{i}").iterdir())
