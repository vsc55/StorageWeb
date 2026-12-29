"""Backends de almacenamiento (disco local, S3, SMB, SFTP, FTP, WebDAV, Azure) con la misma batería de pruebas."""
import pytest
from tests.helpers import S, L

from storageweb.core import backends, locations
from storageweb.core.backends import BackendError, LocalBackend, UnavailableBackend
from storageweb.core.backends.s3 import S3Backend
from storageweb.core.backends.smb import SMBBackend
from storageweb.core.safe_paths import PathError

from storageweb.core.backends.azure import AzureBlobBackend
from storageweb.core.backends.ftp import FTPBackend, FTPConnector
from storageweb.core.backends.sftp import SFTPBackend
from storageweb.core.backends.webdav import WebDAVBackend

from tests.fakes import (ClientError, FakeAzureContainer, FakeFTP, FakeS3, FakeSFTPSession, FakeSMB,
                         fake_webdav_client)


@pytest.fixture(params=["local", "s3", "smb", "sftp", "ftp", "ftp-sin-mlsd", "webdav", "azure"])
def backend(request, tmp_path):
    staging = tmp_path / "staging"
    remote = tmp_path / "remoto"
    if request.param == "local":
        (tmp_path / "disk").mkdir()
        return LocalBackend(tmp_path / "disk", staging)
    if request.param == "s3":
        return S3Backend(FakeS3(), "bucket", "pre/fijo", staging)
    if request.param == "smb":
        (tmp_path / "smb" / "nas" / "files" / "base").mkdir(parents=True)
        return SMBBackend(FakeSMB(tmp_path / "smb"), "nas", "files", "base", staging)
    remote.mkdir()
    if request.param == "sftp":
        return SFTPBackend(FakeSFTPSession(remote), "/srv/base", staging)
    if request.param.startswith("ftp"):
        connector = FTPConnector({"host": "ftp", "tls": False},
                                 ftp_class=FakeFTP(remote, mlsd=request.param == "ftp"))
        return FTPBackend(connector, "/datos/base", staging)
    if request.param == "webdav":
        return WebDAVBackend(fake_webdav_client(remote), "carpeta con espacios/base", staging)
    return AzureBlobBackend(FakeAzureContainer(), "pre/fijo", staging)


def _put(backend, tmp_path, rel: str, data: bytes) -> None:
    local = backend.staging_dir("") / "tmp.part"
    local.write_bytes(data)
    backend.store(local, rel)
    assert not local.exists()


def test_root_and_mkdir(backend, tmp_path):
    backend.ensure_root()
    assert backend.root_exists() and backend.is_dir("")
    backend.mkdir("informes")
    assert backend.is_dir("informes") and not backend.is_file("informes")
    with pytest.raises(FileExistsError):
        backend.mkdir("informes")
    assert backend.stat("nada") is None


def test_store_list_open_and_seek(backend, tmp_path):
    backend.ensure_root()
    backend.mkdir("docs")
    data = bytes(range(256)) * 10
    _put(backend, tmp_path, "docs/a.bin", data)
    _put(backend, tmp_path, "docs/b.txt", b"hola")
    backend.mkdir("docs/sub")
    entries = {e.name: e for e in backend.listdir("docs")}
    assert set(entries) == {"a.bin", "b.txt", "sub"}
    assert entries["a.bin"].size == len(data) and not entries["a.bin"].is_dir and entries["sub"].is_dir
    assert entries["a.bin"].mtime > 0
    fh, size, _mtime = backend.open("docs/a.bin")
    with fh:
        assert size == len(data)
        fh.seek(1000)
        assert fh.read(10) == data[1000:1010]
        fh.seek(0)
        assert fh.read() == data
    with pytest.raises(FileNotFoundError):
        backend.open("docs/sub")


