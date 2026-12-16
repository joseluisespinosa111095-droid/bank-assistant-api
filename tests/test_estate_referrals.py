from tests.test_real_estate import enable, unit, units, owner, other, base
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db
from models import UserModel


def test_private_referral_lifecycle(d1_env):
    enable(d1_env, "a")
    enable(d1_env, "c")
    c, h = _login(other)
    o, oh = _login(owner)
    uid = c.post(units, headers=h, json=unit).json()["id"]
    path = f"{units}/{uid}/interests"
    deal = c.post(path, headers=h, json={"customer_id": d1_env["cust_a_id"]}).json()[
        "id"
    ]
    target = f"{base}/interests/{deal}"
    record = target + "/referral"
    receipt = target + "/receipt"
    ledger = base + "/referrals"
    data = dict(
        version=0, rate_bps=500, share_bps=5000, partner="Socio", reference="FOL-99"
    )
    payment = dict(version=1, received_minor=1200000, currency="USD", receipt="REC-1")
    assert c.put(record, json=data).status_code == 403
    assert o.put(record, json=data, headers=oh).status_code == 404
    assert (
        c.put(record, json=data | dict(share_bps=10001), headers=h).status_code == 422
    )
    saved = c.put(record, json=data, headers=h)
    assert saved.is_success, saved.text
    assert saved.json()["status"] == "ESTIMATE"
    assert c.put(record, json=data, headers=h).status_code == 409
    assert c.post(receipt, json=payment, headers=h).status_code == 409
    assert o.get(ledger).json()["items"] == []
    assert c.get(path).json()[0]["referral"]["partner"] == "Socio"
    assert c.patch(
        f"{path}/{deal}",
        headers=h,
        json=dict(version=1, stage="WON", price_minor=50000000, currency="USD"),
    ).is_success
    row = c.get(ledger).json()["items"][0]
    assert row["status"] == "PENDING" and row["expected_minor"] == 1250000
    assert (
        c.post(receipt, json=payment | dict(currency="MXN"), headers=h).status_code
        == 409
    )
    assert c.post(receipt, json=payment, headers=h).json()["received_minor"] == 1200000
    assert c.post(receipt, json=payment, headers=h).status_code == 409
    assert c.get(ledger).json()["items"][0]["status"] == "RECEIVED"
    with d1_env["SessionLocal"]() as db:
        db.get(UserModel, d1_env["u_a"]).role = "SALES_AGENT"
        db.commit()
    assert c.get(ledger).status_code == 403
    assert c.put(record, json=data, headers=h).status_code == 403
    assert c.post(receipt, json=payment, headers=h).status_code == 403
    assert "referral" not in c.get(path).json()[0]
