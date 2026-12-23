from tests.test_broker_frontend import _run_cdp_eval


def test_directory_navigation_and_duplicate_recovery():
    result = _run_cdp_eval("""
    (async () => {
        const get = s => document.querySelector(s);
        const wait = async s => {
            for (let n=0; n<100; n++) {
                if (get(s)) return get(s);
                await new Promise(r => setTimeout(r,30));
            }
            throw Error('Missing '+s);
        };
        const person = {kind:'customer',id:1,code:'CL-5',name:'Ana <em>Sol</em>',
            phone:'5512341234',state:'ACTIVE',activity:[],shared_phone:true};
        const user = {role:'OWNER_ADMIN',preferred_language:'es',enabled_modules:['CORE']};
        window.fetch = async (url,opts={}) => {
            if (url.startsWith('/api/directory?')) return Response.json({total:1,items:[person]});
            if (url === '/api/directory/customer/1') return Response.json(person);
            if (url === '/api/customers?check_directory=true' && opts.method==='POST')
                return Response.json({detail:{existing_contact:{...person,contact_type:'customer'}}},{status:409});
            return Response.json({});
        };
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        currentUser=user;
        NuraI18n.currentLang='es';
        applyShellMode(false,user);
        get('#side-btn-customers').click();
        const row=await wait('.d-person');
        const safe=!row.querySelector('em') && !!row.querySelector('.d-warning');
        get('#directory-search').click();
        (await wait('dialog .d-person')).click();
        await wait('#dir-panel');
        const core = !get('#tab-directory').textContent.includes('Cotizaciones');
        get('[data-do=list]').click();
        get('#tab-directory [data-do=add]').click();
        const form=get('#directory-modal form');
        form.elements.first_name.value='Ana';
        form.elements.last_name.value='Sol';
        form.elements.phone_primary.value=person.phone;
        form.requestSubmit();
        (await wait('#directory-modal [role=alert] button')).click();
        await wait('#dir-panel');
        const linked = get('.d-name').textContent.includes('CL-5');
        applyShellMode(false,{...user,role:'OPERATIONS_OFFICER'});
        const restricted = !get('#tab-directory [data-do=add]');
        Directory.configure(null);
        return {safe,core,linked,restricted,cleared:!get('#tab-directory').textContent};
    })()
    """)
    assert all(result[key] for key in ("safe", "core", "linked", "restricted", "cleared"))


def test_profile_actions_keep_contact_and_obey_permissions():
    result = _run_cdp_eval("""
    (async () => {
        const get = s => document.querySelector(s);
        const wait = async s => {
            for(let n=0;n<100;n++){
                if(get(s)) return get(s);
                await new Promise(r=>setTimeout(r,25));
            }
            throw Error(s);
        };
        const user={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],preferred_language:'es'};
        let person, saved, scheduled;
        window.fetch=async(url,opts={})=>{
            if(url.startsWith('/api/directory?')) return Response.json({items:[person],total:1});
            if(url.startsWith('/api/directory/')) return Response.json(person);
            if(url.endsWith('/interactions') && opts.method==='POST'){
                saved=[url,JSON.parse(opts.body)];
                person.activity=[{text:saved[1].content,at:'2026-01-01'}];
            }
            if(url.includes('calendar') && opts.method==='POST') scheduled=JSON.parse(opts.body);
            return Response.json({});
        };
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        NuraI18n.currentLang='es';
        const show=async(kind,role)=>{
            person={kind,id:5,name:'Ana Sol',phone:'+525512341234',code:'ABC',activity:[],quotes:[],
                state:kind==='lead'?'NEW':'ACTIVE',meeting:'2099-01-01',next_action:'2099-01-01'};
            currentUser={...user,role};
            applyShellMode(false,currentUser);
            get('#side-btn-customers').click();
            (await wait('.d-person')).click();
            await wait('#dir-panel');
        };
        for(const kind of ['lead','customer']){
            await show(kind,user.role);
            if(get('[data-do=detail]') || !get('[data-do=quote]') || !get('[data-do=edit]') ||
                get('#dir-panel').textContent.includes('Próximo seguimiento')) return {fail:'actions'};
            get('[data-do=schedule]').click();
            if(get('#csf-name').textContent!=='Ana Sol'||get('#csf-kind-lead') || !get('#csf-picker').hidden)
                return {fail:'contact'};
            get('#csf-datetime').value='2099-01-01T12:00';
            await handleCalendarScheduleSubmit(null);
            if(!scheduled || scheduled[kind+'_id']!==5 || scheduled.quote_id || scheduled.from_daily_queue)
                return {fail:'schedule',scheduled};
            await wait('#dir-panel');
            get('[data-do=tab1]').click();
            get('[data-do=log]').click();
            const form=get('#directory-modal form');
            form.elements.comment.value='Test note';
            await form.onsubmit({preventDefault(){}});
            await wait('#dir-panel');
            if(saved[0]!=='/api/'+kind+'s/5/interactions'||saved[1].visibility!=='INTERNAL'||
                !get('#dir-panel').textContent.includes('Test note')||
                get('[data-do=tab1]').getAttribute('aria-pressed')!=='true') return {fail:'note'};
        }
        await show('lead','OPERATIONS_OFFICER');
        return {restricted:!get('[data-do=edit], [data-do=log], [data-do=quote]')};
    })()
    """)
    assert result == {"restricted": True}


