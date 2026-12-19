from datetime import datetime, timezone, timedelta
from models import CommerceQuoteModel, AuditLogModel, InteractionModel, UserModel
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from tests.test_commerce_sales import accepted
from tests.test_platform_admin import migrated_template_db, p3_env, _seed_actors, _login_client

REPORT = '/api/commerce/results'
GUIDE = '/api/onboarding'
CAL = '/api/leads/calendar'


def test_progress_and_permissions(d1_env):
    c,h = _login('ventas@tallernorte.mx')
    assert c.get('/api/platform/adoption').status_code == 403
    assert c.get(REPORT+'?period=bad').status_code == 422
    assert c.get(REPORT).json()['to_sale']['percent'] is None
    assert c.post(GUIDE+'/queue').status_code == 403
    for _ in range(2):
        assert c.post(GUIDE+'/queue',headers=h).json()['steps']['queue']
    assert c.get(GUIDE).json()['steps']['queue']
    other,_ = _login('owner@despachocore.mx')
    assert other.get(REPORT).status_code == 403
    assert other.get(GUIDE).json()['steps'].keys() == {'business','appointment','queue'}
    assert not other.get(GUIDE).json()['steps']['queue']
    with d1_env['SessionLocal']() as db:
        assert db.query(AuditLogModel).filter_by(event_type='ONBOARDING_QUEUE_REVIEWED').count()==1
        db.get(UserModel,d1_env['u_a']).role='SALES_AGENT'
        db.commit()
    assert c.get(GUIDE).status_code==403


def test_distinct_cohort_and_link_validation(d1_env):
    c,h,q,p = accepted(d1_env,'quoted')
    _,_,q2,_ = accepted(d1_env,'quoted')
    qid = int(q.split('/')[-1])
    at = datetime.now(timezone.utc)+timedelta(days=5)
    body = dict(quote_id=qid, customer_id=p['customer_id'], activity_type='MEETING',scheduled_at=at.isoformat())
    assert c.post(CAL,json=dict(body,activity_type='CALL'),headers=h).status_code == 422
    assert c.post(CAL,json=dict(body,customer_id=99999),headers=h).status_code == 409
    other,oh = _login('ventas@clinicasur.mx')
    assert other.post(CAL,json=body,headers=oh).status_code == 404
    other,oh = _login('owner@despachocore.mx')
    assert other.post(CAL,json=body,headers=oh).status_code == 403
    for i in range(2):
        r=c.post(CAL,json=dict(body,scheduled_at=(at+timedelta(days=i)).isoformat()),headers=h)
        assert r.is_success,r.text
    for event in ['whatsapp_open_requested','whatsapp_send_confirmed','whatsapp_send_confirmed']:
        r=c.post(q+'/whatsapp-events',headers=h,json={'event':event,'message':'Prueba'})
        assert r.is_success,r.text
    assert c.get(GUIDE).json()['steps']['appointment']
    for period in ['today','7d','30d','month']:
        data=c.get(REPORT+'?period='+period).json()
        assert data['quotes']==2 and data['confirmed']==1 and data['follow_ups']==0
        assert data['appointments']==2 and data['to_appointment']=={'count':1,'percent':50}
    with d1_env['SessionLocal']() as db:
        assert db.query(InteractionModel).filter_by(calendar_ref=f'quote/{qid}').count()==2
        db.get(CommerceQuoteModel,qid).created_at=at-timedelta(days=60)
        db.commit()
    assert c.get(REPORT).json()['to_appointment']['count']==0


def test_sales_and_repeat_visits(d1_env):
    c,h,q,p = accepted(d1_env)
    at=datetime.now(timezone.utc)+timedelta(days=30)
    p.update(amount=10000,months=2,first_due=at.date().isoformat())
    sale=c.post(q+'/sale',headers=h,json=p).json()
    r=c.post(f"/api/commerce/sales/{sale['id']}/installments/1/appointment",headers=h,json={'at':at.isoformat()})
    assert r.is_success,r.text
    data=c.get(REPORT).json()
    assert data['sales']==data['installment_visits']==data['appointments']==1
    assert data['to_sale']['percent']==100 and data['to_appointment']['percent']==0
    other,_=_login('ventas@clinicasur.mx')
    assert other.get(REPORT).json()['sales']==0


def test_adoption_aggregates_only(p3_env):
    ids=_seed_actors(p3_env["SessionLocal"])
    c,_,_=_login_client("super@nura.nura.io",ids["password"])
    rows=c.get('/api/platform/adoption').json()
    assert rows and all(set(row)=={'id','name','percent','last','users','days','quotes','sales'} for row in rows)
    assert c.get(GUIDE).status_code==403


def test_lead_booking_and_follow_up(d1_env):
    c, h = _login('ventas@tallernorte.mx')
    lead = c.post('/api/leads', headers=h, json={
        'first_name':'Mateo', 'last_name':'Luna', 'phone_primary':'5581112233'
    }).json()
    future = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    quote = c.post('/api/commerce/quotes', headers=h, json={
        'lead_id':lead['id'], 'status':'quoted', 'next_action_at':future,
        'items':[{'description':'Servicio', 'quantity':1, 'unit_price':120.0}]
    }).json()
    qid = quote['id']
    booked = c.post(CAL, headers=h, json=dict(
        lead_id=lead['id'], quote_id=qid, activity_type='MEETING', scheduled_at=future))
    assert booked.is_success, booked.text
    logged = c.post(f'/api/daily-queue/deal/{qid}/result', headers=h, json={
        'note':'Aceptó la propuesta', 'channel':'note', 'stage':'closed_won'
    })
    assert logged.is_success, logged.text
    data = c.get(REPORT).json()
    assert data['follow_ups'] == data['to_appointment']['count'] == 1
    assert data['sales'] == data['confirmed'] == 0


def test_my_day_appointment_replaces_only_linked_reminder(d1_env):
    c, h = _login('ventas@tallernorte.mx')
    now = datetime.now(timezone.utc)
    lead = c.post('/api/leads', headers=h, json={
        'first_name':'Ana', 'last_name':'Demo', 'phone_primary':'5581119233',
        'next_action_at': now.isoformat()
    }).json()
    def create_quote():
        return c.post('/api/commerce/quotes', headers=h, json={
            'lead_id':lead['id'], 'status':'quoted', 'next_action_at':now.isoformat(),
            'notes':'Privado',
            'items':[{'description':'Servicio', 'quantity':1, 'unit_price':120.0}]
        }).json()['id']
    a, b = create_quote(), create_quote()
    def tasks():
        return {(i['entity_type'],i['entity_id']) for i in c.get('/api/daily-queue').json()['due_today']}
    assert {('deal', a), ('deal', b), ('lead', lead['id'])} <= tasks()
    body = dict(from_daily_queue=True, lead_id=lead['id'], quote_id=a,
                activity_type='MEETING', scheduled_at=(now+timedelta(days=4)).isoformat())
    assert c.post(CAL, headers=h, json=body | {'scheduled_at':now.isoformat()}).status_code == 422
    assert ('deal',a) in tasks()
    booked = c.post(CAL, headers=h, json=body)
    assert booked.is_success, booked.text
    assert c.post(CAL, headers=h, json=body).status_code == 409
    remaining = tasks()
    assert ('deal',a) not in remaining and ('deal',b) in remaining
    assert ('lead',lead['id']) not in remaining
    quote = c.get(f'/api/commerce/quotes/{a}').json()
    assert quote['status'] == 'quoted' and quote['notes'] == 'Privado'
    assert datetime.fromisoformat(quote['next_action_at']) == datetime.fromisoformat(body['scheduled_at'])
