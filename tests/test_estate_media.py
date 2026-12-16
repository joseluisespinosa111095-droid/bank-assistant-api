from io import BytesIO
from PIL import Image
from tests.test_real_estate import enable, unit, units, owner, other
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db


def image(color):
    out = BytesIO()
    im = Image.new("RGB", (960, 540), color)
    exif = Image.Exif()
    exif[270] = "DO NOT STORE"
    im.save(out, "JPEG", exif=exif)
    return out.getvalue()


def test_private_gallery(d1_env):
    enable(d1_env, "c")
    enable(d1_env, "a")
    c, h = _login(owner)
    a, ah = _login(other)
    uid = c.post(units, headers=h, json=unit).json()["id"]
    path = f"{units}/{uid}/photos"
    add = path + "?usage_confirmed=true"
    data = image("red")
    assert c.post(path, headers=h, content=data).status_code == 422
    assert c.post(add, content=data).status_code == 403
    assert c.post(add, headers=h, content=b"not a photo").status_code == 422
    assert (
        c.post(add, headers=h, content=b"a" * (12 * 1024 * 1024 + 1)).status_code == 413
    )
    assert a.post(add, headers=ah, content=data).status_code == 404
    one = c.post(add, headers=h, content=data).json()["id"]
    assert c.post(add, headers=h, content=data).status_code == 409
    two = c.post(add, headers=h, content=image("blue")).json()["id"]
    assert c.get(units).json()["items"][0]["cover_id"] == one
    url = f"{path}/{two}"
    assert a.get(url).status_code == 404
    assert a.get(path).status_code == 404
    assert a.delete(url, headers=ah).status_code == 404
    assert a.patch(url + "/cover", headers=ah).status_code == 404
    r = c.get(url)
    assert "no-store" in r.headers["cache-control"]
    assert not Image.open(BytesIO(r.content)).getexif()
    assert Image.open(BytesIO(c.get(url + "?thumb=true").content)).width == 480
    assert c.patch(url + "/cover", headers=h).is_success
    assert c.get(path).json()[0]["id"] == two
    assert c.delete(url, headers=h).is_success
    assert c.get(url).status_code == 404
    assert c.get(units).json()["items"][0]["cover_id"] == one
    assert c.patch(
        f"{units}/{uid}", json={"archived": True, "version": 1}, headers=h
    ).is_success
    assert c.get(f"{path}/{one}").status_code == 404


def test_read_only_gallery(d1_env):
    enable(d1_env, "c", "SALES_AGENT")
    c, h = _login(owner)
    path = units + "/1/photos"
    assert (
        c.post(
            path + "?usage_confirmed=true", headers=h, content=image("red")
        ).status_code
        == 403
    )
    assert c.delete(path + "/1", headers=h).status_code == 403
    assert c.patch(path + "/1/cover", headers=h).status_code == 403
