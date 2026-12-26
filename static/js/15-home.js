/* Shared commercial shell. No tenant names, balances or module choices in storage. */
window.NuraHome = (() => {
    const el = id => document.getElementById(id);
    const tr = (es,en) => NuraI18n.currentLang === 'es' ? es : en;
    const amount = cents => Number.isSafeInteger(cents)
        ? '$'+(cents/100).toLocaleString('en-US',{minimumFractionDigits:cents%100 ? 2 : 0,maximumFractionDigits:2})
        : '—';
    const icons = {
        cash:'M3 6h18v13H3z M3 10h18 M6 15h4',
        bill:'M5 3h10l4 4v14H5z M14 3v5h5 M9 12h6 M9 16h6',
        late:'M12 3L2 21h20z M12 10v4 M12 17v.3',
        quote:'M3 3h9l10 10-9 9L3 12z M8 8h.4',
        phone:'M4 3h5l1 5-3 2q2 5 7 7l2-3 5 1v5Q5 22 3 4z'
    };
    const icon = key => `<i class="home-${key}"><svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${icons[key]}"/></svg></i>`;
    let viewer, cache, period = 'month';
    const tasks = el('home-tasks'), panel = el('dash-commerce-section');

    function greeting(local) {
        const clock = local ? new Date(local.slice(0,19)+'Z') : new Date();
        const hour = local ? clock.getUTCHours() : clock.getHours();
        const hello = hour < 12 ? tr('Buenos días','Good morning') :
            hour < 19 ? tr('Buenas tardes','Good afternoon') : tr('Buenas noches','Good evening');
        const first = viewer.full_name?.trim().split(/\s+/)[0];
        el('dash-main-title').textContent = first ? hello+', '+first : hello;
        const date = clock.toLocaleDateString(tr('es-MX','en-US'),{dateStyle:'full',timeZone:local?'UTC':undefined});
        el('dash-main-subtitle').textContent = date.charAt(0).toUpperCase()+date.slice(1);
        el('dash-main-subtitle').classList.remove('hidden');
    }

    let briefVersion=0;
    function showBrief(data) {
        ++briefVersion;
        const root=el('home-brief');
        root.hidden=true;
        root.replaceChildren();
        if (!viewer || !Number.isInteger(data?.total)) return;
        const badge=el('side-badge-daily-queue');
        badge.textContent=String(data.total);
        badge.classList.toggle('hidden',!data.total);
        const messages=[data.total===0?tr('Todo al día','All caught up'):
            data.total===1?tr('1 pendiente','1 task'):data.total+tr(' pendientes',' tasks')];
        if (data.overdue) messages.push(tr('Vencidos','Overdue')+' · '+data.overdue);
        if (data.accepted && hasModule('COMMERCE',viewer)) {
            const quotes=data.accepted===1?tr(' cotización aceptada sin venta',' accepted quote without a sale'):
                tr(' cotizaciones aceptadas sin venta',' accepted quotes without a sale');
            messages.push(data.accepted+quotes+' ('+amount(data.accepted_cents)+' MXN)');
        }
        if (data.expiring) messages.push(data.expiring===1?tr('1 cotización próxima a vencer','1 quote expiring soon'):
            data.expiring+tr(' cotizaciones próximas a vencer',' quotes expiring soon'));
        if (data.recover) messages.push(tr('Retomar contacto','Reconnect')+' · '+data.recover);
        const reason=window.priorityReason?.(data.first);
        const body=document.createElement('div');
        const heading=document.createElement('strong');
        heading.textContent=reason?tr('Primero · ','First · ')+reason:tr('Resumen del día','Daily overview');
        const line=document.createElement('p');
        line.textContent=messages.join('  •  ');
        body.append(heading,line);
        root.append(body);
        if (data.total) {
            const button=document.createElement('button');
            button.type='button';
            const target={
                accepted:['quotes','Revisar ventas pendientes','Review pending sales'],
                attended:['quotes','Revisar ventas pendientes','Review pending sales'],
                expiry:['quotes','Revisar cotizaciones','Review quotes'],
                quote_idle:['quotes','Retomar cotizaciones','Follow up on quotes'],
                missed:['recover','Reagendar citas','Rebook appointments'],
                after_visit:['recover','Dar seguimiento','Follow up'],
                return:['recover','Retomar contacto','Reconnect'],
                meeting_soon:['due','Revisar próxima cita','Review next appointment'],
                payment_late:['collections','Revisar cobranza','Review collections']
            }[data.first] || ['all','Ver prioridades','View priorities'];
            button.textContent=tr(target[1],target[2])+' →';
            button.onclick=()=>window.openPriorityQueue(target[0]);
            root.append(button);
        }
        root.hidden=false;
    }
    async function refreshBrief() {
        showBrief(null);
        if (!viewer || !hasModule('CORE',viewer)) return;
        const ticket=briefVersion;
        try {
            const res=await fetch('/api/daily-queue?brief=true',{cache:'no-store'});
            if (!res.ok) return;
            const data=await res.json();
            if (ticket===briefVersion) showBrief(data);
        } catch { /* Keep the rest of the dashboard usable on a failed read. */ }
    }
    function configure(user) {
        if (!user || user!==viewer) showBrief(null);
        const commerce = !!user && hasModule('COMMERCE',user);
        el('app-view').classList.toggle('nura-work',!!user);
        el('app-view').classList.toggle('sales-home',commerce);
        const activity = el('dash-recent-activity-toggle')?.parentElement;
        const destination = el(commerce?'tab-results':'dash-core-funnel-card');
        if (activity && destination && activity.parentElement !== destination) {
            destination.append(activity);
            activity.classList.toggle('fintech-card',commerce);
            activity.classList.toggle('p-5',commerce);
        }
        if (viewer !== user || !commerce) {
            cache = null;
            period = 'month';
            tasks.replaceChildren();
            panel.replaceChildren();
        }
        viewer = user;
        if (!user) return;
        const label = (selector,es,en) => {
            const node = document.querySelector(selector);
            if (node) node.textContent = tr(es,en);
        };
        label('#sidebar-commercial-nav > p','Operación','Operations');
        label('#side-btn-home span','Inicio','Home');
        label('#side-btn-daily-queue span.truncate','Tu Día','My Day');
        label('#side-btn-customers span','Clientes','Customers');
        label('#mob-nav-home-label','Inicio','Home');
        label('#btn-daily-queue span','Tu Día','My Day');
        label('#side-btn-leads span','Oportunidades','Opportunities');
        label('#side-btn-sales span','Ventas','Sales');
        label('#side-btn-ia span','NURA IA','NURA AI');
        label('#side-btn-perfil span','Configuración','Settings');
        label('#sidebar-commercial-nav > div:has(#side-btn-ia) > p','Herramientas','Tools');
        label('#sidebar-commercial-nav > div:has(#side-btn-commerce) > p','Comercial','Commerce');
        label('#top-btn-new-commerce-quote span','+ Nueva cotización','+ New quote');
        label('#top-btn-new-customer span','+ Nuevo cliente','+ New customer');
        el('home-sale').classList.toggle('module-hidden',!commerce ||
            !['OWNER_ADMIN','CREDIT_ADVISOR','OPERATIONS_OFFICER'].includes(user.role));
        label('#home-sale','+ Nueva venta','+ New sale');
        if (!commerce) return;
        label('#side-lending-section-label','Finanzas','Finance');
        label('#side-btn-loans-label','Cobranza','Collections');
        label('#side-btn-simulator-label','Simulador','Simulator');
        label('#home-book','+ Agendar cita','+ Schedule');
        label('#home-client','+ Nuevo cliente','+ New customer');
        const writable = ['OWNER_ADMIN','CREDIT_ADVISOR','SALES_AGENT'].includes(user.role);
        for (const id of ['home-client','top-btn-new-commerce-quote']) {
            el(id).classList.toggle('module-hidden',!writable);
        }
        el('home-broker').classList.toggle('module-hidden',!writable || !hasModule('BROKER',user));
        label('#home-broker','+ Expediente','+ Broker case');
        el('home-book').classList.toggle('module-hidden',!writable && user.role !== 'OPERATIONS_OFFICER');
        greeting(cache?.data.local_time);
        if (cache) render(cache.core,cache.data);
    }

    function loading() {
        refreshBrief();
        if (!viewer || !hasModule('COMMERCE',viewer)) return;
        cache = null;
        tasks.replaceChildren();
        panel.replaceChildren();
    }

    function openQuotes(filter) {
        el('comm-quote-search').value='';
        switchTab('commerce');
        setCommerceStatusFilter(filter,cache?.data.month_start);
    }
    const actions = {
        sales: () => NuraSales.periodReport('sales',period),
        receipts: () => NuraSales.periodReport('receipts',period),
        todayReceipts: () => NuraSales.periodReport('receipts','today'),
        late: () => NuraSales.list(null,'overdue'),
        due: () => NuraSales.list(null,'pending'),
        calls: () => { switchTab('leads'); switchLeadsSubView('call-list'); },
        wins: () => openQuotes('won_month'),
        commerce: () => openQuotes('open'),
        queue: () => switchTab('daily-queue'),
        leads: () => switchTab('leads'),
        customers: () => switchTab('directory')
    };
    for (const root of [tasks,panel]) root.addEventListener('click', event => {
        const key = event.target.closest('[data-home]')?.dataset.home;
        if (key) actions[key]?.();
    });

    function render(core,data) {
        if (!viewer || !hasModule('COMMERCE',viewer)) return;
        cache = {core,data};
        greeting(data.local_time);
        const s = data.sales || {};
        const task = (type,key,label,n) => `<button type="button" data-home="${key}">${icon(type)}<span>${label}</span><b>${Number.isInteger(n)?n:'—'}</b>›</button>`;
        tasks.innerHTML = `<div class="home-line"><h2>${tr('Tu Día','My Day')}</h2><button data-home="queue">${tr('Ver Tu Día','View tasks')} →</button></div>`
            +task('late','late',tr('Mensualidades vencidas','Overdue installments'),s.overdue_installments)
            +task('bill','queue',tr('Cotizaciones por seguir','Quotes due for follow-up'),data.follow_ups_due)
            +task('phone','calls',tr('Llamadas de hoy','Calls today'),core.call_list_today)
            +task('quote','calls',tr('Llamadas vencidas','Overdue calls'),core.call_list_overdue);
        const count = (n,one,many) => Number.isInteger(n) ? n+' '+(n===1?one:many) : '—';
        const clients = n => count(n,tr('cliente','customer'),tr('clientes','customers'));
        const card = (type,key,label,value,sub) => `<button type="button" class="fintech-card" data-home="${key}"><span>${label}</span>${icon(type)}<strong>${value}</strong><small>${sub}</small></button>`;
        panel.innerHTML = `<div class="home-caption">${tr('Ventas comerciales · MXN · El saldo por cobrar incluye lo vencido','Commercial sales · MXN · Outstanding includes overdue')}</div>
            <div class="home-kpis">`+
            card('cash','todayReceipts',tr('Cobrado hoy','Collected today'),amount(s.received_today),count(s.payments_today,tr('pago','payment'),tr('pagos','payments')))+
            card('bill','due',tr('Por cobrar','Outstanding'),amount(s.balance),clients(s.customers))+
            card('late','late',tr('Vencido','Overdue'),amount(s.overdue),clients(s.overdue_customers))+
            card('quote','commerce',tr('Por cerrar','Open pipeline'),amount(Math.round(data.open_pipeline_amount*100)),count(data.open_quotes_count,tr('cotización','quote'),tr('cotizaciones','quotes')))+
            `</div><section class="fintech-card home-report"><div class="home-line"><h2>${tr('Resumen comercial','Sales overview')}</h2>
            <select class="fintech-input" aria-label="${tr('Periodo de ventas y cobros','Sales and receipts period')}">
            <option value="month">${tr('Este mes','This month')}</option><option value="today">${tr('Hoy','Today')}</option></select></div>
            <div class="home-stats"></div><button data-home="wins">${tr('Cotizaciones aceptadas este mes','Quotes accepted this month')} · ${amount(Math.round(data.won_month_amount*100))} →</button></section>`;
        const selector = panel.querySelector('select');
        selector.value = period;
        const stat = (key,label,value) => `<button data-home="${key}"><span>${label}</span><strong>${escapeHtml(String(value ?? '—'))}</strong></button>`;
        const update = () => {
            period = selector.value;
            const suffix = period === 'month' ? tr(' del mes',' this month') : tr(' de hoy',' today');
            panel.querySelector('.home-stats').innerHTML =
                stat('customers',tr('Clientes activos','Active customers'),core.active_customers)+
                stat('leads',tr('Oportunidades abiertas','Open opportunities'),core.open_leads)+
                stat('sales',tr('Ventas','Sales')+suffix,amount(s['sold_'+period]))+
                (period==='month'?stat('receipts',tr('Cobros','Receipts')+suffix,amount(s.received_month)):'');
            panel.querySelector('[data-home=wins]').hidden = period!=='month';
        };
        selector.onchange = update;
        update();
    }
    return {configure,loading,render,showBrief};
})();
