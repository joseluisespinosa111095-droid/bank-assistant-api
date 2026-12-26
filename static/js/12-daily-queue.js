/* =========================================================================
   12. CORE TRANSVERSAL ACTIVE FOLLOW-UP ("TU DIA EN NURA")
   Strictly calls CORE /api/daily-queue* endpoints. Zero direct calls to
   /api/loans/* or /api/broker/*.
   ========================================================================= */
(function () {
    'use strict';

    const dqState = {
        requestId: 0,
        lastPayload: null,
        itemsByKey: new Map(),
        busyDealIds: new Set(),
    };

    function _isEs() {
        return typeof NuraI18n !== 'undefined' && NuraI18n.currentLang === 'es';
    }

    function _esc(str) {
        if (typeof escapeHtml === 'function') return escapeHtml(str);
        return String(str ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function _fmtAmount(cents, currency) {
        if (cents === null || cents === undefined || Number(cents) <= 0) return '';
        if (typeof NuraFinancialEngine !== 'undefined' && typeof NuraFinancialEngine.formatMXNFromCents === 'function') {
            return NuraFinancialEngine.formatMXNFromCents(Number(cents));
        }
        return `$${(Number(cents) / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${currency || 'MXN'}`;
    }

    function _fmtDateShort(isoStr) {
        if (!isoStr) return '—';
        if (currentUser?.crm_timezone) return new Date(isoStr).toLocaleString(NuraI18n.getLocale(),
            {dateStyle:'medium', timeStyle:'short', timeZone:currentUser.crm_timezone});
        if (typeof formatDateTimeShort === 'function') return formatDateTimeShort(isoStr);
        return String(isoStr).slice(0, 16).replace('T', ' ');
    }

    function _cadenceLabel(step, isEs) {
        const n = Math.min(Number(step), 3);
        return isEs ? `Intento ${n} de 3` : `Attempt ${n} of 3`;
    }

    // The API interprets datetime-local values in the CRM zone. Add calendar days
    // to its displayed date, retaining the displayed hour across DST changes.
    function _localDateTimeValueFromOffsetDays(days, baseIso = null) {
        const now = new Date();
        const base = baseIso && Number.isFinite(Date.parse(baseIso)) ? new Date(baseIso) : now;
        const fmt = new Intl.DateTimeFormat('en-CA', {
            timeZone:currentUser?.crm_timezone, year:'numeric', month:'2-digit', day:'2-digit',
            hour:'2-digit', minute:'2-digit', hourCycle:'h23',
        });
        const parts = date => Object.fromEntries(fmt.formatToParts(date).map(p => [p.type,p.value]));
        const {year,month,day} = parts(base > now ? base : now);
        const {hour,minute} = parts(base);
        const date = new Date(Date.UTC(+year, +month-1, +day + Number(days)));
        return date.toISOString().slice(0,10) + 'T' + hour + ':' + minute;
    }

    function bookingButton(item) {
        if (!['lead','deal'].includes(item.entity_type)) return '';
        return `<button type="button" class="btn-primary dq-book" onclick="bookDailyTask('${item.entity_type}',${Number(item.entity_id)},this)">${_isEs() ? 'Agendar cita' : 'Schedule appointment'}</button>`;
    }

    async function leaveResultForm() {
        if (document.getElementById('daily-queue-result-modal').classList.contains('hidden')) return true;
        if (!document.getElementById('dq-res-note').value.trim()) return true;
        return NuraUI.confirm({
            title: _isEs() ? '¿Salir sin guardar el resultado?' : 'Leave without saving the result?',
            message: _isEs() ? 'Se perderá el comentario que escribiste.' : 'Your comment will be discarded.',
            confirmText: _isEs() ? 'Continuar' : 'Continue',
        });
    }

    window.bookDailyTask = async (type, id, button) => {
        const item = dqState.itemsByKey.get(type + ':' + id);
        if (!item || button.disabled || !['OWNER_ADMIN','SALES_AGENT','CREDIT_ADVISOR'].includes(currentUser?.role)) return;
        const session = queueSession;
        button.disabled = true;
        try {
            if (!await leaveResultForm() || session !== queueSession) return;
            if (type === 'deal') return await Activation.book(id, null, true);
            if (type !== 'lead') return;
            closeDailyQueueResultModal();
            openCalendarScheduleModal(null, 'lead', {
                fromDailyQueue: true, lead_id:id, contact_name:item.client_name, quote_number:item.reference_code,
            });
        } finally {
            button.disabled = false;
        }
    };

    function configureResult(item) {
        const es = _isEs();
        const options = document.getElementById('dq-options');
        const lead = item?.entity_type === 'lead';
        const deal = item?.entity_type === 'deal';
        const stage = document.getElementById('dq-res-stage');
        const financial = lead && (hasModule('LENDING') || hasModule('BROKER')) &&
            ((!hasModule('COMMERCE') && !hasModule('REAL_ESTATE')) || item.amount_cents > 0 || ['QUALIFIED','APPLICATION_STARTED','UNDER_REVIEW','APPROVED'].includes(item.stage_or_status));
        document.getElementById('dq-zone').textContent = currentUser?.crm_timezone || '';
        const simple = (lead && !financial) || deal;
        document.getElementById('dq-result-modal-title').textContent = simple
            ? (es ? '¿Cómo te fue con el cliente?' : 'How did it go?')
            : (es ? 'Registrar resultado' : 'Log result');
        options.replaceChildren();
        options.hidden = !lead && !deal;
        if (options.hidden) return;
        options.innerHTML = bookingButton(item);
        if (lead && hasModule('COMMERCE')) {
            const quote = document.createElement('button');
            quote.type = 'button';
            quote.className = 'nura-btn-secondary';
            quote.textContent = es ? 'Crear cotización' : 'Create quote';
            quote.onclick = async () => {
                if (!await leaveResultForm() || !quote.isConnected) return;
                closeDailyQueueResultModal();
                openCommerceQuoteModal('lead', item.entity_id);
            };
            options.append(quote);
        }
        const note = document.getElementById('dq-res-note');
        note.dataset.suggestion = '';
        const select = lead ? stage : document.getElementById('dq-res-deal-status');
        if (lead) {
            const names = es
                ? {'':'Otro resultado', CONTACT_ATTEMPTED:'No contestó', CONTACTED:'Está interesado', NURTURE:'Volver a contactar', LOST:'No le interesa'}
                : {'':'Other outcome', CONTACT_ATTEMPTED:'No answer', CONTACTED:'Interested', NURTURE:'Follow up later', LOST:'Not interested'};
            for (const opt of stage.options) {
                opt.dataset.original ??= opt.textContent;
                opt.hidden = opt.disabled = simple && !Object.hasOwn(names,opt.value);
                opt.textContent = simple && !opt.hidden ? names[opt.value] : opt.dataset.original;
            }
            stage.labels[0].textContent = simple ? (es ? 'Resultado' : 'Outcome') : (es ? 'Etapa de la oportunidad' : 'Opportunity stage');
        }
        select.onchange = () => {
            syncDailyQueueResultStageUI();
            if (!simple) return;
            if (!note.value.trim() || note.value === note.dataset.suggestion) {
                note.value = select.value ? select.selectedOptions[0].textContent : '';
                note.dataset.suggestion = note.value;
            }
        };
    }

    const descriptions = {
        expiry:['Cotización próxima a vencer','Quote expiring soon'],
        after_visit:['Asistió sin venta ni seguimiento posterior','Attended without a sale or follow-up'],
        return:['Retomar contacto después de la última compra','Reconnect after the last purchase'],
        meeting_soon:['Cita en la próxima hora','Appointment within the hour'],
        attended:['Asistió a la cita vinculada y falta registrar la venta','Attended the linked appointment. Sale pending'],
        accepted:['Cotización aceptada sin venta registrada','Accepted quote without a sale'],
        overdue:['Seguimiento o cita pendiente de resolver','Past appointment or follow-up needs review'],
        payment_late:['Hay cuotas vencidas','Overdue installments'],
        payment_today:['Hay un pago programado para hoy','Payment due today'],
        upcoming:['Próximo vencimiento','Upcoming installment'],
        meeting:['Cita de hoy','Appointment today'],
        follow_up:['Seguimiento programado','Scheduled follow-up'],
        missed:['No asistió y no hay otra cita programada','Missed appointment with no rebooking'],
        idle:['Más de 72 horas sin contacto','No contact in 72 hours'],
        quote_idle:['Cotización sin avances en 72 horas','No quote activity in 72 hours']
    };
    window.priorityReason=code=>descriptions[code]?.[_isEs()?0:1] || '';
    const deferred = new Set();
    window.openPriorityQueue=(filter='all')=>{
        dqState.filter=filter;
        switchTab('daily-queue');
    };
    function _renderCard(item, blockType) {
        const isEs = _isEs();
        const key = `${item.entity_type}:${item.entity_id}`;
        dqState.itemsByKey.set(key, item);

        if (['accepted','missed','opportunity','expiry'].includes(item.entity_type)) {
            const accepted=item.entity_type==='accepted';
            const quote=accepted || item.entity_type==='expiry';
            const kind=item.customer_id?'customer':'lead';
            const cid=Number(item.customer_id||item.lead_id);
            const canSell=accepted && hasModule('COMMERCE') && NuraSales.canCollect() &&
                (item.customer_id || currentUser.role!=='OPERATIONS_OFFICER');
            return `<article class="fintech-card dq-task">
              <div class="dq-name"><h4><button type="button" onclick="Directory.open('${kind}',${cid})">${_esc(item.client_name)}</button></h4>
              ${accepted?`<strong>${_esc(_fmtAmount(item.amount_cents,'MXN'))}</strong>`:''}</div>
              <p class="dq-time">${_esc(quote?[item.reference_code,item.valid_until].filter(Boolean).join(' · '):_fmtDateShort(item.at))}</p>
              <div class="dq-actions"><button type="button" onclick="Directory.open('${kind}',${cid},${quote?3:0})">${quote?(isEs?'Ver cotizaciones':'Review quotes'):(isEs?'Abrir perfil':'Open profile')}</button>
              ${!quote && hasModule('COMMERCE')?`<button type="button" onclick="Directory.open('${kind}',${cid},'draft')">${isEs?'Preparar mensaje':'Draft message'}</button>`:''}
              ${canSell?`<button type="button" onclick="NuraSales.start(${Number(item.entity_id)})">${isEs?'Registrar venta':'Register sale'}</button>`:''}</div>
            </article>`;
        }
        if (item.entity_type === 'sale') {
            if (!hasModule('COMMERCE')) return '';
            const id=Number(item.entity_id), cid=Number(item.customer_id);
            const amount=(item.amount_cents/100).toLocaleString(isEs?'es-MX':'en-US',{style:'currency',currency:'MXN'});
            return `<article class="fintech-card dq-task">
                <div class="dq-name"><button type="button" onclick="Directory.open('customer',${cid})">${_esc(item.client_name)}</button>
                <strong>${_esc(amount)} MXN</strong></div>
                <p>${isEs?'Venta':'Sale'} · ${_esc(item.reference_code)} · ${Number(item.installment_count)} ${isEs?'cuota':'installment'}${item.installment_count===1?'':'s'}</p>
                <p class="dq-time">${isEs?'Primer vencimiento pendiente':'First outstanding due date'} · ${_esc(item.due_date.split('-').reverse().join('/'))}</p>
                <div class="dq-actions"><button type="button" onclick="NuraSales.list(${id})">${isEs?'Ver venta':'View sale'}</button>
                ${NuraSales.canCollect()?`<button type="button" onclick="NuraSales.collect(${id},${cid})">${isEs?'Registrar abono':'Record payment'}</button>`:''}</div>
            </article>`;
        }
        if (item.entity_type === 'estate') {
            const status = item.inactive_owner ? (isEs?'Reasignar':'Reassign') :
                item.overdue ? (isEs?'Atrasado':'Overdue') : item.next_action_at ?
                    (isEs?'Programado':'Scheduled') : (isEs?'Sin próxima acción':'No next step');
            const when = item.next_action_at ? _fmtDateShort(item.next_action_at) : '';
            return `<article class="fintech-card p-4 space-y-2">
                <p class="text-xs font-semibold text-slate-600">${isEs?'Seguimiento inmobiliario':'Property follow-up'} · ${_esc(item.reference_code)} · ${_esc(status)}</p>
                <h3 class="font-bold text-slate-900">${_esc(item.client_name)} · ${_esc(item.title)}</h3>
                <p class="text-sm break-words">${_esc(item.last_note || (isEs?'Definir seguimiento':'Plan follow-up'))}</p>
                <p class="text-xs text-slate-600">${_esc([item.owner_name,when].filter(Boolean).join(' · '))}</p>
                <button type="button" class="nura-btn-secondary w-full min-h-[44px]" onclick="NuraEstate.fromQueue(${Number(item.unit_id)},${Number(item.entity_id)})">${isEs?'Abrir oportunidad':'Open opportunity'}</button>
            </article>`;
        }
        const label = {
            lead: isEs ? 'Seguimiento' : 'Follow-up', deal: isEs ? 'Cotización' : 'Quote',
            customer: isEs ? 'Cliente' : 'Client', loan: isEs ? 'Pago pendiente' : 'Payment due',
            broker_case: isEs ? 'Expediente' : 'Case',
        }[item.entity_type] || (isEs ? 'Seguimiento' : 'Follow-up');
        const overdue = item.urgency_label === 'Atrasado';
        const urgency = overdue ? (isEs ? 'Atrasado' : 'Overdue') :
            item.urgency_label === 'Vence hoy' ? (isEs ? 'Hoy' : 'Today') : item.urgency_label;
        const amountStr = _fmtAmount(item.amount_cents, item.currency);
        const noteText = (item.last_note && String(item.last_note).trim())
            ? String(item.last_note).trim()
            : (isEs ? 'Sin nota previa registrada.' : 'No previous note recorded.');

        const dateLabel = item.due_date
            ? `${isEs ? 'Vence:' : 'Due:'} ${_esc(item.due_date)}`
            : (item.next_action_at
                ? `${isEs ? 'Seguimiento:' : 'Follow-up:'} ${_esc(_fmtDateShort(item.next_action_at))}`
                : `${isEs ? 'Último contacto:' : 'Last contact:'} ${_esc(_fmtDateShort(item.last_contact_at))}`);

        const canAct = !(
            typeof currentUser !== 'undefined' &&
            currentUser &&
            currentUser.role === 'OPERATIONS_OFFICER' &&
            (item.entity_type === 'lead' || item.entity_type === 'broker_case' || item.entity_type === 'deal')
        );

        const waBtnLabel = item.phone ? 'WhatsApp' : (isEs ? 'Preparar mensaje' : 'Prepare message');
        const resBtnLabel = isEs ? 'Registrar resultado' : 'Log Result';
        const activity = item.activity_type === 'MEETING' ? (isEs ? 'Cita' : 'Meeting')
            : item.activity_type === 'CALL' ? (isEs ? 'Llamada' : 'Call') : '';
        const title = String(item.entity_type === 'lead' && typeof tEnum === 'function'
            ? tEnum(item.title || '') : item.title || '').trim();
        const subject = title.replace(/^(cotización|quote)\s*·\s*/i, '');
        const task = [activity || label, subject && !/^general$/i.test(subject) ? subject : '']
            .filter(Boolean).join(' · ');
        const phone = item.phone ? (typeof renderPhoneLink === 'function'
            ? renderPhoneLink(item.phone) : _esc(item.phone)) : (isEs ? 'Sin teléfono registrado' : 'No phone on file');
        const info = [item.reference_code, item.entity_type === 'lead' && item.cadence_step > 0
            ? _cadenceLabel(item.cadence_step, isEs) : ''].filter(Boolean).join(' · ');

        return `
            <article class="fintech-card dq-task">
                <div class="dq-name">
                    <h4>${['customer','lead'].includes(item.entity_type)
                        ? `<button type="button" onclick="Directory.open('${item.entity_type}',${Number(item.entity_id)})">${_esc(item.client_name)}</button>`
                        : _esc(item.client_name)}</h4>
                    ${amountStr ? `<strong>${_esc(amountStr)}</strong>` : ''}
                </div>
                <p>${_esc(task)}</p>
                <p class="dq-time${overdue ? ' dq-late' : ''}">${urgency && blockType === 'collections' ? _esc(urgency) + ' · ' : ''}${dateLabel}</p>
                    ${item.entity_type === 'loan' && item.installment_count > 1 ? `
                        <p class="text-xs text-slate-600">${isEs
                            ? 'El total agrupa varias cuotas. WhatsApp recuerda la primera pendiente por'
                            : 'Total includes multiple installments. WhatsApp reminds about the first outstanding payment of'}
                            <strong>${_esc(_fmtAmount(item.first_installment_cents, item.currency))}</strong>.
                        </p>` : ''}
                ${canAct ? `
                <div class="dq-actions">
                    ${bookingButton(item)}
                    <button type="button" class="dq-message" onclick="triggerDailyQueueNudge('${_esc(item.entity_type)}', ${Number(item.entity_id)}, this)">${waBtnLabel}</button>
                </div>` : ''}
                <div class="dq-footer">
                    ${canAct ? `<button type="button" onclick="openDailyQueueResultModal('${_esc(item.entity_type)}', ${Number(item.entity_id)})">${resBtnLabel}</button>` : ''}
                    <details class="dq-more">
                        <summary>${isEs ? 'Detalles' : 'Details'}</summary>
                        <div class="dq-info">
                            <p>${phone}</p>
                            ${info ? `<p>${_esc(info)}</p>` : ''}
                            ${blockType === 'cooling' && urgency ? `<p>${_esc(urgency)}</p>` : ''}
                            <p>${_esc(noteText)}</p>
                        </div>
                        ${canAct && item.entity_type === 'deal' ? `
                    <div class="grid grid-cols-3 gap-1.5" data-dq-deal-quick-actions="${Number(item.entity_id)}">
                        <button type="button" onclick="quickRescheduleDealDays(${Number(item.entity_id)}, 3, this)" class="py-1.5 px-1.5 sm:px-2 rounded-lg bg-slate-50 hover:bg-slate-100 text-slate-700 border border-slate-200 text-[11px] font-semibold whitespace-nowrap transition">
                            ${isEs ? 'Reagendar +3d' : '+3d Follow-up'}
                        </button>
                        <button type="button" onclick="quickCloseDeal(${Number(item.entity_id)}, 'closed_won', this)" class="py-1.5 px-1.5 sm:px-2 rounded-lg bg-emerald-50 hover:bg-emerald-100 text-emerald-800 border border-emerald-200 text-[11px] font-semibold whitespace-nowrap transition">
                            ${isEs ? '✓ Aceptada' : '✓ Accepted'}
                        </button>
                        <button type="button" onclick="quickCloseDeal(${Number(item.entity_id)}, 'closed_lost', this)" class="py-1.5 px-1.5 sm:px-2 rounded-lg bg-red-50/70 hover:bg-red-100 text-red-700 border border-red-200 text-[11px] font-semibold whitespace-nowrap transition">
                            ${isEs ? '✕ Rechazada' : '✕ Declined'}
                        </button>
                    </div>` : ''}
                    </details>
                </div>
            </article>
        `;
    }

    function _renderList(containerId, items, blockType, emptyTitle, emptySubtitle, emptyActionHtml = '') {
        const el = document.getElementById(containerId);
        if (!el) return;
        if (!Array.isArray(items) || items.length === 0) {
            el.innerHTML = `
                <div class="fintech-card p-6 bg-white text-center space-y-2">
                    <div class="space-y-1">
                        <p class="text-xs font-bold text-slate-700">${_esc(emptyTitle)}</p>
                        <p class="text-[11px] text-slate-400">${_esc(emptySubtitle)}</p>
                    </div>
                    ${emptyActionHtml ? `<div class="pt-1">${emptyActionHtml}</div>` : ''}
                </div>
            `;
            return;
        }
        const cards = rows => {
            const groups = new Map();
            for (const item of rows) {
                const key = item.customer_id ? 'customer:'+item.customer_id : item.lead_id ?
                    'lead:'+item.lead_id : item.entity_type+':'+item.entity_id;
                if (!groups.has(key)) groups.set(key,[]);
                groups.get(key).push(item);
            }
            return [...groups.values()].map(group=>{
                const html = group.map(item=>_renderCard(item,blockType)).join('');
                return group.length===1 ? html : '<div class="dq-group">'+html+'</div>';
            }).join('');
        };
        if (blockType !== 'due') { el.innerHTML = cards(items); return; }
        const late = i => i.urgency_label === 'Atrasado' || i.overdue;
        const group = (rows, title) => rows.length
            ? `<h3 class="text-sm font-bold text-slate-700">${title} · ${rows.length}</h3>` + cards(rows) : '';
        el.innerHTML = group(items.filter(late), _isEs() ? 'Atrasados' : 'Overdue') +
            group(items.filter(i => !late(i)), _isEs() ? 'Para hoy' : 'For today');
    }

    function renderPriorities(data, groups) {
        const filters=document.getElementById('dq-filters');
        const grid=document.getElementById('dq-blocks-grid');
        const list=document.getElementById('dq-ranked');
        const lookup=new Map();
        for (const [group,items] of Object.entries(groups)) {
            for (const item of items) lookup.set(item.entity_type+':'+item.entity_id,{group,item});
        }
        const rows=data.priorities.filter(p=>lookup.has(p.key)).map(p=>({...p,...lookup.get(p.key)}));
        if (!rows.length) return false;
        grid.hidden=true;
        list.hidden=false;
        for (const id of ['dq-due-today-list','dq-cooling-down-list','dq-collections-due-list'])
            document.getElementById(id).replaceChildren();
        const labels=_isEs()?{all:'Prioridades',due:'Citas y seguimientos',quotes:'Cotizaciones',recover:'Retomar contacto',collections:'Cobranza',cooling:'Sin contacto'}:
            {all:'Priorities',due:'Follow-ups',quotes:'Quotes',recover:'Reconnect',collections:'Collections',cooling:'Inactive'};
        const match=(r,key)=>key==='all'||(r.segment||r.group)===key;
        for (const r of rows) {
            if (!r.segment && r.group==='suggestion') r.segment=['expiry','accepted'].includes(r.item.entity_type)?'quotes':'recover';
        }
        const id=r=>r.key+'@'+r.at;
        if (!rows.some(r=>match(r,dqState.filter))) dqState.filter='all';
        const draw=()=>{
            for (const b of filters.children) b.setAttribute('aria-pressed',String(b.dataset.filter===dqState.filter));
            const shown=rows.filter(r=>match(r,dqState.filter))
                .sort((a,b)=>Number(deferred.has(id(a)))-Number(deferred.has(id(b))));
            list.innerHTML=shown.map((r,i)=>{
                const delayed=deferred.has(id(r));
                const label=delayed?(_isEs()?'Restaurar':'Restore'):(_isEs()?'Dejar para después':'Move to end');
                return `<section class="dq-ranked-row">
                    <div class="dq-why"><span>${_esc(priorityReason(r.reason))}${r.expires_soon?_esc((_isEs()?' · Vence ':' · Expires ')+r.expires_soon):''}${r.reason==='return' && data.reminders?' · '+Number(data.reminders.return_days)+(_isEs()?' días o más':' days or more'):''}</span>
                    <button type="button" data-defer="${i}" aria-pressed="${delayed}">${label}</button></div>
                    ${_renderCard(r.item,r.group)}</section>`;
            }).join('');
            list.onclick=e=>{
                const btn=e.target.closest('[data-defer]');
                if (!btn) return;
                const key=id(shown[Number(btn.dataset.defer)]);
                if (deferred.has(key)) deferred.delete(key); else deferred.add(key);
                draw();
                list.querySelector('[data-defer]')?.focus({preventScroll:true});
            };
        };
        filters.replaceChildren();
        for (const [key,label] of Object.entries(labels)) {
            const count=rows.filter(r=>match(r,key)).length;
            if (!count) continue;
            const b=document.createElement('button');
            b.type='button';
            b.dataset.filter=key;
            b.textContent=label+' · '+count;
            b.onclick=()=>{dqState.filter=key;draw();};
            filters.append(b);
        }
        draw();
        return true;
    }

    function drawRules(rules) {
        const panel=document.getElementById('dq-rules');
        panel.replaceChildren();
        panel.hidden=!rules || currentUser?.role!=='OWNER_ADMIN';
        if (panel.hidden) return;
        const tr=(es,en)=>_isEs()?es:en;
        const fields=[
            ['expiry_days',0,30,tr('Días de aviso antes de vencer una cotización','Days before quote expiry')],
            ['visit_days',1,30,tr('Días para mostrar visitas sin seguimiento','Days to show visits without follow-up')],
            ['return_days',30,365,tr('Días sin compra para sugerir contacto','Days without a purchase before outreach')]
        ];
        panel.innerHTML='<details><summary>'+tr('Ajustar seguimientos','Follow-up settings')+'</summary><form>'+
            fields.map(([key,min,max,label])=>'<label>'+label+' ('+min+'–'+max+')<input type="number" required min="'+
                min+'" max="'+max+'" name="'+key+'" value="'+Number(rules[key])+'"></label>').join('')+
            '<p>'+tr('Se aplica a todo el equipo. Las sugerencias de regreso se muestran durante 90 días. No se envían mensajes.',
                'Applies to the team. Return suggestions appear for 90 days. No messages are sent.')+'</p>'+
            '<button type="submit">'+tr('Guardar plazos','Save settings')+'</button><span role="alert"></span></form></details>';
        const form=panel.querySelector('form');
        form.onsubmit=async event=>{
            event.preventDefault();
            const save=form.querySelector('button'), error=form.querySelector('[role=alert]');
            if (save.disabled || !form.isConnected) return;
            const payload={revision:rules.revision};
            for (const [key] of fields) payload[key]=form.elements[key].valueAsNumber;
            save.disabled=true;
            error.textContent='';
            try {
                const res=await fetch('/api/daily-queue/reminders',{method:'POST',credentials:'same-origin',
                    headers:{'X-CSRF-Token':getCookie('csrf_token'),'Content-Type':'application/json'},
                    body:JSON.stringify(payload)});
                if (!form.isConnected) return;
                if (!res.ok) {
                    error.textContent=res.status===409?tr('Otra persona cambió los plazos. Actualiza Tu Día.',
                        'Settings changed. Refresh My Day.'):tr('No se pudo guardar.','Could not save.');
                    return;
                }
                NuraUI.toast(tr('Plazos guardados','Settings saved'),{type:'success'});
                await loadDailyQueue();
            } catch {
                error.textContent=tr('Actualiza para comprobar los plazos.','Refresh to check the settings.');
            } finally {save.disabled=false;}
        };
    }

    function renderDailyQueue(data) {
        if (!data || typeof data !== 'object') return;
        const isEs = _isEs();
        dqState.itemsByKey.clear();

        const dueToday = Array.isArray(data.due_today) ? data.due_today : [];
        const dueKeys = new Set(dueToday.map(i => i.entity_type + ':' + i.entity_id));
        const coolingDown = (data.cooling_down || []).filter(i => !dueKeys.has(i.entity_type + ':' + i.entity_id));
        const collectionRows = Array.isArray(data.collections_due) ? data.collections_due : [];
        const enabledModules = Array.isArray(data.enabled_modules) ? data.enabled_modules : [];
        const hasLending = enabledModules.includes('LENDING');
        const hasCommerce = enabledModules.includes('COMMERCE');
        drawRules(hasCommerce && data.reminders);
        const collectionsDue = collectionRows.filter(r=>r.entity_type==='sale'?hasCommerce:hasLending);
        const canWrite = Boolean(
            typeof currentUser !== 'undefined' &&
            currentUser &&
            ['OWNER_ADMIN', 'SALES_AGENT', 'CREDIT_ADVISOR'].includes(currentUser.role)
        );
        const create = document.getElementById('dq-mobile-create');
        if (create) create.hidden = !canWrite;
        const dueEmptyAction = canWrite && hasCommerce && typeof openCommerceQuoteModal === 'function'
            ? `<button type="button" onclick="openCommerceQuoteModal()" class="btn-primary sm:hidden py-2 px-4 rounded-xl text-xs shadow-sm">+ ${isEs ? 'Nueva cotización' : 'New quote'}</button>`
            : '';

        const setCount = (id, val) => {
            const node = document.getElementById(id);
            if (node) node.innerText = String(val);
        };
        setCount('dq-count-due', dueToday.length);
        setCount('dq-count-cooling', coolingDown.length);
        setCount('dq-count-collections', collectionsDue.length);
        setCount('dq-badge-due', dueToday.length);
        setCount('dq-badge-cooling', coolingDown.length);
        setCount('dq-badge-collections', collectionsDue.length);

        const suggestions=(data.suggestions||[]).filter(r=>r.entity_type==='missed'||hasCommerce);
        const totalActionable = suggestions.length + dueToday.length + coolingDown.length + (hasLending || hasCommerce ? collectionsDue.length : 0);
        const sideBadge = document.getElementById('side-badge-daily-queue');
        if (sideBadge) {
            sideBadge.innerText = String(totalActionable);
            sideBadge.classList.toggle('hidden', totalActionable === 0);
        }

        const ranked=document.getElementById('dq-ranked');
        ranked.replaceChildren();
        ranked.onclick=null;
        ranked.hidden=true;
        document.getElementById('dq-blocks-grid').hidden=false;
        if (data.brief) window.NuraHome?.showBrief?.(data.brief);
        if (data.priorities?.length && renderPriorities(data,{
            due:dueToday,collections:collectionsDue,cooling:coolingDown,suggestion:suggestions
        })) return;
        const filters = document.getElementById('dq-filters');
        const sections = [
            ['due','dq-due-today-list',dueToday.length,isEs?'Seguimientos y citas':'Follow-ups and appointments'],
            ['collections','dq-collections-due-list',collectionsDue.length,isEs?'Cobranza':'Collections'],
            ['cooling','dq-cooling-down-list',coolingDown.length,isEs?'Sin contacto en 72 h':'No contact in 72h']
        ];
        const apply = value => {
            dqState.filter = value;
            for (const [key,id,count] of sections) {
                const section = document.getElementById(id).parentElement;
                section.hidden = value==='all' ? !count && (totalActionable>0 || key!=='due') : key!==value;
            }
            for (const button of filters.children)
                button.setAttribute('aria-pressed',String(button.dataset.filter===value));
        };
        filters.replaceChildren();
        for (const [key,,count,label] of [['all',null,totalActionable,isEs?'Todos':'All'],...sections]) {
            if (!count && key!=='all') continue;
            const button = document.createElement('button');
            button.type='button';
            button.dataset.filter=key;
            button.textContent=label+' · '+count;
            button.onclick=()=>apply(key);
            filters.append(button);
        }
        apply(sections.some(([key,,n])=>key===dqState.filter && n)?dqState.filter:'all');

        _renderList(
            'dq-due-today-list',
            dueToday,
            'due',
            isEs ? 'Todo al día' : 'Nothing due today',
            isEs ? 'Todos tus seguimientos, citas y cotizaciones están al día.' : 'All follow-ups, appointments, and quotes are up to date.',
            dueEmptyAction
        );
        _renderList(
            'dq-cooling-down-list',
            coolingDown,
            'cooling',
            isEs ? 'Sin pendientes por retomar' : 'No cooling-down leads (+72h)',
            isEs ? 'Aquí aparecerán los seguimientos sin actividad reciente.' : 'Great cadence: no opportunity exceeds 72h without contact.'
        );
        _renderList(
            'dq-collections-due-list',
            collectionsDue,
            'collections',
            isEs ? 'Sin cobranza próxima (48h)' : 'No upcoming collections (48h)',
            isEs ? 'No hay cuotas vencidas ni por vencer en las próximas 48 horas.' : 'No installments overdue or maturing within 48 hours.'
        );
    }

    let queueSession = 0;
    window.resetDailyQueue = () => {
        queueSession++;
        deferred.clear();
        drawRules(null);
        const ranked=document.getElementById('dq-ranked');
        ranked.onclick=null;
        ranked.replaceChildren();
        ranked.hidden=true;
        dqState.requestId++;
        dqState.lastPayload = null;
        dqState.filter='all';
        document.getElementById('dq-filters')?.replaceChildren();
        dqState.itemsByKey.clear();
        for(const id of ['dq-due-today-list','dq-cooling-down-list','dq-collections-due-list'])
            document.getElementById(id)?.replaceChildren();
        document.getElementById('side-badge-daily-queue')?.classList.add('hidden');
    };
    async function loadDailyQueue() {
        // A booking or role change can require fresh data while an older read is pending.
        const request = ++dqState.requestId;
        const errBox = document.getElementById('dq-error-box');
        if (errBox) errBox.classList.add('hidden');

        try {
            const res = await fetch('/api/daily-queue', { credentials: 'same-origin' });
            if (request !== dqState.requestId) return;
            if (res.status === 401) {
                if (typeof mostrarAuthView === 'function') mostrarAuthView();
                return;
            }
            if (!res.ok) {
                let msg = `HTTP ${res.status}`;
                try {
                    const errData = await res.json();
                    if (errData && errData.detail) msg = String(errData.detail);
                } catch (_) {}
                throw new Error(msg);
            }
            const data = await res.json();
            if (request !== dqState.requestId) return;
            dqState.lastPayload = data;
            renderDailyQueue(data);
        } catch (err) {
            if (request !== dqState.requestId) return;
            if (errBox) {
                errBox.innerText = (_isEs() ? 'No se pudo cargar Tu Día en NURA: ' : 'Could not load My Day in NURA: ') + (err.message || err);
                errBox.classList.remove('hidden');
            }
        }
    }

    async function triggerDailyQueueNudge(entityType, entityId, btnEl) {
        const key = `${entityType}:${entityId}`;
        const item = dqState.itemsByKey.get(key) || null;
        if (typeof openWhatsAppPrepareModal === 'function') {
            await openWhatsAppPrepareModal({
                mode: 'daily_queue',
                entityType,
                entityId: Number(entityId),
                item,
            });
            return;
        }
        // Fallback if shared WhatsApp modal is unavailable
        const isEs = _isEs();
        const prevText = btnEl ? btnEl.innerHTML : '';
        if (btnEl) {
            btnEl.disabled = true;
            btnEl.innerText = isEs ? 'Preparando...' : 'Preparing...';
        }
        try {
            const csrf = typeof getCookie === 'function' ? getCookie('csrf_token') : null;
            const headers = { 'Accept': 'application/json' };
            if (csrf) headers['X-CSRF-Token'] = csrf;

            const res = await fetch(`/api/daily-queue/${encodeURIComponent(entityType)}/${Number(entityId)}/nudge`, {
                method: 'POST',
                credentials: 'same-origin',
                headers,
            });
            if (res.status === 401) {
                if (typeof mostrarAuthView === 'function') mostrarAuthView();
                return;
            }
            const data = await res.json();
            if (!res.ok) {
                throw new Error(data?.detail || `HTTP ${res.status}`);
            }

            if (data.whatsapp_url) {
                window.open(data.whatsapp_url, '_blank', 'noopener,noreferrer');
            }
            await loadDailyQueue();
        } catch (err) {
            if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                NuraUI.toast(err.message || (isEs ? 'Error al generar mensaje' : 'Failed to generate nudge'), { type: 'error' });
            }
        } finally {
            if (btnEl) {
                btnEl.disabled = false;
                btnEl.innerHTML = prevText;
            }
        }
    }

    function _setDealQuickActionsDisabled(dealId, disabled) {
        const wrap = document.querySelector(`[data-dq-deal-quick-actions="${Number(dealId)}"]`);
        if (!wrap) return;
        wrap.querySelectorAll('button').forEach(b => {
            b.disabled = Boolean(disabled);
        });
    }

    function _buildCalendarOffsetLocalIso(baseIso, offsetDays) {
        return _localDateTimeValueFromOffsetDays(offsetDays, baseIso);
    }

    async function quickRescheduleDealDays(dealId, days, btnEl) {
        const numId = Number(dealId);
        if (!Number.isSafeInteger(numId) || numId <= 0 || dqState.busyDealIds.has(numId)) return;
        const isEs = _isEs();
        const item = dqState.itemsByKey.get(`deal:${numId}`) || null;
        const targetLocalIso = _buildCalendarOffsetLocalIso(item?.next_action_at || null, Number(days || 3));

        dqState.busyDealIds.add(numId);
        _setDealQuickActionsDisabled(numId, true);
        const prevTxt = btnEl ? btnEl.innerText : '';
        if (btnEl) btnEl.innerText = isEs ? 'Guardando...' : 'Saving...';

        try {
            const csrf = typeof getCookie === 'function' ? getCookie('csrf_token') : null;
            const headers = { 'Content-Type': 'application/json', 'Accept': 'application/json' };
            if (csrf) headers['X-CSRF-Token'] = csrf;

            const res = await fetch(`/api/daily-queue/deal/${numId}/result`, {
                method: 'POST',
                credentials: 'same-origin',
                headers,
                body: JSON.stringify({
                    note: isEs ? `Seguimiento reagendado +${days} días` : `Follow-up rescheduled +${days} days`,
                    channel: 'note',
                    stage: 'follow_up',
                    next_action_at: targetLocalIso,
                }),
            });
            if (res.status === 401) {
                if (typeof mostrarAuthView === 'function') mostrarAuthView();
                return;
            }
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                throw new Error(data?.detail || `HTTP ${res.status}`);
            }
            if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                NuraUI.toast(
                    isEs ? `Cotización ${data.quote_number || ''} reagendada +${days} días.` : `Quote ${data.quote_number || ''} rescheduled +${days} days.`,
                    { type: 'success' }
                );
            }
            await loadDailyQueue();
            if (typeof loadCommerceQuotes === 'function') loadCommerceQuotes();
            if (typeof loadDashboardSummary === 'function') loadDashboardSummary();
        } catch (err) {
            if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                NuraUI.toast(err.message || (isEs ? 'No se pudo reagendar.' : 'Could not reschedule.'), { type: 'error' });
            }
        } finally {
            dqState.busyDealIds.delete(numId);
            _setDealQuickActionsDisabled(numId, false);
            if (btnEl && document.body.contains(btnEl)) btnEl.innerText = prevTxt;
        }
    }

    async function quickCloseDeal(dealId, targetStatus, btnEl) {
        const numId = Number(dealId);
        if (!Number.isSafeInteger(numId) || numId <= 0 || dqState.busyDealIds.has(numId)) return;
        const isEs = _isEs();
        const isWon = targetStatus === 'closed_won';
        const item = dqState.itemsByKey.get(`deal:${numId}`) || null;

        if (isWon && !await confirmOutcome(true)) return;
        if (!isWon && typeof NuraUI !== 'undefined' && NuraUI.confirm) {
            const ok = await NuraUI.confirm({
                title: isEs ? 'Marcar cotización como Rechazada' : 'Mark Quote as Lost',
                message: isEs
                    ? `¿Confirmas marcar ${item?.reference_code || 'esta cotización'} (${item?.client_name || ''}) como Rechazada? Saldrá de Tu Día en NURA.`
                    : `Mark ${item?.reference_code || 'this quote'} (${item?.client_name || ''}) as Lost? It will leave My Day.`,
                confirmText: isEs ? 'Marcar Rechazada' : 'Mark Lost',
                cancelText: isEs ? 'Cancelar' : 'Cancel',
                variant: 'danger',
            });
            if (!ok) return;
        }

        dqState.busyDealIds.add(numId);
        _setDealQuickActionsDisabled(numId, true);
        const prevTxt = btnEl ? btnEl.innerText : '';
        if (btnEl) btnEl.innerText = isEs ? 'Cerrando...' : 'Closing...';

        try {
            const csrf = typeof getCookie === 'function' ? getCookie('csrf_token') : null;
            const headers = { 'Content-Type': 'application/json', 'Accept': 'application/json' };
            if (csrf) headers['X-CSRF-Token'] = csrf;

            const res = await fetch(`/api/daily-queue/deal/${numId}/result`, {
                method: 'POST',
                credentials: 'same-origin',
                headers,
                body: JSON.stringify({
                    note: isWon
                        ? (isEs ? 'Cotización marcada como Aceptada desde Tu Día' : 'Quote marked Won from My Day')
                        : (isEs ? 'Cotización marcada como Rechazada desde Tu Día' : 'Quote marked Lost from My Day'),
                    channel: 'note',
                    stage: targetStatus,
                    next_action_at: null,
                }),
            });
            if (res.status === 401) {
                if (typeof mostrarAuthView === 'function') mostrarAuthView();
                return;
            }
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                throw new Error(data?.detail || `HTTP ${res.status}`);
            }

            if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                NuraUI.toast(
                    isWon
                        ? (isEs ? `Cotización ${data.quote_number || ''} marcada como Aceptada.` : `Quote ${data.quote_number || ''} marked Won.`)
                        : (isEs ? `Cotización ${data.quote_number || ''} marcada como Rechazada.` : `Quote ${data.quote_number || ''} marked Lost.`),
                    { type: 'success' }
                );
            }
            await loadDailyQueue();
            if (typeof loadCommerceQuotes === 'function') loadCommerceQuotes();
            if (typeof loadDashboardSummary === 'function') loadDashboardSummary();
            if (typeof loadCrmCalendar === 'function') loadCrmCalendar();

            if (
                isWon &&
                data.contact_type === 'lead' &&
                data.lead_id &&
                data.lead_stage !== 'CONVERTED' &&
                typeof promptVoluntaryLeadConversion === 'function'
            ) {
                promptVoluntaryLeadConversion({
                    leadId: data.lead_id,
                    contactName: data.contact_name,
                    quoteNumber: data.quote_number,
                });
            } else if (isWon && NuraSales.canCollect()) {
                NuraSales.start(numId);
            }
        } catch (err) {
            if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                NuraUI.toast(err.message || (isEs ? 'No se pudo actualizar la cotización.' : 'Could not update quote.'), { type: 'error' });
            }
        } finally {
            dqState.busyDealIds.delete(numId);
            _setDealQuickActionsDisabled(numId, false);
            if (btnEl && document.body.contains(btnEl)) btnEl.innerText = prevTxt;
        }
    }

    function syncDailyQueueResultStageUI() {
        const entityType = document.getElementById('dq-res-entity-type')?.value || '';
        const leadFields = document.getElementById('dq-res-lead-fields');
        const customerFields = document.getElementById('dq-res-customer-fields');
        const dealFields = document.getElementById('dq-res-deal-fields');
        const stageSelect = document.getElementById('dq-res-stage');
        const nextWrap = document.getElementById('dq-res-next-action-wrap');
        const nextInput = document.getElementById('dq-res-next-action-at');
        const lostWrap = document.getElementById('dq-res-lost-reason-wrap');
        const dealStatusSelect = document.getElementById('dq-res-deal-status');
        const dealNextWrap = document.getElementById('dq-res-deal-next-wrap');
        const dealNextInput = document.getElementById('dq-res-deal-next-at');

        const isLead = entityType === 'lead';
        const isCustomer = entityType === 'customer';
        const isDeal = entityType === 'deal';
        if (leadFields) leadFields.classList.toggle('hidden', !isLead);
        if (customerFields) customerFields.classList.toggle('hidden', !isCustomer);
        if (dealFields) dealFields.classList.toggle('hidden', !isDeal);

        if (isLead) {
            const selectedStage = (stageSelect?.value || '').toUpperCase();
            const isClosingLost = selectedStage === 'LOST';
            if (nextWrap) nextWrap.classList.toggle('hidden', isClosingLost);
            if (lostWrap) lostWrap.classList.toggle('hidden', !isClosingLost);
            if (nextInput) nextInput.required = !isClosingLost;
            if (dealNextInput) dealNextInput.required = false;
            return;
        }

        if (nextInput) nextInput.required = false;

        if (isDeal) {
            const selDealStatus = (dealStatusSelect?.value || 'follow_up').toLowerCase();
            const isOpenDeal = selDealStatus === 'quoted' || selDealStatus === 'follow_up';
            if (dealNextWrap) dealNextWrap.classList.toggle('hidden', !isOpenDeal);
            if (dealNextInput) dealNextInput.required = isOpenDeal;
            return;
        }

        if (dealNextInput) dealNextInput.required = false;
    }

    function setDailyQueueNextActionPreset(days) {
        const entityType = document.getElementById('dq-res-entity-type')?.value || '';
        const targetId = entityType === 'customer'
            ? 'dq-res-cust-next-at'
            : (entityType === 'deal' ? 'dq-res-deal-next-at' : 'dq-res-next-action-at');
        const nextInput = document.getElementById(targetId);
        if (nextInput) {
            nextInput.value = _localDateTimeValueFromOffsetDays(days);
        }
    }

    function clearDailyQueueCustomerReschedule() {
        const nextInput = document.getElementById('dq-res-cust-next-at');
        if (nextInput) nextInput.value = '';
    }

    function openDailyQueueResultModal(entityType, entityId) {
        const key = `${entityType}:${entityId}`;
        const item = dqState.itemsByKey.get(key);
        const modal = document.getElementById('daily-queue-result-modal');
        if (!modal) return;

        document.getElementById('dq-res-error')?.classList.add('hidden');
        document.getElementById('dq-result-form')?.reset();
        document.getElementById('dq-res-entity-type').value = entityType;
        document.getElementById('dq-res-entity-id').value = String(entityId);
        document.getElementById('dq-res-current-stage').value = item?.stage_or_status || '';
        const interInput = document.getElementById('dq-res-interaction-id');
        if (interInput) interInput.value = item?.interaction_id ? String(item.interaction_id) : '';

        const channelEl = document.getElementById('dq-res-channel');
        if (channelEl && item?.activity_type) {
            channelEl.value = item.activity_type === 'MEETING' ? 'meeting' : 'call';
        }

        const targetLabel = document.getElementById('dq-res-target-label');
        if (targetLabel) {
            targetLabel.innerText = item
                ? `${item.client_name} · ${item.reference_code || item.title || ''}`
                : `${entityType} #${entityId}`;
        }

        if (entityType === 'lead') {
            setDailyQueueNextActionPreset(1);
        } else if (entityType === 'customer') {
            clearDailyQueueCustomerReschedule();
        } else if (entityType === 'deal') {
            const dealStatusEl = document.getElementById('dq-res-deal-status');
            if (dealStatusEl) {
                dealStatusEl.value = (item?.stage_or_status && ['quoted', 'follow_up', 'closed_won', 'closed_lost'].includes(item.stage_or_status))
                    ? item.stage_or_status
                    : 'follow_up';
            }
            setDailyQueueNextActionPreset(1);
        }
        configureResult(item);
        syncDailyQueueResultStageUI();
        modal.firstElementChild.scrollTop = 0;
        modal.classList.remove('hidden');
        modal.querySelector('#dq-options button, #dq-res-channel')?.focus({preventScroll:true});
    }

    function closeDailyQueueResultModal() {
        document.getElementById('daily-queue-result-modal')?.classList.add('hidden');
    }

    function confirmOutcome(won) {
        const es = _isEs();
        return NuraUI.confirm({
            title: won ? (es ? '¿El cliente aceptó la cotización?' : 'Did the customer accept the quote?')
                : (es ? '¿Cerrar este seguimiento?' : 'Close this follow-up?'),
            message: won ? (es ? 'La cotización quedará ganada. El cobro se registra por separado.' : 'The quote will be won. Payment is recorded separately.')
                : (es ? 'Dejará de aparecer en Tu Día.' : 'This will remove it from My Day.'),
            variant: won ? 'primary' : 'danger',
        });
    }

    async function handleDailyQueueResultSubmit(e) {
        e.preventDefault();
        const isEs = _isEs();
        const errBox = document.getElementById('dq-res-error');
        const submitBtn = document.getElementById('dq-res-submit-btn');
        if (errBox) errBox.classList.add('hidden');

        const entityType = document.getElementById('dq-res-entity-type').value;
        const entityId = Number(document.getElementById('dq-res-entity-id').value);
        const note = (document.getElementById('dq-res-note').value || '').trim();
        const channel = document.getElementById('dq-res-channel').value || 'note';

        const body = { note, channel };
        if (entityType === 'lead') {
            const stageVal = (document.getElementById('dq-res-stage')?.value || '').trim();
            const currentStage = document.getElementById('dq-res-current-stage').value;
            const retry = stageVal === 'CONTACT_ATTEMPTED' && !['NEW','CONTACT_ATTEMPTED'].includes(currentStage);
            if (stageVal && !retry) body.stage = stageVal;
            if (stageVal !== 'LOST') {
                const nextAtVal = (document.getElementById('dq-res-next-action-at')?.value || '').trim();
                body.next_action_at = nextAtVal || null;
                const nextNoteVal = (document.getElementById('dq-res-next-action-note')?.value || '').trim();
                if (nextNoteVal) body.next_action_note = nextNoteVal;
            } else {
                const lostReasonVal = (document.getElementById('dq-res-lost-reason')?.value || '').trim();
                if (lostReasonVal) body.lost_reason = lostReasonVal;
            }
        } else if (entityType === 'customer') {
            const interIdVal = Number(document.getElementById('dq-res-interaction-id')?.value);
            if (Number.isSafeInteger(interIdVal) && interIdVal > 0) {
                body.interaction_id = interIdVal;
            }
            const custNextAt = (document.getElementById('dq-res-cust-next-at')?.value || '').trim();
            if (custNextAt) {
                body.next_action_at = custNextAt;
            }
        } else if (entityType === 'deal') {
            const dealStatus = (document.getElementById('dq-res-deal-status')?.value || '').trim();
            if (dealStatus) body.stage = dealStatus;
            const isOpenDeal = dealStatus === 'quoted' || dealStatus === 'follow_up';
            const dealNextAt = (document.getElementById('dq-res-deal-next-at')?.value || '').trim();
            body.next_action_at = isOpenDeal ? (dealNextAt || null) : null;
        }

        const _runSubmit = async () => {
            try {
                const csrf = typeof getCookie === 'function' ? getCookie('csrf_token') : null;
                const headers = { 'Content-Type': 'application/json', 'Accept': 'application/json' };
                if (csrf) headers['X-CSRF-Token'] = csrf;

                if (['LOST','closed_lost','closed_won'].includes(body.stage) &&
                    !await confirmOutcome(body.stage === 'closed_won')) return;
                const res = await fetch(`/api/daily-queue/${encodeURIComponent(entityType)}/${entityId}/result`, {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers,
                    body: JSON.stringify(body),
                });
                if (res.status === 401) {
                    closeDailyQueueResultModal();
                    if (typeof mostrarAuthView === 'function') mostrarAuthView();
                    return;
                }
                const data = await res.json();
                if (!res.ok) {
                    throw new Error(data?.detail || `HTTP ${res.status}`);
                }

                closeDailyQueueResultModal();
                if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                    NuraUI.toast(
                        isEs ? 'Resultado de seguimiento registrado.' : 'Follow-up result saved.',
                        { type: 'success' }
                    );
                }
                await loadDailyQueue();
                if (typeof loadCrmCalendar === 'function') loadCrmCalendar();
                if (typeof loadDashboardSummary === 'function') loadDashboardSummary();
                if (entityType === 'deal' && typeof loadCommerceQuotes === 'function') loadCommerceQuotes();
                if (
                    entityType === 'deal' &&
                    data.stage === 'closed_won' &&
                    data.contact_type === 'lead' &&
                    data.lead_id &&
                    data.lead_stage !== 'CONVERTED' &&
                    typeof promptVoluntaryLeadConversion === 'function'
                ) {
                    promptVoluntaryLeadConversion({
                        leadId: data.lead_id,
                        contactName: data.contact_name,
                        quoteNumber: data.quote_number,
                    });
                } else if (entityType === 'deal' && data.stage === 'closed_won' && NuraSales.canCollect()) {
                    NuraSales.start(entityId);
                }
            } catch (err) {
                if (errBox) {
                    errBox.innerText = err.message || (isEs ? 'No se pudo guardar el resultado.' : 'Could not save result.');
                    errBox.classList.remove('hidden');
                }
            }
        };

        if (typeof NuraUI !== 'undefined' && typeof NuraUI.withButtonLoading === 'function') {
            await NuraUI.withButtonLoading(submitBtn, isEs ? 'Guardando...' : 'Saving...', _runSubmit);
        } else {
            await _runSubmit();
        }
    }

    function rerenderDailyQueueOnLangChange() {
        if (dqState.lastPayload) {
            renderDailyQueue(dqState.lastPayload);
        }
    }

    window.loadDailyQueue = loadDailyQueue;
    window.triggerDailyQueueNudge = triggerDailyQueueNudge;
    window.quickRescheduleDealDays = quickRescheduleDealDays;
    window.quickCloseDeal = quickCloseDeal;
    window.openDailyQueueResultModal = openDailyQueueResultModal;
    window.closeDailyQueueResultModal = closeDailyQueueResultModal;
    window.handleDailyQueueResultSubmit = handleDailyQueueResultSubmit;
    window.syncDailyQueueResultStageUI = syncDailyQueueResultStageUI;
    window.setDailyQueueNextActionPreset = setDailyQueueNextActionPreset;
    window.clearDailyQueueCustomerReschedule = clearDailyQueueCustomerReschedule;
    window.rerenderDailyQueueOnLangChange = rerenderDailyQueueOnLangChange;
})();
