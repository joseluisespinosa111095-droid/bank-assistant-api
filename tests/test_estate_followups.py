from datetime import datetime, timedelta, timezone
from tests.test_real_estate import enable, unit, units, owner, other, base
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db
from models import EstateFollowup as Task, UserModel


def setup_deal(env):
    enable(env, "a")
    c, h = _login(other)

    def make():
        uid = c.post(units, headers=h, json=unit).json()["id"]
        path = f"{units}/{uid}/interests"
        did = c.post(path, headers=h, json=dict(customer_id=env["cust_a_id"])).json()[
            "id"
        ]
        return path, did, f"{path}/{did}/followup"

    return c, h, make


def cards(c):
    response = c.get("/api/daily-queue")
    assert response.is_success, response.text
    return [
        x
        for name in ("due_today", "cooling_down")
        for x in response.json()[name]
        if x["entity_type"] == "estate"
    ]


def plan(version=1, days=2):
    return dict(
        version=version,
        mode="PLAN",
        action="Enviar contrapropuesta",
        due_at=(datetime.now(timezone.utc) + timedelta(days=days)).isoformat(),
    )


def test_two_houses_due_result_and_closure(d1_env):
    c, h, make = setup_deal(d1_env)
    p, did, target = make()
    p2, did2, target2 = make()
    for t in [target, target2]:
        assert c.post(t, json=plan(), headers=h).is_success
        assert c.post(t, json=plan(), headers=h).status_code == 409
    assert not cards(c)
    with d1_env["SessionLocal"]() as db:
        db.query(Task).update(
            dict(due_at=datetime.now(timezone.utc) - timedelta(minutes=5))
        )
        db.commit()
    assert {x["entity_id"] for x in cards(c)} == {did, did2}
    assert c.patch(
        f"{p2}/{did2}", headers=h, json=dict(stage="LOST", version=2)
    ).is_success
    assert [x["entity_id"] for x in cards(c)] == [did]
    assert c.post(
        target, headers=h, json=dict(mode="DONE", version=2, result="Respuesta enviada")
    ).is_success
    assert not cards(c)
    assert c.get(p).json()[0]["last_result"]["result"] == "Respuesta enviada"
    report = c.get(base + "/results").json()
    assert report["due"] == 2 and report["on_time"] == 0
    assert report["opened"] == 2 and report["active"] == 1
    assert c.post(target2, headers=h, json=plan(3)).status_code == 409


def test_onboarding_visit_no_duplicate_no_commerce_pollution(d1_env):
    c, h, make = setup_deal(d1_env)
    steps = lambda: c.get("/api/onboarding").json()["steps"]
    assert not steps()["estate_unit"]
    p, did, target = make()
    assert steps()["estate_buyer"] and steps()["estate_unit"]
    assert c.patch(
        f"{p}/{did}", headers=h, json=dict(stage="OFFER", version=1)
    ).is_success
    assert cards(c)[0]["stage_or_status"] == "OFFER"
    at = datetime.now(timezone.utc) + timedelta(days=3)
    visit = c.post(
        "/api/leads/calendar",
        headers=h,
        json=dict(
            customer_id=d1_env["cust_a_id"],
            activity_type="MEETING",
            estate_id=did,
            scheduled_at=at.isoformat(),
        ),
    )
    assert visit.is_success
    assert not cards(c)
    assert steps()["estate_visit"] and not steps()["appointment"]
    assert c.get("/api/commerce/results").json()["appointments"] == 0
    assert c.get(base + "/results").json()["scheduled"] == 1
    assert c.post(target, headers=h, json=plan(2)).is_success
    assert steps()["estate_plan"]
    assert c.post(target, headers=h, json=plan(3, 5)).is_success
    with d1_env["SessionLocal"]() as db:
        assert db.query(Task).filter_by(outcome="REPLACED").count() == 1
        assert db.query(Task).filter_by(outcome=None).count() == 1


