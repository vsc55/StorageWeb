"""Las dependencias entre las bibliotecas comprobadas (core/advisories/dependencies.py): caminos, árbol y datos del diagrama."""
from __future__ import annotations

from storageweb.core.advisories import dependencies


def _row(name, group="other", by=(), state="current", vulns=(), feature="", ecosystem="PyPI"):
    return {"name": name, "group": group, "required_by": list(by), "state": state, "vulns": list(vulns),
            "feature": feature, "installed": "1.0", "latest": "2.0" if state == "behind" else "1.0",
            "ecosystem": ecosystem}


def K(name, ecosystem="PyPI"):          # noqa: N802 (corta, como U()/G() de tests/helpers)
    """La clave de una biblioteca en el grafo (ecosistema y nombre canónico)."""
    return dependencies.node_key(name, ecosystem)


ROWS = [
    _row("Flask", "required"),
    _row("Werkzeug", "required", by=["Flask"]),
    _row("Jinja2", by=["Flask", "mkdocs"]),
    _row("MarkupSafe", by=["Jinja2", "Werkzeug", "mkdocs"]),
    _row("boto3", "optional", feature="S3", state="behind"),
    _row("botocore", by=["boto3", "s3transfer"], vulns=[{"id": "X"}]),
    _row("s3transfer", by=["boto3"]),
    _row("mkdocs", "tools"),
    _row("mermaid", "javascript", ecosystem="npm"),
    _row("pip"),
    _row("suelta", by=["no-comprobada"]),
]


def test_paths_go_from_storageweb_or_the_tools_down_to_the_library():
    graph = dependencies.Graph(ROWS)
    found = graph.paths(K("markupsafe"))
    steps = [p["steps"] for p in found["paths"]]
    assert ["Werkzeug", "MarkupSafe"] in steps and ["Flask", "Jinja2", "MarkupSafe"] in steps
    assert ["Flask", "Werkzeug", "MarkupSafe"] in steps
    assert found["origin"] == "storageweb" and found["total"] == 5        # 3 desde StorageWeb, 2 desde mkdocs
    # Primero los de StorageWeb, los cortos antes; los de las herramientas, al final
    assert found["paths"][0]["root"] == "storageweb" and found["paths"][-1]["root"] == "tools"
    assert found["more_count"] == 0
    many = dependencies.Graph([_row("top", "required")] + [_row(f"m{i}", by=["top"]) for i in range(7)]
                              + [_row("abajo", by=[f"m{i}" for i in range(7)])]).paths(K("abajo"))
    assert many["total"] == 7 and len(many["paths"]) == dependencies.PATHS_SHOWN and many["more_count"] == 2
    # Con un extra: su nombre en el primer paso
    boto = graph.paths(K("botocore"))
    assert {p["feature"] for p in boto["paths"]} == {"S3"} and boto["total"] == 2
    assert graph.paths(K("mermaid", "npm"))["paths"][0]["included"]
    # Nadie la pide, o la pide una que no se comprobó: sin caminos
    assert graph.paths(K("pip")) == {"paths": [], "total": 0, "more_count": 0, "origin": "none"}
    assert graph.paths(K("suelta"))["origin"] == "none"
    assert graph.paths(K("no-existe"))["total"] == 0


def test_the_tree_shows_each_library_once_and_counts_what_is_inside():
    graph = dependencies.Graph(ROWS)
    tree = graph.tree()
    storageweb, *rest = tree
    kinds = [b["kind"] for b in storageweb["branches"]]
    assert kinds == ["required", "optional", "tools"]
    assert [b["kind"] for b in rest] == ["javascript", "none"]
    required = storageweb["branches"][0]
    flask = next(n for n in required["nodes"] if n["key"] == K("flask"))
    # Werkzeug la pide StorageWeb: dentro de Flask es «más abajo» (sale entera en su sitio, arriba de la rama)
    inner = {c["key"]: c for c in flask["children"]}
    assert inner[K("werkzeug")]["again"] and inner[K("werkzeug")]["position"] == "below"
    assert not inner[K("jinja2")]["again"]
    markup = inner[K("jinja2")]["children"][0]
    assert markup["key"] == K("markupsafe") and not markup["again"]
    werkzeug = next(n for n in required["nodes"] if n["key"] == K("werkzeug"))
    assert werkzeug["children"][0]["again"] and werkzeug["children"][0]["position"] == "above"
    # Lo de dentro, contado: botocore (vulnerabilidades) cuelga de boto3 (versión nueva)
    s3 = storageweb["branches"][1]
    assert s3["feature"] == "S3" and s3["bad"] == 1 and s3["behind"] == 1
    boto3 = s3["nodes"][0]
    assert boto3["state"] == "behind" and boto3["bad"] == 1 and boto3["count"] == 2
    assert storageweb["bad"] == 1
    nobody = rest[1]
    assert {n["key"] for n in nobody["nodes"]} == {K("pip"), K("suelta")}


