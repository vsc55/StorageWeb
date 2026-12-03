"""La gravedad de un aviso: la puntuación base CVSS 3.x de su vector (lo que define la especificación, no una opinión
de StorageWeb) y su banda (ninguna, baja, moderada, alta, crítica)."""
from __future__ import annotations

_CVSS_W = {
    "AV": {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2},
    "AC": {"L": 0.77, "H": 0.44},
    "UI": {"N": 0.85, "R": 0.62},
    "C": {"H": 0.56, "L": 0.22, "N": 0.0},
    "I": {"H": 0.56, "L": 0.22, "N": 0.0},
    "A": {"H": 0.56, "L": 0.22, "N": 0.0},
}
# Los privilegios dependen del alcance: con el alcance cambiado valían más
_CVSS_PR = {False: {"N": 0.85, "L": 0.62, "H": 0.27}, True: {"N": 0.85, "L": 0.68, "H": 0.50}}
# Las bandas, de menos a más grave (su índice ordena)
RATINGS = ("none", "low", "moderate", "high", "critical")


def _roundup(value: float) -> float:
    """Un decimal, siempre hacia arriba: el redondeo de la especificación, sobre enteros (``math.ceil(x * 10) / 10``
    discrepa de las puntuaciones publicadas cuando el producto se queda un pelo por debajo de una décima)."""
    scaled = int(round(value * 100000))
    if scaled % 10000 == 0:
        return scaled / 100000.0
    return (scaled // 10000 + 1) / 10.0


def cvss_score(vector: str) -> float | None:
    """La puntuación base CVSS 3.x de un vector, o ``None`` si no lo es (desconocido no es 0.0: cero es la de una
    vulnerabilidad sin impacto)."""
    text = str(vector or "")
    if not text.upper().startswith("CVSS:3"):
        return None
    parts = {}
    for chunk in text.split("/")[1:]:
        key, _sep, val = chunk.partition(":")
        parts[key.strip().upper()] = val.strip().upper()
    try:
        changed = parts["S"] == "C"
        av, ac, ui = _CVSS_W["AV"][parts["AV"]], _CVSS_W["AC"][parts["AC"]], _CVSS_W["UI"][parts["UI"]]
        pr = _CVSS_PR[changed][parts["PR"]]
        conf, integ, avail = _CVSS_W["C"][parts["C"]], _CVSS_W["I"][parts["I"]], _CVSS_W["A"][parts["A"]]
    except KeyError:
        return None
    iss = 1.0 - ((1.0 - conf) * (1.0 - integ) * (1.0 - avail))
    impact = 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15 if changed else 6.42 * iss
    if impact <= 0:
        return 0.0
    total = impact + 8.22 * av * ac * pr * ui
    return _roundup(min(total * 1.08 if changed else total, 10.0))


def rating_of(score: float | None) -> str:
    """La banda de una puntuación (``""`` sin puntuación)."""
    if score is None:
        return ""
    if score <= 0:
        return "none"
    if score < 4.0:
        return "low"
    if score < 7.0:
        return "moderate"
    return "high" if score < 9.0 else "critical"
