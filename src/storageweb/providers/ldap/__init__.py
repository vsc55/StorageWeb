"""La familia «ldap»: directorios LDAP y Active Directory. Varios a la vez: cada uno es un elemento de
``auth.ldap.providers`` y una forma de entrar con usuario y contraseña con su clave (``ldap-<uid>``), su pestaña y sus
cuentas. Lo de hablar con el directorio, en ``client.py`` (con ``ldap3``, el extra opcional ``[ldap]``: sin él, «No
disponible aquí»); las plantillas (Active Directory, OpenLDAP, FreeIPA, otro), en ``presets.py``; la forma de entrar,
en ``method.py``."""
