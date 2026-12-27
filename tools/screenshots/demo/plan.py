"""Qué se captura de la demo (tools/screenshots/demo): una entrada por captura —el fichero, la página, cómo
prepararla y qué recortar—. Una captura nueva es una línea más."""
from __future__ import annotations

from .data import ADFS_UID, CRED_UID, ENTRAID_SAML_UID, ENTRAID_UID, NAS_UID, SHARE_UIDS
from .seed import DEMO_LINK


def plan(uids: dict) -> list[dict]:
    """Qué se captura. ``js`` se ejecuta antes de la captura (seleccionar filas, abrir el buscador…)."""
    select = ("(names) => names.forEach(n => document.querySelector(`tr.file-row[data-name=\"${n}\"] "
              "input[type=checkbox]`).click())")
    return [
        # El Resumen, lo primero: su actividad reciente es la de la demo, no la de las capturas que vienen después
        {"file": "admin/resumen.webp", "path": "/admin/", "as": "ana.garcia", "height": 1000},
        # El Inicio, también antes de las demás: sus Novedades y Recientes son los de la demo
        {"file": "uso/inicio.webp", "path": "/home", "as": "ana.garcia", "height": 1000},
        {"file": "uso/inicio-personalizar.webp", "path": "/home", "as": "ana.garcia", "height": 760,
         "js": "document.querySelector('[data-home=toggle]').click()", "wait": 500},
        {"file": "uso/inicio-sesion.webp", "path": "/login?show_page=1", "as": None},
        {"file": "uso/explorador.webp", "path": "/f/home/", "as": "ana.garcia",
         "js": f"({select})(['Informe trimestral T3.pdf'])"},
        {"file": "uso/seleccion.webp", "path": "/f/home/", "as": "ana.garcia",
         "js": f"({select})(['Presupuesto 2026.xlsx', 'Notas reunión dirección.docx', 'Plan de proyecto.md'])"},
        {"file": "uso/compartida.webp", "path": "/f/proyectos/", "as": "ana.garcia"},
        # Duplicados (con el índice): la pestaña, con la primera fila desplegada, y «Quedarme con una»
        {"file": "uso/duplicados.webp", "path": "/search/duplicates", "as": "ana.garcia", "height": 820,
         "js": "var b=document.querySelector('[data-dup-toggle]');if(b)b.click();"},
        {"file": "uso/duplicados-quedarme.webp", "path": "/search/duplicates", "as": "ana.garcia", "height": 820,
         "js": "var b=document.querySelector('[data-dedupe]');if(b)b.click();", "wait": 1500},
        # Buscar: los resultados llegan en segundo plano; con el panel de filtros abierto y el primero elegido
        {"file": "uso/buscar.webp", "path": "/search?q=presupuesto&search_content=1", "as": "ana.garcia", "height": 860,
         "js": "setTimeout(function(){var b=document.querySelector('[data-finder-facets]');if(b&&b.getAttribute('aria-pressed')!=='true')b.click();"
               "var r=document.querySelector('tr.finder-row[data-trash=\"0\"]');if(r)r.click();},2500)", "wait": 5000},
        # El historial: fijadas arriba y la línea de tiempo; y el desplegable de la caja de Buscar
        {"file": "uso/buscar-historial.webp", "path": "/search/history", "as": "ana.garcia", "height": 820},
        {"file": "uso/buscar-desplegable.webp", "path": "/search", "as": "ana.garcia", "height": 620,
         "js": "var i=document.querySelector('.finder-search input[name=q]');if(i){i.focus();i.click();"
               "i.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}));}"},
        {"file": "uso/recientes.webp", "path": "/recent", "as": "ana.garcia"},
        {"file": "uso/visor-markdown.webp", "path": "/view/home/Plan%20de%20proyecto.md", "as": "ana.garcia",
         "wait": 2500},   # el diagrama se dibuja en su marco
        {"file": "uso/visor-texto.webp", "path": "/view/home/Registro%20de%20copias.log", "as": "ana.garcia"},
        {"file": "uso/visor-codigo.webp", "path": "/view/proyectos/Web%20corporativa/publicar.py", "as": "ana.garcia"},
        {"file": "uso/compartir.webp", "path": "/f/home/", "as": "ana.garcia",
         "js": f"({select})(['Informe trimestral T3.pdf']);"
               " document.querySelector('#selection-bar [data-action=link]').click()", "wait": 900},
        {"file": "uso/enlace.webp", "path": f"/s/{DEMO_LINK.get('token', '')}", "as": None},
        {"file": "uso/enlace-archivo.webp", "path": f"/s/{DEMO_LINK.get('file', '')}", "as": None},
        {"file": "uso/visor-imagen.webp", "path": "/view/proyectos/Web%20corporativa/Maquetas/Inicio%20v3.png",
         "as": "ana.garcia", "wait": 900},
        {"file": "uso/editor.webp", "path": "/edit/home/Plan%20de%20proyecto.md", "as": "ana.garcia"},
        {"file": "uso/papelera.webp", "path": "/trash?view=list", "as": "ana.garcia",
         "js": "document.querySelector('.trash-toggle[data-rows-url]')?.click()", "wait": 900},
        {"file": "uso/papelera-explorador.webp", "path": "/trash?view=explorer", "as": "ana.garcia",
         "js": "document.querySelector('#trash-pick tr[data-dir=\"0\"]')?.click()", "wait": 900},
        {"file": "uso/perfil.webp", "path": "/profile/security", "as": "ana.garcia"},
        {"file": "uso/perfil-tokens.webp", "path": "/profile/tokens", "as": "ana.garcia"},
        {"file": "uso/mi-actividad.webp", "path": "/profile/activity?view=table&period=7", "as": "ana.garcia",
         "height": 1150},
        {"file": "uso/mi-actividad-linea.webp", "path": "/profile/activity?view=timeline&period=7", "as": "ana.garcia",
         "height": 1150},
        {"file": "uso/mi-actividad-detalle.webp", "path": "/profile/activity?view=table&period=7", "as": "ana.garcia",
         "js": "[...document.querySelectorAll('#activity .act-open')].find((b) => b.textContent.startsWith('Subiste'))?.click()",
         "wait": 400},
        {"file": "uso/mfa-alta.webp", "path": "/profile/mfa", "as": "ana.garcia"},
        {"file": "uso/mfa-codigo.webp", "path": "/login/mfa", "as": "luis.martin"},
        {"file": "uso/explorador-oscuro.webp", "path": "/f/home/Documentos/", "as": "ana.garcia", "scheme": "dark"},
        {"file": "uso/movil.webp", "path": "/f/home/", "as": "ana.garcia", "width": 390, "height": 760,
         "mobile": True},
        {"file": "admin/buscador.webp", "path": "/admin/", "as": "ana.garcia",
         "js": "(() => { const d = document.getElementById('admin-search'); d.showModal();"
               " const i = d.querySelector('input'); i.value = 'cuota'; i.dispatchEvent(new Event('input')); })()",
         "wait": 900},
        {"file": "admin/usuarios.webp", "path": "/admin/users/", "as": "ana.garcia"},
        {"file": "admin/usuario.webp", "path": f"/admin/users/{uids['marta.lopez@ejemplo.com']}", "as": "ana.garcia"},
        {"file": "admin/importar.webp", "path": f"/admin/users/import?method=oidc-{ENTRAID_UID}&all=1", "as": "ana.garcia",
         "js": "document.querySelector('input[name=external_ids]').click()", "wait": 900},
        {"file": "admin/examinar.webp", "path": f"/admin/users/{uids['ana.garcia']}", "as": "ana.garcia",
         "js": "(() => { const s = document.getElementById('sec-favorites'); s.scrollIntoView({block: 'center'});"
               " s.querySelector('.path-browse').click(); })()", "wait": 1200},
        {"file": "admin/grupos.webp", "path": "/admin/groups/", "as": "ana.garcia"},
        {"file": "admin/roles.webp", "path": "/admin/access/roles/list", "as": "ana.garcia"},
        {"file": "admin/matriz.webp", "path": "/admin/access/shares/matrix", "as": "ana.garcia"},
        {"file": "admin/carpetas.webp", "path": "/admin/access/shares?view=list", "as": "ana.garcia"},
        {"file": "admin/carpeta.webp", "path": f"/admin/access/shares/{SHARE_UIDS['contabilidad']}?tab=who", "as": "ana.garcia"},
        # Seguridad → Inicio de sesión: una por pestaña (Ahora, Métodos de inicio de sesión, Verificación en dos pasos, Local, Entra ID)
        {"file": "admin/inicio-sesion.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[0].click()", "wait": 500},
        {"file": "admin/inicio-sesion-formas.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[2].click()", "wait": 500},
        {"file": "admin/inicio-sesion-verificacion.webp", "path": "/admin/settings/auth", "as": "ana.garcia",
         "height": 1000, "js": "document.querySelectorAll('.js-tabs .tabs .tab')[1].click()", "wait": 500},
        # Probar una cuenta: una cuenta del sistema (PAM simulado) que aún no existe, como en la página de inicio de sesión
        {"file": "admin/inicio-sesion-probar.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent.trim() === 'Probar').click();"
               "document.querySelector('[data-test-user]').value='juan';"
               "document.querySelector('[data-test-password]').value='demo';"
               "document.querySelector('[data-test-run]').click()", "wait": 1200},
        # Probar → SSO: el proveedor elegido (el AD FS de la fábrica), antes de ir a él
        {"file": "admin/inicio-sesion-probar-sso.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 800,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent.trim() === 'Probar').click();"
               "document.querySelectorAll('.auth-tests > .tabs .tab')[1].click();"
               f"document.querySelector('[data-test-sso-select]').value = 'saml-{ADFS_UID}'", "wait": 600},
        {"file": "admin/inicio-sesion-local.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs > .tabs .tab')[3].click()", "wait": 500},
        {"file": "admin/inicio-sesion-pam.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs > .tabs .tab')[4].click()", "wait": 500},
        {"file": "admin/inicio-sesion-entra.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Entra ID').click()",
         "wait": 500},
        # Un proveedor OAuth2 / OIDC (el Keycloak de la demo) y la pestaña de dar de alta otro, con su plantilla elegida
        {"file": "admin/inicio-sesion-oidc.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Keycloak').click()",
         "wait": 500},
        {"file": "admin/inicio-sesion-oidc-entra.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Fabrikam').click()",
         "wait": 500},
        {"file": "admin/inicio-sesion-oidc-nuevo.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Añadir SSO').click();"
               "document.querySelector('input[name=preset][value=authentik]').click();"
               "const l = document.querySelector('[data-oidc-label]'); l.value = 'authentik de la oficina';"
               "l.dispatchEvent(new Event('input', {bubbles: true}));"
               "document.querySelector('[data-oidc-add] [data-oidc-issuer]').value = 'https://auth.ejemplo.com/application/o/storageweb/'",
         "wait": 500},
        # El alta de un Entra ID: «Regístrala por mí» (solo el nombre y lo que va a pasar)
        {"file": "admin/inicio-sesion-entra-nuevo.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Añadir SSO').click();"
               "document.querySelector('input[name=preset][value=entraid]').click();"
               "const l = document.querySelector('[data-oidc-label]'); l.value = 'Entra ID de la filial';"
               "l.dispatchEvent(new Event('input', {bubbles: true}));"
               "document.querySelector('[data-oidc-label]').scrollIntoView({block: 'center'})",
         "wait": 500},
        # Un proveedor SAML 2.0 (el AD FS de la demo)
        {"file": "admin/inicio-sesion-saml.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'AD FS de la fábrica').click()",
         "wait": 500},
        {"file": "admin/inicio-sesion-ldap.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Active Directory de la oficina').click()",
         "wait": 500},
        {"file": "admin/inicio-sesion-ldap-nuevo.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'LDAP / AD').click();"
               "document.querySelector('input[name=preset][value=ad]').click();"
               "document.querySelector('[data-ldap-label]').value = 'Active Directory de la fábrica';"
               "document.querySelector('[data-ldap-server]').value = 'dc1.fabrica.local';"
               "document.querySelector('[data-ldap-base]').value = 'DC=fabrica,DC=local';"
               "document.querySelector('[data-ldap-bind]').value = 'CN=storageweb,OU=Servicios,DC=fabrica,DC=local';"
               "document.querySelector('[data-ldap-add]').scrollIntoView({block: 'start'})",
         "wait": 500},
        {"file": "admin/inicio-sesion-saml-nuevo.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Añadir SSO').click();"
               "document.querySelector('input[name=preset][value=adfs]').click();"
               "const l = document.querySelector('[data-oidc-label]'); l.value = 'AD FS de la oficina';"
               "l.dispatchEvent(new Event('input', {bubbles: true}));"
               "document.querySelector('[data-saml-metadata]').value = "
               "'https://adfs.oficina.ejemplo.com/FederationMetadata/2007-06/FederationMetadata.xml';"
               "document.querySelector('[data-oidc-label]').scrollIntoView({block: 'center'})",
         "wait": 500},
        # Entra ID por SAML: el alta con «Regístrala por mí» y el asistente que crea su aplicación
        {"file": "admin/inicio-sesion-saml-entra-nuevo.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Añadir SSO').click();"
               "document.querySelector('input[name=preset][value=entraid]').click();"
               "document.querySelector('input[name=protocol][value=saml]').click();"
               "const l = document.querySelector('[data-oidc-label]'); l.value = 'Entra ID de la filial';"
               "l.dispatchEvent(new Event('input', {bubbles: true}));"
               "document.querySelector('[data-oidc-label]').scrollIntoView({block: 'center'})",
         "wait": 500},
        {"file": "admin/inicio-sesion-saml-entra.webp", "path": f"/admin/settings/auth/entraid/saml/{ENTRAID_SAML_UID}/register",
         "as": "ana.garcia", "height": 900},
        {"file": "admin/contrasenas-rechazadas.webp", "path": "/admin/settings/passwords", "as": "ana.garcia",
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[1].click()", "wait": 600},
        {"file": "admin/contrasenas.webp", "path": "/admin/settings/passwords", "as": "ana.garcia",
         "js": "(() => { document.querySelectorAll('.js-tabs .tabs .tab')[3].click();"
               " const t = document.getElementById('password-test');"
               " t.querySelector('[name=test_password]').value = 'Ejemplo-2026';"
               " t.querySelector('.js-pw-show').click(); t.querySelector('.js-try').click();"
               " })()", "wait": 1400},
        {"file": "admin/estado-seguridad.webp", "path": "/admin/settings/security_status", "as": "ana.garcia"},
        {"file": "admin/vulnerabilidades.webp", "path": "/admin/settings/vulnerabilities", "as": "ana.garcia"},
        {"file": "admin/vulnerabilidades-estado.webp", "path": "/admin/settings/vulnerabilities", "as": "ana.garcia", "height": 1100,
         "js": "document.querySelectorAll('.adv-tabs .tabs .tab')[0].click()", "wait": 600},
        {"file": "admin/integridad.webp", "path": "/admin/settings/integrity", "as": "ana.garcia", "height": 1100,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[1].click()", "wait": 600},          # Por revisar
        {"file": "admin/integridad-evolucion.webp", "path": "/admin/settings/integrity?period=30d", "as": "ana.garcia",
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[0].click()", "wait": 600},          # Ahora
        {"file": "admin/integridad-ajustes.webp", "path": "/admin/settings/integrity", "as": "ana.garcia",
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[2].click()", "wait": 600},
        {"file": "admin/carpetas-servidor.webp", "path": "/admin/locations/server?tab=allowed", "as": "ana.garcia"},
        {"file": "admin/compartir.webp", "path": "/admin/settings/links", "as": "ana.garcia"},
        {"file": "admin/cuotas.webp", "path": "/admin/settings/quotas", "as": "ana.garcia"},
        {"file": "admin/personales.webp", "path": "/admin/settings/homes", "as": "ana.garcia"},
        {"file": "admin/archivos.webp", "path": "/admin/settings/files", "as": "ana.garcia"},
        {"file": "admin/red.webp", "path": "/admin/settings/network", "as": "ana.garcia"},
        {"file": "admin/monitorizacion.webp", "path": "/admin/settings/monitoring", "as": "ana.garcia"},
        {"file": "admin/notificaciones-correo.webp", "path": "/admin/settings/notifications", "as": "ana.garcia",
         "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim() === 'Correo')"
               "?.click()", "wait": 600},
        {"file": "admin/notificaciones.webp", "path": "/admin/settings/notifications", "as": "ana.garcia",
         "height": 1100,
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Qué se avisa')"
               "?.click()", "wait": 600},
        {"file": "admin/notificaciones-telegram.webp", "path": "/admin/settings/notifications", "as": "ana.garcia",
         "height": 1250,
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim() === 'Telegram')"
               "?.click()", "wait": 600},
        {"file": "admin/notificaciones-personales.webp", "path": "/admin/settings/notifications", "as": "ana.garcia",
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim() === 'Personales')"
               "?.click()", "wait": 600},
        {"file": "admin/notificaciones-historial.webp", "path": "/admin/settings/notifications", "as": "ana.garcia",
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Historial')"
               "?.click()", "wait": 600},
        {"file": "uso/perfil-notificaciones.webp", "path": "/profile/notifications", "as": "ana.garcia",
         "height": 1150},
        {"file": "admin/general.webp", "path": "/admin/settings/general", "as": "ana.garcia"},
        {"file": "admin/marca.webp", "path": "/admin/settings/appearance", "as": "ana.garcia"},
        {"file": "admin/apariencia-explorador.webp", "path": "/admin/settings/appearance", "as": "ana.garcia",
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.includes('Explorador'))"
               "?.click()", "wait": 600},
        {"file": "admin/ubicaciones.webp", "path": "/admin/locations/", "as": "ana.garcia"},
        {"file": "admin/ubicaciones-ficha.webp", "path": f"/admin/locations/{NAS_UID}?tab=summary", "as": "ana.garcia"},
        {"file": "admin/credenciales.webp", "path": "/admin/credentials/", "as": "ana.garcia"},
        {"file": "admin/credenciales-ficha.webp", "path": f"/admin/credentials/{CRED_UID}", "as": "ana.garcia"},
        {"file": "admin/papelera.webp", "path": "/admin/settings/trash", "as": "ana.garcia"},
        {"file": "admin/vista-previa.webp", "path": "/admin/settings/preview", "as": "ana.garcia"},
        {"file": "admin/copias.webp", "path": "/admin/settings/backups", "as": "ana.garcia"},
        # (Mantenimiento solo pinta la pestaña abierta: cada captura pide la suya, ?tab=)
        {"file": "admin/mantenimiento.webp", "path": "/admin/settings/maintenance?tab=tasks", "as": "ana.garcia",      # la lista de tareas
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Tareas programadas')?.click()",
         "wait": 600},
        {"file": "admin/mantenimiento-tarea.webp", "path": "/admin/settings/maintenance?tab=tasks", "as": "ana.garcia",
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Tareas programadas')?.click();"
               " document.querySelector('#mt-task-trash_check form button').click()", "wait": 2500},
        {"file": "admin/mantenimiento-programacion.webp", "path": "/admin/settings/maintenance?tab=schedule", "as": "ana.garcia", "width": 1366,
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Programación')"
               "?.click()", "wait": 600},
        {"file": "admin/mantenimiento-paneles.webp", "path": "/admin/settings/maintenance?schedule_view=panels&schedule_task=trash_check",
         "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Programación')"
               "?.click(); document.querySelector('.mt-schedule-views').scrollIntoView()", "wait": 900},
        {"file": "admin/mantenimiento-segundo-plano.webp", "path": "/admin/settings/maintenance?tab=background", "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'En segundo plano')"
               "?.click()", "wait": 600},
        {"file": "admin/mantenimiento-ahora.webp", "path": "/admin/settings/maintenance?period=7d&now_view=summary", "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim().startsWith('Ahora'))"
               "?.click()", "wait": 600},
        {"file": "admin/mantenimiento-ahora-cuadricula.webp", "path": "/admin/settings/maintenance?period=7d&now_view=grid", "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim().startsWith('Ahora'))"
               "?.click()", "wait": 600},
        {"file": "admin/mantenimiento-servicios.webp", "path": "/admin/settings/maintenance?tab=services", "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim().startsWith('Servicios'))"
               "?.click()", "wait": 600},
        {"file": "admin/mantenimiento-base-de-datos.webp", "path": "/admin/settings/maintenance?tab=database", "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Base de datos')"
               "?.click()", "wait": 600},
        {"file": "admin/mantenimiento-cuanto-se-guarda.webp", "path": "/admin/settings/maintenance?tab=keep", "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim().startsWith('Cuánto se guarda'))"
               "?.click()", "wait": 600},
        {"file": "admin/mantenimiento-historial.webp", "path": "/admin/settings/maintenance?tab=tasks", "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Tareas programadas')"
               "?.click(); document.querySelector('#mt-task-trash_check a.mt-task-history').click()", "wait": 1500},
        {"file": "admin/bloqueos.webp", "path": "/admin/settings/blocking", "as": "ana.garcia"},            # Ahora
        {"file": "admin/bloqueos-bloqueadas.webp", "path": "/admin/settings/blocking", "as": "ana.garcia",
         "js": "(() => { document.querySelectorAll('.js-tabs .tabs .tab')[1].click(); const i = document.querySelector('#blk-ip-rules input[name=network]');"
               " i.value = '192.0.2.0/24'; i.dispatchEvent(new Event('input', {bubbles: true})); })()", "wait": 1200},
        {"file": "admin/bloqueos-reglas.webp", "path": "/admin/settings/blocking", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[3].click()", "wait": 600},
        # Las estadísticas de una dirección (la de más fallos de Ahora: bloqueada sola) y de una cuenta (ana.garcia)
        {"file": "admin/bloqueos-estadisticas-ip.webp", "path": "/admin/settings/blocking", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelector('#blk-now [data-ip-stats*=\"network=203.0.113.58\"]').click()", "wait": 1500},
        {"file": "admin/bloqueos-estadisticas-cuenta.webp", "path": "/admin/settings/blocking", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelector('#blk-now [data-ip-stats*=\"username=ana.garcia\"]').click()", "wait": 1500},
        {"file": "admin/bloqueos-avisos.webp", "path": "/admin/settings/blocking", "as": "ana.garcia", "height": 980,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[4].click()", "wait": 600},
        {"file": "admin/sesiones-ahora.webp", "path": "/admin/settings/sessions?tab=now&period=7d", "as": "ana.garcia", "height": 1000},
        {"file": "admin/sesiones.webp", "path": "/admin/settings/sessions?tab=sessions&sessions_view=list", "as": "ana.garcia",
         "height": 1000, "js": "var b=document.querySelectorAll('#sessions-list [data-detail-toggle]')[1];if(b)b.click()", "wait": 600},
        {"file": "admin/sesiones-tokens.webp", "path": "/admin/settings/sessions?tab=tokens&tokens_view=people&tokens_kind=all",
         "as": "ana.garcia", "height": 1000},
        {"file": "admin/sesiones-nuevo-token.webp", "path": "/admin/settings/sessions?tab=tokens&tokens_view=list&tokens_kind=all",
         "as": "ana.garcia", "height": 900, "js": "document.querySelector('#tokens-list a[href*=\"tokens/new\"]').click()", "wait": 800},
        {"file": "admin/aplicaciones.webp", "path": "/admin/settings/apps", "as": "ana.garcia", "height": 1050},
        {"file": "admin/vscode-ahora.webp", "path": "/admin/settings/vscode", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[0].click()", "wait": 600},
        {"file": "admin/vscode-conexion.webp", "path": "/admin/settings/vscode", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[4].click()", "wait": 600},
        # La ficha de un equipo, abierta (pulsar su nombre: tables.js la pide y la pone debajo)
        {"file": "admin/vscode-equipo.webp", "path": "/admin/settings/vscode?devices_view=list", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[4].click();"
               "setTimeout(function(){var b=document.querySelector('#vsc-devices [data-detail-toggle]');if(b)b.click();},300)",
         "wait": 1500},
        # Seguridad → Auditoría: el registro y una captura por pestaña (Ahora, Ajustes, SIEM)
        # (con filtros puestos: cada control con lo suyo, resaltado y con su ✕)
        {"file": "admin/auditoria.webp", "path": "/admin/settings/audit?min_level=warning&topic=security&user_uid=",
         "as": "ana.garcia", "height": 1000},
        {"file": "admin/auditoria-resumen.webp", "path": "/admin/settings/audit?summary_period=30d", "as": "ana.garcia",
         "height": 1050, "js": "document.querySelectorAll('.js-tabs .tabs .tab')[0].click()", "wait": 600},
        {"file": "admin/auditoria-ajustes.webp", "path": "/admin/settings/audit", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[2].click()", "wait": 600},
        # (con «Enviar una prueba» pulsada: el colector no está, así que dice por qué no llega)
        {"file": "admin/auditoria-siem.webp", "path": "/admin/settings/audit", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[3].click();"
               " document.querySelector('button[form=siem-test-form]').click();"
               " setTimeout(() => document.querySelectorAll('.toast').forEach((t) => t.remove()), 7000)", "wait": 8000},
        {"file": "admin/sistema.webp", "path": "/admin/settings/about", "as": "ana.garcia"},
        # El menú de la zona plegado (solo la clase: sin guardarlo en la cuenta de Ana, que verían las siguientes)
        {"file": "admin/menu-plegado.webp", "path": "/admin/settings/audit", "as": "ana.garcia", "height": 700,
         "js": "document.querySelector('.zone-layout').classList.add('is-folded')", "wait": 400},
        # La última: deja el widget «Mi actividad» en el Inicio de Ana (las anteriores ven el Inicio de serie)
        {"file": "uso/inicio-actividad.webp", "path": "/home", "as": "ana.garcia",
         "js": "SW.fetch('/home/widgets', {method: 'POST', headers: {'Content-Type': 'application/json'},"
               " body: JSON.stringify({widgets: ['activity', 'recent', 'space', 'fav']})})"
               ".then(() => SW.nav.reload())", "wait": 2500},
    ]
