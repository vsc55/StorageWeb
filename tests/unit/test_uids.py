"""Los uid de cuentas y grupos: los generados nunca caen en el rango reservado de lo que viene de serie."""
import uuid

from storageweb import uids


def test_new_is_a_v4_outside_the_reserved_range():
    made = {uids.new() for _ in range(2000)}
    assert len(made) == 2000
    for value in made:
        assert uuid.UUID(value).version == 4 and not uids.is_reserved(value)


def test_builtin_uids_are_reserved_and_known():
    assert uids.BUILTIN == {uids.GROUP_ADMINS, uids.ACTOR_SYSTEM, uids.ACTOR_CLI}
    assert uids.ACTORS == {"system": uids.ACTOR_SYSTEM, "cli": uids.ACTOR_CLI}
    for value in uids.BUILTIN:
        assert uids.is_reserved(value) and not uids.unknown_reserved(value)
        assert not uids.unknown_reserved(value.upper())       # sin distinguir mayúsculas


def test_reserved_range():
    assert uids.is_reserved("00000000-0000-5000-8000-000000000099")      # grupos
    assert uids.is_reserved("00000000-0000-1000-8000-00000000abcd")      # cuentas
    assert uids.unknown_reserved("00000000-0000-5000-8000-000000000002")  # del rango, pero de nadie
    assert not uids.is_reserved("00000000-0000-4000-8000-000000000001")  # un v4: fuera del rango
    assert not uids.is_reserved("00000000-0000-2000-8000-000000000001")
    assert not uids.is_reserved("admins") and not uids.is_reserved("") and not uids.is_reserved(None)
    assert not uids.unknown_reserved("oid-cualquiera") and not uids.unknown_reserved(None)
