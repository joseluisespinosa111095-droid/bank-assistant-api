from datetime import datetime, timezone, timedelta

from models import UserModel
from services.sales import local_day
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from tests.test_broker_frontend import _run_cdp_eval

QUEUE = '/api/daily-queue'
RULES = QUEUE + '/reminders'
DEFAULT = dict(expiry_days=3, visit_days=14, return_days=90, revision=0)


def test_reminder_validation_and_isolation(d1_env):
    c, h = _login('ventas@tallernorte.mx')
    other, _ = _login('ventas@clinicasur.mx')
    core, ch = _login('owner@despachocore.mx')
    assert c.get(QUEUE).json()['reminders'] == DEFAULT
    assert 'reminders' not in core.get(QUEUE).json()
    assert core.post(RULES, headers=ch, json=DEFAULT).status_code == 403
    assert c.post(RULES, json=DEFAULT).status_code == 403
    for bad in [dict(visit_days=0),dict(expiry_days=31),dict(return_days=366),dict(tenant_id=3)]:
        assert c.post(RULES, headers=h, json=dict(DEFAULT, **bad)).status_code == 422
    settings = dict(DEFAULT, expiry_days=7, visit_days=5, return_days=180)
    saved = c.post(RULES, headers=h, json=settings)
    assert saved.status_code == 200, saved.text
    assert c.get(QUEUE).json()['reminders'] == dict(settings, revision=1)
    assert c.post(RULES, headers=h, json=DEFAULT).status_code == 409
    assert other.get(QUEUE).json()['reminders'] == DEFAULT
    with d1_env['SessionLocal']() as db:
        db.get(UserModel, d1_env['u_a']).role = 'SALES_AGENT'
        db.commit()
    agent, ah = _login('ventas@tallernorte.mx')
    assert agent.post(RULES, headers=ah, json=dict(DEFAULT, revision=1)).status_code == 403


def test_quote_has_one_priority_and_no_personal_data_in_brief(d1_env):
    c, h = _login('ventas@tallernorte.mx')
    now = datetime.now(timezone.utc)
    data = dict(customer_id=d1_env['cust_a_id'], valid_until=(local_day()+timedelta(days=6)).isoformat(),
                next_action_at=(now+timedelta(days=10)).isoformat(),
                items=[dict(description='Servicio', quantity=1, unit_price=300)])
    quote = c.post('/api/commerce/quotes', headers=h, json=data).json()
    assert not c.get(QUEUE).json()['brief']['expiring']
    assert c.post(RULES, headers=h, json=dict(DEFAULT, expiry_days=7)).is_success
    assert c.get(QUEUE).json()['brief']['expiring'] == 1
    assert c.get('/api/directory/customer/'+str(d1_env['cust_a_id'])).json()['recommendation']['reason']=='expiry'
    patch = dict(next_action_at=(now-timedelta(minutes=1)).isoformat())
    assert c.patch('/api/commerce/quotes/'+str(quote['id']), headers=h, json=patch).is_success
    result = c.get(QUEUE).json()
    assert len(result['priorities']) == 1 and result['priorities'][0]['segment']=='quotes'
    assert result['brief']['expiring'] == 1
    assert 'customer_id' not in str(result['brief']) and 'client_name' not in str(result['brief'])


def test_segment_and_review_draft_on_phone():
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s);
        const user={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],crm_timezone:'America/Tijuana'};
        const brief={total:2,recover:1,first:'after_visit',accepted:0,overdue:0};
        const person={kind:'customer',id:3,state:'ACTIVE',name:'Ana',sales:[],quotes:[],
            activity:[{outcome:'ATTENDED',type:'MEETING',text:'private',appointment_at:'2026-12-25T12:00Z'}]};
        const payload={brief,enabled_modules:user.enabled_modules,
            reminders:{expiry_days:3,visit_days:14,return_days:90,revision:0},
            suggestions:[{entity_type:'opportunity',entity_id:3,customer_id:3,client_name:'Ana',
                at:'2026-12-25T12:00Z',reason:'after_visit'}],
            priorities:[{key:'opportunity:3',reason:'after_visit',segment:'recover'},{key:'lead:4',reason:'idle'}],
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
        applyShellMode(false,user);
        await loadDailyQueue();
        const action=get('#home-brief button');
        const suggested=action.textContent.includes('Dar seguimiento');
        action.click();
        await loadDailyQueue();
        const filtered=get('#dq-ranked').textContent.includes('Ana') && !get('#dq-ranked').textContent.includes('Pedro');
        const rules=get('#dq-rules input[name=return_days]').value==='90';
        const fits=get('#dq-ranked').scrollWidth<=get('#dq-ranked').clientWidth+1;
        get('#dq-ranked .dq-actions button:last-child').click();
        for(let i=0;i<50 && !get('#directory-modal textarea');i++) await new Promise(r=>setTimeout(r,10));
        const draft=get('#directory-modal textarea')?.value||'';
        return {suggested,filtered,rules,fits,private:draft.includes('visita')&&!draft.includes('private'),safe:!posts.length};
    })()""", viewport_width=390)
    assert result and all(result.values()), result
