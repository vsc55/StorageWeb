"""Las dependencias entre las bibliotecas comprobadas (*Seguridad → Vulnerabilidades*): quién pide a quién, a partir
de las filas guardadas por ``advisories.check`` (``group``, ``feature`` y ``required_by`` de cada una). De aquí salen
los caminos de «¿Por qué está instalada?», la vista Árbol y los datos del diagrama (``static/js/admin/advisories.js``).

Todo es puro: lee las filas, nunca lo instalado ni internet. Lo que no tiene ``required_by`` (un resultado de antes)
sale sin caminos ni ramas, sin romper nada."""
from __future__ import annotations

from .diagnostics import canonical

# De dónde cuelga cada origen: lo que pide StorageWeb (siempre o con un extra) y lo que viene copiado con él, de
# StorageWeb; las herramientas de desarrollo, aparte
ROOTS = {"required": "storageweb", "optional": "storageweb", "javascript": "storageweb", "tools": "tools"}
MAX_PATHS = 50              # los caminos que se cuentan como mucho (la biblioteca de abajo de todo puede tener muchos)
SHOWN_PATHS = 5             # los que se enseñan en el globo; el resto, «y N más»


def state_of(row: dict) -> str:
    """``bad`` con vulnerabilidades conocidas, ``new`` con una versión más nueva, ``unknown`` si no se supo su versión
    más nueva (PyPI o npm no la dijo: no se puede decir que esté al día) y ``ok`` si no."""
    if row.get("vulns"):
        return "bad"
    return {"behind": "new", "unknown": "unknown"}.get(str(row.get("state") or ""), "ok")


