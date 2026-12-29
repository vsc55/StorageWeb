"""Las carpetas de StorageWeb (la personal y las compartidas) y lo que hay dentro. Cada raíz lleva su ``backend``
(disco local, S3, SMB…: ver ``core/backends``); el resto del código trabaja con rutas relativas a la raíz y no sabe
dónde están los archivos. Un módulo por tema; aquí, solo lo que se usa desde fuera (``storage.root_at``…):

* ``roots.py``   — qué carpetas tiene cada persona, quién entra en una compartida y por qué, la carpeta personal
* ``hidden.py``  — lo oculto para todos (``storage.hidden_patterns``) y lo interno (la papelera)
* ``listing.py`` — listar una carpeta, el árbol, el espacio libre, las migas
"""
from __future__ import annotations
from .roots import (  # noqa: F401
    address_of,
    available_roots,
    disk_folders,
    effective_groups,
    explain_access,
    root_at,
    HOME,
    home_after_rename,
    home_owner,
    home_path_for,
    home_quota_mb,
    home_quota_source,
    home_root,
    home_template_of,
    homes_enabled,
    make_root,
    root_by_key,
    RootNotFound,
    share_access,
    share_reasons,
    share_root,
    target_of,
)
from .hidden import (  # noqa: F401
    check_nothing_hidden_inside,
    check_visible_name,
    hidden_follows_path,
    hidden_inside,
    MAX_HIDDEN_SCAN,
    is_hidden,
    is_internal,
)
from .listing import (  # noqa: F401
    breadcrumbs,
    EntryError,
    existing_entry,
    ext_of,
    folder_tree,
    each_visible,
    list_directory,
    list_whole,
    ListingTooLarge,
    mtime_text,
    SORT_KEYS,
    SPACE_BAD,
    space_of,
    SPACE_WARN,
    MAX_TREE_LEVELS,
    with_texts,
)
