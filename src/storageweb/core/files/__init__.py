"""Operaciones sobre archivos, sobre cualquier almacenamiento (disco, S3, SMB…) a través de los backends de cada
carpeta y respetando lo oculto para todos (``storage.hidden_patterns``). Los permisos los comprueba quien llama (la web, la API,
la unidad de red, las tareas). Las columnas del explorador son ``core/browse.py``. Un módulo por tema; este, solo
reexporta lo que se usa desde fuera (``files.transfer_item``…):

* ``common.py``   — ``FilesError``
* ``paths.py``    — lo que acompaña a una ruta que cambia o desaparece: favoritos, enlaces, recientes, un acceso directo
* ``upload.py``   — recibir un archivo subido (nombre, tamaño, cuota)
* ``transfer.py`` — mover y copiar, con los conflictos de nombre
* ``placing.py``  — ponerlo en su sitio, también encima de lo que hay, sin perder lo de antes si falla
* ``operations.py`` — lo que mueve, sustituye o borra, apuntado por si el servidor se corta a mitad
* ``zip.py``      — descargar como ZIP, en streaming y sin archivos temporales
* ``names.py``    — filtrar un listado por nombre
"""
from __future__ import annotations
from .common import (  # noqa: F401
    FilesError,
)
from .paths import (  # noqa: F401
    leave_shortcut,
    path_deleted,
    path_moved,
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
