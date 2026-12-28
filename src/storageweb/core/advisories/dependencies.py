"""Las dependencias entre las bibliotecas comprobadas (*Seguridad → Vulnerabilidades*): quién pide a quién, a partir
de las filas guardadas por ``advisories.check`` (``group``, ``feature`` y ``required_by`` de cada una). De aquí salen
los caminos de «¿Por qué está instalada?», la vista Árbol y los datos del diagrama (``static/js/admin/advisories.js``).

Todo es puro: lee las filas, nunca lo instalado ni internet. Lo que no tiene ``required_by`` (un resultado de antes)
sale sin caminos ni ramas, sin romper nada.

Cada biblioteca es un nudo con su **clave**: ecosistema y nombre canónico (``pypi-flask``, ``npm-mermaid``; :func:`node_key`),
así que una de Python y otra de JavaScript que se llamen igual son dos. Quien la pide se busca en su mismo ecosistema
(``required_by`` sale de los metadatos de los paquetes de Python: solo nombra paquetes de Python)."""
from __future__ import annotations

from ..diagnostics import canonical

# De dónde cuelga cada origen: lo que pide StorageWeb (siempre o con un extra) y lo que viene copiado con él, de
# StorageWeb; las herramientas de desarrollo, aparte
ROOTS = {"required": "storageweb", "optional": "storageweb", "javascript": "storageweb", "tools": "tools"}
MAX_PATHS = 50              # los caminos que se cuentan como mucho (la biblioteca de abajo de todo puede tener muchos)
PATHS_SHOWN = 5             # los que se enseñan en el globo; el resto, «y N más»
DEFAULT_ECOSYSTEM = "PyPI"  # el de una fila sin él (un resultado de antes)


def node_key(name: str, ecosystem: str = DEFAULT_ECOSYSTEM) -> str:
    """La clave de una biblioteca: ``pypi-flask``. El prefijo es fijo por ecosistema, así que dos nunca chocan."""
    return f"{str(ecosystem or DEFAULT_ECOSYSTEM).lower()}-{canonical(name)}"


def key_of(row: dict) -> str:
    return node_key(str(row.get("name") or ""), str(row.get("ecosystem") or DEFAULT_ECOSYSTEM))


def state_of(row: dict) -> str:
    """``bad`` con vulnerabilidades conocidas, ``behind`` con una versión más nueva, ``unknown`` si no se supo su versión
    más nueva (PyPI o npm no la dijo: no se puede decir que esté al día) y ``ok`` si no."""
    if row.get("vulns"):
        return "bad"
    return {"behind": "behind", "unknown": "unknown"}.get(str(row.get("state") or ""), "ok")