def test_calendar_mixed_results_preserve_identity_and_appointment():
    result = _run_cdp_eval("""
    (async () => {
        currentUser = {role:'OWNER_ADMIN', enabled_modules:['CORE']};
        const el = id => document.getElementById('csf-'+id);
        const saved = [];
        window.fetch = async (url, opts={}) => {
            if(url.startsWith('/api/directory?')) return Response.json({total:2,items:[
                {kind:'customer',id:9,name:'Ana',code:'C-9',phone:'5551234567'},
                {kind:'lead',id:9,name:'Ana',code:'L-9',phone:'5551234567'}
            ]});
            if(url==='/api/leads/calendar' && opts.method==='POST') saved.push(JSON.parse(opts.body));
            return Response.json({});
        };
        for(const i of [0,1]){
            await openCalendarScheduleModal('2099-01-01');
            el('notes').value='Prueba';
            const choices=el('results').querySelectorAll('button');
            if(choices.length!==2 || choices[0].textContent===choices[1].textContent) throw Error('Ambiguous');
            choices[i].click();
            await handleCalendarScheduleSubmit();
        }
        return saved;
    })()
    """)
    assert len(result) == 2
    assert result[0]["customer_id"] == 9 and "lead_id" not in result[0]
    assert result[1]["lead_id"] == 9 and "customer_id" not in result[1]
    assert all(row["notes"] == "Prueba" for row in result)


def test_directory_integrated_record_and_late_response():
    result = _run_cdp_eval("""
    (async () => {
        currentUser = {role:'OWNER_ADMIN',preferred_language:'es',enabled_modules:['CORE']};
        NuraI18n.currentLang = 'es';
        let release, started;
        const waiting = new Promise(resolve => started=resolve);
        const get = s => document.querySelector(s);
        window.fetch = async url => {
            if(url.startsWith('/api/directory/customer/')) return Response.json({
                kind:'customer',id:Number(url.split('/').pop()),name:'Ana',code:'C-1',state:'ACTIVE',activity:[]});
            if(url==='/api/customers/2') {
                started();
                await new Promise(resolve => release=resolve);
            }
            return Response.json({id:url==='/api/customers/2'?2:1,customer_number:'C-1',
                full_legal_name:'Ana',entity_type:'INDIVIDUAL',status:'ACTIVE',
                verification_status:'VERIFIED',phone_primary:'5511001100'});
        };
        applyShellMode(false,currentUser);
        await Directory.open('customer',1,'personal');
        const mounted = !!get('#directory-tools:not([hidden]) #ctab-panel-personal:not(.hidden)');
        const restricted = !/Broker|Financiamiento|Financing/.test(get('#directory-content').textContent);
        const late = Directory.open('customer',2,'personal');
        await waiting;
        await Directory.open('customer',1);
        release();
        await late;
        return {mounted,restricted,clean:!get('#directory-tools #customer-detail-view') && !currentSelectedCustomer};
    })()
    """)
    assert result == {"mounted": True, "restricted": True, "clean": True}


