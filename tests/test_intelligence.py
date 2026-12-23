"""Priority rules, signed-in read paths and browser actions with synthetic data."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from models import InteractionModel
from services.intelligence import scheduled, next_action, order
from services.sales import local_day
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from tests.test_commerce_sales import accepted, BASE
from tests.test_broker_frontend import _run_cdp_eval

QUEUE = '/api/daily-queue'
NOW = datetime(2030, 5, 10, 16, tzinfo=timezone.utc)


def test_clock_and_profile_priority():
    call = scheduled(NOW-timedelta(hours=2), False, NOW)
    meeting = scheduled(NOW+timedelta(hours=1), True, NOW)
    assert min([call, meeting], key=order)['reason']=='meeting_soon'
    assert scheduled(NOW+timedelta(minutes=61), True, NOW)['reason']=='meeting'
    profile=dict(kind='customer',state='ACTIVE',id=1,activity=[
        dict(follow=NOW+timedelta(minutes=30),follow_type='MEETING'),
        dict(follow=NOW-timedelta(minutes=20),follow_type='CALL')])
    assert next_action(None, 1, profile, [], NOW)['action']=='appointments'
    profile['activity']=[dict(outcome='NO_SHOW',appointment_at=NOW-timedelta(days=1),follow=None)]
    assert next_action(None, 1, profile, [], NOW)['action']=='schedule'
    profile['activity'].append(dict(follow=NOW+timedelta(days=2),follow_type='MEETING'))
    assert next_action(None, 1, profile, [], NOW) is None


def test_accepted_visit_sale_payment_and_isolation(d1_env):
    client, headers, q, payload=accepted(d1_env)
    qid=int(q.split('/')[-1])
    cid=payload['customer_id']
    profile=f'/api/directory/customer/{cid}'
    def action():
        return client.get(profile).json()['recommendation']
    assert action()['reason']=='accepted'
    brief=client.get(QUEUE+'?brief=true').json()
    assert brief['accepted']==1 and brief['accepted_cents']==150001
    assert 'client_name' not in str(brief)
    other,_=_login('ventas@clinicasur.mx')
    assert not other.get(QUEUE).json()['suggestions']
    core,_=_login('owner@despachocore.mx')
    assert core.get(QUEUE+'?brief=true').json()['accepted']==0
    with d1_env['SessionLocal']() as db:
        visit=InteractionModel(tenant_id=d1_env['t_a'],customer_id=cid,interaction_type='MEETING',
            outcome='ATTENDED',calendar_ref='quote/99999',content='Test',created_by_user_id=d1_env['u_a'],
            appointment_at=datetime.now(timezone.utc)-timedelta(minutes=5))
        db.add(visit)
        db.commit()
        assert action()['reason']=='accepted'
        visit.calendar_ref=f'quote/{qid}'
        db.commit()
    assert action()['reason']=='attended'
    queue=client.get(QUEUE).json()
    assert queue['priorities'][0]['reason']=='attended'
    assert queue['priorities'][0]['key']==f'accepted:{qid}'
    payload.update(amount=50000, months=1, first_due=local_day().isoformat())
    sale=client.post(q+'/sale',headers=headers,json=payload).json()
    assert action()['action']=='payment' and action()['cents']==100001
    assert client.get(QUEUE+'?brief=true').json()['accepted']==0
    pay=dict(amount=100001,expected_balance=100001,method='cash',key=str(uuid4()))
    assert client.post(BASE+f"/sales/{sale['id']}/payments",headers=headers,json=pay).is_success
    assert action() is None
    assert client.get(QUEUE+'?brief=true').json()['total']==0


def test_missed_visit_rebooking_clears_suggestion(d1_env):
    client,_=_login('ventas@tallernorte.mx')
    with d1_env['SessionLocal']() as db:
        event=dict(tenant_id=d1_env['t_a'],customer_id=d1_env['cust_a_id'],interaction_type='MEETING',
                   content='Test',created_by_user_id=d1_env['u_a'])
        db.add(InteractionModel(**event,outcome='NO_SHOW',appointment_at=datetime.now(timezone.utc)-timedelta(hours=1)))
        db.commit()
        assert client.get(QUEUE).json()['brief']['first']=='missed'
        db.add(InteractionModel(**event,next_follow_up_at=datetime.now(timezone.utc)+timedelta(days=3),
                                next_follow_up_type='MEETING'))
        db.commit()
        assert client.get(QUEUE).json()['brief']['total']==0


def test_recommendations_ui_is_read_only_until_user_action():
    result=_run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s);
        const user={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],crm_timezone:'America/Tijuana'};
        const brief={total:2,first:'accepted',accepted:1,accepted_cents:350000,overdue:0};
        const quote={entity_type:'accepted',entity_id:2,customer_id:3,client_name:'Ana <em>Test</em>',
            amount_cents:350000,reference_code:'COT-2'};
        const person={kind:'customer',id:3,state:'ACTIVE',name:'Ana',activity:[],sales:[],
            quotes:[{id:2,code:'COT-2',cents:350000,status:'closed_won'}],
            recommendation:{action:'sale',reason:'accepted',code:'COT-2',id:2,cents:350000}};
        const payload={brief,enabled_modules:user.enabled_modules,suggestions:[quote],
            priorities:[{key:'accepted:2',reason:'accepted'},{key:'lead:4',reason:'idle'}],
            cooling_down:[{entity_type:'lead',entity_id:4,client_name:'Pedro',reference_code:'LD-4'}]};
        const posts=[];
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST') posts.push(url);
            return Response.json(url==='/api/daily-queue'?payload:url.includes('brief=true')?brief:
                url.startsWith('/api/directory/customer/')?person:{items:[],total:0});
        };
        currentUser=user;
        NuraI18n.currentLang='es';
        get('#app-view').classList.remove('hidden');
        applyShellMode(false,currentUser);
        await loadDailyQueue();
        const line=()=>get('#dq-ranked .dq-ranked-row').textContent;
        const ordered=line().includes('COT-2') && !get('#dq-ranked em');
        const summary=get('#home-brief').textContent.includes('3,500');
        get('#dq-ranked [data-defer]').click();
        const later=line().includes('Pedro');
        get('#dq-ranked [aria-pressed=true]').click();
        const restored=line().includes('COT-2');
        await Directory.open('customer',3);
        const sale=get('[data-do=nextAction]').textContent.includes('Registrar venta');
        currentUser.role='SALES_AGENT';
        await Directory.open('customer',3);
        const readOnly=get('[data-do=nextAction]').textContent.includes('Ver cotización');
        resetDailyQueue();
        NuraHome.configure(null);
        return {ordered,summary,later,restored,sale,readOnly,safe:posts.length===0,
                cleared:!get('#dq-ranked').textContent && !get('#home-brief').textContent};
    })()""")
    assert result and all(result.values()), result
