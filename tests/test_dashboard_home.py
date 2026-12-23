from tests.test_broker_frontend import _run_cdp_eval


def test_home_keeps_appointments_first_and_scopes_sales_by_module_and_role():
    result = _run_cdp_eval("""
    (async () => {
        const byId = id => document.getElementById(id);
        byId('auth-view').classList.add('hidden');
        byId('app-view').classList.remove('hidden');
        byId('tab-home').classList.add('active');
        const user = {role:'OWNER_ADMIN',full_name:'Ana Prueba',enabled_modules:['CORE','COMMERCE','LENDING']};
        currentUser = user;
        NuraI18n.currentLang = 'es';
        applyShellMode(false, user);
        NuraHome.render({active_customers:4}, {local_time:'2026-12-15T10:00:00-08:00',
            sales:{received_today:125015,received_month:950000,sold_month:1000000,sold_today:200000}});
        const tasks = byId('home-tasks');
        const panel = byId('dash-commerce-section');
        const select = panel.querySelector('select');
        const before = panel.querySelector('.home-stats').textContent;
        select.value = 'today';
        select.dispatchEvent(new Event('change'));
        const after = panel.querySelector('.home-stats').textContent;
        const cash = panel.querySelector('[data-home=todayReceipts]');
        const daily = cash.getClientRects().length && cash.innerText.includes('$1,250.15')
            && panel.innerText.split('$1,250.15').length===2;
        const first = byId('dash-today-appointments-card').compareDocumentPosition(panel) & Node.DOCUMENT_POSITION_FOLLOWING;
        const heading = byId('dash-main-title').textContent;
        const unique = ['top-btn-new-commerce-quote','dash-new-quote'].filter(id=>byId(id).getClientRects().length).length;
        window.fetch = async () => new Response('{}',{status:503});
        await loadDashboardTodayAppointments();
        const retry = byId('dash-today-appts-list').textContent;
        applyShellMode(false,{...user,role:'OPERATIONS_OFFICER',enabled_modules:['CORE','COMMERCE']});
        const restricted = ['home-client','dash-new-quote','home-broker'].every(id=>byId(id).classList.contains('module-hidden'));
        applyShellMode(false,{...user,enabled_modules:['CORE']});
        return {first,heading,before,after,daily,unique,retry,restricted,clear:!tasks.childElementCount && !panel.childElementCount};
    })()
    """)
    assert result['first'] and result['heading'] == 'Buenos días, Ana'
    assert '$9,500' in result['before'] and '$10,000' in result['before']
    assert result['daily'] and '$2,000' in result['after'] and '$9,500' not in result['after']
    assert result['unique'] == 1 and result['restricted'] and result['clear']
    assert 'Reintentar' in result['retry']


def test_mobile_home_compact_appointments_and_confirmed_actions():
    result = _run_cdp_eval("""
    (async () => {
        const get = s => document.querySelector(s);
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        get('#tab-home').classList.add('active');
        currentUser = {role:'OWNER_ADMIN',full_name:'Ana Prueba',enabled_modules:['CORE','COMMERCE','LENDING']};
        NuraI18n.currentLang = 'es';
        applyShellMode(false, currentUser);
        const now = new Date();
        const date = new Date(+now - now.getTimezoneOffset()*60000).toISOString().slice(0,10);
        const events = [
            {id:1, date, time:'15:00', contact_type:'customer', customer_id:12, activity_type:'MEETING',
             person_name:'Ana de los Angeles '.repeat(4), phone_primary:'5551234567', notes:'Servicio <b>extra</b>'.repeat(8)},
            {id:2, date, time:'16:00', lead_id:7, activity_type:'CALL', person_name:'Juan'}
        ];
        let writes = 0, opened;
        window.fetch = async (url, opts={}) => {
            if ((opts.method || 'GET') !== 'GET') writes++;
            return Response.json({events});
        };
        Directory.open = (kind, id) => { opened = kind + id; };
        await loadDashboardTodayAppointments();
        const [row, call] = document.querySelectorAll('[data-today-appt-row]');
        const sale = get('#home-sale').getBoundingClientRect();
        const quote = get('#dash-new-quote').getBoundingClientRect();
        const checks = {
            mobile: document.documentElement.clientWidth === 390 && !get('#user-email-display').getClientRects().length,
            aligned: sale.width > 0 && Math.abs(sale.width-quote.width)<2 && sale.height===quote.height,
            compact: row.offsetHeight > 0 && row.offsetHeight < 125 && row.scrollWidth <= row.clientWidth,
            whatsapp: row.querySelector('a').href.startsWith('https://wa.me/525551234567?') && !call.querySelector('a'),
            call: call.querySelector('.appt-person').textContent.includes('Llamada')
        };
        row.querySelector('.appt-person').click();
        checks.profile = opened === 'customer12';
        call.querySelector('.appt-person').click();
        checks.lead = opened === 'lead7';
        for (const outcome of ['rescheduled','cancelled','attended']) {
            if (outcome !== 'attended') {
                row.querySelector('[data-appt-more]').click();
                const details = row.querySelector('.appt-details');
                checks.details = !details.hidden && !details.querySelector('b') && details.textContent.includes(events[0].notes);
            }
            row.querySelector('[data-outcome="'+outcome+'"]').click();
            checks[outcome] = get('#cdm-opt-'+outcome).getAttribute('aria-checked') === 'true'
                && get('#cdm-next-action-at').required === (outcome === 'rescheduled');
            closeCalendarDispositionModal();
        }
        if (!Object.values(checks).every(Boolean)) throw Error(JSON.stringify({checks, width:document.documentElement.clientWidth, sale, quote, row:row.getBoundingClientRect(), scroll:row.scrollWidth}));
        return {...checks, noWrites:writes===0};
    })()
    """, viewport_width=390)
    assert result and all(result.values()), result
