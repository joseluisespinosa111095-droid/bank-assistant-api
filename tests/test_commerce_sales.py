from datetime import date, datetime, timedelta, timezone
from uuid import uuid4
import shutil
import subprocess

from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from models import UserModel, LoanModel

BASE = '/api/commerce'


def accepted(env, status="closed_won"):
    c, h = _login("ventas@tallernorte.mx")
    cid = env['cust_a_id']
    r = c.post(BASE+'/quotes', headers=h, json={"customer_id":cid, "status":status,
        "notes":"PRIVADO", "customer_terms":"Vigencia siete días",
        "items":[{"description":"Limpieza", "quantity":1,"unit_price":1500.01}]})
    assert r.status_code == 201, r.text
    qid = r.json()["id"]
    payload = dict(key=str(uuid4()), amount=150001, method="cash", months=0,
                   expected_total=150001, customer_id=cid)
    return c,h,f"{BASE}/quotes/{qid}",payload


def test_cash_sale_receipt_history_and_isolation(d1_env):
    c,h,q,p = accepted(d1_env)
    assert c.post(q+'/sale',json=p).status_code == 403
    r = c.post(q+'/sale',headers=h,json=p)
    assert r.status_code == 200, r.text
    sale = r.json()
    assert sale['balance'] == 0 and not sale['schedule'] and len(sale['payments']) == 1
    assert c.post(q+'/sale',headers=h,json=p).json() == sale
    assert c.post(q+'/sale',headers=h,json=dict(p,key=str(uuid4()))).status_code == 409
    assert c.patch(q,headers=h,json={"status":"quoted","next_action_at":"2030-01-01"}).status_code == 422
    with d1_env['SessionLocal']() as db:
        assert db.query(LoanModel).count() == 0
    other, oh = _login('ventas@clinicasur.mx')
    history = f"{BASE}/customers/{p['customer_id']}/history"
    assert other.get(history).status_code == 404
    assert c.get(history).json()['sales'] == [sale]
    assert other.get(BASE+'/sales').json()['items'] == []
    assert other.post(q+'/sale',headers=oh,json=p).status_code == 404
    receipt = f"{BASE}/payments/{sale['payments'][0]['id']}/pdf"
    for url, marker in [(receipt,"REC-"),(q+'/pdf',"Limpieza")]:
        assert other.get(url).status_code == 404
        pdf = c.get(url)
        assert pdf.content.startswith(b"%PDF") and "no-store" in pdf.headers['cache-control']
        if shutil.which("pdftotext"):
            content = subprocess.check_output(["pdftotext","-","-"],input=pdf.content).decode()
            assert marker in content and "PRIVADO" not in content and "1,500.01" in content
    core,_ = _login('owner@despachocore.mx')
    assert core.get(BASE+'/sales').status_code == 403


def test_plan_rounding_booking_partial_payment_and_duplicate(d1_env):
    c,h,q,p = accepted(d1_env)
    year = date.today().year + 1
    p.update(amount=50000, months=3, first_due=f"{year}-01-31")
    r=c.post(q+'/sale',headers=h,json=p)
    assert r.status_code == 200, r.text
    sale=r.json()
    assert [row["amount"] for row in sale["schedule"]] == [33334,33334,33333]
    assert sale['schedule'][1]['due'][5:] in ['02-28','02-29']
    assert sale['schedule'][2]['due'].endswith('03-31')
    url=f"{BASE}/sales/{sale['id']}"
    book=url+'/installments/1/appointment'
    at = f"{year}-01-31T16:00:00Z"
    r=c.post(book,headers=h,json={"at":at})
    assert r.status_code == 200 and r.json()['balance']==100001, r.text
    assert c.post(book,headers=h,json={"at":at}).status_code == 409
    cal=c.get(f"/api/leads/calendar?year={year}&month=1").json()
    event = next(e for e in cal['events'] if sale['number'] in e['notes'])
    r=c.post('/api/leads/calendar/disposition',headers=h,json=dict(interaction_id=event['interaction_id'],
        contact_type='customer', contact_id=p['customer_id'], outcome='rescheduled', activity_type='MEETING',
        next_action_at=f"{year}-02-01T17:00:00Z"))
    assert r.is_success, r.text
    assert c.get(BASE+'/sales').json()['items'][0]['schedule'][0]['appointment'].startswith(f"{year}-02-01")
    post = lambda body: c.post(url+'/payments',headers=h,json=body)
    pay=dict(amount=40000,expected_balance=100001,method='card',key=str(uuid4()))
    assert post(dict(pay,amount=100002)).status_code == 409
    assert post(dict(pay,amount=12.1)).status_code == 422
    data=post(pay).json()
    assert data['balance']==60001 and len(data['payments'])==2
    assert [row['pending'] for row in data['schedule']]==[0,26668,33333]
    assert post(pay).json()==data
    assert post(dict(pay,amount=1)).status_code==409
    assert post(dict(pay,key=str(uuid4()))).status_code==409
    assert post(dict(pay,key=str(uuid4()),expected_balance=60001,amount=60001)).json()['balance']==0


def test_unaccepted_and_role_gates(d1_env):
    c,h,q,p=accepted(d1_env,'quoted')
    assert c.post(q+'/sale',headers=h,json=p).status_code == 409
    with d1_env['SessionLocal']() as db:
        db.get(UserModel,d1_env['u_a']).role='SALES_AGENT'
        db.commit()
    assert c.post(q+'/sale',headers=h,json=p).status_code == 403


def test_dashboard_cashflow_and_overdue_are_tenant_scoped(d1_env):
    from models import CommerceSale, CommercePayment
    from services.sales import local_day
    c, h, q, p = accepted(d1_env)
    today = local_day()
    p.update(amount=50000, months=3, first_due=today.isoformat())
    sale = c.post(q+'/sale', headers=h, json=p).json()
    summary = lambda: c.get(BASE+'/summary').json()['sales']
    assert summary()['overdue'] == 0
    with d1_env['SessionLocal']() as db:
        db.get(CommerceSale, sale['id']).first_due = today - timedelta(days=1)
        db.get(CommercePayment, sale['payments'][0]['id']).created_at = datetime.now(timezone.utc)-timedelta(days=40)
        db.commit()
    pay = dict(amount=10000, expected_balance=100001, method='card', key=str(uuid4()))
    assert c.post(f"{BASE}/sales/{sale['id']}/payments", headers=h, json=pay).is_success
    assert summary() == dict(received_today=10000, payments_today=1, received_month=10000,
        sold_today=150001, sold_month=150001, balance=90001, customers=1,
        overdue=23334, overdue_customers=1, overdue_installments=1)
    other, _ = _login('ventas@clinicasur.mx')
    assert not any(other.get(BASE+'/summary').json()['sales'].values())
