from datetime import datetime, timezone, timedelta
from tests.test_real_estate import enable, unit, units, owner, other
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db

cal = "/api/leads/calendar"


def test_distinct_visits_conversion_and_sale(d1_env):
    enable(d1_env, "c")
    c, h = _login(owner)

    def post(path, **payload):
        r = c.post(path, json=payload, headers=h)
        assert r.is_success, r.text
        return r.json()

    def lead(phone):
        return post(
            "/api/leads", first_name="Ana", last_name="Prueba", phone_primary=phone
        )["id"]

    buyer = lead("5588009900")
    other_buyer = lead("5588009911")
    paths = [f"{units}/{post(units, **unit)['id']}/interests" for _ in range(2)]
    deals = [post(path, lead_id=buyer)["id"] for path in paths]
    rival = post(paths[0], lead_id=other_buyer)["id"]
    assert c.post(paths[0], json={"lead_id": buyer}, headers=h).status_code == 409
    at = datetime(datetime.now().year + 1, 5, 10, 18, tzinfo=timezone.utc)
    events = []
    for i, key in enumerate(deals):
        body = dict(
            lead_id=buyer,
            activity_type="MEETING",
            estate_id=key,
            scheduled_at=(at + timedelta(days=i)).isoformat(),
        )
        assert (
            c.post(cal, json=body | dict(lead_id=other_buyer), headers=h).status_code
            == 409
        )
        events.append(post(cal, **body)["interaction_id"])
    calendar = c.get(cal, params=dict(year=at.year, month=5)).json()["events"]
    assert {e["interaction_id"] for e in calendar} == set(events)
    assert all(len(c.get(p).json()[-1]["visits"]) == 1 for p in paths)

    def progress(i, **data):
        return c.patch(
            f"{paths[i]}/{deals[i]}", json=dict(version=1, **data), headers=h
        )

    assert progress(1, stage="LOST").status_code == 409

    def dispose(i, outcome, **data):
        return post(
            cal + "/disposition",
            contact_type="lead",
            contact_id=buyer,
            interaction_id=events[i],
            outcome=outcome,
            **data,
        )

    dispose(1, "cancelled")
    assert progress(1, stage="LOST").is_success
    assert len(c.get(paths[0]).json()[-1]["visits"]) == 1
    dispose(0, "attended")
    post(f"/api/leads/{buyer}/convert")
    assert c.get(paths[0]).json()[-1]["customer_id"]
    won = dict(stage="WON", currency="USD", price_minor=1234500)
    assert progress(0, **won).is_success
    assert progress(0, **won).is_success
    assert c.get(paths[0]).json()[0]["stage"] == "LOST"
    assert (
        c.patch(
            f"{paths[0]}/{rival}", headers=h, json=dict(version=1, **won)
        ).status_code
        == 409
    )
    assert c.get(paths[0].split("/interests")[0]).json()["status"] == "SOLD"


def test_deal_access(d1_env):
    enable(d1_env, "a")
    c, h = _login(other)
    path = f"{units}/{c.post(units, headers=h, json=unit).json()['id']}/interests"
    data = {"customer_id": d1_env["cust_a_id"]}
    assert c.post(path, headers=h, json=data).status_code == 201
    outsider, oh = _login(owner)
    assert outsider.get(path).status_code == 403
    enable(d1_env, "c")
    assert outsider.get(path).status_code == 404
    assert outsider.post(path, json=data, headers=oh).status_code == 404


def test_inline_buyer_atomic_and_duplicate(d1_env):
    enable(d1_env, "c")
    c, h = _login(owner)
    key = c.post(units, json=unit, headers=h).json()["id"]
    path = f"{units}/{key}/interests"
    buyer = dict(first_name="Ana", last_name="Demo", phone_primary="5588664422")
    body = dict(new_lead=buyer)
    assert c.post(path, json=dict(**body, lead_id=1), headers=h).status_code == 422
    failed = c.post(f"{units}/999999/interests", json=body, headers=h)
    assert failed.status_code == 404
    saved = c.post(path, json=body, headers=h)
    assert saved.status_code == 201, saved.text
    duplicate = c.post(path, json=body, headers=h)
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "DUPLICATE_PHONE"
    records = c.get(path).json()
    assert len(records) == 1 and records[0]["id"] == saved.json()["id"]
    assert c.get("/api/auth/me").json()["crm_timezone"]
