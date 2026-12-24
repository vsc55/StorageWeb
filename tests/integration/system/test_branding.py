"""La marca desde la web (*Sistema → Apariencia*): el logo y el color, el SVG aislado y los archivos que se rechazan."""
import io


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


def test_logo_and_color(app, admin):
    client, token = admin
    resp = client.post("/admin/settings/branding/logo", data={"_csrf": token, "logo": (io.BytesIO(PNG), "mi-logo.png")},
                       content_type="multipart/form-data")
    assert resp.status_code == 302
    html = client.get("/f/home/").get_data(as_text=True)
    assert "/branding/logo?v=" in html
    assert app.test_client().get("/branding/logo").data == PNG                  # también sin iniciar sesión
    from tests.helpers import page_form
    data = page_form(client, "/admin/settings/appearance")          # Sistema → Apariencia → Tema y marca
    data.update({"branding_primary_color": ["custom"], "branding_primary_custom": ["#AA3300"]})       # «Otro…», con su selector
    assert client.post("/admin/settings/appearance", data=data).status_code == 302
    html = app.test_client().get("/login").get_data(as_text=True)
    assert "/branding.css?v=" in html
    assert "--primary: #aa3300" in client.get("/branding.css").get_data(as_text=True)
    page = client.get("/admin/settings/appearance").get_data(as_text=True)
    assert 'name="branding_primary_color" value="custom" checked' in page and 'value="#aa3300" aria-label="Tu propio color principal"' in page
    # Una de las muestras, y la de serie («»: sin color propio)
    data.update({"branding_primary_color": ["#7c3aed"]})
    client.post("/admin/settings/appearance", data=data)
    assert "--primary: #7c3aed" in client.get("/branding.css").get_data(as_text=True)
    assert 'name="branding_primary_color" value="#7c3aed" checked' in client.get("/admin/settings/appearance").get_data(as_text=True)
    data.update({"branding_primary_color": [""]})
    client.post("/admin/settings/appearance", data=data)
    assert 'name="branding_primary_color" value="" checked' in client.get("/admin/settings/appearance").get_data(as_text=True)
    client.post("/admin/settings/branding/logo/delete", data={"_csrf": token})
    assert app.test_client().get("/branding/logo").status_code == 404


def test_svg_logo_is_sandboxed_and_bad_files_refused(app, admin):
    client, token = admin
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"
    client.post("/admin/settings/branding/logo", data={"_csrf": token, "logo": (io.BytesIO(svg), "l.svg")},
                content_type="multipart/form-data")
    resp = app.test_client().get("/branding/logo")
    assert resp.mimetype == "image/svg+xml" and "sandbox" in resp.headers["Content-Security-Policy"]
    html = client.post("/admin/settings/branding/logo", data={"_csrf": token, "logo": (io.BytesIO(b"GIF89a"), "l.gif")},
                       content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)
    assert "PNG, JPEG, WebP o SVG" in html
