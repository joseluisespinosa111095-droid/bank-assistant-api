from datetime import datetime, timedelta, timezone
from uuid import uuid4

from models import InteractionModel, CommerceSale, CommercePayment, UserModel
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


def test_draft_and_cash_browser():
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s);
        const user={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],crm_timezone:'America/Tijuana'};
        const person={kind:'customer',id:3,state:'ACTIVE',name:'Ana Norte',activity:[],sales:[],
            phone:'+526641234567',quotes:[{id:2,code:'COT-2',cents:350000,status:'quoted',notes:'PRIVATE'}],
            recommendation:{action:'quote',reason:'expiry',code:'COT-2',id:2}};
        const amounts={receipts:1,sales:1,cash:20000,total:20000,card:0,transfer:0,other:0,pending:0};
        const posts=[];
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST') posts.push(url);
            return Response.json(url.endsWith('/cash-close')?{day:'2026-12-26',amounts}:
                url.startsWith('/api/directory/customer/')?person:{items:[],total:0,today:'2026-12-26'});
        };
        currentUser=user;
        NuraI18n.currentLang='es';
        get('#app-view').classList.remove('hidden');
        applyShellMode(false,currentUser);
        await Directory.open('customer',3);
        get('[data-do=draft]').click();
        const input=get('#directory-modal textarea');
        const safe=input.value.includes('Ana') && input.value.includes('COT-2') && !input.value.includes('PRIVATE');
        let target='';
        window.open=url=>{target=url};
        input.value='Texto & revisión';
        get('[data-do=shareDraft]').click();
        const edited=new URL(target).searchParams.get('text')===input.value;
        get('#directory-modal').close();
        const wait=async selector=>{
            for(let i=0;i<50 && !get(selector);i++) await new Promise(r=>setTimeout(r,10));
            return get(selector);
        };
        NuraSales.list();
        (await wait('#sales-body [data-action=cash]')).click();
        const amount=await wait('#cash-count input');
        amount.value='199.50';
        amount.dispatchEvent(new Event('input'));
        const difference=get('#cash-difference').textContent.includes('-') &&
            get('#cash-difference').textContent.includes('0.50');
        window.confirm=()=>false;
        get('#cash-count button').click();
        return {safe,edited,difference,noWrites:!posts.length};
    })()""")
    assert result and all(result.values()), result


def test_close_denies_users_without_cash_access(d1_env):
    core, _ = _login('owner@despachocore.mx')
    assert core.get(CLOSE).status_code == 403
    with d1_env['SessionLocal']() as db:
        db.get(UserModel, d1_env['u_a']).role = 'SALES_AGENT'
        db.commit()
    sales, headers = _login('ventas@tallernorte.mx')
    assert sales.get(CLOSE).status_code == 403
    assert sales.get(CLOSE+'/history').status_code == 403
    assert sales.post(CLOSE, headers=headers, json=dict(
        day=local_day().isoformat(),counted=0,revision=0,expected={})).status_code == 403