def test_record_actions_and_conversion_resume_without_payment():
    result = _run_cdp_eval("""
    (async () => {
        const get = s => document.querySelector(s);
        const wait = async s => {
            for(let n=0;n<100;n++){
                if(get(s)) return get(s);
                await new Promise(r=>setTimeout(r,25));
            }
            throw Error('Missing '+s);
        };
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],
            preferred_language:'es',crm_timezone:'America/Tijuana'};
        NuraI18n.currentLang='es';
        const q={id:17,lead_id:5,quote_number:'COT-17',status:'closed_won',
            contact_name:'Ana',total_amount_decimal:'1500.00',
            items:[{description:'Servicio',quantity:1,subtotal:1500}]};
        const person={kind:'lead',id:5,name:'Ana',code:'L-5',state:'NEW',
            quotes:[{id:17,code:q.quote_number,cents:150000,status:q.status}],
            activity:[{follow:'2031-05-07T18:30:00Z',follow_type:'MEETING',text:'Visita',
                interaction_id:65,lead_id:5}]};
        let posts=[];
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST') posts.push(url);
            if(url==='/api/directory/lead/5') return Response.json(person);
            if(url==='/api/commerce/quotes/17') return Response.json(q);
            if(url==='/api/leads/5/convert'){
                q.converted_customer_id=9;
                return Response.json({customer:{id:9}});
            }
            return Response.json({items:[],total:0,events:[]});
        };
        applyShellMode(false,currentUser);
        await Directory.open('lead',5);
        const picker=get('.d-switch select');
        picker.value='2';
        picker.dispatchEvent(new Event('change'));
        get('[data-do=move0]').click();
        const move=get('#cdm-opt-rescheduled').getAttribute('aria-checked');
        closeCalendarDispositionModal();
        get('[data-do=cancel0]').click();
        const cancel=get('#cdm-opt-cancelled').getAttribute('aria-checked');
        closeCalendarDispositionModal();
        get('[data-do=tab3]').click();
        get('.d-quote summary').click();
        (await wait('.d-quote [data-do=checkout]')).click();
        await wait('#commerce-won-convert-modal:not(.hidden)');
        await confirmVoluntaryLeadConversionFromQuote();
        await wait('#sale-form');
        return {move,cancel,posts,correct:get('#sales-body').textContent.includes('COT-17')};
    })()
    """)
    assert result == {"move": "true", "cancel": "true", "posts": ["/api/leads/5/convert"], "correct": True}