def test_an_s3_that_does_not_copy_folder_markers(tmp_path):
    """SeaweedFS no encuentra los marcadores de las carpetas al copiarlos: la carpeta se mueve igual."""
    class Picky(FakeS3):
        def copy_object(self, Bucket, Key, CopySource):
            if CopySource["Key"].endswith("/") or CopySource["Key"] not in self.objects:
                raise ClientError("NoSuchKey")
            super().copy_object(Bucket, Key, CopySource)
    s3 = Picky()
    backend = S3Backend(s3, "bucket", "", tmp_path)
    backend.mkdir("a")
    _put(backend, tmp_path, "a/f.txt", b"uno")
    backend.mkdir("a/sub")
    gone = []
    s3.delete_object = lambda Bucket, Key: (gone.append(Key), FakeS3.delete_object(s3, Bucket, Key))
    backend.move("a", "b")
    assert sorted(s3.objects) == ["b/", "b/f.txt", "b/sub/"]
    assert gone == ["a/sub/", "a/f.txt", "a/"], "la carpeta, después de lo que tiene dentro"
    with pytest.raises(ClientError):                 # lo demás sí es un error: no se inventa un archivo vacío
        backend._move_object("no-está.txt", "c.txt")


def test_move_and_copy(backend, tmp_path):
    backend.ensure_root()
    backend.mkdir("a")
    backend.mkdir("b")
    _put(backend, tmp_path, "a/f.txt", b"uno")
    backend.mkdir("a/sub")
    _put(backend, tmp_path, "a/sub/g.txt", b"dos")
    # Mover un archivo a otra carpeta y una carpeta entera dentro de otra
    assert backend.move("a/f.txt", "b/f.txt") == "b/f.txt"
    assert backend.stat("a/f.txt") is None and backend.is_file("b/f.txt")
    backend.move("a/sub", "b/sub")
    assert backend.is_file("b/sub/g.txt") and backend.stat("a/sub") is None
    with pytest.raises(FileExistsError):
        backend.move("b/f.txt", "b/sub/g.txt")
    with pytest.raises(FileNotFoundError):
        backend.move("b/f.txt", "no-existe/f.txt")
    with pytest.raises(BackendError):
        backend.move("b", "b/sub/b")  # una carpeta dentro de sí misma
    # Copiar un archivo y una carpeta con su contenido
    backend.copy("b/f.txt", "a/copia.txt")
    backend.copy("b", "a/b2")
    fh, _, _ = backend.open("a/b2/sub/g.txt")
    with fh:
        assert fh.read() == b"dos"
    assert backend.is_file("b/f.txt") and backend.is_file("a/copia.txt")
    with pytest.raises(BackendError):
        backend.copy("a", "a/dentro")


def test_copy_between_backends(backend, tmp_path):
    """De cualquier almacenamiento al disco local (y vuelta): lo que hace WebDAV entre carpetas."""
    backend.ensure_root()
    backend.mkdir("d")
    _put(backend, tmp_path, "d/x.bin", bytes(range(256)) * 50)
    (tmp_path / "otro").mkdir()
    local = LocalBackend(tmp_path / "otro", tmp_path / "st2")
    backends.copy_between(backend, "d", local, "copia")
    assert (tmp_path / "otro" / "copia" / "x.bin").read_bytes() == bytes(range(256)) * 50
    backends.copy_between(local, "copia/x.bin", backend, "d/vuelta.bin")
    assert backend.stat("d/vuelta.bin").size == 256 * 50


def test_unique_rel_rename_and_delete(backend, tmp_path):
    backend.ensure_root()
    _put(backend, tmp_path, "a.txt", b"1")
    assert backend.unique_rel("", "a.txt") == "a (1).txt"
    assert backend.rename("a.txt", "b.txt") == "b.txt"
    assert backend.stat("a.txt") is None and backend.is_file("b.txt")
    backend.mkdir("dir")
    backend.mkdir("dir/sub")
    _put(backend, tmp_path, "dir/sub/x.txt", b"x")
    with pytest.raises(FileExistsError):
        backend.rename("dir", "b.txt")
    backend.rename("dir", "carpeta")
    assert backend.is_file("carpeta/sub/x.txt") and backend.stat("dir") is None
    backend.delete("carpeta")
    assert backend.stat("carpeta") is None and backend.stat("carpeta/sub/x.txt") is None
    assert [e.name for e in backend.listdir("")] == ["b.txt"]


def test_paths_never_leave_the_root(backend):
    for bad in ("../x", "a/../../x", "C:/Windows"):
        with pytest.raises(PathError):
            backend.stat(bad)


def test_clean_rel():
    assert backends.clean_rel("/a//b/./c/") == "a/b/c"
    assert backends.clean_rel("a\\b") == "a/b"
    assert backends.clean_rel("") == ""
    assert backends.join_rel("", "a", "", "b") == "a/b"
    assert backends.parent_rel("a/b/c") == "a/b" and backends.parent_rel("a") == ""


