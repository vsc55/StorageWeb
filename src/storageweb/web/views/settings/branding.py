"""Logo e imagen del inicio de sesión propios (Sistema → Apariencia)."""
from __future__ import annotations

from flask import flash

from ....core import branding
from ....core.audit.details import detail_of
from ....i18n import _
from ...context import boot_config
from ...guards import admin_required, audit_event
from . import bp
from ...forms import uploaded
from .common import save_partial, to_page

# Imagen → (campo del formulario, acciones de auditoría al subir y al quitar, mensajes de subida y de borrado)
_IMAGES = {
    "logo": ("logo", "branding_logo_updated", "branding_logo_removed",
             lambda: _("Logo updated."), lambda: _("Logo removed.")),
    "login_image": ("login_image", "branding_login_image_updated", "branding_login_image_removed",
                    lambda: _("Sign-in image updated."), lambda: _("Sign-in image removed.")),
    "link_image": ("link_image", "branding_link_image_updated", "branding_link_image_removed",
                    lambda: _("Share link page photo updated."), lambda: _("Share link page photo removed.")),
}


def _upload(kind: str):
    """Guarda la imagen ``kind`` (el logo, el fondo…) y la pone en los ajustes. La foto de los enlaces, además, queda
    elegida como su fondo."""
    field, updated, _removed, done, _gone = _IMAGES[kind]
    item = uploaded(field)
    cfg = boot_config()
    try:
        if item is None:
            raise branding.BrandingError(_("Choose an image."))
        name = branding.save_image(cfg, kind, item.filename, item.read(branding.IMAGES[kind].max_bytes + 1))
    except branding.BrandingError as exc:
        flash(exc.message, "error")
        return to_page("appearance")
    # (la foto de la página de un enlace, recién subida: también elegida como su fondo, si no lo estaba)
    extra = ({"link_art": [*[a for a in (cfg_link_art() or []) if a != "random"], "photo"]}
             if kind == "link_image" and "photo" not in (cfg_link_art() or []) else {})
    _draft, error = save_partial(lambda: {"branding": {kind: name, **extra}}, strict=True)
    if error:
        flash(error.message, "error")
    else:
        audit_event(updated, None, detail_of(name=name))
        flash(done(), "ok")
    return to_page("appearance")


def cfg_link_art() -> list:
    from ...context import settings  # noqa: PLC0415
    return list(settings()["branding"].get("link_art") or [])


def _remove(kind: str):
    _field, _updated, removed, _done, gone = _IMAGES[kind]
    branding.remove_image(boot_config(), kind)
    save_partial(lambda: {"branding": {kind: ""}}, strict=True)
    audit_event(removed)
    flash(gone(), "ok")
    return to_page("appearance")


@bp.route("/branding/logo", methods=["POST"])
@admin_required
def branding_logo_upload():
    return _upload("logo")


@bp.route("/branding/logo/delete", methods=["POST"])
@admin_required
def branding_logo_delete():
    return _remove("logo")


@bp.route("/branding/login-image", methods=["POST"])
@admin_required
def branding_login_image_upload():
    return _upload("login_image")


@bp.route("/branding/login-image/delete", methods=["POST"])
@admin_required
def branding_login_image_delete():
    return _remove("login_image")


@bp.route("/branding/link-image", methods=["POST"])
@admin_required
def branding_link_image_upload():
    return _upload("link_image")


@bp.route("/branding/link-image/delete", methods=["POST"])
@admin_required
def branding_link_image_delete():
    return _remove("link_image")
