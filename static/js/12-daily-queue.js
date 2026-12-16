/* =========================================================================
   12. CORE TRANSVERSAL ACTIVE FOLLOW-UP ("TU DIA EN NURA")
   Strictly calls CORE /api/daily-queue* endpoints. Zero direct calls to
   /api/loans/* or /api/broker/*.
   ========================================================================= */
(function () {
    'use strict';

    const dqState = {
        loading: false,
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
        if (typeof formatDateTimeShort === 'function') return formatDateTimeShort(isoStr);
        return String(isoStr).slice(0, 16).replace('T', ' ');
    }

    function _moduleBadgeClass(mod) {
        if (mod === 'LENDING') return 'bg-emerald-50 text-emerald-700 border-emerald-200';
        if (mod === 'BROKER') return 'bg-indigo-50 text-indigo-700 border-indigo-200';
        if (mod === 'COMMERCE') return 'bg-amber-50 text-amber-800 border-amber-200';
        return 'bg-blue-50 text-blue-700 border-blue-200';
    }

    function _cadenceLabel(step, isEs) {
        const s = Number(step || 0);
        if (s === 1) return isEs ? 'Cadencia: Día 1 (1/3)' : 'Cadence: Day 1 (1/3)';
        if (s === 2) return isEs ? 'Cadencia: Día 3 (2/3)' : 'Cadence: Day 3 (2/3)';
        if (s >= 3) return isEs ? 'Cadencia: Día 7 (3/3)' : 'Cadence: Day 7 (3/3)';
        return isEs ? 'Sin iniciar (0/3)' : 'Not started (0/3)';
    }

    function _localDateTimeValueFromOffsetDays(days) {
        const d = new Date(Date.now() + Number(days) * 24 * 60 * 60 * 1000);
        const pad = n => String(n).padStart(2, '0');
        return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    }

    function _renderCard(item, blockType) {
        const isEs = _isEs();
        const key = `${item.entity_type}:${item.entity_id}`;
        dqState.itemsByKey.set(key, item);

        if (item.entity_type === 'estate') {
            const status = item.inactive_owner ? (isEs?'Reasignar':'Reassign') :
                item.overdue ? (isEs?'Atrasado':'Overdue') : item.next_action_at ?
                    (isEs?'Programado':'Scheduled') : (isEs?'Sin próxima acción':'No next step');
            const when = item.next_action_at ? new Date(item.next_action_at).toLocaleString(NuraI18n.getLocale(), {dateStyle:'medium', timeStyle:'short'}) : '';
            return `<article class="fintech-card p-4 space-y-2">
                <p class="text-xs font-semibold text-slate-600">${_esc(item.reference_code)} · ${_esc(status)}</p>
                <h3 class="font-bold text-slate-900">${_esc(item.client_name)} · ${_esc(item.title)}</h3>
                <p class="text-sm break-words">${_esc(item.last_note || (isEs?'Definir seguimiento':'Plan follow-up'))}</p>
                <p class="text-xs text-slate-600">${_esc([item.owner_name,when].filter(Boolean).join(' · '))}</p>
                <button type="button" class="nura-btn-secondary w-full min-h-[44px]" onclick="NuraEstate.fromQueue(${Number(item.unit_id)},${Number(item.entity_id)})">${isEs?'Abrir oportunidad':'Open opportunity'}</button>
            </article>`;
        }
        const modBadge = _moduleBadgeClass(item.source_module);
        const amountStr = _fmtAmount(item.amount_cents, item.currency);
        const noteText = (item.last_note && String(item.last_note).trim())
            ? String(item.last_note).trim()
            : (isEs ? 'Sin nota previa registrada.' : 'No previous note recorded.');

        const dateLabel = item.due_date
            ? `${isEs ? 'Vence:' : 'Due:'} ${_esc(item.due_date)}`
            : (item.next_action_at
                ? `${isEs ? 'Acción:' : 'Action:'} ${_esc(_fmtDateShort(item.next_action_at))}`
                : `${isEs ? 'Último contacto:' : 'Last contact:'} ${_esc(_fmtDateShort(item.last_contact_at))}`);

        const urgencyClass = blockType === 'collections'
            ? 'bg-red-50 text-red-700 border-red-200'
            : (blockType === 'cooling'
                ? 'bg-amber-50 text-amber-800 border-amber-200'
                : 'bg-slate-100 text-slate-700 border-slate-200');

        const canAct = !(
            typeof currentUser !== 'undefined' &&
            currentUser &&
            currentUser.role === 'OPERATIONS_OFFICER' &&
            (item.entity_type === 'lead' || item.entity_type === 'broker_case' || item.entity_type === 'deal')
        );

        const waBtnLabel = isEs ? 'Preparar WhatsApp' : 'Prepare WhatsApp';
        const resBtnLabel = isEs ? 'Registrar resultado' : 'Log Result';
        const noPhoneHint = !item.phone
            ? `<span class="text-[10px] text-amber-700 font-semibold">${isEs ? 'Sin teléfono registrado' : 'No phone on file'}</span>`
            : '';
        const phoneLinkHtml = item.phone
            ? `<span class="inline-flex items-center gap-1 text-slate-600 font-medium">📞 ${typeof renderPhoneLink === 'function' ? renderPhoneLink(item.phone) : _esc(item.phone)}</span>`
            : '';

        const contactBadge = item.contact_type === 'customer'
            ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full border bg-violet-50 text-violet-700 border-violet-200">${isEs ? 'Cliente' : 'Client'}</span>`
            : (item.contact_type === 'lead'
                ? `<span class="text-[10px] font-semibold px-2 py-0.5 rounded-full border bg-slate-50 text-slate-600 border-slate-200">${isEs ? 'Prospecto' : 'Lead'}</span>`
                : '');

        const activityBadge = item.activity_type === 'MEETING'
            ? `<span class="text-[10px] font-semibold px-2 py-0.5 rounded-full border bg-emerald-50 text-emerald-700 border-emerald-200">🤝 ${isEs ? 'Cita' : 'Meeting'}</span>`
            : (item.activity_type === 'CALL'
                ? `<span class="text-[10px] font-semibold px-2 py-0.5 rounded-full border bg-sky-50 text-sky-700 border-sky-200">📞 ${isEs ? 'Llamada' : 'Call'}</span>`
                : '');

        return `
            <article class="fintech-card p-4 bg-white flex flex-col justify-between gap-3 border border-slate-200/90 hover:border-brand-600/40 transition">
                <div class="space-y-2">
                    <div class="flex items-start justify-between gap-2">
                        <div class="min-w-0">
                            <div class="flex items-center gap-1.5 flex-wrap">
                                <span class="text-[10px] font-extrabold px-2 py-0.5 rounded-full border ${modBadge}">${_esc(item.source_module)}</span>
                                ${contactBadge}
                                ${activityBadge}
                                ${item.reference_code ? `<span class="font-mono text-[10px] font-bold text-slate-500">${_esc(item.reference_code)}</span>` : ''}
                                ${item.urgency_label ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-full border ${urgencyClass}">${_esc(item.urgency_label)}</span>` : ''}
                            </div>
                            <h4 class="text-sm font-bold text-slate-900 mt-1.5 truncate">${_esc(item.client_name)}</h4>
                            <p class="text-xs text-slate-600 truncate">${_esc(item.entity_type === 'lead' && typeof tEnum === 'function' ? tEnum(item.title) : (item.title || ''))}</p>
                        </div>
                        ${amountStr ? `<div class="text-right shrink-0"><p class="text-xs font-extrabold font-mono text-slate-900">${_esc(amountStr)}</p></div>` : ''}
                    </div>

                    ${item.entity_type === 'loan' && item.installment_count > 1 ? `
                        <p class="text-xs text-slate-600">${isEs
                            ? 'El total agrupa varias cuotas. WhatsApp recuerda la primera pendiente por'
                            : 'Total includes multiple installments. WhatsApp reminds about the first outstanding payment of'}
                            <strong>${_esc(_fmtAmount(item.first_installment_cents, item.currency))}</strong>.
                        </p>` : ''}
                    <div class="bg-slate-50 border border-slate-100 rounded-xl px-3 py-2">
                        <p class="text-xs text-slate-600 line-clamp-2 leading-relaxed">${_esc(noteText)}</p>
                    </div>

                    <div class="flex items-center justify-between gap-2 text-[11px] text-slate-500 flex-wrap">
                        <span>${dateLabel}</span>
                        ${phoneLinkHtml}
                        ${item.entity_type === 'lead' ? `<span class="font-semibold text-slate-600">${_esc(_cadenceLabel(item.cadence_step, isEs))}</span>` : ''}
                        ${noPhoneHint}
                    </div>
                </div>

                ${canAct ? `
                <div class="space-y-2 pt-2 border-t border-slate-100">
                    <div class="flex items-center gap-2">
                        <button type="button" onclick="triggerDailyQueueNudge('${_esc(item.entity_type)}', ${Number(item.entity_id)}, this)" class="flex-1 min-w-0 min-h-[40px] py-2 px-2.5 sm:px-3 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold transition flex items-center justify-center gap-1.5 shadow-sm">
                            <span class="truncate">${waBtnLabel}</span>
                        </button>
                        <button type="button" onclick="openDailyQueueResultModal('${_esc(item.entity_type)}', ${Number(item.entity_id)})" class="flex-1 min-w-0 min-h-[40px] py-2 px-2.5 sm:px-3 rounded-xl nura-btn-secondary text-xs flex items-center justify-center gap-1.5">
                            <span class="truncate">${resBtnLabel}</span>
                        </button>
                    </div>
                    ${item.entity_type === 'deal' ? `
                    <div class="grid grid-cols-3 gap-1.5" data-dq-deal-quick-actions="${Number(item.entity_id)}">
                        <button type="button" onclick="quickRescheduleDealDays(${Number(item.entity_id)}, 3, this)" class="py-1.5 px-1.5 sm:px-2 rounded-lg bg-slate-50 hover:bg-slate-100 text-slate-700 border border-slate-200 text-[11px] font-semibold whitespace-nowrap transition">
                            ${isEs ? 'Reagendar +3d' : '+3d Follow-up'}
                        </button>
                        <button type="button" onclick="quickCloseDeal(${Number(item.entity_id)}, 'closed_won', this)" class="py-1.5 px-1.5 sm:px-2 rounded-lg bg-emerald-50 hover:bg-emerald-100 text-emerald-800 border border-emerald-200 text-[11px] font-semibold whitespace-nowrap transition">
                            ${isEs ? '✓ Ganada' : '✓ Won'}
                        </button>
                        <button type="button" onclick="quickCloseDeal(${Number(item.entity_id)}, 'closed_lost', this)" class="py-1.5 px-1.5 sm:px-2 rounded-lg bg-red-50/70 hover:bg-red-100 text-red-700 border border-red-200 text-[11px] font-semibold whitespace-nowrap transition">
                            ${isEs ? '✕ Perdida' : '✕ Lost'}
                        </button>
                    </div>
                    ` : ''}
                </div>
                ` : ''}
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
        el.innerHTML = items.map(item => _renderCard(item, blockType)).join('');
    }

    function renderDailyQueue(data) {
        if (!data || typeof data !== 'object') return;
        const isEs = _isEs();
        dqState.itemsByKey.clear();

        const dueToday = Array.isArray(data.due_today) ? data.due_today : [];
        const coolingDown = Array.isArray(data.cooling_down) ? data.cooling_down : [];
        const collectionsDue = Array.isArray(data.collections_due) ? data.collections_due : [];
        const enabledModules = Array.isArray(data.enabled_modules) ? data.enabled_modules : [];
        const hasLending = enabledModules.includes('LENDING');
        const hasCommerce = enabledModules.includes('COMMERCE');
        const canWrite = Boolean(
            typeof currentUser !== 'undefined' &&
            currentUser &&
            ['OWNER_ADMIN', 'SALES_AGENT', 'CREDIT_ADVISOR'].includes(currentUser.role)
        );
        const dueEmptyAction = canWrite
            ? (hasCommerce && typeof openCommerceQuoteModal === 'function'
                ? `<button type="button" onclick="openCommerceQuoteModal()" class="btn-primary py-2 px-4 rounded-xl text-xs shadow-sm">+ Nueva Cotización</button>`
                : `<button type="button" onclick="openLeadFormModal('create')" class="btn-primary py-2 px-4 rounded-xl text-xs shadow-sm">+ Nuevo Prospecto</button>`)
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

        const totalActionable = dueToday.length + coolingDown.length + (hasLending ? collectionsDue.length : 0);
        const sideBadge = document.getElementById('side-badge-daily-queue');
        if (sideBadge) {
            sideBadge.innerText = String(totalActionable);
            sideBadge.classList.toggle('hidden', totalActionable === 0);
        }

        const gridWrap = document.getElementById('dq-blocks-grid');
        if (gridWrap) {
            gridWrap.classList.toggle('lg:grid-cols-3', hasLending);
            gridWrap.classList.toggle('lg:grid-cols-2', !hasLending);
        }
        const summaryGrid = document.getElementById('dq-summary-grid');
        if (summaryGrid) {
            summaryGrid.classList.toggle('sm:grid-cols-3', hasLending);
            summaryGrid.classList.toggle('sm:grid-cols-2', !hasLending);
        }

        _renderList(
            'dq-due-today-list',
            dueToday,
            'due',
            isEs ? 'Sin pendientes vencidos para hoy' : 'Nothing due today',
            isEs ? 'Todos tus prospectos, citas y cotizaciones están al día.' : 'All open prospects, appointments, and quotes are up to date.',
            dueEmptyAction
        );
        _renderList(
            'dq-cooling-down-list',
            coolingDown,
            'cooling',
            isEs ? 'Sin prospectos enfriándose (+72h)' : 'No cooling-down leads (+72h)',
            isEs ? 'Excelente ritmo: ningún prospecto supera 72 horas sin contacto.' : 'Great cadence: no open lead exceeds 72h without contact.'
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
        dqState.loading = false;
        dqState.lastPayload = null;
        dqState.itemsByKey.clear();
        for(const id of ['dq-due-today-list','dq-cooling-down-list','dq-collections-due-list'])
            document.getElementById(id)?.replaceChildren();
        document.getElementById('side-badge-daily-queue')?.classList.add('hidden');
    };
    async function loadDailyQueue() {
        const session = queueSession;
        if (dqState.loading) return;
        dqState.loading = true;
        const errBox = document.getElementById('dq-error-box');
        if (errBox) errBox.classList.add('hidden');

        try {
            const res = await fetch('/api/daily-queue', { credentials: 'same-origin' });
            if (session !== queueSession) return;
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
            if (session !== queueSession) return;
            dqState.lastPayload = data;
            renderDailyQueue(data);
        } catch (err) {
            if (errBox) {
                errBox.innerText = (_isEs() ? 'No se pudo cargar Tu Día en NURA: ' : 'Could not load My Day in NURA: ') + (err.message || err);
                errBox.classList.remove('hidden');
            }
        } finally {
            if (session === queueSession) dqState.loading = false;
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
        const now = new Date();
        const pad = n => String(n).padStart(2, '0');
        let target = new Date(now.getTime() + Number(offsetDays) * 24 * 60 * 60 * 1000);
        if (baseIso) {
            const parsed = new Date(baseIso);
            if (!Number.isNaN(parsed.getTime())) {
                if (parsed.getTime() > now.getTime()) {
                    target = new Date(parsed.getTime() + Number(offsetDays) * 24 * 60 * 60 * 1000);
                } else {
                    target.setHours(parsed.getHours(), parsed.getMinutes(), 0, 0);
                }
            }
        }
        return `${target.getFullYear()}-${pad(target.getMonth() + 1)}-${pad(target.getDate())}T${pad(target.getHours())}:${pad(target.getMinutes())}`;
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

        if (!isWon && typeof NuraUI !== 'undefined' && NuraUI.confirm) {
            const ok = await NuraUI.confirm({
                title: isEs ? 'Marcar cotización como Perdida' : 'Mark Quote as Lost',
                message: isEs
                    ? `¿Confirmas marcar ${item?.reference_code || 'esta cotización'} (${item?.client_name || ''}) como Perdida? Saldrá de Tu Día en NURA.`
                    : `Mark ${item?.reference_code || 'this quote'} (${item?.client_name || ''}) as Lost? It will leave My Day.`,
                confirmText: isEs ? 'Marcar Perdida' : 'Mark Lost',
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
                        ? (isEs ? 'Cotización marcada como Ganada desde Tu Día' : 'Quote marked Won from My Day')
                        : (isEs ? 'Cotización marcada como Perdida desde Tu Día' : 'Quote marked Lost from My Day'),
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
                        ? (isEs ? `Cotización ${data.quote_number || ''} marcada como Ganada.` : `Quote ${data.quote_number || ''} marked Won.`)
                        : (isEs ? `Cotización ${data.quote_number || ''} marcada como Perdida.` : `Quote ${data.quote_number || ''} marked Lost.`),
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
                ? `${item.client_name} · ${item.reference_code || item.title || ''} (${item.source_module})`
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
        syncDailyQueueResultStageUI();
        modal.classList.remove('hidden');
        document.getElementById('dq-res-note')?.focus();
    }

    function closeDailyQueueResultModal() {
        document.getElementById('daily-queue-result-modal')?.classList.add('hidden');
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
            if (stageVal) body.stage = stageVal;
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
