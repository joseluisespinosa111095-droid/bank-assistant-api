/* Sales and payments. The server owns balances, rounding and allocations. */
window.NuraSales = (() => {
    'use strict';
    const el = id => document.getElementById(id);
    const dialog = el('sales-dialog');
    const body = el('sales-body');
    const esc = value => escapeHtml(String(value ?? ''));
    const money = cents => (cents / 100).toLocaleString('es-MX', {
        style: 'currency', currency: 'MXN', minimumFractionDigits: 2
    }) + ' MXN';
    const when = iso => new Date(iso).toLocaleString('es-MX', {dateStyle:'medium',timeStyle:'short'});
    const day = iso => iso.split('-').reverse().join('/');
    const methods = {cash:'Efectivo', transfer:'Transferencia', card:'Tarjeta', other:'Otro'};
    const canCollect = () => ['OWNER_ADMIN','CREDIT_ADVISOR','OPERATIONS_OFFICER'].includes(currentUser?.role);
    const btn = (action, label, id='', primary=false) =>
        `<button type="button" data-action="${action}" data-id="${esc(id)}" class="${primary ? 'sale-primary' : ''}">${esc(label)}</button>`;
    const pdfActions = (kind, id) =>
        `<a download href="/api/commerce/${kind}/${Number(id)}/pdf">Descargar PDF</a> ` +
        btn(kind === 'payments' ? 'receipt' : 'quote','Compartir PDF',id);
    const card = value => `<div class="sale-card">${value}</div>`;
    const muted = value => `<p class="sale-muted">${esc(value)}</p>`;
    const row = (left,right) => `<div class="sale-row">${left}${right}</div>`;
    const methodField = `<label>Forma de pago<select name="method">${Object.entries(methods)
        .map(([id,name])=>`<option value="${id}">${name}</option>`).join('')}</select></label>`;
    let revision = 0, busy = false, fileUrl, file, selected, today;
    const fail = msg => {
        el('sales-error').textContent = msg;
        el('sales-error').hidden = !msg;
    };
    function release() {
        if (fileUrl) URL.revokeObjectURL(fileUrl);
        fileUrl = file = null;
    }
    function reset() {
        ++revision;
        busy = false;
        release();
        selected = today = null;
        dialog.close();
        body.replaceChildren();
        fail('');
    }
    function close() {
        if (!busy) reset();
    }
    dialog.addEventListener('cancel', e => { e.preventDefault(); close(); });
    dialog.addEventListener('keydown', e => { if (e.key === 'Escape') e.stopPropagation(); });
    function show(title, html) {
        release();
        fail('');
        el('sales-heading').textContent = title;
        body.innerHTML = html;
        body.scrollTop = 0;
        if (!dialog.open) dialog.showModal();
        return ++revision;
    }
    async function request(path, payload, binary=false) {
        const opts = {credentials:'same-origin',cache:'no-store'};
        if (payload) {
            opts.method = 'POST';
            opts.headers = {'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token')};
            opts.body = JSON.stringify(payload);
        }
        const res = await fetch('/api/commerce/' + path, opts);
        if (res.status === 401) {
            mostrarAuthView();
            throw Error('Sesión expirada.');
        }
        if (!res.ok) {
            const d = (await res.json().catch(()=>({}))).detail;
            throw Error(typeof d === 'string' ? d : d?.code === 'SLOT_OCCUPIED'
                ? 'Ya hay una cita a esa hora. Elige otro horario.' : 'No se pudo completar la acción. Revisa los datos y los permisos.');
        }
        return binary ? res : res.json();
    }
    async function read(title, task) {
        const token = show(title,muted('Cargando…'));
        try {
            const render = await task();
            if (token === revision) render();
        } catch (err) {
            if (token === revision) { body.replaceChildren(); fail(err.message); }
        }
    }
    function salesCard(s) {
        const next = s.schedule.find(x=>x.pending);
        const due = next ? `<p class="${next.due < today ? 'sale-late' : 'sale-muted'}">Cuota ${next.number} · ${day(next.due)} · ${money(next.pending)}</p>`
            : '<p class="sale-paid">Liquidada</p>';
        return card(row(`<strong>${esc(s.customer)}</strong>`,btn('sale','Ver venta',s.id)) +
            muted(s.number+' · '+s.quote)+
            (s.lines?.length?muted(s.lines.map(x=>x.description).join(' · ')):'')+`<strong>Saldo ${money(s.balance)}</strong>`+due);
    }
    function periodReport(view, period) {
        const payments = view === 'receipts';
        const title = (payments?'Cobros':'Ventas')+(period==='today'?' de hoy':' del mes');
        read(title,async()=>{
            const {items} = await request('sales?view='+view+'&period='+period);
            return ()=>show(title,card(row('Total',money(items.reduce((sum,r)=>sum+r.amount,0))))+
                (items.map(r=>card(row(esc(r.customer),money(r.amount))+
                    muted([r.at,r.number,payments?r.sale:''].filter(Boolean).join(' · '))+
                    btn('sale','Ver venta',r.sale_id)+(payments?pdfActions('payments',r.id):''))).join('') ||
                    muted('Sin movimientos en este periodo.')));
        });
    }
    function breakdown(a) {
        return muted(a.receipts+' cobros · '+a.sales+' ventas')+
            Object.entries(methods).map(([key,name])=>row(esc(name),money(a[key]))).join('')+
            row('<strong>Total cobrado</strong>','<strong>'+money(a.total)+'</strong>')+
            muted('Saldo pendiente de ventas de ese día · '+money(a.pending));
    }
    function closeDetails(c) {
        return card('<strong>'+day(c.day)+' · Corte '+c.revision+'</strong>'+
            muted(c.actor+' · '+when(c.at))+breakdown(c.amounts)+
            row('Efectivo contado',money(c.counted))+row('Diferencia',money(c.difference)));
    }
    function closeHistory(before) {
        read('Historial de cortes',async()=>{
            const data=await request('cash-close/history'+(before?'?before='+before:''));
            return ()=>show('Historial de cortes',btn('cash','Volver al corte')+
                muted('Cada corte incluye el día completo hasta esa hora. No sumes versiones del mismo día.')+
                (data.map(closeDetails).join('')||muted('No hay más cortes.'))+
                (data.length===30?btn('closes','Anteriores',data.at(-1).id):''));
        });
    }
    function cash() {
        read('Corte de caja',async()=>{
            const {day:date,amounts:a,previous:p}=await request('cash-close');
            return ()=>{
                const closed=p && Object.keys(a).every(k=>a[k]===p.amounts[k]);
                const token=show('Corte de caja · '+day(date),btn('list','Ventas')+btn('closes','Historial')+
                    btn('cash','Actualizar')+(closed ? muted('Sin nuevos movimientos.')+closeDetails(p) :
                    (p?muted('Hay movimientos posteriores al corte. El nuevo corte incluirá todo el día.'):
                        muted('Cobros comerciales de todo el negocio, incluidos abonos de ventas anteriores.'))+
                    card(breakdown(a))+'<form id="cash-count">'+
                    amountField('Efectivo contado sin fondo inicial','')+
                    '<p aria-live="polite" id="cash-difference"></p>'+submit('Revisar corte')+'</form>'));
                if (closed) return;
                const form=el('cash-count'), input=form.elements.amount;
                input.oninput=()=>{
                    const n=cents(input.value);
                    el('cash-difference').textContent=Number.isFinite(n)?'Diferencia · '+money(n-a.cash):'';
                };
                form.onsubmit=async e=>{
                    e.preventDefault();
                    const n=cents(input.value);
                    if (busy || token!==revision) return;
                    if (!Number.isSafeInteger(n)) return fail('Revisa el efectivo contado. Usa hasta dos decimales.');
                    if (!confirm('¿Guardar el corte de '+day(date)+'?\nContado '+money(n)+'\nDiferencia '+money(n-a.cash)+'\nSe conservará en el historial.')) return;
                    busy=true;
                    try {
                        const saved=await request('cash-close',{day:date,expected:a,counted:n,revision:p?.revision||0});
                        if (token===revision) { busy=false; show('Corte guardado',closeDetails(saved)+btn('list','Ventas')+btn('closes','Historial')); }
                    } catch (err) {
                        if (token===revision) fail(err.message);
                    } finally { if (token===revision) busy=false; }
                };
            };
        });
    }
    function list(id=null, scope='all') {
        selected = null;
        closeMobileDrawer({restoreFocus:false});
        read('Ventas y abonos',async()=>{
            const data = await request('sales');
            return () => {
                today = data.today;
                if (id) return detail(data.items.find(x=>x.id===id));
                const items = data.items.filter(s => scope === 'overdue'
                    ? s.schedule.some(row => row.pending > 0 && row.due < today)
                    : scope === 'pending' ? s.balance > 0 : true).sort((a,b)=>Number(!a.balance)-Number(!b.balance));
                show(scope === 'overdue' ? 'Ventas con mensualidades vencidas' : scope === 'pending' ? 'Ventas con saldo' : 'Ventas y abonos',card(muted(scope === 'overdue' ? 'Saldo total de estas ventas, incluidas cuotas futuras' : 'Por cobrar en ventas comerciales')+
                    `<p class="sale-total">${money(items.reduce((sum,s)=>sum+s.balance,0))}</p>`)+
                    (canCollect()?btn('new-sale','+ Nueva venta','',true):'')+
                    (canCollect()?btn('cash','Corte de caja'):'')+btn('catalog','Catálogo')+(scope==='all'?btn('pending','Por cobrar'):btn('list','Todas las ventas'))+
                    '<input type="search" id="sale-search" aria-label="Buscar venta" placeholder="Cliente, venta o cotización">'+
                    '<div class="sale-stack" id="sale-results"></div>');
                const search = el('sale-search');
                const filter = () => {
                    const found = items.filter(x=>[x.customer,x.number,x.quote,...(x.lines||[]).map(l=>l.description)].join(' ').toLowerCase().includes(search.value.trim().toLowerCase()));
                    el('sale-results').innerHTML = found.map(salesCard).join('') || muted(items.length
                        ? 'Sin coincidencias.' : scope !== 'all' ? 'No hay ventas en esta categoría.' : 'Todavía no hay ventas.');
                };
                search.oninput = filter;
                filter();
            };
        });
    }
    function start(id) {
        selected = null;
        read('Registrar venta',async()=>{
            const q = await request('quotes/'+id);
            return () => {
                if (q.sale_id) return list(q.sale_id);
                if (q.status !== 'closed_won') throw Error('Confirma la aceptación de la cotización.');
                const customer = q.customer_id || q.converted_customer_id;
                if (!customer) {
                    close();
                    return promptVoluntaryLeadConversion({resumeQuoteId:canCollect()?id:null,leadId:q.lead_id,contactName:q.contact_name,quoteNumber:q.quote_number});
                }
                checkout(q,customer);
            };
        });
    }
    function cents(raw) {
        const text = raw.trim().replace(',','.');
        if (!/^\d{1,10}(\.\d{1,2})?$/.test(text)) return NaN;
        const [whole,part=''] = text.split('.');
        return Number(whole)*100+Number(part.padEnd(2,'0'));
    }
    const amountField = (label, value) => `<label>${label} (MXN)<input type="text" name="amount" required inputmode="decimal" value="${value}" placeholder="0.00"></label>`;
    const submit = label => `<button class="sale-primary" type="submit">${label}</button>`;
    function direct(person=null, previous=null) {
        if (!canCollect() || !hasModule('COMMERCE') || busy) return;
        selected=null;
        const writable=['OWNER_ADMIN','CREDIT_ADVISOR'].includes(currentUser.role);
        if (!person) {
            const token=show('Nueva venta',
                '<label>Buscar cliente<input id="ds-search" type="search" placeholder="Nombre, teléfono o folio"></label>'+
                '<div class="sale-stack" id="ds-people" aria-live="polite"></div>'+
                (writable?btn('new-person','+ Nuevo cliente'):'')+btn('public','Público general · Pago completo'));
            const search=el('ds-search'), results=el('ds-people');
            let seq=0, timer;
            search.oninput=()=>{
                clearTimeout(timer);
                const n=++seq;
                results.replaceChildren();
                if (!search.value.trim()) return;
                timer=setTimeout(async()=>{
                    try {
                        const data=await Directory.activeContacts(search.value,1,12);
                        if (revision!==token || n!==seq) return;
                        results.innerHTML=data.items.map((x,i)=>btn('buyer',x.name,i)).join('') ||
                            muted('Sin coincidencias. Prueba otro nombre o teléfono.');
                        results.querySelectorAll('button').forEach(b=>b.onclick=()=>{
                            const x=data.items[Number(b.dataset.id)];
                            direct({kind:x.contact_type,id:x.id,name:x.name},previous);
                        });
                    } catch { if (revision===token && n===seq) fail('No se pudo buscar al cliente.'); }
                },200);
            };
            body.querySelector('[data-action=public]').onclick=()=>direct({kind:'public',id:null,name:'Público general'},previous);
            const create=body.querySelector('[data-action=new-person]');
            if (create) create.onclick=()=>{close();Directory.create(person=>direct(person,previous));};
            search.focus();
            return;
        }
        if (person.kind==='lead') {
            show('Completar expediente',card(esc(person.name))+muted(writable
                ? 'Para vender a este cliente primero se guardará su expediente. Este paso no registra ningún cobro.'
                : 'Pide a un administrador que complete el expediente antes de vender.')+
                (writable?btn('convert','Completar expediente y continuar','',true):'')+btn('new-sale','Volver'));
            if (writable) body.querySelector('[data-action=convert]').onclick=async e=>{
                const token=revision;
                e.currentTarget.disabled=true;
                try {
                    const res=await fetch('/api/leads/'+Number(person.id)+'/convert',{method:'POST',
                        headers:{'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token')},body:'{}'});
                    const data=await res.json();
                    if (revision!==token) return;
                    if (!res.ok || !data.customer?.id) throw Error();
                    Directory.refreshProfile();
                    direct({...person,kind:'customer',id:data.customer.id},previous);
                } catch { if (revision===token) fail('Revisa el expediente antes de continuar.'); }
            };
            return;
        }
        const initial=previous?.lines?.map(x=>({description:x.description,quantity100:x.quantity100,
            price:x.price,discount:0,item_id:null})) || [];
        editLines(person,previous?.draft || initial,previous?.number);
    }

    function editLines(person,lines,source) {
        const token=show('Nueva venta',row('<strong>'+esc(person.name)+'</strong>',btn('switch-buyer','Cambiar cliente'))+
            (source?muted('Borrador de '+source+' con precios originales y sin descuentos. Revisa los importes.'):'')+
            '<form id="ds-form"><label>Catálogo<select id="ds-catalog"><option value="">Cargando…</option></select></label>'+
            '<div id="ds-lines" class="sale-stack"></div>'+btn('manual','+ Concepto manual')+
            '<p class="sale-total" id="ds-total" aria-live="polite"></p>'+submit('Continuar al cobro')+'</form>');
        const form=el('ds-form'), list=el('ds-lines'), select=el('ds-catalog');
        function calculate(){
            let total=0, valid=true;
            const result=[...list.children].map(node=>{
                const value=k=>node.querySelector('[name='+k+']').value.trim();
                const quantity100=cents(value('qty')),price=cents(value('price')),discount=cents(value('discount'));
                const subtotal=Number.isSafeInteger(quantity100) && Number.isSafeInteger(price)
                    ? Number((BigInt(quantity100)*BigInt(price)+50n)/100n)-discount : NaN;
                const ok=quantity100>0 && subtotal>=0 && subtotal<=999999999999;
                node.querySelector('output').textContent=ok?money(subtotal):'Revisa cantidad, precio y descuento';
                total+=subtotal;
                valid=valid && ok && !!value('description');
                return {item_id:Number(node.dataset.item)||null,description:value('description'),quantity100,price,discount};
            });
            el('ds-total').textContent=Number.isSafeInteger(total)&&total>=0?'Total '+money(total):'Revisa los importes';
            return {total,lines:result,valid:valid && total>0 && total<=999999999999};
        }
        function add(x={}){
            if (list.children.length>=100) return fail('Máximo 100 conceptos por venta.');
            const node=document.createElement('fieldset');
            node.className='sale-card';
            node.dataset.item=x.item_id||'';
            const field=(key,label,v)=>`<label>${label}<input name="${key}" inputmode="decimal" required value="${(v/100).toFixed(2)}"></label>`;
            node.innerHTML=`<label>Producto o servicio<input name="description" maxlength="255" required value="${esc(x.description)}"></label>`+
                '<div class="ds-fields">'+field('qty','Cantidad',x.quantity100??100)+field('price','Precio MXN',x.price??0)+
                field('discount','Descuento MXN',x.discount??0)+'</div>'+row('<output></output>',btn('remove','Quitar'));
            node.querySelector('button').onclick=()=>{node.remove();calculate();};
            list.append(node);
            calculate();
        }
        lines.forEach(add);
        if (!lines.length) add();
        body.querySelector('[data-action=switch-buyer]').onclick=()=>{
            const {lines}=calculate();
            if (lines.some(x=>![x.quantity100,x.price,x.discount].every(Number.isSafeInteger)))
                return fail('Revisa los importes antes de cambiar de cliente.');
            direct(null,{draft:lines,number:source});
        };
        form.oninput=calculate;
        form.querySelector('[data-action=manual]').onclick=()=>{add();list.lastChild.querySelector('input').focus();};
        request('items').then(data=>{
            if (token!==revision) return;
            const items=data.items.filter(x=>x.is_active!==false);
            select.innerHTML='<option value="">'+(items.length?'Agregar del catálogo…':'Sin productos disponibles')+'</option>'+
                items.map((x,i)=>`<option value="${i}">${esc(x.name)} · ${money(Math.round(x.unit_price*100))}</option>`).join('');
            select.onchange=()=>{
                if (!select.value) return;
                const x=items[Number(select.value)];
                const last=list.lastElementChild;
                if (last && !last.querySelector('[name=description]').value.trim() &&
                    !Number(last.querySelector('[name=price]').value)) last.remove();
                add({item_id:x.id,description:x.name,price:Math.round(x.unit_price*100)});
                select.value='';
            };
        }).catch(()=>{select.innerHTML='<option>Catálogo no disponible</option>';});
        form.onsubmit=e=>{
            e.preventDefault();
            const data=calculate();
            if (!data.valid) return fail('Revisa los conceptos y el total. El descuento es por renglón.');
            checkout({contact_name:person.name,quote_number:'Venta directa',items:data.lines,
                total_amount_decimal:(data.total/100).toFixed(2),direct:true,person,source},person.id);
        };
    }

    function repeat(sale) {
        if (!sale?.lines?.length) return;
        direct({kind:sale.customer_id?'customer':'public',id:sale.customer_id,name:sale.customer},sale);
    }
    function checkout(q,customer) {
        const total = cents(q.total_amount_decimal);
        if (!(total>0)) throw Error('La cotización debe tener un total positivo.');
        show('Registrar venta',card(`<strong>${esc(q.contact_name)} · ${esc(q.quote_number)}</strong>`+
            `<div class="sale-total">${money(total)}</div>`+muted(q.items.map(x=>x.description).join(' · ')))+
            `<form id="sale-form">
            <label>Tipo de cobro<select name="mode"><option value="full">Pago completo</option>${customer?'<option value="plan">Anticipo y pagos sin intereses</option>':''}</select></label>
            <div class="sale-stack" id="sale-plan" hidden>
            ${amountField('Anticipo recibido','0.00')}
            <label>Mensualidades<input name="months" type="number" min="1" max="120" value="1" required></label>
            <label>Primer vencimiento<input name="due" type="date" required></label>
            ${muted('Usa una mensualidad para cobrar el resto en una sola fecha. Puedes registrar abonos antes del vencimiento.')}
            <p id="sale-preview" aria-live="polite"></p></div>
            ${methodField}${q.direct?btn('edit-lines','Editar conceptos'):''}${submit('Revisar venta')}</form>`);
        const f = el('sale-form'), fields = f.elements;
        if (q.direct) f.querySelector('[data-action=edit-lines]').onclick=()=>editLines(q.person,q.items,q.source);
        const recalc = () => {
            const plan = fields.mode.value==='plan';
            el('sale-plan').hidden = !plan;
            for (const input of el('sale-plan').querySelectorAll('input')) input.disabled = !plan;
            const amount = plan ? cents(fields.amount.value) : total;
            const months = plan ? Number(fields.months.value) : 0;
            const balance = total-amount;
            fields.method.parentElement.hidden = amount===0;
            const valid = !plan || (Number.isInteger(months) && months>=1 && months<=120 && balance>=months && amount>=0);
            let summary = '';
            if (plan && valid) {
                const low = Math.floor(balance/months), extra = balance%months;
                summary = 'Saldo '+money(balance)+' · '+(extra ? extra+' de '+money(low+1)+' y ' : '')+(months-extra)+' de '+money(low);
            }
            el('sale-preview').textContent = valid ? summary : 'Revisa el anticipo y el número de mensualidades.';
            return {amount,months,summary,valid};
        };
        f.oninput = recalc;
        f.onchange = recalc;
        recalc();
        f.onsubmit = e => {
            e.preventDefault();
            const {amount,months,summary,valid} = recalc();
            if (!valid) return fail('El anticipo debe ser menor que el total.');
            const due = months ? fields.due.value : null;
            review(q.direct?'sales':'quotes/'+q.id+'/sale', {...(q.direct?{lines:q.items}:{}),customer_id:customer,expected_total:total,amount,months,first_due:due,method:fields.method.value},
                q.contact_name+' · '+q.quote_number, summary ? summary+' · Primer pago '+day(due) : 'Venta de contado');
        };
    }
    function review(path, payload, title, note) {
        const form = el('sale-form');
        const data = {...payload,key:crypto.randomUUID()};
        form.hidden = true;
        fail('');
        body.insertAdjacentHTML('beforeend',`<div id="sale-review" class="sale-stack">
            <strong>${esc(title)}</strong>${muted(note)}
            ${card(muted(payload.amount ? 'Dinero recibido · '+methods[payload.method] : 'Sin pago inicial')+
                `<p class="sale-total">${money(payload.amount)}</p>`)}
            ${muted('NURA registra el dinero recibido fuera de la aplicación. Verifica el importe antes de confirmar.')}
            ${btn('confirm',payload.amount?'Confirmar dinero recibido':'Confirmar venta sin anticipo','',true)}
            ${btn('edit','Corregir')}</div>`);
        el('sale-review').scrollIntoView({block:'nearest'});
        el('sale-review').querySelector('[data-action="confirm"]').onclick = ()=>write(path,data);
    }
    async function write(path,data) {
        if (busy) return;
        busy = true;
        fail('');
        const token = revision;
        const buttons = Array.from(dialog.querySelectorAll('button'));
        buttons.forEach(b=>b.disabled=true);
        try {
            const sale = await request(path,data);
            if (token !== revision) return;
            detail(sale, path.endsWith('appointment') ? 'Cita agendada. El saldo sigue igual.' :
                path.endsWith('payments') ? 'Abono registrado.' : 'Venta registrada.');
            Directory.refreshProfile();
            if (el('tab-daily-queue')?.classList.contains('active') || el('tab-directory')?.classList.contains('active')) loadDailyQueue();
            if (!path.endsWith('appointment') && typeof loadDashboardSummary==='function' &&
                el('tab-home')?.classList.contains('active')) loadDashboardSummary();
            if (path.endsWith('/sale')) loadCommerceQuotes();
            if (path.endsWith('appointment')) {
                loadDashboardSummary();
                if (el('tab-calendar')?.classList.contains('active')) loadCrmCalendar('main-calendar-root');
            }
        } catch (err) {
            if (token === revision) fail(err instanceof TypeError ?
                'No se pudo verificar la operación. Revisa Ventas y abonos antes de repetirla.' : err.message);
        } finally {
            busy=false;
            buttons.forEach(b=>b.disabled=false);
        }
    }
    function detail(s,message='') {
        if (!s) throw Error('Venta no encontrada.');
        selected = s;
        const next = s.schedule.find(r=>r.pending);
        show(s.number, (message?`<p class="sale-paid" role="status">${esc(message)}</p>`:'')+
            card(row(`<strong>${esc(s.customer)}</strong>`,s.customer_id?btn('history','Historial',s.customer_id):'')+
                muted(s.quote+' · '+when(s.at))+`<p class="sale-total">Saldo ${money(s.balance)}</p>`+
                muted('Total '+money(s.total)+' · Pagado '+money(s.total-s.balance)))+
            (s.lines?.length?card(s.lines.map(x=>row(esc(x.description),'<strong>'+money(x.subtotal)+'</strong>')+
                muted((x.quantity100/100)+' × '+money(x.price)+(x.discount?' · Descuento '+money(x.discount):''))).join('')+
                (canCollect()?btn('repeat','Repetir venta'):'')):'')+
            (next && canCollect()?btn('payment','Registrar abono','',true):'')+
            '<h3>Recibos</h3>'+
            (s.payments.slice().reverse().map(p=>card(row(
                `<strong>${money(p.amount)}</strong>`,pdfActions('payments',p.id))+
                muted([p.number,methods[p.method],when(p.at)].join(' · ')))).join('') || muted('Sin pagos registrados.'))+
            (s.schedule.length ? '<h3>Mensualidades sin intereses</h3>'+muted('Los abonos cubren primero la cuota más antigua. Agendar una cita no registra un pago.') : '')+
            s.schedule.map(r=>card(row(`<strong>#${r.number} · ${day(r.due)}</strong>`,`<strong>${money(r.amount)}</strong>`)+
                (r.pending?muted('Pendiente '+money(r.pending)):'<p class="sale-paid">Pagada</p>')+
                (r.appointment?muted('Cita · '+when(r.appointment)):r.pending?btn('book','Agendar cita',r.number):''))).join('')+
            btn('list','Todas las ventas'));
    }
    function collect(id, customerId) {
        if (!canCollect() || !hasModule('COMMERCE')) return;
        read('Registrar pago',async()=>{
            const data = await request('sales?customer_id='+Number(customerId)+'&sale_id='+Number(id));
            return () => {
                const sale = data.items.find(x=>x.id===id && x.customer_id===customerId);
                if (!sale || !canCollect()) throw Error('Actualiza el perfil antes de cobrar.');
                if (!(sale.balance>0) || !sale.schedule.some(x=>x.pending>0)) return detail(sale);
                selected = sale;
                today = data.today;
                payment();
            };
        });
    }
    function payment() {
        const s=selected;
        show('Registrar abono',card(`<strong>${esc(s.customer)} · ${esc(s.number)}</strong>`+
            muted('Saldo '+money(s.balance)))+`<form id="sale-form">
            ${amountField('Importe recibido',(s.schedule.find(x=>x.pending).pending/100).toFixed(2))}
            ${methodField}${submit('Revisar abono')}${btn('detail','Volver')}</form>`);
        el('sale-form').onsubmit = e=>{
            e.preventDefault();
            const fields=e.target.elements, amount=cents(fields.amount.value);
            if (!(amount>0 && amount<=s.balance)) return fail('El abono debe ser positivo y no superar el saldo.');
            review('sales/'+s.id+'/payments',{amount,method:fields.method.value,expected_balance:s.balance},
                s.customer+' · '+s.number,'Saldo después del abono '+money(s.balance-amount));
        };
    }
    function book(number) {
        const s=selected, r=s.schedule[number-1];
        show('Agendar cita',card(`<strong>${esc(s.customer)} · Cuota ${number}</strong>`+muted('Vencimiento '+day(r.due)))+
            `<form id="sale-form"><label>Fecha y hora local<input type="datetime-local" required name="at" value="${r.due}T10:00"></label>
            ${muted('La fecha de pago se conserva.')}${submit('Agendar cita')}${btn('detail','Volver')}</form>`);
        el('sale-form').onsubmit=e=>{
            e.preventDefault();
            const at = new Date(e.target.elements.at.value);
            if (!(at > new Date())) return fail('Elige una fecha futura.');
            write('sales/'+s.id+'/installments/'+number+'/appointment',{at:at.toISOString()});
        };
    }
    const translate = text => ({
        quoted:'Abierta', follow_up:'En seguimiento', closed_won:'Aceptada', closed_lost:'Rechazada',
        FOLLOW_UP_REQUIRED:'Seguimiento programado', ATTENDED:'Asistió', NO_SHOW:'No asistió',
        CANCELLED:'Cancelada', RESCHEDULED:'Reprogramada', whatsapp_prepared:'WhatsApp preparado',
        whatsapp_send_confirmed:'Envío confirmado', whatsapp_open_requested:'Apertura de WhatsApp',
        POSTED:'Registrado', REVERSED:'Revertido'
    })[text] || text;
    function history(id) {
        close();
        return Directory.open('customer',id,1);
    }
    async function events(id) {
        const data=await request('customers/'+Number(id)+'/history');
        return data.events.map(e=>({...e,title:translate(e.title),detail:translate(e.detail)}));
    }
    function pdf(kind,id) {
        if (!id) return;
        const restore = dialog.open ? selected : null;
        read('Preparar PDF',async()=>{
            const res=await request(kind+'/'+Number(id)+'/pdf',null,true);
            const blob=await res.blob();
            if (blob.type!=='application/pdf') throw Error('No se pudo preparar el PDF.');
            const name=res.headers.get('Content-Disposition')?.match(/filename="([\w-]+\.pdf)"/)?.[1] || 'NURA.pdf';
            return ()=>{
                const doc = new File([blob],name,{type:'application/pdf'});
                const supported = navigator.share && navigator.canShare?.({files:[doc]});
                const url=URL.createObjectURL(doc);
                show('Compartir PDF',card(`<strong>${esc(name)}</strong>`)+
                    muted(supported?'Elige WhatsApp y confirma el destinatario en tu teléfono.':'Descarga el archivo y adjúntalo en WhatsApp.')+
                    (supported?btn('share','Compartir archivo','',true):'')+
                    `<a href="${url}" download="${esc(name)}">Descargar PDF</a>`+
                    muted('Compartir no marca el mensaje como enviado.')+(restore?btn('detail','Volver a la venta'):''));
                fileUrl=url;
                file=doc;
            };
        });
    }
    body.addEventListener('click',async e=>{
        const button=e.target.closest('[data-action]');
        if (!button || busy) return;
        const id=Number(button.dataset.id);
        switch(button.dataset.action) {
        case 'cash': return cash();
        case 'closes': return closeHistory(id);
        case 'new-sale': return direct();
        case 'repeat': return repeat(selected);
        case 'catalog': close(); return openCommerceCatalogFromNav();
        case 'pending': return list(null,'pending');
        case 'list': return list();
        case 'sale': return list(id);
        case 'history': return history(id);
        case 'payment': return payment();
        case 'book': return book(id);
        case 'detail': return detail(selected);
        case 'quote': return pdf('quotes',id);
        case 'receipt': return pdf('payments',id);
        case 'edit':
            el('sale-review').remove();
            el('sale-form').hidden=false;
            fail('');
            return;
        case 'share':
            try { await navigator.share({files:[file]}); }
            catch(err) { if (err.name!=='AbortError') fail('No se pudo compartir. Descarga el PDF para adjuntarlo.'); }
        }
    });
    return {list,periodReport,start,events,history,pdf,canCollect,collect,direct,repeat,close,reset};
})();