def test_same_or_inside(tmp_path, monkeypatch):
    """Si dos rutas son la misma cosa: sin mayúsculas donde el almacenamiento no las distingue."""
    from storageweb.core.backends import base
    from storageweb.core.safe_paths import is_internal_name
    disk = LocalBackend(tmp_path, tmp_path)
    for caseless in (True, False):
        monkeypatch.setattr(base, "CASELESS_DISK", caseless)
        assert disk.same_or_inside("a/b", "a") and disk.same_or_inside("a", "a/") and not disk.same_or_inside("ab", "a")
        assert disk.same_or_inside("A/b", "a") is caseless
    disk.windows_names = True  # un servidor Windows (SFTP, FTP, WebDAV) o SMB: nunca distinguen
    assert disk.same_or_inside("A.TXT", "a.txt")
    assert is_internal_name(".SW-Trash") and is_internal_name(".SW-UPLOAD-1.part") and not is_internal_name("sw-trash")


def test_s3_paginates_and_maps_errors(tmp_path):
    s3 = FakeS3(page_size=1)
    backend = S3Backend(s3, "bucket", "", tmp_path)
    for i in range(5):
        s3.put(f"f{i}.txt", b"x")
    s3.put("d/z.txt", b"z")
    assert sorted(e.name for e in backend.listdir("")) == ["d", "f0.txt", "f1.txt", "f2.txt", "f3.txt", "f4.txt"]
    assert backend.is_dir("d")
    s3.fail = "AccessDenied"
    with pytest.raises(BackendError, match="S3"):
        backend.listdir("")
    with pytest.raises(BackendError, match="no existe"):
        S3Backend(FakeS3(), "otro", "", tmp_path).check()


def test_s3_reads_only_from_the_requested_offset(tmp_path):
    s3 = FakeS3()
    s3.put("big.bin", bytes(1000))
    fh, size, _ = S3Backend(s3, "bucket", "", tmp_path).open("big.bin")
    fh.seek(990)
    assert fh.read() == bytes(10) and size == 1000
    assert s3.calls.count("get_object") == 1


def test_unavailable_backend(tmp_path):
    backend = UnavailableBackend("sin conexión", tmp_path)
    for call in (backend.root_exists, lambda: backend.listdir(""), lambda: backend.stat("a"), backend.check):
        with pytest.raises(BackendError, match="sin conexión"):
            call()


def test_backend_for_and_client_cache(tmp_path, monkeypatch):
    made = []
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "s3", lambda loc: made.append(loc) or FakeS3(loc["bucket"]))
    backends.clear_cache()
    loc = {"uid": L("s3"), "label": "s3", "type": "s3", "bucket": "bucket", "prefix": "base"}
    first = backends.backend_for(loc, "docs", tmp_path)
    assert isinstance(first, S3Backend) and first.prefix == "base/docs"
    backends.backend_for(loc, "otra", tmp_path)
    assert len(made) == 1  # un cliente por ubicación
    backends.backend_for({**loc, "secret_key": "nuevo"}, "", tmp_path)
    assert len(made) == 2  # credenciales nuevas: cliente nuevo

    def broken(_loc):
        raise RuntimeError("DNS")
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "smb", broken)
    failed = backends.backend_for({"uid": L("nas"), "label": "nas", "type": "smb", "host":"x", "share": "y"}, "", tmp_path)
    assert isinstance(failed, UnavailableBackend) and "DNS" in failed.message
    assert locations.connection_error({"data_dir": str(tmp_path)}, {"uid": L("nas"), "label": "nas", "type": "smb", "host": "x",
                                                         "share": "y"})
    backends.clear_cache()


