/* Owner setup, commercial results and platform adoption. No per-tenant data in browser storage. */
window.Activation = (() => {
    const el = id => document.getElementById(id);
    const tr = (es,en) => NuraI18n.currentLang === 'es' ? es : en;
    const owner = () => currentUser?.role === 'OWNER_ADMIN' && !isPlatformSuperadmin(currentUser);
    const guide = el('start-guide'), report = el('act-report'), companies = el('act-organizations');
    const period = el('act-period'), queue = el('act-queue');
    const esc = value => escapeHtml(String(value ?? '—'));
    let generation = 0, guideSeq = 0, reportSeq = 0, reopened = false, guided = false;

    async function request(path, post = false) {
        const response = await fetch('/api/'+path, post
            ? {method:'POST',headers:{'X-CSRF-Token':getCookie('csrf_token')}}
            : {cache:'no-store'});
        if (!response.ok) throw Error('HTTP '+response.status);
        return response.json();
    }
    function reset() {
        generation++;
        reopened = guided = false;
        for (const node of [guide,queue,report,companies]) node.replaceChildren();
        guide.hidden = queue.hidden = true;
        el('adoption').open = false;
        el('review-guide').classList.add('hidden');
        period.value = '7d';
    }
    function retry(root,run) {
        root.hidden = false;
        root.innerHTML = `<button class="act-link">${tr('No se pudo cargar. Reintentar','Unable to load. Retry')}</button>`;
        root.querySelector('button').onclick = run;
    }
    function labels(user) {
        el('review-guide').classList.toggle('hidden',user.role !== 'OWNER_ADMIN');
        el('review-guide').textContent=tr('Revisar guía de inicio','Review setup guide');
        el('side-btn-results').querySelector('span').textContent=tr('Resultados','Results');
        el('tab-results').querySelector('h1').textContent=tr('Resultados','Results');
        [...period.options].forEach((option,i) => option.textContent=tr(
            ['Hoy','Últimos 7 días','Últimos 30 días','Este mes'][i],
            ['Today','Last 7 days','Last 30 days','This month'][i]));
    }
    const steps = () => ({
        business:[tr('Configura tu negocio','Set up your business'),
            tr('Guarda el teléfono comercial en Configuración. El logo y la dirección son opcionales.','Save your business phone in Settings. Logo and address are optional.')],
        estate_unit:[tr('Agrega un inmueble','Add a property'),tr('Guarda una propiedad y su precio.','Save a property and its price.')],
        estate_buyer:[tr('Vincula un interesado','Link a buyer'),tr('En Inmuebles, abre Interesados y busca un cliente.','Open Buyers on a property and search for a customer.')],
        estate_visit:[tr('Agenda una visita','Book a property visit'),tr('En Interesados, elige Agendar visita.','Choose Schedule visit under Buyers.')],
        estate_plan:[tr('Programa un seguimiento','Plan a follow-up'),tr('En Interesados, guarda la próxima acción y su fecha.','In Buyers, save a next action and due date.')],
        catalog:[tr('Agrega un producto o servicio','Add a product or service'),
            tr('Guarda un nombre y un precio en el catálogo para reutilizarlos al cotizar.','Save a name and price in the catalog to reuse on quotes.')],
        quote:[tr('Crea tu primera cotización','Create your first quote'),
            tr('Elige o crea un cliente, agrega un producto o servicio y fija la fecha para volver a contactarlo.','Choose or create a customer, add an item and set a follow-up date.')],
        appointment:[tr('Agenda tu primera cita','Book your first appointment'),
            hasModule('COMMERCE') ? tr('Desde Cotizaciones, elige Agendar cita en la propuesta correspondiente para medir su conversión.','Choose Schedule on the relevant quote to track conversion.') : tr('Elige un contacto y una fecha para una cita en persona.','Select a contact and date for a meeting.')],
        queue:[tr('Organiza Tu Día','Plan My Day'),
            tr('Revisa los vencimientos y aprende cómo registrar el siguiente paso.','Check due items and learn how to record the next step.')]
    });
    function draw(data) {
        const list = Object.entries(data.steps);
        const doneCount=list.filter(([,done])=>done).length;
        const next = list.find(([,done]) => !done)?.[0];
        const expanded = reopened || !!guide.querySelector('details[open]');
        guide.hidden = !next && !reopened;
        if (guide.hidden) { guide.replaceChildren(); return; }
        const copy = steps();
        const button = (id,title) => `<button type="button" data-start="${id}" class="act-link">${title} →</button>`;
        guide.innerHTML = `<details class="fintech-card" ${expanded?'open':''}>
            <summary>${tr('Primeros pasos en NURA','Getting started in NURA')} · ${doneCount} ${tr('de','of')} ${list.length}</summary>
            <progress max="100" value="${data.percent}" aria-label="Progreso"></progress>
            ${list.map(([id,done])=>`<div class="act-step"><b>${done?'✓':'○'}</b><div>${button(id,copy[id][0])}<p>${copy[id][1]}</p></div></div>`).join('')}
            ${!next?`<button data-start="finish" class="act-link">${tr('Cerrar guía','Close guide')}</button>`:''}</details>
            ${next?`<div class="act-next"><small>${tr('Siguiente paso','Next step')}</small>${button(next,copy[next][0])}<p>${copy[next][1]}</p></div>`:''}`;
        if (reopened) guide.scrollIntoView({block:'center'});
        reopened = false;
    }
    async function refresh() {
        if (!owner()) return;
        const session = generation, seq = ++guideSeq;
        try {
            const data = await request('onboarding');
            if (generation===session && seq===guideSeq && owner()) draw(data);
        } catch {
            if (generation===session && seq===guideSeq) retry(guide,refresh);
        }
    }
    function reopen() {
        if (!owner()) return;
        reopened = true;
        switchTab('home');
    }
    function afterBusiness() {
        if (guided && currentUser?.business_phone) reopen();
    }
    function review() {
        switchTab('daily-queue');
        queue.hidden = false;
        queue.innerHTML = `<div class="fintech-card"><h2>${tr('Organiza tu día','Plan your day')}</h2>
            <p>${tr('Empieza por lo vencido y lo de hoy. Abre un pendiente, contacta al cliente y usa Registrar resultado para guardar lo ocurrido y fijar la próxima acción. Si la lista está vacía, programa un seguimiento desde Clientes.','Start with overdue items and tasks due today. Contact the customer, record the outcome and set the next action. If the list is empty, schedule a customer follow-up.')}</p>
            <button type="button" class="btn-primary">${tr('Entendido, volver al inicio','Got it, back to Home')}</button></div>`;
        const done=queue.querySelector('button');
        done.onclick=async()=>{
            const session=generation;
            done.disabled=true;
            try {
                await request('onboarding/queue',true);
                if (session!==generation) return;
                guided=false;
                switchTab('home');
                NuraUI.toast(tr('Guía de pendientes revisada','Task guide reviewed'),{type:'success'});
            } catch {
                done.disabled=false;
                done.textContent=tr('No se guardó. Reintentar','Not saved. Retry');
            }
        };
    }
    guide.addEventListener('click',event=>{
        const step=event.target.closest('[data-start]')?.dataset.start;
        if (!step || !owner()) return;
        guided=true;
        if (step==='business') {
            switchTab('perfil');
            el('tb-business-phone').focus();
            el('tenant-branding-card').scrollIntoView({block:'center'});
        }
        if (step.startsWith('estate_') && hasModule('REAL_ESTATE')) {
            switchTab('estate');
            if(step==='estate_unit') document.querySelector('#tab-estate [data-action=new]')?.click();
        }
        if (step==='catalog') openCommerceCatalogModal();
        if (step==='quote') openCommerceQuoteModal();
        if (step==='queue') review();
        if (step==='appointment') {
            if (hasModule('COMMERCE')) {
                switchTab('commerce');
                el('comm-quote-search').value='';
                setCommerceStatusFilter('all');
                NuraUI.toast(tr('Selecciona Agendar cita en la cotización correspondiente.','Schedule from the relevant quote.'));
            } else {
                openCalendarScheduleModal();
                el('csf-activity-type').value='MEETING';
            }
        }
        if (step==='finish') guide.hidden=true;
    });
    async function book(id,fromMessage=null,fromDailyQueue=false) {
        const session=generation;
        const opener=document.activeElement;
        try {
            const quote=await request('commerce/quotes/'+Number(id));
            if (session!==generation || !hasModule('COMMERCE') || !opener?.isConnected ||
                (fromMessage && !fromMessage())) return;
            if (fromMessage) closeWhatsAppPrepareModal();
            if (fromDailyQueue) {
                if (!['quoted','follow_up'].includes(quote.status)) throw Error();
                closeDailyQueueResultModal();
            }
            openCalendarScheduleModal(null,'lead',{...quote,fromDailyQueue});
        } catch {
            NuraUI.toast(tr('No se pudo abrir la cotización. Actualiza e intenta otra vez.','Could not load the quote. Refresh and retry.'),{type:'error'});
        }
    }
    async function results() {
        if (!hasModule('COMMERCE') || isPlatformSuperadmin(currentUser)) return;
        const session=generation, seq=++reportSeq;
        report.textContent=tr('Cargando resultados…','Loading results…');
        try {
            const d=await request('commerce/results?period='+period.value);
            if(session!==generation || seq!==reportSeq) return;
            const cards=[
                [tr('Cotizaciones creadas','Quotes created'),d.quotes],
                [tr('Con envío confirmado','Send confirmed'),d.confirmed],
                [tr('Seguimientos registrados','Follow-ups logged'),d.follow_ups],
                [tr('Citas agendadas','Appointments booked'),d.appointments],
                [tr('Ventas registradas','Sales registered'),d.sales]
            ];
            const rate=(title,metric)=>`<div class="fintech-card"><h3>${title}</h3>
                <strong>${metric.percent===null?'—':esc(metric.percent)+'%'}</strong>
                <progress max="100" value="${Number(metric.percent)}" aria-label="${title}"></progress>
                <p>${d.quotes ? esc(metric.count)+' / '+esc(d.quotes) : tr('Aún sin cotizaciones','No quotes yet')}</p></div>`;
            report.innerHTML=`<div class="act-metrics">${cards.map(([title,n])=>`<div class="fintech-card"><h3>${title}</h3><strong>${esc(n)}</strong></div>`).join('')}</div>
                <p>${tr('Cada indicador cuenta acciones del periodo. El envío se confirma manualmente una vez por cotización. Los seguimientos son resultados de Mis pendientes. Las citas se cuentan al agendar, sin llamadas ni reprogramaciones. Citas por mensualidad incluidas','Each measure uses its own event date. Sends are manually confirmed once per quote. Follow-ups are task outcomes. Appointments exclude calls and reschedules. Included installment visits')} · ${esc(d.installment_visits)}</p>
                <h2>${tr('Conversión de las cotizaciones creadas en el periodo','Conversion of quotes created in the period')}</h2>
                <div class="act-rates">${rate(tr('A cita vinculada','To linked appointment'),d.to_appointment)}${rate(tr('A venta','To sale'),d.to_sale)}</div>
                <p>${tr('Cada cotización cuenta una vez por indicador. Solo se atribuyen citas agendadas con el botón de la cotización. Se excluyen las visitas de mensualidad y las citas anteriores sin vínculo. Una venta requiere Registrar venta.','Each quote counts once per measure. Only bookings made from the quote count. Repeat installment visits and historical unlinked appointments are excluded. A sale requires registration.')}</p>
                <button class="act-link" onclick="switchTab('commerce')">${tr('Ver cotizaciones','View quotes')} →</button>`;
        } catch {
            if(session===generation && seq===reportSeq) retry(report,results);
        }
    }
    async function adoption() {
        if (!isPlatformSuperadmin(currentUser) || !el('adoption').open) return;
        const session=generation;
        companies.textContent='Cargando…';
        try {
            const rows=await request('platform/adoption');
            if (session!==generation) return;
            companies.innerHTML=`<p>Progreso actual y última actividad histórica. Usuarios, días activos, cotizaciones y ventas de los últimos 7 días. Solo se cuentan acciones operativas registradas.</p>
                <div class="act-scroll"><table><thead><tr>${['Empresa','Guía','Última actividad','Usuarios','Días','Cotizaciones','Ventas'].map(h=>'<th>'+h+'</th>').join('')}</tr></thead>
                <tbody>${rows.map(r=>`<tr>${[r.name,r.percent+'%',r.last?new Date(r.last).toLocaleDateString('es-MX'):'—',r.users,r.days,r.quotes,r.sales].map(v=>'<td>'+esc(v)+'</td>').join('')}</tr>`).join('')}</tbody></table></div>`;
        } catch { if (session===generation) retry(companies,adoption); }
    }
    function navigate(tab) {
        queue.hidden=true;
        if (tab==='home') refresh();
        if (tab==='results') results();
        if (tab==='platform-orgs') adoption();
    }
    period.onchange=results;
    el('adoption').ontoggle=adoption;
    el('act-package').onchange=event=>{
        if (!event.target.value || !isPlatformSuperadmin(currentUser)) return;
        const selected=event.target.value.split(',');
        const inputs=[...el('plat-create-modules-list').querySelectorAll('[data-module-code]')];
        if (!selected.every(code=>inputs.some(i=>i.dataset.moduleCode===code && (!i.disabled || i.checked)))) {
            event.target.value='';
            return NuraUI.toast('Espera a que cargue el catálogo y revisa los módulos disponibles.',{type:'warning'});
        }
        inputs.forEach(i=>{if(!i.disabled)i.checked=selected.includes(i.dataset.moduleCode);});
        togglePlatformCreateLenderField();
    };
    el('plat-create-modules-list').addEventListener('change',()=>el('act-package').value='');
    return {reset,labels,navigate,refresh,reopen,book,afterBusiness};
})();
