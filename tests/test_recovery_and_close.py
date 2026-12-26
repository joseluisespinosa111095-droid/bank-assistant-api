from datetime import datetime, timedelta, timezone
from uuid import uuid4

from models import InteractionModel, CommerceSale, CommercePayment
from services.sales import local_day
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from tests.test_commerce_sales import accepted, BASE

CLOSE = BASE + '/cash-close'
QUEUE = '/api/daily-queue'


def test_snapshots_cash_conflict_history_and_tenant(d1_env):
    c, h, q, sale = accepted(d1_env)
    before = c.get(CLOSE).json()
    request = dict(day=before['day'], expected=before['amounts'], counted=49000, revision=0)
    sale.update(months=1, first_due=local_day().isoformat(), amount=50000)
    sold = c.post(q+'/sale', headers=h, json=sale).json()
    assert c.post(CLOSE, headers=h, json=request).status_code == 409
    request['expected'] = c.get(CLOSE).json()['amounts']
    assert request['expected'] == dict(receipts=1, sales=1, cash=50000, transfer=0, card=0,
                                       other=0, total=50000, pending=100001)
    assert c.post(CLOSE, json=request).status_code == 403
    first = c.post(CLOSE, headers=h, json=request)
    assert first.status_code == 200, first.text
    assert first.json()['difference'] == -1000
    assert c.post(CLOSE, headers=h, json=request).status_code == 409
    request['revision'] = 1
    assert c.post(CLOSE, headers=h, json=request).status_code == 409
    other, _ = _login('ventas@clinicasur.mx')
    assert other.get(CLOSE+'/history').json() == []
    assert other.get(CLOSE).json()['amounts']['total'] == 0
    pay = dict(amount=100001, method='transfer', key=str(uuid4()), expected_balance=100001)
    assert c.post(BASE+f"/sales/{sold['id']}/payments", headers=h, json=pay).is_success
    request['expected'] = c.get(CLOSE).json()['amounts']
    assert request['expected']['pending'] == 0 and request['expected']['transfer'] == 100001
    assert c.post(CLOSE, headers=h, json=request).json()['revision'] == 2
    assert c.get(CLOSE+'/history').json()[1] == first.json()


def test_return_and_payment_on_older_sale(d1_env):
    c, h, q, sale = accepted(d1_env)
    assert c.post(q+'/sale', headers=h, json=sale).is_success
    with d1_env['SessionLocal']() as db:
        old = datetime.now(timezone.utc)-timedelta(days=100)
        db.query(CommerceSale).filter_by(tenant_id=d1_env['t_a']).update({'created_at': old})
        db.commit()
        today = c.get(CLOSE).json()['amounts']
        assert today['cash'] == 150001 and today['sales'] == today['pending'] == 0
        db.query(CommercePayment).filter_by(tenant_id=d1_env['t_a']).update({'created_at': old})
        db.commit()
    assert 'return' in [r['reason'] for r in c.get(QUEUE).json()['suggestions']]


def test_visit_without_next_step(d1_env):
    c, _ = _login('ventas@tallernorte.mx')
    with d1_env['SessionLocal']() as db:
        event = InteractionModel(tenant_id=d1_env['t_a'], customer_id=d1_env['cust_a_id'],
            interaction_type='MEETING', content='Private', outcome='ATTENDED',
            appointment_at=datetime.now(timezone.utc)-timedelta(hours=1), created_by_user_id=d1_env['u_a'])
        db.add(event)
        db.commit()
        assert c.get(QUEUE).json()['brief']['first'] == 'after_visit'
        event.next_follow_up_at = datetime.now(timezone.utc)+timedelta(days=2)
        event.next_follow_up_type = 'MEETING'
        db.commit()
        assert not c.get(QUEUE).json()['suggestions']


def test_expiry_explicit_only(d1_env):
    c, h = _login('ventas@tallernorte.mx')
    data = dict(customer_id=d1_env['cust_a_id'], valid_until=local_day().isoformat(),
                next_action_at=(datetime.now(timezone.utc)+timedelta(days=5)).isoformat(),
                items=[dict(description='Servicio', quantity=1, unit_price=300)])
    q = c.post(BASE+'/quotes', headers=h, json=data)
    assert q.status_code == 201, q.text
    assert c.get(QUEUE).json()['brief']['first'] == 'expiry'
    assert c.patch(BASE+'/quotes/'+str(q.json()['id']),headers=h,json={'valid_until':None}).is_success
    assert not c.get(QUEUE).json()['suggestions']