def test_home_search_and_daily_queue_layout():
    result = _run_cdp_eval("""
    (async () => {
        const get = s => document.querySelector(s);
        const visible = s => !!get(s)?.getClientRects().length;
        const payload = {enabled_modules:['CORE','COMMERCE','LENDING'],
            due_today:[{entity_type:'deal', entity_id:7, client_name:'Ana Sol',
                title:'Cotización · Limpieza', reference_code:'COT-7', phone:'5551234567',
                last_note:'Nota interna <em>texto</em>', urgency_label:'Atrasado'}]};
        window.fetch = async url => Response.json(url==='/api/daily-queue' ? payload : {items:[],total:0});
        currentUser={role:'OWNER_ADMIN',enabled_modules:payload.enabled_modules};
        NuraI18n.currentLang='es';
        get('#app-view').classList.remove('hidden');
        applyShellMode(false,currentUser);
        NuraHome.configure(currentUser);
        get('#tab-home').classList.add('active');
        const search=visible('#directory-search') && !visible('#topbar-commercial-actions');
        get('#directory-search').click();
        const dialog=!!get('#directory-modal[open] input');
        get('#directory-modal').close();
        get('#tab-home').classList.remove('active');
        get('#tab-daily-queue').classList.add('active');
        await loadDailyQueue();
        NuraHome.render({active_customers:2,open_leads:1},{local_time:'2026-12-22T12:00:00-08:00',
            open_pipeline_amount:100,won_month_amount:50,sales:{received_today:3000,received_month:4000,
            sold_today:10000,sold_month:11000}});
        const selector=get('.home-report select');
        const months=!!get('.home-stats [data-home=receipts]');
        selector.value='today';
        selector.dispatchEvent(new Event('change'));
        const periods=months && !get('.home-stats [data-home=receipts]') &&
            !!get('[data-home=todayReceipts]') && !!get('#tab-results #dash-recent-activity-toggle');
        const single=visible('#top-btn-new-customer') && !visible('#dq-mobile-create');
        const compact={
            summaryHidden:!visible('#dq-summary-grid'),
            booking:visible('.dq-task .dq-book'),
            message:visible('.dq-task .dq-message'),
            result:visible('.dq-footer > button'),
            collapsed:!get('.dq-more').open && !visible('.dq-info')
        };
        get('.dq-more summary').click();
        const details=visible('[data-dq-deal-quick-actions]') && visible('.dq-info') &&
            get('.dq-info').textContent.includes('COT-7') && !get('.dq-info em');
        currentUser.role='OPERATIONS_OFFICER';
        await loadDailyQueue();
        const restricted=!get('.dq-actions') && !get('[data-dq-deal-quick-actions]');
        currentUser.role='OWNER_ADMIN';
        currentUser.enabled_modules=payload.enabled_modules=['CORE','COMMERCE'];
        payload.collections_due=[{entity_type:'sale',entity_id:5,customer_id:3,client_name:'Ana Sol',
            reference_code:'V-5',amount_cents:32000,installment_count:1,due_date:'2026-12-23'}];
        await loadDailyQueue();
        get('#dq-filters [data-filter=collections]').click();
        const collections=visible('#dq-collections-section .dq-task') &&
            !visible('#dq-due-today-list article') && get('#dq-collections-section').textContent.includes('V-5');
        currentUser.role='SALES_AGENT';
        await loadDailyQueue();
        const readOnly=!get('#dq-collections-section [onclick*="collect("]');
        return {search,dialog,single,periods,...compact,details,restricted,collections,readOnly};
    })()
    """)
    assert result and all(result.values()), [k for k,v in result.items() if not v]


def test_visit_history_and_profile_payments_without_automatic_charge():
    result = _run_cdp_eval("""
    (async()=>{
        const get = s=>document.querySelector(s);
        const wait = async s=>{
            for (let i=0;i<80;i++) {
                if(get(s)) return get(s);
                await new Promise(r=>setTimeout(r,25));
            }
            throw Error('Missing '+s);
        };
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],crm_timezone:'America/Tijuana'};
        NuraI18n.currentLang='es';
        const sale={id:11,customer_id:3,customer:'Ana',number:'V-1',quote_id:17,quote:'COT-17',
            balance:50000,total:150000,schedule:[{number:1,pending:25000}]};
        const person={kind:'customer',id:3,name:'Ana',state:'ACTIVE',code:'CL-3',
            activity:[{type:'MEETING',outcome:'ATTENDED',appointment_at:'2031-05-07T18:30:00Z',text:'Consulta'},
                {type:'MEETING',outcome:'CANCELLED',at:'2030-01-04T12:00:00Z',text:'Anterior'}],
            sales:[sale,{...sale,id:12,number:'V-2',quote_id:19,quote:'COT-19',balance:0}],
            quotes:[17,18,19].map(id=>({id,code:'COT-'+id,status:'closed_won',cents:150000}))};
        let posts=[];
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST') posts.push(url);
            if(url==='/api/directory/customer/3') return Response.json(person);
            if(url==='/api/commerce/customers/3/history') return Response.json({events:[
                {at:'2030-05-01T10:00:00Z',title:'R-7',detail:'V-1',amount:50000,payment_id:7}]});
            if(url==='/api/commerce/sales?customer_id=3&sale_id=11') return Response.json({items:[sale]});
            if(url==='/api/commerce/quotes/18') return Response.json({id:18,customer_id:3,contact_name:'Ana',
                quote_number:'COT-18',status:'closed_won',total_amount_decimal:'1500.00',items:[]});
            return Response.json({items:[],total:0,events:[]});
        };
        applyShellMode(false,currentUser);
        await Directory.open('customer',3,1);
        if(!get('#dir-panel a[href="/api/commerce/payments/7/pdf"]') ||
            !get('#dir-panel').textContent.includes('R-7')) throw Error('Receipt missing in history');
        await Directory.open('customer',3,2);
        const panel=get('#dir-panel').textContent;
        const past=panel.includes('Asistió') && panel.includes('Resultado registrado el') && !get('[data-do=result0]');
        get('[data-do=payment]').click();
        const unique=!!get('[data-do=charge0]') && !get('[data-do=charge1]') && !get('[data-do=balance1]');
        get('[data-do=balance0]').click();
        const amount=(await wait('#sale-form [name=amount]')).value;
        get('#sale-form').requestSubmit();
        const review=!!get('#sale-review [data-action=confirm]');
        NuraSales.close();
        await Directory.open('customer',3,'payment');
        get('[data-do=charge0]').click();
        await wait('#sale-form');
        const quote=get('#sales-body').textContent.includes('COT-18');
        NuraSales.close();
        currentUser.role='SALES_AGENT';
        await Directory.open('customer',3);
        return {past,unique,amount,quote,posts,review,restricted:!get('[data-do=payment]')};
    })()
    """)
    assert result == dict(past=True, unique=True, amount='250.00', quote=True, posts=[], review=True, restricted=True)


