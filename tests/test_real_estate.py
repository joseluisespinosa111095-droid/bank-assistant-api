import pytest
from sqlalchemy.exc import IntegrityError
from models import TenantModuleModel, UserModel, RealEstateUnit, AuditLogModel
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db

base = "/api/real-estate"
units = base + "/units"
devs = base + "/developments"
location = dict(city="Punta Mita", state="Nayarit")
unit = dict(
    **location, title="Casa", kind="HOUSE", currency="USD", price_minor=45500001
)
owner = "owner@despachocore.mx"
other = "ventas@tallernorte.mx"


def enable(env, tenant, role="OWNER_ADMIN"):
    with env["SessionLocal"]() as db:
        db.add(
            TenantModuleModel(
                tenant_id=env["t_" + tenant], module_code="REAL_ESTATE", is_enabled=True
            )
        )
        db.get(UserModel, env["u_" + tenant]).role = role
        db.commit()


def test_inventory_lifecycle(d1_env):
    enable(d1_env, "c")
    c, h = _login(owner)
    assert c.post(units, json=unit).status_code == 403
    for data in [
        dict(tenant_id=1),
        dict(price_minor=-1),
        dict(currency="EUR"),
        dict(price_minor=2.45),
    ]:
        assert c.post(units, headers=h, json=unit | data).status_code == 422
    d = c.post(devs, headers=h, json=dict(**location, name="Pacífico"))
    assert d.status_code == 201, d.text
    did = d.json()["id"]
    p = unit | dict(development_id=did, unit_code=" a1 ")
    assert c.post(units, headers=h, json=p | dict(city="Otro")).status_code == 422
    r = c.post(units, headers=h, json=p)
    assert r.status_code == 201, r.text
    assert r.json()["folio"] == "RE-00001" and r.json()["unit_code"] == "A1"
    assert c.post(units, headers=h, json=p | dict(unit_code="A1")).status_code == 409
    assert (
        c.post(units, headers=h, json=unit | dict(currency="MXN")).json()["folio"]
        == "RE-00002"
    )
    assert c.get(units + "?min_price=1").status_code == 422
    assert (
        c.get(units + "?currency=USD&max_price=45500001&q=a1&status=AVAILABLE").json()[
            "total"
        ]
        == 1
    )
    assert c.get(units + "?limit=1&offset=1").json()["items"][0]["folio"] == "RE-00001"
    dp = f"{devs}/{did}"
    path = f"{units}/{r.json()['id']}"

    def patch(path, version, **kwargs):
        return c.patch(path, headers=h, json=dict(version=version, **kwargs))

    assert patch(dp, 1, archived=True).status_code == 409
    assert patch(path, 1, status="SOLD").json()["version"] == 2
    assert patch(path, 1, title="Viejo").status_code == 409
    assert patch(path, 2, status="AVAILABLE").status_code == 422
    assert patch(path, 2, status="AVAILABLE", reason="Corrección").status_code == 200
    assert patch(path, 3, archived=True).is_success
    assert c.get(path).status_code == 404
    assert patch(dp, 1, archived=True).is_success
    assert c.get(devs).json()["total"] == 0
    with d1_env["SessionLocal"]() as db:
        assert (
            db.query(AuditLogModel)
            .filter_by(tenant_id=d1_env["t_c"], event_type="REAL_ESTATE_ARCHIVED")
            .count()
            == 2
        )


def test_roles_and_module(d1_env):
    c, h = _login(owner)
    assert c.get(units).status_code == 403
    enable(d1_env, "a", "SALES_AGENT")
    a, ah = _login(other)
    assert a.get(units).is_success
    assert a.post(units, headers=ah, json=unit).status_code == 403
    enable(d1_env, "b", "CREDIT_ADVISOR")
    assert _login("ventas@clinicasur.mx")[0].get(devs).status_code == 403


def test_tenant_boundaries(d1_env):
    enable(d1_env, "a")
    enable(d1_env, "c")
    c, h = _login(owner)
    a, ah = _login(other)
    did = c.post(devs, headers=h, json=dict(**location, name="Privado")).json()["id"]
    row = c.post(units, headers=h, json=unit).json()
    path = f"{units}/{row['id']}"
    assert a.get(units).json()["total"] == 0
    assert a.get(path).status_code == 404
    assert (
        a.patch(path, headers=ah, json=dict(version=1, title="Otra")).status_code == 404
    )
    assert (
        a.post(
            units, headers=ah, json=unit | dict(development_id=did, unit_code="A")
        ).status_code
        == 404
    )
    second = a.post(units, headers=ah, json=unit).json()
    assert second["folio"] == row["folio"]
    with d1_env["SessionLocal"]() as db:
        record = db.get(RealEstateUnit, second["id"])
        record.development_id = did
        record.unit_code = "B"
        with pytest.raises(IntegrityError):
            db.commit()