def test_missing_library_is_reported(tmp_path, monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_boto(name, *args, **kwargs):
        if name in ("boto3", "smbclient"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", no_boto)
    backends.clear_cache()
    backend = backends.backend_for({"uid": L("s3"), "label": "s3", "type": "s3", "bucket": "b"}, "", tmp_path)
    assert isinstance(backend, UnavailableBackend) and "boto3" in backend.message
    backend = backends.backend_for({"uid": L("nas"), "label": "nas", "type": "smb", "host":"s", "share": "x"}, "", tmp_path)
    assert isinstance(backend, UnavailableBackend) and "smbprotocol" in backend.message


def test_locations_helpers():
    s3 = {"uid": L("s3"), "label": "S3", "type": "s3", "bucket": "b", "prefix": "p"}
    nas = {"uid": L("nas"), "label": "NAS", "type": "smb", "host":"srv", "share": "files", "path": "sw"}
    assert locations.describe(s3, "docs") == "s3://b/p/docs"
    assert locations.describe(nas) == "\\\\srv\\files\\sw"
    cfg = {"storage": {"locations": [s3, nas], "home_location": L("nas"),
                       "shares": [{"uid": S("docs"), "address": "docs", "label": "Docs", "location_uid": L("s3"), "path": "docs"}]}}
    assert locations.where(cfg, L("s3"), "docs") == "s3://b/p/docs"
    assert locations.where(cfg, "", "/srv/x") == "/srv/x"
    assert locations.use_labels(cfg, L("s3")) == ["Docs"]
    assert locations.use_labels(cfg, L("nas")) == ["Carpetas personales"]
    with pytest.raises(locations.LocationError, match="Docs"):
        locations.remove(cfg, L("s3"))
    assert locations.local_exists(L("s3"), "docs") is None
    stored = {**nas, "password": "viejo", "username": "u", "port": 445, "encrypt": True}
    form = {"label": "NAS 2", "host":"srv2", "share": "files", "path": "", "username": "u", "password": "",
            "port": "445", "encrypt": "on"}
    # Otro servidor con la contraseña vacía: no se reusa la guardada (iría a otro sitio), se pide otra vez
    with pytest.raises(locations.LocationError, match="srv2|Servidor"):
        locations.from_form(form, stored)
    edited = locations.from_form({**form, "host": stored["host"]}, stored)
    assert edited["password"] == "viejo" and edited["uid"] == L("nas") and edited["label"] == "NAS 2"
    assert locations.from_form({**form, "password": "nuevo"}, stored)["password"] == "nuevo"
    # Quitar un interruptor de protección (aquí, cifrar en SMB; en FTP, TLS o comprobar el certificado; en WebDAV, el
    # certificado) con la contraseña vacía: tampoco se reusa, se mandaría con menos protección
    same_server = {**form, "host": stored["host"]}
    with pytest.raises(locations.LocationError, match="Cifrar|encrypt"):
        locations.from_form({k: v for k, v in same_server.items() if k != "encrypt"}, stored)


def test_a_draft_client_is_its_own_and_is_closed(monkeypatch):
    """Probar algo sin guardar usa un cliente propio (no el de la caché, que comparten las ubicaciones guardadas) y lo
    cierra al acabar."""
    closed = []

    class Client:
        def close(self):
            closed.append(self)

    monkeypatch.setitem(backends.CLIENT_FACTORIES, "smb", lambda loc: Client())
    backends.clear_cache()
    loc = {"type": "smb", "host":"srv", "share": "s"}
    mine = backends.new_client(loc)
    assert isinstance(mine, Client) and backends._clients == {}               # fuera de la caché
    other = backends.new_client(dict(loc))                                    # otra prueba idéntica a la vez
    assert other is not mine
    backends.close_client(mine)
    assert closed == [mine]                                                   # la otra sigue con el suyo abierto


class _Trickle:
    """Un lector remoto que da un byte en cada lectura (lo que puede hacer SFTP o una respuesta HTTP por trozos)."""

    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def read(self, size=-1):
        if size is None or size < 0:
            piece, self.pos = self.data[self.pos:], len(self.data)
            return piece
        piece = self.data[self.pos:self.pos + min(size, 1)]
        self.pos += len(piece)
        return piece

    def seek(self, pos):
        self.pos = pos

    def close(self):
        pass


class _RemoteFile:
    def __init__(self, data: bytes):
        self.data = data

    def local_path(self, rel):
        return None

    def open(self, rel):
        return _Trickle(self.data), len(self.data), 0


def test_read_at_keeps_reading_a_remote_file_until_it_has_enough(tmp_path):
    remote = _RemoteFile(b"0123456789")
    assert backends.read_at(remote, "a.txt", 0, 4) == b"0123"          # antes: solo b"0" (una lectura)
    assert backends.read_at(remote, "a.txt", 6, 100) == b"6789"
    assert backends.read_at(remote, "a.txt") == b"0123456789"
    (tmp_path / "b.txt").write_bytes(b"abcdef")
    assert backends.read_at(LocalBackend(tmp_path, tmp_path), "b.txt", 2, 3) == b"cde"
