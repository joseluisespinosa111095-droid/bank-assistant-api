from uuid import uuid4

from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db

ROOT = "/api/inbox"


def test_manual_log_isolation_retry_and_status(d1_env):
    c,h = _login("ventas@tallernorte.mx")
    other,oh = _login("ventas@clinicasur.mx")
    cid = d1_env["cust_a_id"]
    data = dict(kind="customer", contact_id=cid, channel="whatsapp", direction="incoming",
                body="Consulta <privada>", request_key=str(uuid4()))
    url = ROOT+"/messages"
    assert c.post(url,json=data).status_code == 403
    assert other.post(url,headers=oh,json=data).status_code == 404
    r = c.post(url,headers=h,json=data)
    assert r.status_code == 200, r.text
    key = r.json()["id"]
    assert c.post(url,headers=h,json=data).json() == r.json()
    assert c.post(url,headers=h,json={**data,"body":"otro"}).status_code == 409
    path = ROOT+f"/threads/{key}"
    a = c.get(path).json()
    assert len(a["messages"]) == 1 and a["state"] == "pending"
    assert other.get(path).status_code == 404
    assert not other.get(ROOT+"/threads").json()["items"]
    assert c.get(ROOT+"/threads?state=pending").json()["items"][0]["preview"] == data["body"]
    assert c.get(ROOT+f"/contacts/customer/{cid}").json()["threads"][0]["id"] == key
    patch = dict(last_id=a["messages"][0]["id"],state="resolved")
    assert other.patch(path,headers=oh,json=patch).status_code == 404
    assert c.patch(path,headers=h,json=patch).status_code == 200
    assert c.get(path).json()["state"] == "resolved"
    data.update(thread_id=key,request_key=str(uuid4()))
    assert c.post(url,headers=h,json=data).status_code == 200
    assert c.patch(path,headers=h,json=patch).status_code == 409
    assert c.get(path).json()["state"] == "pending"
    assert c.post(url,headers=h,json={**data,"channel":"email"}).status_code == 409


def test_templates(d1_env):
    c,h = _login("ventas@tallernorte.mx")
    other,oh = _login("ventas@clinicasur.mx")
    url = ROOT+"/templates"
    data = dict(name="Saludo",body="Hola {{cliente}} de {{negocio}}",channel="both")
    assert c.post(url,headers=h,json={**data,"body":"{{clave}}"}).status_code == 422
    r = c.post(url,headers=h,json=data)
    assert r.status_code == 200, r.text
    path = url+"/"+str(r.json()["id"])
    assert c.post(url,headers=h,json=data).status_code == 409
    assert not other.get(url).json()["items"]
    assert other.put(path,headers=oh,json=data).status_code == 404
    assert other.delete(path,headers=oh).status_code == 404
    assert c.put(path,headers=h,json={**data,"name":"Otra"}).status_code == 200
    assert c.get(url).json()["items"][0]["name"] == "Otra"
    assert c.delete(path,headers=h).status_code == 200
    assert not c.get(url).json()["items"]

