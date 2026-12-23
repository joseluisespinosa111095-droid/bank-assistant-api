from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from tests.test_commerce_sales import accepted
from models import CustomerModel, LeadModel

BASE = "/api/directory"


def test_search_and_conversion(d1_env):
    c, h = _login("ventas@tallernorte.mx")
    other, _ = _login("ventas@clinicasur.mx")
    cid = d1_env["cust_a_id"]
    def search(q):
        return c.get(BASE, params={"search": q}).json()["items"]
    assert search("+52 (55) 4433-2211")[0]["id"] == cid
    assert search("%") == []
    assert other.get(BASE).json()["total"] == 0
    assert other.get(f"{BASE}/customer/{cid}").status_code == 404
    payload = dict(first_name="Diego", last_name="Morales", phone_primary="5590001122",
                   email="diego@example.com")
    r = c.post("/api/leads", headers=h, json=payload)
    assert r.status_code == 200, r.text
    lead = r.json()
    assert c.post("/api/leads", headers=h, json=payload).status_code == 409
    assert search("DIEGO@")[0]["kind"] == "lead"
    assert other.get(f"{BASE}/lead/{lead['id']}").status_code == 404
    assert c.get(BASE+"?page_size=1&page=2").json()["items"][0]["kind"] == "customer"
    with d1_env["SessionLocal"]() as db:
        row = db.get(LeadModel, lead["id"])
        row.phone_primary_normalized = "5544332211"
        row.phone_primary = "5544332211"
        db.commit()
    assert len(search("5544332211")) == 2
    assert search("Diego")[0]["shared_phone"]
    with d1_env["SessionLocal"]() as db:
        row = db.get(LeadModel, lead["id"])
        row.converted_customer_id = cid
        row.stage = "CONVERTED"
        db.commit()
    assert len(search("")) == 1 and not search("")[0]["shared_phone"]
    assert search(lead["lead_number"])[0]["id"] == cid
    assert c.get(f"{BASE}/lead/{lead['id']}").json()["kind"] == "customer"


def test_core_and_commerce(d1_env):
    c, h = _login("owner@despachocore.mx")
    r = c.post("/api/leads", headers=h, json=dict(first_name="Sofia", last_name="Tapia",
                                                   phone_primary="5588991100"))
    data = c.get(f"{BASE}/lead/{r.json()['id']}").json()
    assert data["name"] == "Sofia Tapia" and "quotes" not in data and "sales" not in data
    c,h,q,p = accepted(d1_env)
    assert c.post(q+"/sale", json=p, headers=h).status_code == 200
    data = c.get(f"{BASE}/customer/{d1_env['cust_a_id']}").json()
    assert data["quotes"][0]["cents"] == data["sales"][0]["total"] == 150001
    assert data["sales"][0]["balance"] == 0
    sale = data["sales"][0]
    assert sale["quote_id"] == data["quotes"][0]["id"]
    query = f"/api/commerce/sales?sale_id={sale['id']}&customer_id="
    assert len(c.get(query+str(d1_env["cust_a_id"])).json()["items"]) == 1
    assert not c.get(query+"99999999").json()["items"]
    assert "PRIVADO" not in str(data["quotes"])


def test_active_directory_filters_before_paging_and_respects_tenant(d1_env):
    c, h = _login("ventas@tallernorte.mx")
    other, _ = _login("ventas@clinicasur.mx")
    for n in (1, 2):
        r = c.post("/api/leads", headers=h, json=dict(first_name="Alba", last_name="Luna",
                                                     phone_primary=f"559123450{n}"))
        assert r.status_code == 200
    with d1_env["SessionLocal"]() as db:
        db.get(LeadModel, r.json()["id"]).stage = "LOST"
        db.commit()
    assert c.get(BASE).json()["total"] == 3
    pages = [c.get(BASE, params={"page_size": 1, "page": i, "active_only": True}).json()
             for i in (1, 2)]
    assert all(p["total"] == 2 for p in pages)
    assert {p["items"][0]["kind"] for p in pages} == {"lead", "customer"}
    assert c.get(BASE+"?active_only=true&search=5591234502").json()["total"] == 0
    assert other.get(BASE+"?active_only=true").json()["total"] == 0

    with d1_env["SessionLocal"]() as db:
        db.get(CustomerModel, d1_env["cust_a_id"]).status = "INACTIVE"
        db.commit()
    assert c.get(BASE+"?active_only=true").json()["total"] == 1
    conflict = c.post("/api/leads", headers=h, json=dict(first_name="Ana", last_name="Luna",
                                                         phone_primary="5544332211"))
    assert conflict.status_code == 409 and conflict.json()["detail"]["inactive"]