class Graph:
    """Las filas de una comprobación como grafo: ``parents`` (quién pide cada una) y ``children`` (qué pide), por
    nombre canónico; solo entre las comprobadas."""

    def __init__(self, rows: list[dict]):
        """``rows``: las bibliotecas comprobadas, como las guarda ``advisories.check``. Quien pide a otra se busca por
        su nombre dentro del mismo ecosistema; si no está entre las comprobadas, esa relación no sale."""
        self.rows = {key_of(r): r for r in rows if r.get("name")}
        self.parents: dict[str, list[str]] = {}
        self.children: dict[str, list[str]] = {k: [] for k in self.rows}
        for k, row in self.rows.items():
            mine = []
            for name in row.get("required_by") or []:
                parent = node_key(name, self._ecosystem(k))           # quien la pide, de su mismo ecosistema
                if parent in self.rows and parent != k and parent not in mine:
                    mine.append(parent)
                    self.children[parent].append(k)
            self.parents[k] = sorted(mine, key=self._sort_key)
        for k in self.children:
            self.children[k].sort(key=self._sort_key)
        self._reach: dict[str, frozenset] = {}
        self._up: dict[str, frozenset] = {}
        # Los nombres que salen en más de un ecosistema: al enseñarlos, con el suyo (``mermaid · npm``)
        seen: dict[str, set[str]] = {}
        for k, row in self.rows.items():
            seen.setdefault(canonical(row.get("name")), set()).add(self._ecosystem(k))
        self._repeated = {name for name, ecosystems in seen.items() if len(ecosystems) > 1}

    state = staticmethod(state_of)           # para las plantillas: advisories_graph.state(fila)
    key_of = staticmethod(key_of)            # y advisories_graph.key_of(fila)

    def _ecosystem(self, k: str) -> str:
        return str(self.rows[k].get("ecosystem") or DEFAULT_ECOSYSTEM)

    def _sort_key(self, key: str) -> str:
        return str(self.rows[key].get("name") or key).lower()

    def name(self, key: str) -> str:
        return str(self.rows[key].get("name") or key)

    def label(self, key: str) -> str:
        """Su nombre para enseñarlo; si otro ecosistema tiene una con el mismo, con el suyo: ``mermaid · npm``."""
        name = self.name(key)
        return f"{name} · {self._ecosystem(key)}" if canonical(name) in self._repeated else name

    def root_of(self, key: str) -> str | None:
        return ROOTS.get(str(self.rows[key].get("group") or ""))

    # ---------------------------------------------------------------- ¿Por qué está instalada?

    def paths(self, which: str | dict) -> dict:
        """Los caminos hasta ``name`` desde StorageWeb o las herramientas: ``{"paths": [{"root", "feature",
        "steps"}], "total", "more_count", "origin"}``. ``steps`` va de arriba abajo (la última es ella); ``feature`` es el
        extra del primer paso (``Opcional: S3``). Primero los de StorageWeb y los cortos. ``origin``: ``storageweb``,
        ``tools`` o ``none`` (nadie la pide). ``which``: su clave o su fila."""
        key = key_of(which) if isinstance(which, dict) else which
        if key not in self.rows:
            return {"paths": [], "total": 0, "more_count": 0, "origin": "none"}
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
            paths.append({"root": root, "steps": [self.label(k) for k in line],
                          "feature": str(top.get("feature") or "") if top.get("group") == "optional" else "",
                          "included": top.get("group") == "javascript"})
        roots = self.roots_above(key)          # de todo lo que hay por encima, no solo de los caminos contados
        origin = "storageweb" if "storageweb" in roots else ("tools" if roots else "none")
        return {"paths": paths[:PATHS_SHOWN], "total": len(paths), "more_count": max(0, len(paths) - PATHS_SHOWN),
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
        """Cuántas hay en ``keys`` por estado; de las que tienen versión nueva, cuántas ya se pueden poner (``ready``)
        y cuántas esperan al plazo (``wait``: ``ripe`` de ``advisories.ripeness``, si las filas lo traen)."""
        keys = list(keys)
        states = [state_of(self.rows[k]) for k in keys]
        ripe = [str(self.rows[k].get("ripe") or "") for k in keys]
        return {"count": len(states), "behind": states.count("behind"), "bad": states.count("bad"),
                "unknown": states.count("unknown"), "ready": ripe.count("ready"), "wait": ripe.count("wait")}

    def tree(self) -> list[dict]:
        """Las ramas de la vista Árbol: StorageWeb (lo que pide siempre, cada extra, lo de desarrollar), las incluidas
        (JavaScript) y las que nadie pide. Cada nudo, entero la primera vez que sale y luego ``again`` («ya arriba»);
        con lo que tiene dentro contado (``count``, ``new``, ``bad``: todo lo que cuelga, aunque salga en otra rama).
        Las de arriba de cada rama (lo que pide StorageWeb, cada extra…) salen enteras ahí aunque otra también las
        pida: dentro de otra son ``again`` con ``position`` ``above`` o ``below`` (dónde está la entera)."""
        seen: set[str] = set()
        top_keys = {k for k, r in self.rows.items() if r.get("group") in ROOTS}

        def node(key: str, trail: tuple) -> dict:
            row = self.rows[key]
            again = key in seen or (bool(trail) and key in top_keys)
            item = {"key": key, "row": row, "state": state_of(row), "again": again, "children": [],
                    "position": "above" if key in seen else "below", **self._tally(self.reach(key))}
            if item["again"]:
                return item
            seen.add(key)
            item["children"] = [node(child, (*trail, key)) for child in self.children.get(key, [])
                                if child not in trail]
            return item

        def by_origin(origin: str) -> list[str]:
            return sorted((k for k, r in self.rows.items() if r.get("group") == origin), key=self._sort_key)

        def branch(kind: str, label: str, keys: list[str], feature: str = "") -> dict:
            nodes = [node(k, ()) for k in keys]
            inside = set(keys).union(*(self.reach(k) for k in keys)) if keys else set()
            return {"kind": kind, "label": label, "feature": feature, "nodes": nodes, "size": len(keys),
                    **self._tally(inside)}

        own = branch("required", "", by_origin("required"))
        extras: dict[str, list[str]] = {}
        for key in by_origin("optional"):
            extras.setdefault(str(self.rows[key].get("feature") or ""), []).append(key)
        optional = [branch("optional", "", keys, feature) for feature, keys in sorted(extras.items())]
        tools = branch("tools", "", by_origin("tools"))
        included = branch("javascript", "", by_origin("javascript"))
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
        return {key: {"name": self.label(key), "ecosystem": self._ecosystem(key),
                      "installed": str(row.get("installed") or ""),
                      "latest": str(row.get("latest") or "") if row.get("state") == "behind" else "",
                      "state": state_of(row), "group": str(row.get("group") or ""),
                      "feature": str(row.get("feature") or ""), "vuln_count": len(row.get("vulns") or []),
                      "parents": self.parents.get(key, []), "children": self.children.get(key, []),
                      "paths": self.paths(key)["total"],
                      # Sus avisos: qué fallo, su gravedad (y la puntuación si es la calculada) y dónde leerlo
                      "release_url": str(row.get("url") or "") if row.get("state") == "behind" else "",
                      # Si ya se puede poner (advisories.ripeness): la versión que se pondría y, si la más nueva
                      # espera al plazo, cuál y qué día estará lista
                      "ripe": str(row.get("ripe") or ""), "to": str(row.get("to") or ""),
                      "later_version": str(row.get("later_version") or ""), "ready_on_text": str(row.get("ready_on_text") or ""),
                      "advisories": [{"id": str(v.get("id") or ""), "url": str(v.get("url") or ""),
                                      "cve": str(v.get("cve") or ""), "cve_url": str(v.get("cve_url") or ""),
                                      "severity": str(v.get("severity") or ""),
                                      "score": v.get("score") if not v.get("severity_published") else None,
                                      "summary": str(v.get("summary") or "")} for v in row.get("vulns") or []],
                      "blocked": [node_key(b["by"], self._ecosystem(key)) for b in row.get("blocked") or []
                                  if b.get("by") and b.get("by") != "Python"]}
                for key, row in self.rows.items()}
