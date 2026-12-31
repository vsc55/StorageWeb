"""Operaciones sobre archivos, sobre cualquier almacenamiento (disco, S3, SMB…) a través de los backends de cada
carpeta y respetando lo oculto para todos (``storage.hidden_patterns``). Los permisos los comprueba quien llama (la web, la API,
la unidad de red, las tareas). Las columnas del explorador son ``core/browse.py``. Un módulo por tema; este, solo
reexporta lo que se usa desde fuera (``files.transfer_item``…):

* ``common.py``   — ``FilesError``
* ``paths.py``    — lo que acompaña a una ruta que cambia o desaparece: favoritos, enlaces, recientes, un acceso directo
* ``upload.py``   — recibir un archivo subido (nombre, tamaño, cuota)
* ``transfer.py`` — mover y copiar, con los conflictos de nombre
* ``placing.py``  — ponerlo en su sitio, también encima de lo que hay, sin perder lo de antes si falla
* ``locks.py``    — los bloqueos de la unidad de red: quién tiene algo en uso, y que nadie se lo cambie
* ``saving.py``   — reconocer cuándo un programa guarda un documento apartando el de antes
* ``properties.py`` — lo que un programa le apunta a un archivo por la unidad de red (sus fechas, sus atributos)
* ``operations.py`` — lo que mueve, sustituye o borra, apuntado por si el servidor se corta a mitad
* ``zip.py``      — descargar como ZIP, en streaming y sin archivos temporales
* ``names.py``    — filtrar un listado por nombre
"""
from __future__ import annotations
from . import properties, saving  # noqa: F401
from .common import (  # noqa: F401
    FilesError,
    ItemInUse,
)
from .paths import (  # noqa: F401
    leave_shortcut,
    path_deleted,
    path_moved,
)
from .locks import (  # noqa: F401
    LockedError,
    require_free,
)
from .operations import (  # noqa: F401
    deleting,
    finish_pending,
    relocating,
)
from .placing import (  # noqa: F401
    place,
)
from .upload import (  # noqa: F401
    make_folder,
    receive,
    UploadRefused,
)
from .transfer import (  # noqa: F401
    CONFLICTS,
    conflicts,
    transfer,
    transfer_item,
)
from .zip import (  # noqa: F401
    zip_name,
    zip_stream,
)
from .names import (  # noqa: F401
    filter_by_name,
)
