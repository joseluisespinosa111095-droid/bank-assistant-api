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