class Graph:
    """Las filas de una comprobación como grafo: ``parents`` (quién pide cada una) y ``children`` (qué pide), por
    nombre canónico; solo entre las comprobadas."""

    def __init__(self, rows: list[dict]):
        self.rows = {canonical(r.get("name")): r for r in rows if r.get("name")}
        self.parents: dict[str, list[str]] = {}
        self.children: dict[str, list[str]] = {key: [] for key in self.rows}
        for key, row in self.rows.items():
            mine = []
            for name in row.get("required_by") or []:
                parent = canonical(name)
                if parent in self.rows and parent != key and parent not in mine:
                    mine.append(parent)
                    self.children[parent].append(key)
            self.parents[key] = sorted(mine, key=self._sort_key)
        for key in self.children:
            self.children[key].sort(key=self._sort_key)
        self._reach: dict[str, frozenset] = {}
        self._up: dict[str, frozenset] = {}

    state = staticmethod(state_of)           # para las plantillas: advisories_graph.state(fila)

    def _sort_key(self, key: str) -> str:
        return str(self.rows[key].get("name") or key).lower()

    def name(self, key: str) -> str:
        return str(self.rows[key].get("name") or key)

    def root_of(self, key: str) -> str | None:
        return ROOTS.get(str(self.rows[key].get("group") or ""))

    # ---------------------------------------------------------------- ¿Por qué está instalada?

    def paths(self, name: str) -> dict:
        """Los caminos hasta ``name`` desde StorageWeb o las herramientas: ``{"paths": [{"root", "feature",
        "steps"}], "total", "more", "origin"}``. ``steps`` va de arriba abajo (la última es ella); ``feature`` es el
        extra del primer paso (``Opcional: S3``). Primero los de StorageWeb y los cortos. ``origin``: ``storageweb``,
        ``tools`` o ``none`` (nadie la pide)."""
        key = canonical(name)
        if key not in self.rows:
            return {"paths": [], "total": 0, "more": 0, "origin": "none"}
        found: list[tuple[str, list[str]]] = []

        def walk(node: str, trail: list[str], want: str) -> None:
            """Los caminos que acaban en el origen ``want``, subiendo solo por donde se llega a él."""
            if len(found) >= MAX_PATHS:
                return
            line = [node, *trail]
            if self.root_of(node) == want:
                found.append((want, line))
            for parent in self.parents.get(node, []):
                if parent not in line and want in self.roots_above(parent):
                    walk(parent, line, want)

        # Primero los de StorageWeb y luego los de las herramientas: con muchos caminos, el recorte de MAX_PATHS
        # nunca deja fuera los de StorageWeb (aunque cuelgue de una cadena larga de herramientas)
        for want in ("storageweb", "tools"):
            walk(key, [], want)
        found.sort(key=lambda p: (p[0] != "storageweb", len(p[1]), [self._sort_key(k) for k in p[1]]))
        paths = []
        for root, line in found:
            top = self.rows[line[0]]
            paths.append({"root": root, "steps": [self.name(k) for k in line],
                          "feature": str(top.get("feature") or "") if top.get("group") == "optional" else "",
                          "included": top.get("group") == "javascript"})
        roots = self.roots_above(key)          # de todo lo que hay por encima, no solo de los caminos contados
        origin = "storageweb" if "storageweb" in roots else ("tools" if roots else "none")
        return {"paths": paths[:SHOWN_PATHS], "total": len(paths), "more": max(0, len(paths) - SHOWN_PATHS),
                "origin": origin}

    # ---------------------------------------------------------------- Árbol

    def _closure(self, key: str, links: dict[str, list[str]]) -> frozenset:
        """Todo lo que se alcanza desde ``key`` siguiendo ``links`` (sin ella), a cualquier profundidad; un ciclo no
        da vueltas ni deja nada a medias."""
        out: set[str] = set()
        todo = list(links.get(key, []))
        while todo:
            node = todo.pop()
            if node == key or node in out:
                continue
            out.add(node)
            todo.extend(links.get(node, []))
        return frozenset(out)

    def reach(self, key: str) -> frozenset:
        """Todo lo que cuelga de ``key`` (sin ella), a cualquier profundidad."""
        if key not in self._reach:
            self._reach[key] = self._closure(key, self.children)
        return self._reach[key]

    def roots_above(self, key: str) -> set[str]:
        """De qué orígenes cuelga ``key`` (``storageweb``, ``tools``), ella incluida: por quién la pide, a cualquier
        altura."""
        if key not in self._up:
            self._up[key] = self._closure(key, self.parents)
        return {r for r in (self.root_of(k) for k in (key, *self._up[key])) if r}

    def _tally(self, keys) -> dict:
        states = [state_of(self.rows[k]) for k in keys]
        return {"count": len(states), "new": states.count("new"), "bad": states.count("bad"),
                "unknown": states.count("unknown")}

    def tree(self) -> list[dict]:
        """Las ramas de la vista Árbol: StorageWeb (lo que pide siempre, cada extra, lo de desarrollar), las incluidas
        (JavaScript) y las que nadie pide. Cada nudo, entero la primera vez que sale y luego ``again`` («ya arriba»);
        con lo que tiene dentro contado (``count``, ``new``, ``bad``: todo lo que cuelga, aunque salga en otra rama).
        Las de arriba de cada rama (lo que pide StorageWeb, cada extra…) salen enteras ahí aunque otra también las
        pida: dentro de otra son ``again`` con ``where`` ``above`` o ``below`` (dónde está la entera)."""
        seen: set[str] = set()
        top_keys = {k for k, r in self.rows.items() if r.get("group") in ROOTS}

        def node(key: str, trail: tuple) -> dict:
            row = self.rows[key]
            again = key in seen or (bool(trail) and key in top_keys)
            item = {"key": key, "row": row, "state": state_of(row), "again": again, "children": [],
                    "where": "above" if key in seen else "below", **self._tally(self.reach(key))}
            if item["again"]:
                return item
            seen.add(key)
            item["children"] = [node(child, (*trail, key)) for child in self.children.get(key, [])
                                if child not in trail]
            return item

        def by_group(group: str) -> list[str]:
            return sorted((k for k, r in self.rows.items() if r.get("group") == group), key=self._sort_key)

        def branch(kind: str, label: str, keys: list[str], feature: str = "") -> dict:
            nodes = [node(k, ()) for k in keys]
            inside = set(keys).union(*(self.reach(k) for k in keys)) if keys else set()
            return {"kind": kind, "label": label, "feature": feature, "nodes": nodes, "size": len(keys),
                    **self._tally(inside)}

        own = branch("required", "", by_group("required"))
        extras: dict[str, list[str]] = {}
        for key in by_group("optional"):
            extras.setdefault(str(self.rows[key].get("feature") or ""), []).append(key)
        optional = [branch("optional", "", keys, feature) for feature, keys in sorted(extras.items())]
        tools = branch("tools", "", by_group("tools"))
        included = branch("javascript", "", by_group("javascript"))
        # Las que no cuelgan de nada de lo anterior: las de arriba (sin quien las pida) y, si queda alguna (un ciclo
        # suelto), también
        loose = [k for k in sorted(self.rows, key=self._sort_key) if k not in seen and not self.parents.get(k)]
        nobody = branch("none", "", loose)
        rest = [k for k in sorted(self.rows, key=self._sort_key) if k not in seen]
        if rest:
            nobody["nodes"] += [node(k, ()) for k in rest if k not in seen]
            nobody["size"] = len(nobody["nodes"])
            nobody.update(self._tally(set().union(*({n["key"], *self.reach(n["key"])} for n in nobody["nodes"]))))
        top = [b for b in (own, *optional, tools) if b["nodes"]]
        inside: set[str] = set()
        for b in top:
            for n in b["nodes"]:
                inside |= {n["key"], *self.reach(n["key"])}
        storageweb = {"kind": "storageweb", "branches": top, **self._tally(inside)}
        return [storageweb] + [b for b in (included, nobody) if b["nodes"]]

    # ---------------------------------------------------------------- Diagrama

    def data(self) -> dict:
        """Lo que necesita el diagrama en el navegador: cada biblioteca con su nombre, versión, estado, origen, quién
        la pide y qué pide (por nombre canónico), cuántos caminos llegan a ella, quién frena su versión más nueva
        (``blocked``: el camino que se pinta de su color) y sus vulnerabilidades (``advisories``)."""
        return {key: {"name": self.name(key), "installed": str(row.get("installed") or ""),
                      "latest": str(row.get("latest") or "") if row.get("state") == "behind" else "",
                      "state": state_of(row), "group": str(row.get("group") or ""),
                      "feature": str(row.get("feature") or ""), "vulns": len(row.get("vulns") or []),
                      "parents": self.parents.get(key, []), "children": self.children.get(key, []),
                      "paths": self.paths(key)["total"],
                      # Sus avisos: qué fallo, su gravedad (y la puntuación si es la calculada) y dónde leerlo
                      "release_url": str(row.get("url") or "") if row.get("state") == "behind" else "",
                      "advisories": [{"id": str(v.get("id") or ""), "url": str(v.get("url") or ""),
                                      "cve": str(v.get("cve") or ""), "cve_url": str(v.get("cve_url") or ""),
                                      "severity": str(v.get("severity") or ""),
                                      "score": v.get("score") if not v.get("published") else None,
                                      "summary": str(v.get("summary") or "")} for v in row.get("vulns") or []],
                      "blocked": [canonical(b.get("by")) for b in row.get("blocked") or []
                                  if b.get("by") and b.get("by") != "Python"]}
                for key, row in self.rows.items()}