def test_calendar_attendance_retains_visit_and_offers_payment():
    result = _run_cdp_eval("""
    (async()=>{
        const get=s=>document.querySelector(s);
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],crm_timezone:'America/Tijuana'};
        NuraI18n.currentLang='es';
        applyShellMode(false,currentUser);
        const now=new Date();
        const date=[now.getFullYear(),String(now.getMonth()+1).padStart(2,'0'),String(now.getDate()).padStart(2,'0')].join('-');
        const event={id:'int-5',interaction_id:5,customer_id:3,contact_type:'customer',
            activity_type:'MEETING',person_name:'Ana',date,time:'10:00'};
        const posts=[];
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST') posts.push(url);
            if(url==='/api/leads/calendar/disposition') return Response.json({quote_customer_id:3});
            if(url.startsWith('/api/leads/calendar?')) return Response.json({
                events:posts.length?[]:[event], history:posts.length && url.includes('include_history=true')
                    ? [{...event,outcome:'ATTENDED'}]:[]});
            if(url==='/api/directory/customer/3') return Response.json({kind:'customer',id:3,name:'Ana',
                code:'CL-3',state:'ACTIVE',activity:[],quotes:[{id:7,code:'COT-7',status:'closed_won',cents:150000}],sales:[]});
            return Response.json({items:[],total:0});
        };
        window.loadDailyQueue=window.loadDashboardSummary=async()=>{};
        await loadCrmCalendar('main-calendar-root');
        get('#main-calendar-root [data-cal-registrar-btn]').click();
        await handleCalendarDispositionSubmit({preventDefault(){}});
        const past=get('#main-calendar-root [data-cal-history]')?.textContent.includes('Asistió');
        const resolved=!get('#main-calendar-root [data-cal-registrar-btn]') && !get('[data-today-registrar-btn]');
        const pay=get('#cdm-post-pay');
        if(!pay.hidden) pay.click();
        for(let i=0;i<60 && !get('[data-do=charge0]');i++) await new Promise(r=>setTimeout(r,25));
        return {past,resolved,choice:!!get('#directory-modal[open] [data-do=charge0]'),posts};
    })()
    """)
    assert result == dict(past=True, resolved=True, choice=True, posts=['/api/leads/calendar/disposition'])