def test_cycles_do_not_loop():
    rows = [_row("a", "required", by=["b"]), _row("b", by=["a"])]
    graph = dependencies.Graph(rows)
    assert graph.reach(K("a")) == {K("b")}
    assert graph.paths(K("b"))["total"] == 1
    assert graph.tree()[0]["branches"][0]["nodes"][0]["children"][0]["key"] == K("b")


def test_data_for_the_diagram():
    data = dependencies.Graph(ROWS).data()
    assert data[K("botocore")]["state"] == "bad" and data[K("botocore")]["parents"] == [K("boto3"), K("s3transfer")]
    assert data[K("boto3")]["children"] == [K("botocore"), K("s3transfer")] and data[K("boto3")]["latest"] == "2.0"
    assert data[K("flask")]["latest"] == ""
    # Sus avisos, para el diagrama: qué fallo, su gravedad y dónde leerlo
    vulnerable = dependencies.Graph([_row("x", vulns=[{"id": "GHSA-1", "url": "https://osv.dev/GHSA-1", "severity": "high",
                                                        "score": 8.1, "published": False, "summary": "Algo",
                                                        "cve": "CVE-2024-1234",
                                                        "cve_url": "https://www.cve.org/CVERecord?id=CVE-2024-1234"}])]).data()
    assert vulnerable[K("x")]["advisories"] == [{"id": "GHSA-1", "url": "https://osv.dev/GHSA-1", "cve": "CVE-2024-1234",
                                              "cve_url": "https://www.cve.org/CVERecord?id=CVE-2024-1234",
                                              "severity": "high", "score": 8.1, "summary": "Algo"}]
    newer = dependencies.Graph([{**_row("y", state="behind"), "url": "https://pypi.org/project/y/2.0/"}]).data()
    assert newer[K("y")]["release_url"] == "https://pypi.org/project/y/2.0/"
    assert data[K("flask")]["advisories"] == []
    # Un resultado de antes, sin required_by: sin ramas, sin romper
    old = dependencies.Graph([{"name": "x", "group": "other"}])
    assert old.paths(K("x"))["total"] == 0 and old.tree()[-1]["kind"] == "none"


def test_a_cycle_does_not_leave_half_a_closure():
    """alpha → beta → alpha y alpha → charlie: lo que cuelga de beta incluye a charlie, se pregunte en el orden que se
    pregunte (antes, preguntar primero por alpha dejaba guardado a beta sin charlie)."""
    rows = [_row("alpha", by=["beta"]), _row("beta", by=["alpha"]), _row("charlie", by=["alpha"])]
    first = dependencies.Graph(rows)
    first.reach(K("alpha"))
    assert first.reach(K("beta")) == {K("alpha"), K("charlie")}
    assert dependencies.Graph(rows).reach(K("beta")) == {K("alpha"), K("charlie")}


def test_a_loose_cycle_is_counted():
    """Un ciclo que nadie pide entra al final en «Nadie las pide», con lo que tiene contado."""
    rows = [_row("uno", by=["dos"], state="behind"), _row("dos", by=["uno"], vulns=[{"id": "X"}])]
    nobody = dependencies.Graph(rows).tree()[-1]
    assert nobody["kind"] == "none" and nobody["size"] == 1
    assert (nobody["count"], nobody["behind"], nobody["bad"]) == (2, 1, 1)


def test_the_origin_does_not_depend_on_the_paths_counted():
    """Con más caminos de las herramientas que MAX_PATHS (delante por orden alfabético), el de StorageWeb se cuenta
    igual y sale el primero."""
    many = dependencies.MAX_PATHS + 5
    rows = [_row(f"tool{i}", "tools") for i in range(many)]
    rows += [_row("zzz-de-storageweb", "required"), _row("abajo", by=[*(f"tool{i}" for i in range(many)),
                                                                     "zzz-de-storageweb"])]
    found = dependencies.Graph(rows).paths(K("abajo"))
    assert found["origin"] == "storageweb" and found["paths"][0]["root"] == "storageweb"



