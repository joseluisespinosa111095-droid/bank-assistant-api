/* One directory. IDs are only unique within their original collection. */
const Directory = (() => {
    const byId = id => document.getElementById(id);
    const section = byId('tab-directory');
    const root = byId('directory-content');
    const tools = byId('directory-tools');
    const storage = byId('directory-storage');
    // Keep one instance of each form and its event listeners. Only mount it
    // inside a verified profile, never as a second standalone profile.
    storage.append(byId('lead-detail-view'),byId('customer-detail-view'));
    function releaseTools() {
        tools.hidden = true;
        if (tools.firstElementChild) storage.append(tools.firstElementChild);
    }
    function resetRecordForms() {
        releaseTools();
        byId('document-upload-form').reset();
        // Shell setup may run before the document preview helper loads.
        if (typeof clearSelectedDocumentPreview === 'function') clearSelectedDocumentPreview();
        byId('cust-doc-error').classList.add('hidden');
        byId('customer-interaction-form').reset();
        byId('cust-interaction-error').classList.add('hidden');
    }
    const modal = byId('directory-modal');
    const tr = (es, en) => NuraI18n.currentLang === 'es' ? es : en;
    const esc = value => escapeHtml(value);
    const customers = () => tr('Clientes', 'Customers');
    const add = () => tr('+ Nuevo cliente', '+ New customer');
    const writable = () => ['OWNER_ADMIN','SALES_AGENT','CREDIT_ADVISOR'].includes(viewer?.role);
    const busy = () => '<p role="status">'+tr('Cargando…','Loading…')+'</p>';
    const error = () => tr('No se pudo cargar. Vuelve a intentarlo.', 'Could not load. Please try again.');
    let opening = false;
    let refreshCurrent;
    function refreshProfile() {
        if (section.classList.contains('active')) return refreshCurrent?.();
    }
    let viewer, term = '', page = 1, version = 0, session = 0;
    const button = (action, label, cls='') =>
        '<button type="button" class="'+cls+'" data-do="'+action+'">'+label+'</button>';

    function configure(user) {
        viewer = user && hasModule('CORE',user) ? user : null;
        version++;
        session++;
        resetRecordForms();
        currentSelectedCustomer = currentSelectedLead = null;
        term = '';
        page = 1;
        modal.close();
        modal.replaceChildren();
        root.replaceChildren();
        const trigger = byId('directory-search');
        trigger.hidden = !viewer;
        const label = tr('Buscar cliente','Search customers');
        trigger.setAttribute('aria-label',label);
        trigger.querySelector('span').textContent = label;
        byId('app-view').classList.toggle('directory-ready', !!viewer);
        if (viewer && section.classList.contains('active')) navigate('directory');
    }

    function navigate(tab) {
        releaseTools();
        version++;
        if (tab !== 'directory' || !viewer) return;
        byId('topbar-section-title').textContent = customers();
        if (opening) return;
        root.innerHTML = '<div class="d-head"><h1>'+customers()+'</h1>'+ button('pipeline',tr('Oportunidades','Opportunities'))+
            (writable() ? button('add',add(),'d-primary') : '')+'</div><div class="d-box"></div>'+
            '<div class="d-footer">'+
            button('records',tr('Expedientes y exportación','Records and export'))+'</div>';
        directory(root.querySelector('.d-box'),false);
    }

    function dialog(title, body) {
        modal.innerHTML = '<div class="d-head"><h2 id="dir-heading">'+title+'</h2>'+
            '<button type="button" aria-label="'+tr('Cerrar','Close')+'" data-do="close">×</button></div>'+body;
        if (!modal.open) modal.showModal();
    }

    function search() {
        if (!viewer) return;
        dialog(tr('Buscar cliente','Find customer'),'<div class="d-results"></div>'+
            (writable() ? button('add',add(),'d-primary') : ''));
        directory(modal.querySelector('.d-results'),true);
    }

    function state(p) {
        if (p.kind === 'lead') return p.state === 'LOST'
            ? tr('Sin seguimiento','Closed') : tr('En seguimiento','Following up');
        return p.state === 'ACTIVE' ? tr('Activo','Active') : tr('Inactivo','Inactive');
    }

    const initials = p => '<span aria-hidden="true" class="d-avatar">'+esc(p.name.trim().split(/\s+/)
        .filter((_,i,a)=>i===0 || i===a.length-1).map(w=>w[0]).join('').toUpperCase())+'</span>';
    const badge = p => '<span class="d-status '+(p.state==='ACTIVE'?'d-green':'')+'">'+state(p)+'</span>';
    const identity = p => initials(p)+'<span><strong>'+esc(p.name)+'</strong><small>'+esc(p.code)+'</small></span>';

    function directory(box, global) {
        const size = global ? 6 : 15;
        let current = global ? 1 : page, seq = 0, timer;
        const placeholder = tr('Nombre, teléfono, correo o folio','Name, phone, email or reference');
        box.innerHTML = '<input type="search" maxlength="120" aria-label="'+placeholder+
            '" placeholder="'+placeholder+'"><div aria-live="polite"></div>';
        const input = box.firstElementChild, out = box.lastElementChild;
        if (global) input.focus();
        else input.value = term;
        input.oninput = () => {
            clearTimeout(timer);
            seq++;
            current = 1;
            out.innerHTML = busy();
            timer = setTimeout(load,230);
        };
        async function load() {
            if (!box.isConnected || !viewer) return;
            const request = ++seq;
            const q = input.value.trim();
            if (!global) { term = q; page = current; }
            out.innerHTML = busy();
            try {
                const params = new URLSearchParams({search:q, page:current, page_size:size});
                const response = await fetch('/api/directory?'+params);
                if (!response.ok) throw Error();
                const data = await response.json();
                if (request !== seq || !box.isConnected || !viewer) return;
                const pages = Math.max(1, Math.ceil(data.total / size));
                if (current > pages) { current = pages; return load(); }
                out.innerHTML = '<p class="d-count">'+data.total+' '+(data.total===1 ?
                    tr('registro','record') : tr('registros','records'))+'</p>';
                if (!data.total) out.insertAdjacentHTML('beforeend','<p>'+tr('No hay coincidencias.','No matches.')+'</p>');
                for (const p of data.items) {
                    const row = document.createElement('button');
                    row.type = 'button';
                    row.className = 'd-person';
                    row.innerHTML = identity(p)+'<span class="d-phone">'+esc(p.phone)+(p.shared_phone ?
                        '<small class="d-warning">'+tr('Teléfono compartido','Shared number')+'</small>' : '')+'</span>'+
                        badge(p)+'<span class="d-arrow" aria-hidden="true">›</span>';
                    row.onclick = () => {
                        if (global) { term = q; page = 1; modal.close(); }
                        open(p.kind,p.id);
                    };
                    out.append(row);
                }
                if (pages > 1) {
                    const nav = document.createElement('div');
                    nav.className = 'd-pages';
                    nav.innerHTML = button('prev',tr('Anterior','Previous'))+current+' / '+pages+
                        button('next',tr('Siguiente','Next'));
                    nav.firstElementChild.disabled = current===1;
                    nav.lastElementChild.disabled = current===pages;
                    nav.firstElementChild.onclick = () => { current--; load(); };
                    nav.lastElementChild.onclick = () => { current++; load(); };
                    out.append(nav);
                }
            } catch {
                if (request === seq) out.innerHTML = '<p role="alert">'+error()+'</p>';
            }
        }
        load();
    }

    function create(onCreated=null) {
        if (!writable()) return;
        const field = (label,name,type,max,required=true) => '<label>'+label+'<input name="'+name+
            '" type="'+type+'" maxlength="'+max+'" '+(required?'required':'')+'></label>';
        dialog(add().slice(2),'<form>'+field(tr('Nombre','First name'),'first_name','text',50)+
            field(tr('Apellidos','Last name'),'last_name','text',75)+
            field(tr('Teléfono','Phone'),'phone_primary','tel',25)+
            field(tr('Correo (opcional)','Email (optional)'),'email','email',255,false)+
            '<label class="d-check"><input type="checkbox" name="follow">'+
            tr('Agregar a seguimiento comercial','Add to sales follow-up')+'</label>'+
            '<div role="alert"></div><button class="d-primary" type="submit">'+tr('Guardar','Save')+'</button></form>');
        const form = modal.querySelector('form');
        if (typeof onCreated==='function') form.elements.follow.closest('label').remove();
        const phone = form.elements.phone_primary;
        if (/^[+()\d -]{10,25}$/.test(term)) phone.value = term;
        const token = session;
        form.onsubmit = async e => {
            e.preventDefault();
            const save = form.querySelector('button[type=submit]'), notice = form.querySelector('[role=alert]');
            if (save.disabled || token !== session) return;
            const body = Object.fromEntries(new FormData(form));
            for (const k in body) body[k] = body[k].trim();
            body.email ||= null;
            save.disabled = true;
            notice.replaceChildren();
            try {
                const follow = !!form.elements.follow?.checked;
                delete body.follow;
                const res = await fetch(follow ? '/api/leads' : '/api/customers?check_directory=true',{method:'POST',body:JSON.stringify(body),
                    headers:{'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token')}});
                const data = await res.json();
                if (token !== session || !form.isConnected || !modal.open) return;
                const match = data.detail?.existing_contact;
                if (res.status === 409 && match) {
                    notice.textContent = tr('Ese teléfono ya está registrado. ','Phone already registered. ');
                    const view = document.createElement('button');
                    view.type='button';
                    view.textContent=tr('Ver ficha de ','View ')+match.name;
                    view.onclick=()=>{modal.close();open(match.contact_type,match.id);};
                    notice.append(view);
                    return;
                }
                if (res.status === 409) {
                    notice.textContent=tr('Ya existe un registro. Revisa el correo o teléfono.',
                        'An entry already exists. Check the email or phone.');
                    return;
                }
                if (!res.ok || !data.id) throw Error();
                modal.close();
                term = ''; page = 1;
                if (typeof onCreated==='function') return onCreated({kind:'customer',id:data.id,
                    name:data.full_legal_name || body.first_name+' '+body.last_name});
                open(follow?'lead':'customer',data.id);
            } catch {
                notice.textContent = tr('No se guardó. Revisa nombre, teléfono y correo.',
                    'Not saved. Check name, phone and email.');
            } finally { save.disabled=false; }
        };
    }

    async function open(kind, id, tab = 0, logCall = false) {
        if (!viewer) return;
        if (!section.classList.contains('active')) {
            opening = true;
            try { switchTab('directory'); } finally { opening = false; }
        }
        if (!section.classList.contains('active')) return;
        const ticket = ++version;
        resetRecordForms();
        currentSelectedCustomer = currentSelectedLead = null;
        root.innerHTML = button('list','‹ '+customers(),'d-back')+busy();
        window.scrollTo(0,0);
        try {
            const res = await fetch('/api/directory/'+kind+'/'+Number(id));
            if (!res.ok) throw Error();
            const p = await res.json();
            if (version !== ticket) return;
            await profile(p, tab, logCall);
        } catch {
            if (version === ticket) root.lastElementChild.textContent = error();
        }
    }

    function interaction(p, refresh) {
        dialog(tr('Registrar interacción','Log interaction'),
            '<form><strong>'+esc(p.name)+'</strong><label>'+tr('Tipo','Type')+
            '<select name="channel">'+[['NOTE',tr('Nota interna','Internal note')],['CALL',tr('Llamada','Call')],
                ['WHATSAPP','WhatsApp'],['EMAIL',tr('Correo','Email')],['MEETING',tr('Reunión','Meeting')]]
                .map(([v,label])=>'<option value="'+v+'">'+label+'</option>').join('')+'</select></label>'+
            '<label>'+tr('Nota interna','Internal note')+
            '<textarea name="comment" required minlength="2" maxlength="2500" rows="4"></textarea></label>'+
            '<div role="alert"></div><button class="d-primary" type="submit">'+tr('Guardar','Save')+'</button></form>');
        const form = modal.querySelector('form');
        const {channel,comment} = form.elements;
        if (p.kind === 'customer') {
            const options = document.createElement('details');
            options.innerHTML = '<summary>'+tr('Más opciones','More options')+'</summary>';
            for (const [name,title] of [['visibility',tr('Visibilidad','Visibility')],['outcome',tr('Resultado de llamada','Call outcome')]]) {
                const label = document.createElement('label');
                label.textContent = title;
                const field = byId('ci-'+name).cloneNode(true);
                field.removeAttribute('id');
                field.name = name;
                field.selectedIndex = 0;
                label.append(field);
                options.append(label);
            }
            comment.parentElement.after(options);
            form.elements.visibility.onchange = () => {
                comment.parentElement.firstChild.textContent = form.elements.visibility.value === 'INTERNAL'
                    ? tr('Nota interna','Internal note') : tr('Comentario visible para el cliente','Customer-facing comment');
            };
        }
        const save = form.querySelector('button');
        const feedback = form.querySelector('[role=alert]');
        const token = session;
        form.onsubmit = async e => {
            e.preventDefault();
            if (save.disabled || token !== session) return;
            const content = comment.value.trim();
            if (content.length < 2) {
                feedback.textContent = tr('Escribe al menos dos caracteres.','Enter at least two characters.');
                return;
            }
            save.disabled = true;
            try {
                const res = await fetch('/api/'+(p.kind==='lead'?'leads':'customers')+'/'+p.id+'/interactions',{
                    method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token')},
                    body:JSON.stringify({content,interaction_type:channel.value,visibility:form.elements.visibility?.value || 'INTERNAL',
                        outcome:form.elements.outcome?.value || undefined,
                        direction:channel.value==='NOTE' && form.elements.visibility?.value!=='CUSTOMER_FACING'?'INTERNAL':'OUTBOUND'})
                });
                if (!res.ok) throw Error();
                if (token !== session) return;
                if (modal.contains(form)) modal.close();
                NuraUI.toast(tr('Interacción guardada','Interaction saved'),{type:'success'});
                refresh();
            } catch {
                feedback.textContent = tr('No se confirmó el guardado. Revisa la actividad antes de reintentar.',
                    'Save not confirmed. Check activity before retrying.');
                save.disabled = false;
            }
        };
    }

    const outcomeLabel = outcome => ({
        ATTENDED:tr('Asistió','Attended'), NO_SHOW:tr('No asistió','No show'),
        CANCELLED:tr('Cancelada','Cancelled'), RESCHEDULED:tr('Reprogramada','Rescheduled')
    })[outcome] || '';

    async function profile(p, tab, logCall) {
        const lead = p.kind === 'lead';
        const lang = tr('es-MX','en-US');
        const date = (iso,time=true) => iso ? new Date(iso).toLocaleString(lang,{
            dateStyle:'medium',timeStyle:time?'short':undefined,timeZone:viewer.crm_timezone || undefined
        }) : '—';
        const money = cents => (cents/100).toLocaleString(lang,{style:'currency',currency:'MXN'})+' MXN';
        const line = (title,sub,right='') => '<div class="d-line"><div><strong>'+esc(title)+
            '</strong><small>'+esc(sub)+'</small></div><b>'+esc(right)+'</b></div>';
        const box = (title,body) => '<section class="d-box"><h3>'+title+'</h3>'+body+'</section>';
        const detail = (key,val) => val ? '<div><small>'+key+'</small><strong>'+esc(val)+'</strong></div>' : '';
        const meetings = new Map();
        if (p.meeting) meetings.set(date(p.meeting),{follow:p.meeting});
        for (const a of p.activity) {
            if (a.follow && (a.follow_type==='MEETING' || (!a.follow_type && a.type==='MEETING')) && !meetings.get(date(a.follow))?.text)
                meetings.set(date(a.follow),a);
        }
        const appointments = [...meetings.values()].sort((a,b)=>Date.parse(a.follow)-Date.parse(b.follow));
        const past = p.activity.filter(a=>a.type==='MEETING' && outcomeLabel(a.outcome))
            .sort((a,b)=>Date.parse(b.appointment_at||b.at)-Date.parse(a.appointment_at||a.at))
            .map(a=>line(a.appointment_at ? date(a.appointment_at) :
                tr('Resultado registrado el ','Outcome recorded on ')+date(a.at),
                [a.text,a.author].filter(Boolean).join(' · '),outcomeLabel(a.outcome))).join('');
        const next = appointments.find(a=>Date.parse(a.follow)>=Date.now());
        const activity = p.activity.map(a=>line(a.text,[a.author,date(a.at)].filter(Boolean).join(' · ')));
        const contact = detail(tr('Teléfono','Phone'),p.phone)+detail(tr('Otro teléfono','Other phone'),p.secondary)+
            detail(tr('Correo','Email'),p.email)+detail(tr('Empresa','Company'),p.company)+
            detail(tr('Dirección','Address'),p.address)+detail(tr('Registro','Created'),date(p.created_at,false));
        const quotes = p.quotes || [];
        const pending = quotes.filter(q=>['quoted','follow_up'].includes(q.status));
        const sold=(p.sales||[]).reduce((sum,s)=>sum+s.total,0);
        const owed=(p.sales||[]).reduce((sum,s)=>sum+s.balance,0);
        const commercial=p.sales ? detail(tr('Total en ventas','Total sales'),money(sold))+
            detail(tr('Total pagado','Total paid'),money(sold-owed))+
            detail(tr('Saldo de ventas','Sales balance'),money(owed))+
            detail(tr('Compras','Purchases'),String(p.sales.length))+
            detail(tr('Última compra','Last purchase'),p.sales.length?date(p.sales[0].at,false):'—') : '';
        const summary = detail(tr('Próxima cita','Next appointment'),next ? date(next.follow) : tr('Sin programar','Not scheduled'))+
            detail(tr('Próximo seguimiento','Next follow-up'),p.next_action &&
                !(next && Date.parse(p.next_action)===Date.parse(p.meeting) && Date.parse(next.follow)===Date.parse(p.meeting)) && date(p.next_action))+
            (p.quotes ? detail(tr('Cotizaciones abiertas','Open quotes'),String(pending.length)) : '')+
            (p.sales?.length ? detail(tr('Total en ventas','Total sales'),money(sold))+
                detail(tr('Saldo de ventas','Sales balance'),money(owed))+
                detail(tr('Última compra','Last purchase'),date(p.sales[0].at,false)) : '');
        const empty = '<p>'+tr('Sin registros por ahora.','No records yet.')+'</p>';
        const recent = tr('Actividad reciente','Recent activity');
        const tabs = [
            [tr('Perfil','Profile'),'<div class="d-grid">'+box(tr('Datos de contacto','Contact details'),contact+
                    (lead?'':button('record',tr('Datos del expediente','Customer record'),'d-back')))+
                box(tr('Resumen','Summary'),summary)+'</div>'+box(recent,activity.slice(0,3).join('')||empty)],
            [tr('Historial','History'),box(tr('Interacciones del equipo','Team interactions'),activity.join('')||empty)],
            [tr('Citas','Appointments'),box(tr('Citas programadas','Scheduled appointments'),appointments.map((a,i)=>
                line(date(a.follow),a.text||'')+
                (a.interaction_id ? '<div class="d-actions">'+
                    button('result'+i,tr('Registrar resultado','Record outcome'))+
                    button('move'+i,tr('Reprogramar','Reschedule'))+
                    button('cancel'+i,tr('Cancelar cita','Cancel appointment'))+'</div>'
                    : button('agenda',tr('Abrir agenda','Open calendar')))).join('')||empty)+
                box(tr('Historial de citas','Appointment history'),past||empty)]
        ];
        const labels = {quoted:tr('Abierta','Open'),follow_up:tr('En seguimiento','Follow-up'),
            closed_won:tr('Aceptada','Accepted'),closed_lost:tr('Rechazada','Declined')};
        if (p.quotes) tabs.push([tr('Cotizaciones','Quotes'),box(tr('Cotizaciones','Quotes'),quotes.map((q,i)=>
            '<details class="d-quote"><summary>'+line(q.code,date(q.at,false)+' · '+
            (p.sales?.some(s=>s.quote_id===q.id)?tr('Vendida','Sold'):labels[q.status]||q.status)+
            (q.valid_until?tr(' · Vence ',' · Expires ')+q.valid_until:''),money(q.cents))+
            '<span>'+tr('Ver cotización','View quote')+'</span></summary><div></div></details>').join('')||empty)]);
        if (p.sales) tabs.push([tr('Ventas','Sales'),box(tr('Resumen comercial','Sales summary'),'<div class="ds-summary">'+commercial+'</div>')+
            (p.sales.map((s,i)=>box(esc(s.number+' · '+s.quote),
                line(date(s.at,false),s.balance===0?tr('Pagada','Paid'):s.balance===s.total?
                    tr('Pendiente','Unpaid'):tr('Pago parcial','Partially paid'),money(s.total))+
                (s.lines||[]).map(x=>line(x.description,(x.quantity100/100)+' × '+money(x.price)+
                    (x.discount?tr(' · Descuento ',' · Discount ')+money(x.discount):''),money(x.subtotal))).join('')+
                line(tr('Pagado','Paid'),money(s.total-s.balance),tr('Saldo ','Balance ')+money(s.balance))+
                '<div class="d-actions">'+button('sale'+i,tr('Ver venta y recibos','View sale and receipts'))+
                (NuraSales.canCollect() && s.balance>0?button('pay'+i,tr('Registrar abono','Record installment')):'')+
                (NuraSales.canCollect() && s.lines?.length?button('repeat'+i,tr('Repetir venta','Repeat sale')):'')+'</div>')).join('')||empty)]);
        if (lead) {
            tabs.push([tr('Oportunidad','Opportunity'),null,'opportunity']);
        } else {
            tabs.push([tr('Expediente','Record'),null,'personal'],
                      [tr('Documentos','Documents'),null,'documents']);
            if (hasModule('LENDING',viewer)) tabs.push(
                [tr('Resumen de crédito','Credit summary'),null,'summary'],
                [tr('Financiamiento','Financing'),null,'loans']);
            if (hasModule('BROKER',viewer)) tabs.push(['Broker',null,'broker']);
        }
        const ticket = version;
        let activeTab = tab;
        const refresh = () => {
            if (version === ticket) return open(p.kind,p.id,activeTab);
        };
        refreshCurrent = refresh;
        const phone = sanitizeTelHref(p.phone);
        const digits = phone.replace(/[^0-9]/g,'');
        const wa = digits.length===10 && !phone.startsWith('+') ? '52'+digits : digits;
        const available = lead ? !['LOST','CONVERTED'].includes(p.state) : p.state==='ACTIVE';
        const actions = [];
        if (available && (writable() || viewer.role==='OPERATIONS_OFFICER'))
            actions.push(button('schedule',tr('Agendar cita','Schedule appointment'),'d-primary'));
        if (available && writable() && p.quotes && hasModule('COMMERCE',viewer))
            actions.push(button('quote',tr('Cotizar','New quote')));
        if (Inbox.allowed()) actions.push(button('inbox','Inbox'));
        const canPay = available && !!p.quotes && hasModule('COMMERCE',viewer) && NuraSales.canCollect();
        const suggestion=available?p.recommendation:null;
        const reason=suggestion && window.priorityReason?.(suggestion.reason);
        const primary=suggestion?.action;
        const linkedQuote=quotes.findIndex(q=>q.id===suggestion?.id);
        const linkedSale=(p.sales||[]).find(s=>s.id===suggestion?.id);
        const saleAllowed = canPay && (!lead || writable()) && linkedQuote>=0 &&
            quotes[linkedQuote].status==='closed_won' && !(p.sales||[]).some(s=>s.quote_id===suggestion.id);
        const payAllowed=canPay && linkedSale?.balance>0;
        const suggestLabel={
            sale:saleAllowed?tr('Registrar venta','Register sale'):tr('Ver cotización','View quote'),
            quote:tr('Revisar cotización','Review quote'),
            payment:payAllowed?tr('Registrar abono','Record payment'):tr('Ver venta','View sale'),
            appointments:tr('Ver citas','View appointments'),
            schedule:tr('Reagendar','Rebook'),
            call:tr('Ver historial','View history')
        }[primary];
        const info = reason ? [reason,suggestion.code,Number.isInteger(suggestion.cents)?money(suggestion.cents):'',
            ['appointments','call','schedule'].includes(primary)?date(suggestion.at):''].filter(Boolean).join(' · ') : '';
        const hint=info && suggestLabel && !(primary==='schedule' && lead && !writable()) ?
            '<aside class="nura-next"><div><strong>'+tr('NURA recomienda','NURA recommends')+'</strong><p>'+esc(info)+
            '</p></div>'+button('nextAction',suggestLabel,'d-primary')+'</aside>':'';
        const payLabel = tr('Registrar pago','Record payment');
        if (canPay) actions.push(button('payment',payLabel,'d-primary'));
        if (writable() || (!lead && viewer.role==='OPERATIONS_OFFICER'))
            actions.push(button('log',tr('Registrar interacción','Log interaction')));
        if (writable()) actions.push(button('edit',tr('Editar','Edit')));
        if (phone) actions.push('<a href="tel:'+phone+'">'+tr('Llamar','Call')+'</a>');
        if (available && (writable() || canPay))
            actions.push(button('draft',tr('Mensaje sugerido','Suggested message')));
        else if (wa.length>=10 && wa.length<=15)
            actions.push('<a href="https://wa.me/'+wa+'" target="_blank" rel="noopener noreferrer">WhatsApp</a>');
        root.innerHTML = button('list','‹ '+customers(),'d-back')+
            '<div class="d-profile"><div class="d-head"><div class="d-name">'+identity(p)+'</div>'+badge(p)+'</div>'+
            '<div class="d-actions">'+actions.join('')+'</div>'+hint+
            '<div class="d-tabs">'+tabs.map(([label],i)=>button('tab'+i,label)).join('')+'</div></div>'+
            '<label class="d-switch">'+tr('Sección','Section')+
            '<select>'+tabs.map(([label],i)=>'<option value="'+i+'">'+label+'</option>').join('')+'</select></label>'+
            '<div id="dir-panel"></div>';
        const controls = root.querySelectorAll('.d-tabs button');
        const picker = root.querySelector('.d-switch select');
        const find = key=>tabs.findIndex(t=>t[2]===key);
        for (const key of ['personal','summary']) {
            const j=find(key);
            if (j<0) continue;
            controls[j].hidden=true;
            picker.options[j].hidden=true;
        }
        picker.onchange = () => select(Number(picker.value));
        let selection = 0;
        async function select(i) {
            const request = ++selection;
            const valid = () => ticket === version && request === selection;
            releaseTools();
            activeTab = i;
            const hintBox=root.querySelector('.nura-next');
            if (hintBox) hintBox.hidden=i!==0;
            const current = tabs[i][2];
            const parent = current==='personal'?0:current==='summary'?find('loans'):i;
            picker.value = String(parent);
            controls.forEach((node,j)=>node.setAttribute('aria-pressed',String(parent===j)));
            const panel = byId('dir-panel');
            const key = tabs[i][2];
            panel.hidden = false;
            if (key) {
                panel.innerHTML = busy();
                try {
                    const ok = lead ? await openLeadDetail(p.id,valid)
                        : await openCustomerDetail(p.id,valid,key);
                    if (!valid()) return;
                    if (!ok) throw Error();
                    const node = byId(lead?'lead-detail-view':'customer-detail-view');
                    if (!lead) switchCustomerProfileTab(key);
                    tools.append(node);
                    tools.hidden = false;
                    panel.replaceChildren();
                    if (!lead) {
                        const target = key==='summary'?'loans':key==='loans'?'summary':null;
                        const label = target?tabs[find(target)][0]:tr('Volver al perfil','Back to profile');
                        panel.innerHTML=button('return',label,'d-back');
                        panel.firstElementChild.onclick=()=>select(target?find(target):0);
                    } else panel.hidden = true;
                    if (logCall && lead && writable()) openLeadInteractionModal();
                    logCall = false;
                } catch {
                    if (valid()) panel.innerHTML = '<p role="alert">'+error()+'</p>';
                }
                return;
            }
            panel.innerHTML = tabs[i][1];
            panel.querySelectorAll('.d-quote').forEach((item,j)=>{
                item.ontoggle = async () => {
                    if (!item.open || !valid()) return;
                    const body = item.lastElementChild;
                    const q = quotes[j];
                    const seq = item.seq = (item.seq || 0)+1;
                    body.innerHTML = busy();
                    try {
                        const res = await fetch('/api/commerce/quotes/'+Number(q.id));
                        if (!res.ok) throw Error();
                        const data = await res.json();
                        if (!valid() || seq!==item.seq) return;
                        if (data.id!==q.id || data.quote_number!==q.code) throw Error();
                        const sale = data.sale_id || (NuraSales.canCollect() &&
                            (data.status==='closed_won' && (writable() || data.customer_id || data.converted_customer_id)
                            || writable() && ['quoted','follow_up'].includes(data.status)));
                        body.innerHTML = data.items.map(x=>line(x.description,'× '+x.quantity,money(Math.round(x.subtotal*100)))).join('')+
                            '<div class="d-actions"><a download href="/api/commerce/quotes/'+Number(q.id)+'/pdf">'+
                            tr('Descargar PDF','Download PDF')+'</a>'+button('pdf',tr('Compartir PDF','Share PDF'))+
                            (writable()?button('send','WhatsApp'):'')+
                            (sale?button('checkout',data.sale_id?tr('Ver venta','View sale'):tr('Registrar venta','Record sale'),'d-primary'):'')+'</div>';
                        body.onclick = e => {
                            if (!valid()) return;
                            const action = e.target.dataset.do;
                            if (action==='pdf') NuraSales.pdf('quotes',q.id);
                            if (action==='send') profileQuoteAction(data,'send');
                            if (action==='checkout') {
                                if (data.sale_id || data.status==='closed_won') NuraSales.start(q.id);
                                else profileQuoteAction(data,'sale');
                            }
                        };
                    } catch {
                        if (valid() && seq===item.seq) body.innerHTML='<p role="alert">'+error()+'</p>';
                    }
                };
            });
            appointments.forEach((a,j)=>{
                for (const [name,outcome] of [['move','rescheduled'],['cancel','cancelled'],['result','attended']]) {
                    const btn = panel.querySelector('[data-do='+name+j+']');
                    if (!btn) continue;
                    btn.onclick = () => {
                        const parts = Object.fromEntries(new Intl.DateTimeFormat('en-GB',{
                            year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',
                            timeZone:viewer.crm_timezone || undefined
                        }).formatToParts(new Date(a.follow)).map(x=>[x.type,x.value]));
                        manageProfileAppointment({...a, id:'profile-'+a.interaction_id,
                            contact_type:a.lead_id?'lead':'customer',activity_type:'MEETING',
                            person_name:p.name,phone_primary:p.phone,
                            date:[parts.year,parts.month,parts.day].join('-'),time:parts.hour+':'+parts.minute},outcome);
                    };
                }
            });
            panel.querySelectorAll('[data-do=agenda]').forEach(b=>b.onclick=()=>switchTab('calendar'));
            (p.sales || []).forEach((s,j)=>{
                const btn = panel.querySelector('[data-do=sale'+j+']');
                if (btn) btn.onclick=()=>NuraSales.list(s.id);
                const pay=panel.querySelector('[data-do=pay'+j+']');
                if (pay) pay.onclick=()=>NuraSales.collect(s.id,p.id);
                const repeat=panel.querySelector('[data-do=repeat'+j+']');
                if (repeat) repeat.onclick=()=>NuraSales.repeat({...s,customer:p.name,customer_id:p.id});
            });
            const record = panel.querySelector('[data-do=record]');
            if (record) record.onclick=()=>select(find('personal'));
            if (i===1 && p.sales && !lead) {
                const authors = new Map(p.activity.map(a=>[a.interaction_id,a.author]));
                try {
                    const events = await NuraSales.events(p.id);
                    if (!valid() || !events.length) return;
                    const entries = events.map(e=>{
                        const kind = e.payment_id?'payments':e.quote_id?'quotes':null;
                        const id = Number(e.payment_id || e.quote_id);
                        return line(e.title,[date(e.at),authors.get(e.interaction_id),e.detail].filter(Boolean).join(' · '),
                            e.amount!=null?money(e.amount):'')+(kind?
                            '<div class="d-actions"><a download href="/api/commerce/'+kind+'/'+id+'/pdf">'+
                            tr('Descargar PDF','Download PDF')+'</a>'+button('share',tr('Compartir PDF','Share PDF'))+'</div>':'');
                    });
                    panel.innerHTML=box(tr('Historial del cliente','Customer history'),entries.join(''));
                    const docs=events.filter(e=>e.payment_id||e.quote_id);
                    panel.querySelectorAll('[data-do=share]').forEach((b,j)=>{
                        const e=docs[j];
                        b.onclick=()=>NuraSales.pdf(e.payment_id?'payments':'quotes',e.payment_id||e.quote_id);
                    });
                } catch {
                    if (valid()) panel.insertAdjacentHTML('afterbegin','<p role="alert">'+
                        tr('Solo se pudieron cargar las interacciones.','Only interactions could be loaded.')+'</p>');
                }
            }
        }
        controls.forEach((node,i)=>node.onclick=()=>select(i));
        const bind = (name,fn) => {
            const control = root.querySelector('[data-do='+name+']');
            if (control) control.onclick = fn;
        };
        function paymentOptions() {
            if (!canPay || version!==ticket) return;
            const sales = p.sales || [];
            const balances = sales.filter(s=>s.balance>0);
            const unpaid = quotes.filter(q=>!sales.some(s=>s.quote_id===q.id || s.quote===q.code) &&
                (q.status==='closed_won' && (!lead || writable()) ||
                    writable() && ['quoted','follow_up'].includes(q.status)));
            dialog(payLabel,'<h3>'+esc(p.name)+'</h3>'+
                (!lead||writable()?button('direct',tr('+ Venta directa','+ Direct sale'),'d-primary'):'')+
                (balances.length ? box(tr('Saldos pendientes','Outstanding balances'),balances.map((s,i)=>
                    line(s.number+' · '+s.quote,date(s.at,false),money(s.balance))+
                    button('balance'+i,tr('Registrar abono','Record installment'),'d-primary')).join('')) : '')+
                (unpaid.length ? box(tr('Cotizaciones sin venta','Quotes without a sale'),unpaid.map((q,i)=>
                    line(q.code,date(q.at,false)+' · '+labels[q.status],money(q.cents))+
                    button('charge'+i,q.status==='closed_won'?tr('Cobrar','Collect'):
                        tr('Confirmar aceptación y cobrar','Confirm acceptance and collect'),'d-primary')).join('')) : '')+
                (!balances.length && !unpaid.length ? '<p>'+tr('No hay saldos ni cotizaciones disponibles para cobrar.',
                    'No outstanding balances or eligible quotes.')+'</p>'+
                    (writable()?button('newQuote',tr('Crear cotización','New quote')):'') : ''));
            const on = (key,fn) => {
                const el = modal.querySelector('[data-do="'+key+'"]');
                if (el) el.onclick=()=>{
                    if (version!==ticket || !NuraSales.canCollect()) return;
                    modal.close();
                    fn();
                };
            };
            on('direct',()=>NuraSales.direct(p));
            on('newQuote',()=>openCommerceQuoteModal(p.kind,p.id,{onSaved:refresh}));
            balances.forEach((s,i)=>on('balance'+i,()=>NuraSales.collect(s.id,p.id)));
            unpaid.forEach((q,i)=>on('charge'+i,async()=>{
                if (q.status==='closed_won') return NuraSales.start(q.id);
                try {
                    const res=await fetch('/api/commerce/quotes/'+Number(q.id),{cache:'no-store'});
                    if (!res.ok) throw Error();
                    const data=await res.json();
                    if (version!==ticket || !section.classList.contains('active') || modal.open) return;
                    if (data.id!==q.id || data.quote_number!==q.code || data.status!==q.status || data.sale_id ||
                        (lead ? data.lead_id : data.customer_id || data.converted_customer_id)!==p.id) {
                        NuraUI.toast(tr('La cotización cambió. Revisa el perfil.','Quote changed. Review the profile.'),{type:'info'});
                        return refresh();
                    }
                    profileQuoteAction(data,'sale');
                } catch { NuraUI.toast(error(),{type:'error'}); }
            }));
        }
        bind('draft',()=>{
            if (!available || version!==ticket) return;
            const first=(p.name||'').trim().split(/\s+/)[0];
            const hello=tr('Hola','Hi')+(first?' '+first:'')+'. ';
            const q=['sale','quote'].includes(primary)?quotes[linkedQuote]:
                (!primary && pending.length===1?pending[0]:null);
            const last=p.activity?.[0];
            let message=tr('¿Cómo podemos ayudarte hoy?','How can we help today?');
            if (q && q.status==='closed_won') {
                message=tr('Gracias por aceptar la cotización '+q.code+'. ¿Coordinamos el siguiente paso?',
                    'Thank you for accepting quote '+q.code+'. Shall we plan the next step?');
            } else if (q?.valid_until && suggestion?.reason==='expiry') {
                message=tr('La cotización '+q.code+' vence el '+q.valid_until+'. ¿Te ayudo a revisar los detalles?',
                    'Quote '+q.code+' expires on '+q.valid_until+'. Would you like to go over the details?');
            } else if (q && ['quoted','follow_up'].includes(q.status)) {
                message=tr('¿Tienes alguna pregunta sobre la cotización '+q.code+'? Con gusto te ayudo.',
                    'Do you have any questions about quote '+q.code+'? I’m happy to help.');
            } else if (primary==='schedule') {
                message=tr('¿Te gustaría reagendar tu cita?','Would you like to reschedule your appointment?');
            } else if (primary==='appointments') {
                message=tr('Te escribo por tu cita. ¿Te ayudo a confirmar o cambiar el horario?',
                    'I’m reaching out about your appointment. Can I help confirm or change the time?');
            } else if (primary==='payment') {
                message=tr('¿Te gustaría revisar tu plan de pagos conmigo?', 'Would you like to review your payment plan together?');
            } else if (last?.outcome==='ATTENDED') {
                message=tr('Gracias por tu visita. ¿Cómo te fue? ¿Te ayudo a programar tu próxima cita?',
                    'Thanks for visiting. How did it go? Can I help schedule your next appointment?');
            } else if (p.sales?.length) {
                message=tr('Gracias por tu última compra. ¿Cómo te fue? ¿Necesitas algo más?',
                    'Thanks for your last purchase. How did it go? Do you need anything else?');
            }
            dialog(tr('Mensaje sugerido','Suggested message'),
                '<p>'+esc(p.name)+'</p><label>'+tr('Revisa y edita antes de compartir','Review and edit before sharing')+
                '<textarea rows="5" maxlength="1500" class="w-full fintech-input"></textarea></label>'+
                '<div class="d-actions">'+button('copyDraft',tr('Copiar','Copy'))+
                (wa.length>=10 && wa.length<=15?button('shareDraft',tr('Abrir WhatsApp','Open WhatsApp'),'d-primary'):'')+
                '</div><p role="status"></p>');
            const field=modal.querySelector('textarea');
            field.value=hello+message;
            const status=modal.querySelector('[role=status]');
            modal.querySelector('[data-do=copyDraft]').onclick=async()=>{
                if (!field.value.trim()) return;
                try {
                    await navigator.clipboard.writeText(field.value.trim());
                    status.textContent=tr('Copiado','Copied');
                } catch {
                    field.select();
                    status.textContent=tr('Selecciona Copiar en tu dispositivo.','Choose Copy on your device.');
                }
            };
            const share=modal.querySelector('[data-do=shareDraft]');
            if (share) share.onclick=()=>{
                if (version===ticket && field.value.trim())
                    window.open('https://wa.me/'+wa+'?text='+encodeURIComponent(field.value.trim()),'_blank','noopener,noreferrer');
            };
        });
        bind('nextAction',async()=>{
            if (version!==ticket || !available) return;
            if (primary==='sale' && saleAllowed && NuraSales.canCollect()) return NuraSales.start(suggestion.id);
            if (primary==='payment' && linkedSale) {
                if (payAllowed && NuraSales.canCollect()) return NuraSales.collect(linkedSale.id,p.id);
                return NuraSales.list(linkedSale.id);
            }
            if ((primary==='quote'||primary==='sale') && linkedQuote>=0) {
                await select(3);
                if (version!==ticket || activeTab!==3) return;
                const item=byId('dir-panel').querySelectorAll('.d-quote')[linkedQuote];
                if (item) {item.open=true;item.scrollIntoView({block:'nearest'});}
                return;
            }
            if (primary==='schedule') return root.querySelector('[data-do=schedule]')?.click();
            return select(primary==='appointments'?2:1);
        });
        bind('inbox',()=>Inbox.contact(p));
        bind('payment',paymentOptions);
        bind('schedule',()=>openCalendarScheduleModal(null,p.kind,{directoryContact:p},refresh));
        bind('quote',()=>openCommerceQuoteModal(p.kind,p.id,{onSaved:refresh}));
        bind('log',()=>interaction(p,refresh));
        bind('edit',async e=>{
            const btn = e.currentTarget;
            btn.disabled = true;
            try {
                const res = await fetch('/api/'+(lead?'leads':'customers')+'/'+p.id);
                if (!res.ok) throw Error();
                const record = await res.json();
                if (version!==ticket) return;
                if (record.id!==p.id || record.converted_customer_id) return refresh();
                if (lead) {
                    openLeadFormModal('edit',refresh,record);
                    byId('lead-modal-title').textContent = tr('Editar cliente','Edit customer');
                } else {
                    openCustomerFormModal('edit',refresh,record);
                }
            } catch {
                if (version===ticket) NuraUI.toast(error(),{type:'error'});
            } finally { btn.disabled = false; }
        });
        const index = typeof tab === 'string' ? tabs.findIndex(t=>t[2]===tab) : tab;
        await select(tabs[index] ? index : 0);
        if (tab==='draft' && ticket===version) root.querySelector('[data-do=draft]')?.click();
        if (tab==='payment') paymentOptions();
    }

    function handle(e) {
        switch(e.target.closest('button')?.dataset.do) {
            case 'close': modal.close(); break;
            case 'add': create(); break;
            case 'list': navigate('directory'); break;
            case 'pipeline': switchTab('leads'); break;
            case 'records': switchTab('customers'); break;
        }
    }
    root.addEventListener('click',handle);
    modal.addEventListener('click',handle);
    modal.addEventListener('close',()=>{if (!modal.open) modal.replaceChildren();});
    async function activeContacts(search, page, size) {
        const params = new URLSearchParams({page, page_size:size, search:search.trim(), active_only:true});
        const res = await fetch('/api/directory?' + params);
        if (!res.ok) throw Error();
        const data = await res.json();
        return {
            total:data.total,
            more:page * size < data.total,
            items:data.items.map(item => ({
                id:item.id, contact_type:item.kind,
                name:[item.name,item.phone,item.code].filter(Boolean).join(' · ')
            }))
        };
    }
    return {configure,navigate,search,create,open,activeContacts,refreshProfile,outcomeLabel};
})();