def test_owner_permissions_dates_and_isolation(d1_env):
    c, h, make = setup_deal(d1_env)
    p, did, target = make()
    assert c.post(target, json=plan()).status_code == 403
    for val in ["bad", "2037-05-03T12:00", "2020-01-01T00:00Z"]:
        assert (
            c.post(target, json=plan() | dict(due_at=val), headers=h).status_code == 422
        )
    o, oh = _login(owner)
    assert o.get(base + "/results").status_code == 403
    enable(d1_env, "c")
    assert o.post(target, json=plan(), headers=oh).status_code == 404
    assert o.get(base + "/results").json()["active"] == 0
    assign = dict(mode="ASSIGN", version=1, owner_user_id=d1_env["u_c"])
    assert c.post(target, json=assign, headers=h).status_code == 404
    assert {x["id"] for x in c.get(base + "/assignees").json()} == {d1_env["u_a"]}
    with d1_env["SessionLocal"]() as db:
        db.get(UserModel, d1_env["u_a"]).role = "SALES_AGENT"
        db.commit()
    assert c.get(base + "/results").status_code == 403
    assert c.get(base + "/assignees").status_code == 403
    assert c.post(target, json=assign, headers=h).status_code == 403
    assert c.post(target, json=plan(), headers=h).is_success


def test_transfer_keeps_deadline_and_limits_access(d1_env):
    c, h, make = setup_deal(d1_env)
    p, did, target = make()
    with d1_env["SessionLocal"]() as db:
        prior = db.get(UserModel, d1_env["u_a"])
        agent = UserModel(
            tenant_id=prior.tenant_id,
            full_name="Nuevo agente",
            email="agent@unit.mx",
            role="SALES_AGENT",
            password_hash=prior.password_hash,
        )
        db.add(agent)
        db.flush()
        uid = agent.id
        db.commit()
    a, ah = _login("agent@unit.mx")
    assert c.post(target, json=plan(), headers=h).is_success
    assert a.post(target, json=plan(2, 3), headers=ah).status_code == 403
    with d1_env["SessionLocal"]() as db:
        db.query(Task).update(
            dict(due_at=datetime.now(timezone.utc) - timedelta(hours=2))
        )
        db.commit()
    assert not cards(a)
    assert c.post(
        target, json=dict(mode="ASSIGN", version=2, owner_user_id=uid), headers=h
    ).is_success
    assert cards(a)[0]["owner_name"] == "Nuevo agente"
    assert a.post(
        target, json=dict(mode="DONE", version=3, result="Atendido"), headers=ah
    ).is_success
    assert not cards(c)


def test_mature_visit_cohort_and_on_time(d1_env):
    from models import InteractionModel, AuditLogModel

    c, h, make = setup_deal(d1_env)
    path, did, target = make()
    now = datetime.now(timezone.utc)
    assert c.post(target, json=plan(), headers=h).is_success
    assert c.post(
        target, json=dict(version=2, mode="DONE", result="Contacto"), headers=h
    ).is_success
    with d1_env["SessionLocal"]() as db:
        task = db.query(Task).one()
        task.due_at = now - timedelta(hours=1)
        task.created_at = now - timedelta(hours=3)
        task.resolved_at = now - timedelta(hours=2)
        for days in (46, 47):
            db.add(
                InteractionModel(
                    tenant_id=d1_env["t_a"],
                    customer_id=d1_env["cust_a_id"],
                    calendar_ref=f"re/{did}",
                    interaction_type="MEETING",
                    outcome="ATTENDED",
                    content="Visita",
                    created_by_user_id=d1_env["u_a"],
                    created_at=now - timedelta(days=days),
                )
            )
        db.add(
            AuditLogModel(
                tenant_id=d1_env["t_a"],
                scope="TENANT",
                resource_type="re_opportunities",
                resource_id=str(did),
                event_type="RE_OPPORTUNITY_OFFER",
                outcome="SUCCESS",
                created_at=now - timedelta(days=44),
            )
        )
        db.commit()
    report = c.get(base + "/results").json()
    assert report["conversion"]["visits"] == report["conversion"]["offers"] == 1
    assert report["percent"] == 100


def test_crm_clock_rejects_dst_gaps_and_folds(d1_env, monkeypatch):
    monkeypatch.setenv("CRM_TIMEZONE", "America/Los_Angeles")
    c, h, make = setup_deal(d1_env)
    path, _, target = make()
    for wall_time in ("2030-03-10T02:30", "2030-11-03T01:30"):
        body = plan() | dict(crm_local=True, due_at=wall_time)
        assert c.post(target, json=body, headers=h).status_code == 422
    body = plan() | dict(crm_local=True, due_at="2030-02-08T10:00")
    assert c.post(target, json=body, headers=h).is_success
    due = c.get(path).json()[0]["followup"]["due_at"]
    assert datetime.fromisoformat(due) == datetime(2030, 2, 8, 18, tzinfo=timezone.utc)