def test_profile_intake_and_appointment_after_conversion(d1_env):
    client, headers = _login("ventas@tallernorte.mx")
    person = dict(first_name="Ada", last_name="Test", phone_primary="5590001144")
    intake = "/api/customers?check_directory=true"
    saved = client.post(intake, headers=headers, json=person)
    assert saved.status_code == 200, saved.text
    assert client.get("/api/leads?search=5590001144").json()["total"] == 0
    for kind, phone in [("customer", "5590001144"), ("lead", "5590001145")]:
        person["phone_primary"] = phone
        if kind == "lead":
            lead = client.post("/api/leads", headers=headers, json=person).json()["id"]
        duplicate = client.post(intake, headers=headers, json=person)
        assert duplicate.status_code == 409
        assert duplicate.json()["detail"]["existing_contact"]["contact_type"] == kind
    slot = dict(lead_id=lead, activity_type="MEETING", scheduled_at="2031-05-07T11:30", notes="Test")
    created = client.post("/api/leads/calendar", headers=headers, json=slot)
    assert created.status_code == 201
    converted = client.post(f"/api/leads/{lead}/convert", headers=headers, json={})
    assert converted.status_code == 200
    profile = client.get(f"{BASE}/lead/{lead}").json()
    assert profile["kind"] == "customer"
    event = next(x for x in profile["activity"] if x["follow_type"] == "MEETING")
    assert event["lead_id"] == lead and event["interaction_id"] == created.json()["interaction_id"]
    outcome = client.post("/api/leads/calendar/disposition", headers=headers, json={
        "contact_type": "lead", "contact_id": lead, "interaction_id": event["interaction_id"],
        "outcome": "attended"})
    assert outcome.status_code == 200
    assert outcome.json()["quote_customer_id"] == profile["id"]
    assert not any(x["follow"] for x in client.get(f"{BASE}/lead/{lead}").json()["activity"])
    profile_data = client.get(f"{BASE}/customer/{profile['id']}").json()
    history = [a for a in profile_data["activity"] if a["outcome"] == "ATTENDED"]
    assert len(history) == 1 and history[0]["appointment_at"] == event["follow"]
    url = "/api/leads/calendar?year=2031&month=5&include_history=true"
    month = client.get(url).json()
    past = [a for a in month["history"] if a["lead_id"] == lead]
    assert len(past) == 1 and past[0]["outcome"] == "ATTENDED"
    assert (past[0]["date"], past[0]["time"]) == ("2031-05-07", "11:30")
    assert not any(a["lead_id"] == lead for a in month["events"])
    assert client.post("/api/leads/calendar/disposition", headers=headers, json={
        "contact_type": "lead", "contact_id": lead, "interaction_id": event["interaction_id"],
        "outcome": "attended"}).status_code == 409
    other, _ = _login("ventas@clinicasur.mx")
    assert past[0] not in other.get(url).json()["history"]


def test_rescheduled_customer_retains_both_slots(d1_env):
    client, h = _login("ventas@tallernorte.mx")
    cid = d1_env["cust_a_id"]
    api = "/api/leads/calendar"
    slot = client.post(api, headers=h, json=dict(customer_id=cid, activity_type="MEETING",
                       scheduled_at="2031-05-12T10:00", notes="Control"))
    assert slot.status_code == 201, slot.text
    payload = dict(contact_id=cid, contact_type="customer", interaction_id=slot.json()["interaction_id"],
                   outcome="rescheduled", next_action_at="2031-05-14T14:30")
    assert client.post(api+"/disposition", headers=h, json=payload).status_code == 200
    url = api+"?year=2031&month=5&include_history=true"
    month = client.get(url).json()
    moved = next(x for x in month["events"] if x["customer_id"] == cid and x["date"]=="2031-05-14")
    assert any(x["outcome"]=="RESCHEDULED" and x["date"]=="2031-05-12" for x in month["history"])
    payload.update(interaction_id=moved["interaction_id"], outcome="no_show", next_action_at=None)
    assert client.post(api+"/disposition", headers=h, json=payload).status_code == 200
    assert any(x["outcome"]=="NO_SHOW" and x["date"]=="2031-05-14" for x in client.get(url).json()["history"])