def test_direct_sale_draft_public_catalog_and_repeat():
    result = _run_cdp_eval("""
    (async()=>{
        const get=s=>document.querySelector(s);
        const wait=async s=>{
            for(let i=0;i<60;i++){if(get(s))return get(s);await new Promise(r=>setTimeout(r,25));}
            throw Error(s);
        };
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE']};
        NuraI18n.currentLang='es';
        const posts=[];
        const sale={customer_id:4,customer:'Ana',id:9,number:'VTA-9',quote:'Venta directa',
            total:145000,balance:50000,at:'2026-11-01T12:00:00Z',
            lines:[{description:'Limpieza',quantity100:150,price:100000,discount:5000,subtotal:145000}]};
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST') posts.push(url);
            if(url==='/api/commerce/items') return Response.json({items:[{id:7,name:'Limpieza',unit_price:1800}]});
            if(url==='/api/directory/customer/4') return Response.json({id:4,kind:'customer',name:'Ana',
                code:'CL-4',state:'ACTIVE',activity:[],quotes:[],sales:[sale]});
            return Response.json({items:[],total:0});
        };
        applyShellMode(false,currentUser);
        NuraHome.configure(currentUser);
        get('#home-sale').click();
        get('[data-action=public]').click();
        await wait('#ds-catalog option[value="0"]');
        const catalog=get('#ds-catalog');
        catalog.value='0';
        catalog.dispatchEvent(new Event('change'));
        const catalogPrice=get('#ds-lines [name=price]').value;
        get('#ds-form').requestSubmit();
        const fullOnly=get('#sale-form [name=mode]').options.length===1;
        get('#sale-form').requestSubmit();
        const review=!!get('#sale-review [data-action=confirm]');
        NuraSales.close();
        await Directory.open('customer',4,4);
        const history=get('#dir-panel').textContent;
        const totals=history.includes('Limpieza') && history.includes('Pago parcial') &&
            history.includes('1,450') && history.includes('1,000') && history.includes('500');
        get('[data-do=repeat0]').click();
        const repeat=get('#ds-lines [name=price]').value==='1000.00' &&
            get('#ds-lines [name=discount]').value==='0.00' && get('#ds-lines [name=qty]').value==='1.50';
        get('#ds-form').requestSubmit();
        const plan=get('#sale-form [name=mode]').options.length===2;
        NuraSales.close();
        get('[data-do=payment]').click();
        get('[data-do=direct]').click();
        const identified=get('#sales-body').textContent.includes('Ana');
        NuraSales.close();
        return {catalogPrice,fullOnly,review,totals,repeat,plan,identified,posts};
    })()
    """)
    assert result == dict(catalogPrice='1800.00',fullOnly=True,review=True,totals=True,
                          repeat=True,plan=True,identified=True,posts=[])


def test_catalog_page_navigation_search_and_permissions():
    result = _run_cdp_eval("""
    (async()=>{
        const get=s=>document.querySelector(s);
        const rows=()=>document.querySelectorAll('#cc-items-list article');
        const items=[{id:1,name:'Revisión <em>preventiva</em>',unit_price:800,item_type:'service'},
                     {id:2,name:'Cepillo',unit_price:55,item_type:'product',has_photo:true}];
        window.fetch=async url=>Response.json({items:url==='/api/commerce/items'?items:[]});
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE']};
        NuraI18n.currentLang='es';
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        applyShellMode(false,currentUser);
        const link=get('#side-btn-commerce-catalog');
        const visible=!!link.getClientRects().length;
        link.click();
        for(let i=0;i<60 && rows().length<2;i++) await new Promise(r=>setTimeout(r,25));
        const page=!!get('#tab-commerce-catalog.active') && get('#commerce-catalog-modal').classList.contains('hidden');
        const content=rows().length===2 && !get('#cc-items-list em') &&
            rows()[0].textContent.includes('800.00 MXN') && !!get('#cc-items-list .cc-media');
        const box=get('#cc-search');
        box.value='revision';
        box.dispatchEvent(new Event('input'));
        const search=rows().length===1 && rows()[0].textContent.includes('preventiva');
        box.value='';
        get('#cc-filters [data-type=product]').click();
        const filter=rows().length===1 && rows()[0].textContent.includes('Cepillo');
        get('#cc-items-list footer button').click();
        const editor=get('#cc-name').value==='Cepillo' && !get('#cc-preview').hidden && get('#cc-preview').src.includes('/2/photo');
        closeCommerceCatalogModal();
        currentUser.role='OPERATIONS_OFFICER';
        await loadCatalogPage();
        const readOnly=get('#cc-new').hidden && !get('#cc-items-list footer') && rows().length===2;
        currentUser.enabled_modules=['CORE'];
        switchTab('home');
        switchTab('commerce-catalog');
        return {visible,page,content,search,filter,editor,readOnly,guard:!get('#tab-commerce-catalog.active')};
    })()
    """)
    assert result and all(result.values()), result
