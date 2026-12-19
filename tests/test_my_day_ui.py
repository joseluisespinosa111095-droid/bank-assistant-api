"""Exercise both booking entry points against isolated contacts and quotes."""
from tests.test_broker_frontend import _run_cdp_eval


def test_my_day_mixed_tenant_and_appointment_links():
    result = _run_cdp_eval("""(async()=>{
        const wait = async fn => {
            for(let i=0;i<200;i++){if(fn())return; await new Promise(r=>setTimeout(r,20))}
            throw Error('Timeout '+fn);
        };
        const me = new URL('/api/auth/me',location.origin).href;
        await wait(()=>performance.getEntriesByName(me).length);
        await new Promise(r=>requestAnimationFrame(r));
        const by = s=>document.querySelector(s);
        const task = {entity_type:'lead',source_module:'CORE',entity_id:7,client_name:'Ana Demo',
            stage_or_status:'NEW',reference_code:'LD-7',urgency_label:'Atrasado'};
        const deal = {...task,entity_type:'deal',source_module:'COMMERCE',entity_id:8,stage_or_status:'quoted',
            reference_code:'COT-8',urgency_label:'Vence hoy',amount_cents:150000};
        const credit = {...task,entity_id:9,amount_cents:500000,reference_code:'LD-9'};
        currentUser = {role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE','LENDING'],crm_timezone:'America/Los_Angeles'};
        const posts=[];
        window.fetch=async(url,opts={})=>{
            if(url==='/api/daily-queue')return Response.json({enabled_modules:currentUser.enabled_modules,
                due_today:[task,deal],cooling_down:[task,credit]});
            if(url==='/api/commerce/quotes/8')return Response.json({id:8,customer_id:33,status:'quoted',
                quote_number:'COT-8',contact_name:'Ana Demo'});
            if(url==='/api/leads/calendar' && opts.method==='POST')posts.push(JSON.parse(opts.body));
            return Response.json({items:[],total:0});
        };
        by('#app-view').classList.remove('hidden');
        NuraI18n.currentLang='es';
        applyShellMode(false,currentUser);
        switchTab('daily-queue');
        await wait(()=>by('#dq-due-today-list .dq-book'));
        const labels=by('#dq-due-today-list').textContent;
        const count=by('#dq-count-cooling').textContent;
        const financial = ()=>!by('#dq-res-stage option[value=APPROVED]').disabled;
        openDailyQueueResultModal('lead',9);
        const creditEnabled=financial();
        closeDailyQueueResultModal();
        by('#dq-due-today-list .dq-actions button:last-child').click();
        const creditHidden=!financial();
        const canQuote=by('#dq-options').textContent.includes('Crear cotización');
        for(let i=0;i<2;i++){
            if(i===0)by('#dq-options .dq-book').click();
            else document.querySelectorAll('#dq-due-today-list .dq-book')[1].click();
            await wait(()=>!by('#calendar-schedule-modal').classList.contains('hidden'));
            by('#csf-datetime').value='2035-02-08T10:00';
            by('#csf-datetime').form.requestSubmit();
            await wait(()=>posts.length===i+1 && by('#calendar-schedule-modal').classList.contains('hidden'));
        }
        const originalFetch=window.fetch;
        let release;
        window.fetch=async url => {
            if(url!=='/api/daily-queue') return originalFetch(url);
            return new Promise(resolve=>{release=resolve});
        };
        const stale=loadDailyQueue();
        window.fetch=originalFetch;
        currentUser.role='OPERATIONS_OFFICER';
        await loadDailyQueue();
        release(Response.json({enabled_modules:currentUser.enabled_modules,due_today:[]}));
        await stale;
        if (!by('#dq-due-today-list article')) throw Error('Stale data replaced current tasks');
        return {labels,count,creditHidden,creditEnabled,canQuote,posts,
            restricted:!by('#dq-due-today-list .dq-book')};
    })()""")
    assert result['count'] == '1'
    assert result['creditHidden'] and result['creditEnabled'] and result['canQuote']
    assert result['restricted']
    assert 'CORE' not in result['labels'] and 'COMMERCE' not in result['labels']
    assert 'Atrasados' in result['labels'] and 'Para hoy' in result['labels']
    lead, quote = result['posts']
    assert lead['lead_id'] == 7 and 'quote_id' not in lead
    assert quote['customer_id'] == 33 and quote['quote_id'] == 8
    assert all(x['from_daily_queue'] and x['activity_type']=='MEETING' for x in (lead,quote))