def test_a_long_chain_of_tools_does_not_hide_storageweb():
    """Una cadena de más de MAX_PATHS bibliotecas de las herramientas que acaba en una que pide StorageWeb: cada una
    es un camino de las herramientas, pero el de StorageWeb (al final de la cadena) se cuenta igual."""
    many = dependencies.MAX_PATHS + 5
    rows = [_row("de-storageweb", "required")]
    rows += [_row(f"t{i:03d}", "tools", by=[f"t{i + 1:03d}" if i + 1 < many else "de-storageweb"])
             for i in range(many)]
    rows.append(_row("abajo", by=["t000"]))
    found = dependencies.Graph(rows).paths(K("abajo"))
    assert found["origin"] == "storageweb" and found["paths"][0]["root"] == "storageweb"
    assert found["paths"][0]["steps"][0] == "de-storageweb" and found["total"] == dependencies.MAX_PATHS


def test_a_library_whose_newest_version_is_not_known_is_not_ok():
    """Sin saber su versión más nueva (PyPI o npm no la dijo) es ``unknown``, contada aparte: no «al día»."""
    rows = [_row("raiz", "required"), _row("hoja", by=["raiz"], state="unknown")]
    graph = dependencies.Graph(rows)
    assert dependencies.state_of(graph.rows[K("hoja")]) == "unknown"
    assert dependencies.state_of(_row("x", state="unknown", vulns=[{"id": "X"}])) == "bad"
    assert graph.tree()[0]["unknown"] == 1 and graph.data()[K("hoja")]["state"] == "unknown"


def test_the_same_name_in_python_and_javascript_is_two_libraries():
    """Una de PyPI y otra de npm que se llaman igual son dos nudos (la clave lleva el ecosistema): ninguna pisa a la
    otra, cada una con quien la pide (de su ecosistema) y sus avisos; al enseñarlas, el nombre lleva el ecosistema."""
    rows = [_row("raiz", "required"), _row("mermaid", by=["raiz"], state="behind"),
            _row("mermaid", "javascript", vulns=[{"id": "GHSA-js"}], ecosystem="npm"),
            _row("raiz", "javascript", ecosystem="npm")]
    graph = dependencies.Graph(rows)
    py, js = K("mermaid"), K("mermaid", "npm")
    assert py != js and {py, js} <= set(graph.rows)
    assert graph.parents[py] == [K("raiz")] and graph.parents[js] == []          # «raiz» de npm no la pide
    data = graph.data()
    assert data[py]["state"] == "behind" and data[js]["state"] == "bad" and data[js]["advisories"][0]["id"] == "GHSA-js"
    assert data[py]["name"] == "mermaid · PyPI" and data[js]["name"] == "mermaid · npm"
    assert graph.paths(rows[1])["paths"][0]["steps"] == ["raiz · PyPI", "mermaid · PyPI"]
    assert dependencies.Graph([_row("flask")]).label(K("flask")) == "flask"        # sin repetir, el nombre solo


def test_ready_and_waiting_are_counted_apart():
    """El árbol cuenta aparte las listas para actualizar y las que esperan al plazo (``ripe``, de
    advisories.ripeness); el diagrama recibe la versión que se pondría y el día en que estará lista."""
    rows = [_row("top", "required"),
            {**_row("a", by=["top"], state="behind"), "latest": "2.0", "ripe": "ready", "to": "2.0"},
            {**_row("b", by=["top"], state="behind"), "latest": "3.0", "ripe": "wait", "to": "3.0",
             "ready_on_text": "11 dic"},
            {**_row("c", by=["top"], state="behind"), "latest": "5.0", "ripe": "ready", "to": "4.0", "later_version": "5.0",
             "ready_on_text": "12 dic"}]
    graph = dependencies.Graph(rows)
    [own] = graph.tree()[0]["branches"]
    assert own["ready"] == 2 and own["wait"] == 1 and own["behind"] == 3
    data = graph.data()
    assert data[K("b")]["ripe"] == "wait" and data[K("b")]["ready_on_text"] == "11 dic"
    assert data[K("c")]["to"] == "4.0" and data[K("c")]["later_version"] == "5.0"
