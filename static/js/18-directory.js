/* One directory. IDs are only unique within their original collection. */
const Directory = (() => {
    const byId = id => document.getElementById(id);
    const root = byId('tab-directory');
    const modal = byId('directory-modal');
    const tr = (es, en) => NuraI18n.currentLang === 'es' ? es : en;
    const esc = value => escapeHtml(value);
    const customers = () => tr('Clientes', 'Customers');
    const add = () => tr('+ Nuevo cliente', '+ New customer');
    const writable = () => ['OWNER_ADMIN','SALES_AGENT','CREDIT_ADVISOR'].includes(viewer?.role);
    const busy = () => '<p role="status">'+tr('Cargando…','Loading…')+'</p>';
    const error = () => tr('No se pudo cargar. Vuelve a intentarlo.', 'Could not load. Please try again.');
    let opening = false;
    let viewer, term = '', page = 1, version = 0, session = 0;
    const button = (action, label, cls='') =>
        '<button type="button" class="'+cls+'" data-do="'+action+'">'+label+'</button>';

    function configure(user) {
        viewer = user && hasModule('CORE',user) ? user : null;
        version++;
        session++;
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
        if (viewer && root.classList.contains('active')) navigate('directory');
    }

    function navigate(tab) {
        version++;
        if (tab !== 'directory' || !viewer) return;
        byId('topbar-section-title').textContent = customers();
        if (opening) return;
        root.innerHTML = '<div class="d-head"><h1>'+customers()+'</h1>'+
            (writable() ? button('add',add(),'d-primary') : '')+'</div><div class="d-box"></div>'+
            '<div class="d-footer">'+button('pipeline',tr('Seguimientos y etapas','Follow-ups and stages'))+
            button('records',tr('Expedientes de clientes','Customer records'))+'</div>';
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

    function create() {
        if (!writable()) return;
        const field = (label,name,type,max,required=true) => '<label>'+label+'<input name="'+name+
            '" type="'+type+'" maxlength="'+max+'" '+(required?'required':'')+'></label>';
        dialog(add().slice(2),'<form>'+field(tr('Nombre','First name'),'first_name','text',50)+
            field(tr('Apellidos','Last name'),'last_name','text',75)+
            field(tr('Teléfono','Phone'),'phone_primary','tel',25)+
            field(tr('Correo (opcional)','Email (optional)'),'email','email',255,false)+
            '<p>'+tr('Se agregará a seguimiento.','This contact will be added to follow-ups.')+'</p>'+
            '<div role="alert"></div><button class="d-primary" type="submit">'+tr('Guardar','Save')+'</button></form>');
        const form = modal.querySelector('form');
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
                // Existing lead intake preserves the follow-up and tenant-wide phone check.
                const res = await fetch('/api/leads',{method:'POST',body:JSON.stringify(body),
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
                open('lead',data.id);
            } catch {
                notice.textContent = tr('No se guardó. Revisa nombre, teléfono y correo.',
                    'Not saved. Check name, phone and email.');
            } finally { save.disabled=false; }
        };
    }

    async function open(kind, id) {
        if (!viewer) return;
        if (!root.classList.contains('active')) {
            opening = true;
            try { switchTab('directory'); } finally { opening = false; }
        }
        if (!root.classList.contains('active')) return;
        const ticket = ++version;
        root.innerHTML = button('list','‹ '+customers(),'d-back')+busy();
        window.scrollTo(0,0);
        try {
            const res = await fetch('/api/directory/'+kind+'/'+Number(id));
            if (!res.ok) throw Error();
            const p = await res.json();
            if (version !== ticket) return;
            profile(p);
        } catch {
            if (version === ticket) root.lastElementChild.textContent = error();
        }
    }

    function profile(p) {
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
        const next = appointments.find(a=>Date.parse(a.follow)>=Date.now());
        const activity = p.activity.map(a=>line(a.text,[a.author,date(a.at)].filter(Boolean).join(' · ')));
        const contact = detail(tr('Teléfono','Phone'),p.phone)+detail(tr('Otro teléfono','Other phone'),p.secondary)+
            detail(tr('Correo','Email'),p.email)+detail(tr('Empresa','Company'),p.company)+
            detail(tr('Dirección','Address'),p.address)+detail(tr('Registro','Created'),date(p.created_at,false));
        const quotes = p.quotes || [];
        const pending = quotes.filter(q=>['quoted','follow_up'].includes(q.status));
        const summary = detail(tr('Próxima cita','Next appointment'),next ? date(next.follow) : tr('Sin programar','Not scheduled'))+
            detail(tr('Próximo seguimiento','Next follow-up'),p.next_action && date(p.next_action))+
            (p.quotes ? detail(tr('Cotizaciones abiertas','Open quotes'),String(pending.length)) : '')+
            (p.sales ? detail(tr('Total en ventas','Total sales'),money(p.sales.reduce((sum,s)=>sum+s.total,0)))+
                detail(tr('Saldo de ventas','Sales balance'),money(p.sales.reduce((sum,s)=>sum+s.balance,0))) : '');
        const empty = '<p>'+tr('Sin registros por ahora.','No records yet.')+'</p>';
        const recent = tr('Actividad reciente','Recent activity');
        const tabs = [
            [tr('Perfil','Profile'),'<div class="d-grid">'+box(tr('Datos de contacto','Contact details'),contact)+
                box(tr('Resumen','Summary'),summary)+'</div>'+box(recent,activity.slice(0,3).join('')||empty)],
            [tr('Actividad','Activity'),box(tr('Interacciones del equipo','Team interactions'),activity.join('')||empty)],
            [tr('Citas','Appointments'),box(tr('Citas registradas','Recorded appointments'),appointments.map(a=>
                line(date(a.follow),a.text||'',Date.parse(a.follow)>=Date.now()?tr('Próxima','Upcoming'):'')).join('')||empty)]
        ];
        const labels = {quoted:tr('Abierta','Open'),follow_up:tr('En seguimiento','Follow-up'),
            closed_won:tr('Aceptada','Accepted'),closed_lost:tr('Rechazada','Declined')};
        if (p.quotes) tabs.push([tr('Cotizaciones','Quotes'),box(tr('Cotizaciones','Quotes'),quotes.map(q=>
            line(q.code,date(q.at,false)+' · '+(labels[q.status]||q.status),money(q.cents))).join('')||empty)]);
        if (p.sales) tabs.push([tr('Ventas','Sales'),box(tr('Ventas y abonos','Sales and payments'),
            (p.sales.map(s=>line(s.number+' · '+s.quote,date(s.at,false),money(s.total))).join('')||empty)+
            button('history',tr('Ver historial y recibos','View history and receipts'),'d-back'))]);
        root.innerHTML = button('list','‹ '+customers(),'d-back')+
            '<div class="d-profile"><div class="d-head"><div class="d-name">'+identity(p)+'</div>'+badge(p)+'</div>'+
            '<div class="d-tabs">'+tabs.map(([label],i)=>button('tab'+i,label)).join('')+'</div></div>'+
            '<div id="dir-panel"></div><div class="d-footer">'+button('detail',tr('Abrir ficha completa','Open full record'))+'</div>';
        const controls = root.querySelectorAll('.d-tabs button');
        function select(i) {
            controls.forEach((node,j)=>node.setAttribute('aria-pressed',String(i===j)));
            byId('dir-panel').innerHTML = tabs[i][1];
            const history = root.querySelector('[data-do=history]');
            if (history) history.onclick = () => window.NuraSales.history(p.id);
        }
        controls.forEach((node,i)=>node.onclick=()=>select(i));
        root.querySelector('[data-do=detail]').onclick=()=>{
            switchTab(lead?'leads':'customers');
            if (lead) openLeadDetail(p.id);
            else openCustomerDetail(p.id);
        };
        select(0);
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
    return {configure,navigate,search,create};
})();
