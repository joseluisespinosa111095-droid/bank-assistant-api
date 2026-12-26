/* =========================================================================
   13. NURA COMMERCE — ENTREGA 1 (CATALOGO LIGERO + COTIZADOR WHATSAPP)
   Strictly scoped to /api/commerce/* plus CORE /api/leads and /api/customers
   pickers. Zero calls to /api/loans/* or /api/broker/*.
   ========================================================================= */
(function () {
    'use strict';

    const commState = {
        loadingQuotes: false,
        loadingCatalog: false,
        statusFilter: 'all', // all | quoted | follow_up | closed_won | closed_lost
        searchTimer: null,
        quotesPayload: null,
        quotesById: new Map(),
        catalogItems: [],
        contactLoadSeq: 0,
        draftLines: [],
        nextDraftLineUid: 1,
        editingCatalogItemId: null,
    };

    let wapSession = 0;
    const wapState = {
        mode: null, // 'commerce_quote' | 'daily_queue'
        quoteId: null,
        quoteObj: null,
        entityType: null,
        entityId: null,
        phone: null,
        hasValidPhone: false,
        openedOnce: false,
        confirmed: false,
        busy: false,
    };

    const wonConvertState = {
        leadId: null,
        contactName: '',
        quoteNumber: '',
        busy: false,
    };

    const STATUS_META = {
        quoted: {
            label: 'Abierta',
            badge: 'bg-blue-50 text-blue-700 border-blue-200',
        },
        follow_up: {
            label: 'En seguimiento',
            badge: 'bg-amber-50 text-amber-800 border-amber-200',
        },
        closed_won: {
            label: 'Aceptada',
            badge: 'bg-emerald-50 text-emerald-700 border-emerald-200',
        },
        closed_lost: {
            label: 'Rechazada',
            badge: 'bg-slate-100 text-slate-600 border-slate-200',
        },
    };

    function _esc(str) {
        if (typeof escapeHtml === 'function') return escapeHtml(str);
        return String(str ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function _fmtMXN(amount) {
        const num = Number(amount);
        const safe = Number.isFinite(num) ? num : 0;
        return `$${safe.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} MXN`;
    }

    function _fmtDateShort(isoStr) {
        if (!isoStr) return '—';
        if (typeof formatDateTimeShort === 'function') return formatDateTimeShort(isoStr);
        return String(isoStr).slice(0, 16).replace('T', ' ');
    }

    function _fmtQty(qty) {
        const n = Number(qty || 0);
        if (!Number.isFinite(n)) return '1';
        return Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/\.?0+$/, '');
    }

    function _fmtPhone(rawPhone) {
        if (!rawPhone) return '';
        if (typeof formatPhoneDisplay === 'function') return formatPhoneDisplay(rawPhone);
        return String(rawPhone).trim();
    }

    function _localDateTimeFromOffsetDays(days, fixedHour = null) {
        const d = new Date();
        d.setDate(d.getDate() + Number(days));
        if (fixedHour !== null) {
            d.setHours(fixedHour, 0, 0, 0);
        }
        const pad = n => String(n).padStart(2, '0');
        return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    }

    function _isoToLocalInputValue(isoStr) {
        if (!isoStr) return '';
        const d = new Date(isoStr);
        if (Number.isNaN(d.getTime())) return '';
        const pad = n => String(n).padStart(2, '0');
        return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    }

    function _normalizeWhatsAppPhone(rawPhone) {
        const digits = String(rawPhone || '').replace(/\D/g, '');
        if (digits.length < 10 || digits.length > 15) return null;
        if (digits.length === 10) return `52${digits}`;
        return digits;
    }

    function _canWriteCommerce() {
        return Boolean(
            typeof currentUser !== 'undefined' &&
            currentUser &&
            ['OWNER_ADMIN', 'SALES_AGENT', 'CREDIT_ADVISOR'].includes(currentUser.role)
        );
    }

    function _headersJson(mutating = false) {
        const headers = { Accept: 'application/json' };
        if (mutating) {
            headers['Content-Type'] = 'application/json';
            const csrf = typeof getCookie === 'function' ? getCookie('csrf_token') : null;
            if (csrf) headers['X-CSRF-Token'] = csrf;
        }
        return headers;
    }

    // =========================================================================
    // 1. WORKSPACE & QUOTES LIST
    // =========================================================================
    async function loadCommerceWorkspace() {
        if (typeof hasModule === 'function' && !hasModule('COMMERCE')) return;
        await loadCommerceQuotes();
    }

    function setCommerceStatusFilter(statusVal,monthStart) {
        if (statusVal==='won_month') {
            commState.monthStart=Date.parse(monthStart);
            if (!Number.isFinite(commState.monthStart)) statusVal='closed_won';
        }
        commState.statusFilter = statusVal || 'all';
        _syncStatusFilterPills();
        if (commState.quotesPayload) {
            renderCommerceQuotes(commState.quotesPayload);
        } else {
            loadCommerceQuotes();
        }
    }

    function debounceCommerceQuoteSearch() {
        clearTimeout(commState.searchTimer);
        commState.searchTimer = setTimeout(() => {
            if (commState.quotesPayload) {
                renderCommerceQuotes(commState.quotesPayload);
            } else {
                loadCommerceQuotes();
            }
        }, 120);
    }

    function _syncStatusFilterPills() {
        const statuses = ['all', 'open', 'closed_won', 'closed_lost'];
        const monthly = document.getElementById('comm-month-filter');
        if (monthly) monthly.hidden=commState.statusFilter!=='won_month';
        statuses.forEach(st => {
            const btn = document.getElementById(`comm-filter-${st}`);
            if (!btn) return;
            const active = commState.statusFilter === st;
            btn.className = active
                ? 'px-3 py-1.5 rounded-xl text-xs font-semibold bg-slate-900 text-white transition'
                : 'px-3 py-1.5 rounded-xl text-xs font-medium bg-white border border-slate-200 text-slate-600 hover:bg-slate-50 transition';
        });
    }

    async function loadCommerceQuotes() {
        if (typeof hasModule === 'function' && !hasModule('COMMERCE')) return;
        const errBox = document.getElementById('comm-error-box');
        if (errBox) errBox.classList.add('hidden');

        try {
            const res = await fetch('/api/commerce/quotes', {
                credentials: 'same-origin',
                headers: _headersJson(false),
            });
            if (res.status === 401) {
                if (typeof mostrarAuthView === 'function') mostrarAuthView();
                return;
            }
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
            }
            commState.quotesPayload = data;
            renderCommerceQuotes(data);
        } catch (err) {
            if (errBox) {
                errBox.innerText = `No se pudieron cargar las cotizaciones: ${err.message || err}`;
                errBox.classList.remove('hidden');
            }
        }
    }

    function _filterCommerceQuotesClientSide(allItems) {
        const filter = commState.statusFilter || 'all';
        const searchRaw = (document.getElementById('comm-quote-search')?.value || '').trim().toLowerCase();
        const searchDigits = searchRaw.replace(/\D/g, '');

        return allItems.filter(q => {
            if (filter === 'won_month') {
                if (q.status!=='closed_won' || !(Date.parse(q.updated_at||q.created_at)>=commState.monthStart)) return false;
            } else if (filter === 'open') {
                if (q.status !== 'quoted' && q.status !== 'follow_up') return false;
            } else if (filter === 'closed_won' || filter === 'closed_lost') {
                if (q.status !== filter) return false;
            } else if (filter === 'quoted' || filter === 'follow_up') {
                if (q.status !== filter) return false;
            }

            if (searchRaw) {
                const haystack = [
                    q.quote_number || '',
                    q.contact_name || '',
                    q.contact_code || '',
                    q.notes || '',
                    q.customer_terms || '',
                ].join(' ').toLowerCase();
                const phoneDigits = String(q.contact_phone || '').replace(/\D/g, '');
                const matchesText = haystack.includes(searchRaw);
                const matchesDigits = Boolean(searchDigits && phoneDigits && phoneDigits.includes(searchDigits));
                if (!matchesText && !matchesDigits) return false;
            }
            return true;
        });
    }

    function renderCommerceQuotes(data) {
        if (!data || typeof data !== 'object') return;
        commState.quotesById.clear();

        const openAmt = Number(data.open_pipeline_amount || 0);
        const openCount = Number(data.open_quotes_count || 0);
        const counts = data.counts || {};
        const allItems = Array.isArray(data.items) ? data.items : [];
        allItems.forEach(q => {
            if (q && q.id !== undefined) commState.quotesById.set(Number(q.id), q);
        });

        const kpiEl = document.getElementById('comm-kpi-open-pipeline');
        if (kpiEl) kpiEl.innerText = _fmtMXN(openAmt);

        const subEl = document.getElementById('comm-kpi-open-sub');
        if (subEl) {
            const qWord = openCount === 1 ? 'cotización abierta' : 'cotizaciones abiertas';
            subEl.innerText = `${openCount} ${qWord}`;
        }

        const setTxt = (id, val) => {
            const el = document.getElementById(id);
            if (el) el.innerText = String(val ?? 0);
        };
        setTxt('comm-kpi-quoted', counts.quoted || 0);
        setTxt('comm-kpi-followup', counts.follow_up || 0);
        setTxt('comm-kpi-won', counts.closed_won || 0);
        setTxt('comm-kpi-lost', counts.closed_lost || 0);

        setTxt('comm-cnt-all', counts.all || allItems.length || 0);
        setTxt('comm-cnt-open', (counts.quoted || 0) + (counts.follow_up || 0));
        setTxt('comm-cnt-closed_won', counts.closed_won || 0);
        setTxt('comm-cnt-closed_lost', counts.closed_lost || 0);

        _syncStatusFilterPills();

        const tbody = document.getElementById('comm-quotes-tbody');
        if (!tbody) return;

        const items = _filterCommerceQuotesClientSide(allItems);
        const canWrite = _canWriteCommerce();

        if (items.length === 0) {
            const hasSearchOrFilter = Boolean(
                (commState.statusFilter && commState.statusFilter !== 'all') ||
                (document.getElementById('comm-quote-search')?.value || '').trim()
            );
            tbody.innerHTML = `
                <tr>
                    <td colspan="5" class="py-12 px-4 text-center">
                        <p class="text-sm font-semibold text-slate-700">${hasSearchOrFilter ? 'No se encontraron cotizaciones con este filtro' : 'Aún no tienes cotizaciones registradas'}</p>
                        <p class="text-xs text-slate-400 mt-1">${hasSearchOrFilter ? 'Prueba cambiando el filtro o limpiando la búsqueda.' : 'Crea tu primera cotización para enviarla por WhatsApp y dar seguimiento.'}</p>
                        </td>
                </tr>
            `;
            return;
        }

        const nowMs = Date.now();

        tbody.innerHTML = items.map(q => {
            const meta = q.sale_id ? {...STATUS_META.closed_won,label:'Vendida'} : STATUS_META[q.status] || { label: q.status, badge: 'bg-slate-100 text-slate-600 border-slate-200' };
            const contactBadge = '<span class="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-violet-50 text-violet-700 border border-violet-200">Cliente</span>';

            const lineCount = Array.isArray(q.items) ? q.items.length : 0;
            const lineLabel = lineCount === 1 ? '1 concepto' : `${lineCount} conceptos`;
            const formattedPhone = _fmtPhone(q.contact_phone);
            const phoneLinkHtml = (typeof renderPhoneLink === 'function')
                ? renderPhoneLink(q.contact_phone, 'Sin teléfono')
                : (formattedPhone ? _esc(formattedPhone) : 'Sin teléfono');

            const isOpen = q.status === 'quoted' || q.status === 'follow_up';
            const nextMs = q.next_action_at ? new Date(q.next_action_at).getTime() : NaN;
            const isOverdue = isOpen && Number.isFinite(nextMs) && nextMs < nowMs;
            const nextActionHtml = q.next_action_at
                ? `<span class="text-xs tabular-nums ${isOverdue ? 'text-red-600 font-semibold' : 'text-slate-700'}">${_esc(_fmtDateShort(q.next_action_at))}</span>${isOverdue ? '<span class="block text-[10px] text-red-500 font-medium">Atrasada</span>' : ''}`
                : '<span class="text-xs text-slate-400">—</span>';

            return `
                <tr class="hover:bg-slate-50/70 transition-colors">
                    <td class="py-3.5 px-4 align-middle">
                        <div class="flex items-center gap-2 flex-wrap">
                            <span class="font-mono text-xs font-semibold text-slate-900">${_esc(q.quote_number)}</span>
                            <span class="text-[10px] font-semibold px-2 py-0.5 rounded-full border ${meta.badge}">${_esc(meta.label)}</span>
                        </div>
                        ${q.notes ? `<p class="text-[11px] text-slate-400 truncate max-w-[240px] mt-0.5">Nota interna · ${_esc(q.notes)}</p>` : ''}
                    </td>
                    <td class="py-3.5 px-4 align-middle">
                        <div class="flex items-center gap-1.5 flex-wrap">
                            <span class="text-xs font-semibold text-slate-900">${_esc(q.contact_name)}</span>
                            ${contactBadge}
                        </div>
                        <p class="text-[11px] text-slate-500 mt-0.5 font-mono">
                            ${q.contact_code ? `${_esc(q.contact_code)} · ` : ''}${phoneLinkHtml}
                        </p>
                    </td>
                    <td class="py-3.5 px-4 text-right align-middle whitespace-nowrap">
                        <p class="text-xs font-bold text-slate-900 tabular-nums">${_esc(_fmtMXN(q.total_amount))}</p>
                        <p class="text-[11px] text-slate-400 mt-0.5">${_esc(lineLabel)}</p>
                    </td>
                    <td class="py-3.5 px-4 align-middle whitespace-nowrap">
                        ${nextActionHtml}
                    </td>
                    <td class="py-3.5 px-4 text-right align-middle whitespace-nowrap">
                        <div class="inline-flex items-center gap-1.5 justify-end">
                            ${isOpen && canWrite && NuraSales.canCollect() ? `
                            <button type="button" onclick="openCommerceStatusModal(${Number(q.id)}, true)" class="btn-primary rounded-lg px-3 py-2 text-xs font-semibold">Registrar venta</button>` : ''}
                            ${q.status === 'closed_won' && (q.sale_id || NuraSales.canCollect() || !q.converted_customer_id && q.lead_id && canWrite) ? `
                            <button type="button" onclick="NuraSales.start(${Number(q.id)})" class="btn-primary rounded-lg px-3 py-2 text-xs font-semibold">${q.sale_id ? 'Ver venta' : q.lead_id && !q.converted_customer_id ? 'Completar expediente' : 'Registrar venta'}</button>` : ''}
                            ${q.status !== 'closed_lost' ? `<button type="button" class="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-brand-700" onclick="Activation.book(${Number(q.id)})">Agendar cita</button>` : ''}
                            <a download href="/api/commerce/quotes/${Number(q.id)}/pdf" class="rounded-lg border border-slate-200 bg-white text-brand-600 px-3 py-2 text-xs font-semibold">Descargar PDF</a>
                            <button type="button" onclick="NuraSales.pdf('quotes',${Number(q.id)})" class="rounded-lg border border-slate-200 bg-white text-brand-600 px-3 py-2 text-xs font-semibold">Compartir PDF</button>
                            ${canWrite ? `<button type="button" onclick="openCommerceQuoteWhatsApp(${Number(q.id)})" class="py-1.5 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-semibold whitespace-nowrap transition">
                                Preparar WhatsApp
                            </button>` : ''}
                            <button type="button" data-comm-print-btn="true" onclick="printCommerceQuote(${Number(q.id)})" class="py-1.5 px-2.5 rounded-lg bg-white border border-slate-200 hover:bg-slate-100 text-slate-700 text-[11px] font-medium whitespace-nowrap transition" title="Imprimir o guardar PDF">
                                Imprimir / PDF
                            </button>
                            ${canWrite ? `
                            <button type="button" data-comm-dup-btn="true" onclick="duplicateCommerceQuote(${Number(q.id)}, this)" class="py-1.5 px-2.5 rounded-lg bg-white border border-slate-200 hover:bg-slate-100 text-slate-700 text-[11px] font-medium whitespace-nowrap transition" title="Duplicar como nueva cotización">
                                Duplicar
                            </button>
                            <button type="button" onclick="openCommerceStatusModal(${Number(q.id)})" class="py-1.5 px-3 rounded-lg bg-white border border-slate-200 hover:bg-slate-100 text-slate-700 text-[11px] font-medium whitespace-nowrap transition">
                                Estatus y notas
                            </button>
                            ` : ''}
                        </div>
                    </td>
                </tr>
            `;
        }).join('');
    }

    function buildCommerceQuotePrintHtml(quoteOrId) {
        const quote = (quoteOrId && typeof quoteOrId === 'object')
            ? quoteOrId
            : commState.quotesById.get(Number(quoteOrId));
        if (!quote) return '';
        const contactTypeLabel = 'Cliente';
        const lines = Array.isArray(quote.items) ? quote.items : [];

        const rowsHtml = lines.map((ln, idx) => `
            <tr class="border-b border-slate-200">
                <td class="py-2.5 px-3 text-slate-500 font-mono text-xs">${idx + 1}</td>
                <td class="py-2.5 px-3 font-medium text-slate-900 text-xs">${_esc(ln.description || '')}</td>
                <td class="py-2.5 px-3 text-right font-mono text-xs text-slate-700">${_esc(_fmtQty(ln.quantity))}</td>
                <td class="py-2.5 px-3 text-right font-mono text-xs text-slate-700">${_esc(_fmtMXN(ln.unit_price))}</td>
                <td class="py-2.5 px-3 text-right font-mono text-xs font-bold text-slate-900">${_esc(_fmtMXN(ln.subtotal))}</td>
            </tr>
        `).join('');

        return `
            <div class="space-y-6">
                <div class="grid grid-cols-2 gap-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs">
                    <div class="space-y-1">
                        <p class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Datos del ${contactTypeLabel}</p>
                        <p class="text-sm font-bold text-slate-900">${_esc(quote.contact_name || '')}</p>
                        ${quote.contact_code ? `<p class="text-slate-600 font-mono">${_esc(quote.contact_code)}</p>` : ''}
                        ${quote.contact_phone ? `<p class="text-slate-600">Tel: ${_esc(_fmtPhone(quote.contact_phone))}</p>` : ''}
                    </div>
                    <div class="space-y-1 text-right">
                        <p class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Detalle de Cotización</p>
                        <p class="text-sm font-bold font-mono text-slate-900">${_esc(quote.quote_number || '')}</p>
                        ${quote.created_at ? `<p class="text-slate-500">Emitida: ${_esc(_fmtDateShort(quote.created_at))}</p>` : ''}
                    </div>
                </div>

                <div class="rounded-xl border border-slate-200 overflow-hidden">
                    <table class="print-commerce-quote-table w-full text-left border-collapse">
                        <thead>
                            <tr class="bg-slate-100 border-b border-slate-200 text-[10px] font-bold uppercase tracking-wider text-slate-600">
                                <th class="py-2.5 px-3 w-10">#</th>
                                <th class="py-2.5 px-3">Concepto / Descripción</th>
                                <th class="py-2.5 px-3 text-right">Cant.</th>
                                <th class="py-2.5 px-3 text-right">Precio Unitario</th>
                                <th class="py-2.5 px-3 text-right">Subtotal</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${rowsHtml}
                        </tbody>
                        <tfoot>
                            <tr class="bg-slate-900 text-white">
                                <td colspan="4" class="py-3 px-3 text-right text-xs font-bold uppercase tracking-wider">Total</td>
                                <td class="py-3 px-3 text-right font-mono text-sm font-extrabold">${_esc(_fmtMXN(quote.total_amount))}</td>
                            </tr>
                        </tfoot>
                    </table>
                </div>

                ${quote.valid_until ? '<p>Válida hasta '+_esc(quote.valid_until.split('-').reverse().join('/'))+'</p>' : ''}
                ${quote.customer_terms ? `
                <div class="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs space-y-1">
                    <p class="text-[10px] font-bold uppercase tracking-wider text-slate-500">Condiciones para el cliente</p>
                    <p class="text-slate-700 whitespace-pre-line leading-relaxed break-words">${_esc(quote.customer_terms)}</p>
                </div>
                ` : ''}

                <p class="text-[11px] text-slate-500 italic pt-1">Cotización informativa.</p>
            </div>
        `;
    }

    async function printCommerceQuote(quoteOrId, session = null) {
        let quote = (quoteOrId && typeof quoteOrId === 'object')
            ? quoteOrId
            : commState.quotesById.get(Number(quoteOrId));
        if (!quote && Number.isSafeInteger(Number(quoteOrId)) && Number(quoteOrId) > 0) {
            try {
                const res = await fetch(`/api/commerce/quotes/${Number(quoteOrId)}`, {
                    credentials: 'same-origin',
                    headers: _headersJson(false),
                });
                if (res.status === 401) {
                    if (typeof mostrarAuthView === 'function') mostrarAuthView();
                    return;
                }
                if (res.ok) {
                    quote = await res.json();
                    commState.quotesById.set(Number(quote.id), quote);
                }
            } catch (_) {}
        }
        if (!quote) {
            if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                NuraUI.toast('No se pudo cargar la cotización para imprimir.', { type: 'error' });
            }
            return;
        }
        if (session !== null && session !== wapSession) return;
        const html = buildCommerceQuotePrintHtml(quote);
        if (typeof executePrint === 'function') {
            executePrint('COTIZACIÓN COMERCIAL', quote.quote_number || `COT-${quote.id}`, html);
        } else {
            NuraUI.toast('No se pudo preparar la cotización. Recarga la página e inténtalo de nuevo.', { type: 'error' });
        }
    }

    // =========================================================================
    // 1B. SHARED 3-EVENT WHATSAPP FLOW (prepared -> open_requested -> send_confirmed)
    // =========================================================================
    function _setWapError(msg) {
        const errBox = document.getElementById('wap-error');
        if (!errBox) return;
        if (!msg) {
            errBox.classList.add('hidden');
            errBox.innerText = '';
            return;
        }
        errBox.innerText = msg;
        errBox.classList.remove('hidden');
    }

    function _setWapStatus(msg, tone = 'info') {
        const box = document.getElementById('wap-status-banner');
        if (!box) return;
        if (!msg) {
            box.classList.add('hidden');
            box.innerText = '';
            return;
        }
        box.className = tone === 'success'
            ? 'p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-semibold'
            : 'p-3 rounded-xl bg-blue-50 border border-blue-200 text-blue-800 text-xs font-medium';
        box.innerText = msg;
        box.classList.remove('hidden');
    }

    async function _postWhatsAppEvent(eventName, customMessage = null) {
        if (wapState.mode === 'commerce_quote') {
            const res = await fetch(`/api/commerce/quotes/${Number(wapState.quoteId)}/whatsapp-events`, {
                method: 'POST',
                credentials: 'same-origin',
                headers: _headersJson(true),
                body: JSON.stringify({
                    event: eventName,
                    message: customMessage,
                    template_mode: 'share',
                }),
            });
            if (res.status === 401) {
                if (typeof mostrarAuthView === 'function') mostrarAuthView();
                throw new Error('Sesión expirada');
            }
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
            }
            return data;
        }

        const res = await fetch(`/api/daily-queue/${encodeURIComponent(wapState.entityType)}/${Number(wapState.entityId)}/whatsapp-event`, {
            method: 'POST',
            credentials: 'same-origin',
            headers: _headersJson(true),
            body: JSON.stringify({
                event: eventName,
                message: customMessage,
            }),
        });
        if (res.status === 401) {
            if (typeof mostrarAuthView === 'function') mostrarAuthView();
            throw new Error('Sesión expirada');
        }
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
        }
        return data;
    }

    async function openWhatsAppPrepareModal(opts = {}) {
        const modal = document.getElementById('whatsapp-prepare-modal');
        if (!modal) return;

        const session = ++wapSession;
        // Detach a prior request's loading button before its finally block runs.
        for (const [id, label] of [['wap-open-btn', 'Abrir WhatsApp'], ['wap-confirm-btn', 'Confirmar envío']]) {
            const old = document.getElementById(id);
            if (old?.getAttribute('aria-busy') === 'true') {
                const fresh = old.cloneNode(false);
                fresh.removeAttribute('aria-busy');
                fresh.textContent = label;
                old.replaceWith(fresh);
            }
        }
        clearTimeout(wapCopyResetTimer);
        wapState.mode = opts.mode === 'daily_queue' ? 'daily_queue' : 'commerce_quote';
        wapState.quoteId = opts.quoteId ? Number(opts.quoteId) : (opts.entityType === 'deal' ? Number(opts.entityId) : null);
        wapState.quoteObj = opts.quoteObj || (wapState.quoteId ? commState.quotesById.get(wapState.quoteId) : null) || null;
        wapState.entityType = opts.entityType || (wapState.mode === 'commerce_quote' ? 'deal' : null);
        wapState.entityId = opts.entityId ? Number(opts.entityId) : wapState.quoteId;
        wapState.phone = null;
        wapState.hasValidPhone = false;
        wapState.openedOnce = false;
        wapState.confirmed = false;
        wapState.busy = true;

        const titleEl = document.getElementById('wap-title');
        const subEl = document.getElementById('wap-subtitle');
        const createdBanner = document.getElementById('wap-created-banner');
        const noPhoneWarn = document.getElementById('wap-no-phone-warn');
        const msgEl = document.getElementById('wap-message');
        const printBtn = document.getElementById('wap-print-btn');
        const copyBtn = document.getElementById('wap-copy-btn');
        const openBtn = document.getElementById('wap-open-btn');
        const confirmBtn = document.getElementById('wap-confirm-btn');

        _setWapError('');
        _setWapStatus('');
        noPhoneWarn?.classList.add('hidden');
        if (copyBtn) {
            copyBtn.disabled = true;
            copyBtn.innerText = 'Copiar mensaje';
            copyBtn.className = 'py-2 px-3.5 rounded-xl bg-white border border-slate-200 hover:bg-slate-100 text-slate-700 font-semibold text-xs transition';
        }

        if (titleEl) {
            titleEl.innerText = opts.justCreated
                ? 'Preparar envío de cotización'
                : 'Preparar envío por WhatsApp';
        }
        if (createdBanner) {
            if (opts.justCreated && wapState.quoteObj) {
                createdBanner.innerText = `✓ Cotización ${wapState.quoteObj.quote_number || ''} guardada (${_fmtMXN(wapState.quoteObj.total_amount)}). Revisa el mensaje o imprime el PDF antes de enviar.`;
                createdBanner.classList.remove('hidden');
            } else {
                createdBanner.classList.add('hidden');
            }
        }
        if (subEl) {
            if (wapState.quoteObj) {
                const fPhone = _fmtPhone(wapState.quoteObj.contact_phone);
                subEl.innerText = `${wapState.quoteObj.quote_number || ''} · ${wapState.quoteObj.contact_name || ''}${fPhone ? ` · ${fPhone}` : ''}`;
            } else if (opts.item) {
                const fPhone = _fmtPhone(opts.item.phone);
                subEl.innerText = `${opts.item.client_name || ''}${opts.item.reference_code ? ` · ${opts.item.reference_code}` : ''}${fPhone ? ` · ${fPhone}` : ''}`;
            } else {
                subEl.innerText = 'Preparando mensaje...';
            }
        }

        const showPrint = Boolean(
            (wapState.mode === 'commerce_quote' && wapState.quoteId) ||
            (wapState.mode === 'daily_queue' && wapState.entityType === 'deal' && wapState.entityId)
        );
        if (printBtn) printBtn.classList.toggle('hidden', !showPrint);
        const download = document.getElementById('wap-download-pdf');
        download.classList.toggle('hidden', !showPrint || !wapState.quoteId);
        if (showPrint && wapState.quoteId) download.href = '/api/commerce/quotes/' + Number(wapState.quoteId) + '/pdf';
        else download.removeAttribute('href');
        document.getElementById('wap-share-pdf')?.classList.toggle('hidden', !showPrint);
        const appointment = document.getElementById('wap-appointment');
        appointment.classList.toggle('hidden', !showPrint || !wapState.quoteId);
        appointment.onclick = () => Activation.book(wapState.quoteId, () => session === wapSession && !wapState.busy);

        if (msgEl) {
            msgEl.value = 'Preparando mensaje...';
            msgEl.disabled = true;
        }
        if (openBtn) openBtn.disabled = true;
        if (confirmBtn) confirmBtn.disabled = true;

        modal.classList.remove('hidden');

        try {
            const data = await _postWhatsAppEvent('whatsapp_prepared', null);
            if (session !== wapSession) return;
            wapState.phone = data.phone || null;
            wapState.hasValidPhone = Boolean(data.whatsapp_url);
            if (msgEl) {
                msgEl.value = data.message || '';
                msgEl.scrollTop = 0;
                if (msgEl.value.length > msgEl.maxLength) {
                    _setWapError('El mensaje supera los 3000 caracteres. Acórtalo o comparte el PDF.');
                }
                msgEl.disabled = false;
            }
            if (subEl && (data.contact_name || data.quote_number)) {
                const bits = [];
                if (data.quote_number) bits.push(data.quote_number);
                if (data.contact_name) bits.push(data.contact_name);
                const fPhone = _fmtPhone(data.phone);
                if (fPhone) bits.push(fPhone);
                if (bits.length) subEl.innerText = bits.join(' · ');
            }
            if (noPhoneWarn) noPhoneWarn.classList.toggle('hidden', wapState.hasValidPhone);
            if (copyBtn) copyBtn.disabled = false;
            if (openBtn) openBtn.disabled = !wapState.hasValidPhone;
            if (confirmBtn) confirmBtn.disabled = false;
        } catch (err) {
            if (session !== wapSession) return;
            if (msgEl) {
                msgEl.value = '';
                msgEl.disabled = false;
            }
            _setWapError(err.message || 'No se pudo preparar el mensaje de WhatsApp.');
        } finally {
            if (session === wapSession) wapState.busy = false;
        }
    }

    function closeWhatsAppPrepareModal() {
        ++wapSession;
        document.getElementById('whatsapp-prepare-modal')?.classList.add('hidden');
    }

    let wapCopyResetTimer = null;
    async function handleWhatsAppCopyMessageClick() {
        const msgEl = document.getElementById('wap-message');
        const copyBtn = document.getElementById('wap-copy-btn');
        const text = (msgEl?.value || '').trim();
        if (!text) return;

        let copied = false;
        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
            try {
                await navigator.clipboard.writeText(text);
                copied = true;
            } catch (_) {}
        }
        if (!copied) {
            try {
                const tmp = document.createElement('textarea');
                tmp.value = text;
                tmp.setAttribute('readonly', '');
                tmp.style.position = 'fixed';
                tmp.style.opacity = '0';
                document.body.appendChild(tmp);
                tmp.select();
                copied = document.execCommand('copy');
                document.body.removeChild(tmp);
            } catch (_) {}
        }

        if (copied && copyBtn) {
            clearTimeout(wapCopyResetTimer);
            copyBtn.innerText = '¡Copiado!';
            copyBtn.className = 'py-2 px-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 font-semibold text-xs transition';
            wapCopyResetTimer = setTimeout(() => {
                copyBtn.innerText = 'Copiar mensaje';
                copyBtn.className = 'py-2 px-3.5 rounded-xl bg-white border border-slate-200 hover:bg-slate-100 text-slate-700 font-semibold text-xs transition';
            }, 1800);
        } else if (!copied && typeof NuraUI !== 'undefined' && NuraUI.toast) {
            NuraUI.toast('No se pudo copiar automáticamente; selecciona el texto manualmente.', { type: 'warning' });
        }
    }

    async function handleWhatsAppPrintQuoteClick() {
        const printBtn = document.getElementById('wap-print-btn');
        const prevTxt = printBtn ? printBtn.innerText : '';
        if (printBtn) {
            printBtn.disabled = true;
            printBtn.innerText = 'Preparando PDF...';
        }
        try {
            if (wapState.quoteObj) {
                await printCommerceQuote(wapState.quoteObj, wapSession);
            } else if (wapState.quoteId) {
                await printCommerceQuote(wapState.quoteId, wapSession);
            }
        } finally {
            if (printBtn) {
                printBtn.disabled = false;
                printBtn.innerText = prevTxt || 'Imprimir / PDF';
            }
        }
    }

    async function handleWhatsAppOpenClick() {
        if (wapState.busy) return;
        const session = wapSession;
        const msgEl = document.getElementById('wap-message');
        const openBtn = document.getElementById('wap-open-btn');
        const confirmBtn = document.getElementById('wap-confirm-btn');
        const editedMsg = (msgEl?.value || '').trim();
        _setWapError('');

        if (editedMsg.length > msgEl.maxLength) {
            _setWapError('Acorta el mensaje a 3000 caracteres o comparte el PDF.');
            return;
        }
        if (!editedMsg) {
            _setWapError('Escribe o conserva un mensaje antes de abrir WhatsApp.');
            return;
        }

        wapState.busy = true;
        if (confirmBtn) confirmBtn.disabled = true;
        try {
            await NuraUI.withButtonLoading(openBtn, 'Abriendo...', async () => {
                try {
                    const data = await _postWhatsAppEvent('whatsapp_open_requested', editedMsg);
                    if (session !== wapSession) return;
                    wapState.openedOnce = true;
                    if (data.whatsapp_url) {
                        window.open(data.whatsapp_url, '_blank', 'noopener,noreferrer');
                        _setWapStatus(
                            'WhatsApp abierto. Este paso no marca la cotización como enviada ni avanza la cadencia; pulsa «Confirmar envío» cuando lo hayas enviado.',
                            'info'
                        );
                    } else {
                        _setWapError('Este contacto no tiene un teléfono válido registrado para abrir WhatsApp.');
                    }
                } catch (err) {
                    if (session !== wapSession) return;
                    _setWapError(err.message || 'No se pudo registrar la apertura de WhatsApp.');
                }
            });
        } finally {
            if (session === wapSession) wapState.busy = false;
            if (session === wapSession && openBtn) openBtn.disabled = !wapState.hasValidPhone;
            if (session === wapSession && confirmBtn) confirmBtn.disabled = false;
        }
    }

    async function handleWhatsAppConfirmSendClick() {
        if (wapState.busy) return;
        const session = wapSession;
        const msgEl = document.getElementById('wap-message');
        const confirmBtn = document.getElementById('wap-confirm-btn');
        const openBtn = document.getElementById('wap-open-btn');
        const editedMsg = (msgEl?.value || '').trim();
        _setWapError('');

        if (editedMsg.length > msgEl.maxLength) {
            _setWapError('Acorta el mensaje a 3000 caracteres o comparte el PDF.');
            return;
        }
        if (!editedMsg) {
            _setWapError('El mensaje no puede estar vacío al confirmar envío.');
            return;
        }

        wapState.busy = true;
        if (openBtn) openBtn.disabled = true;
        try {
            await NuraUI.withButtonLoading(confirmBtn, 'Confirmando...', async () => {
                try {
                    await _postWhatsAppEvent('whatsapp_send_confirmed', editedMsg);
                    if (session !== wapSession) return;
                    wapState.confirmed = true;
                    closeWhatsAppPrepareModal();
                    if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                        NuraUI.toast('Envío confirmado manualmente y registrado en seguimiento.', { type: 'success' });
                    }
                    if (typeof loadCommerceQuotes === 'function' && typeof hasModule === 'function' && hasModule('COMMERCE')) {
                        loadCommerceQuotes();
                    }
                    if (typeof loadDailyQueue === 'function') loadDailyQueue();
                    if (typeof loadDashboardSummary === 'function') loadDashboardSummary();
                } catch (err) {
                    if (session !== wapSession) return;
                    _setWapError(err.message || 'No se pudo confirmar el envío.');
                }
            });
        } finally {
            if (session === wapSession) wapState.busy = false;
            if (session === wapSession && openBtn) openBtn.disabled = !wapState.hasValidPhone;
        }
    }

    function openCommerceQuoteWhatsApp(quoteId) {
        const numId = Number(quoteId);
        const quote = commState.quotesById.get(numId) || null;
        openWhatsAppPrepareModal({
            mode: 'commerce_quote',
            quoteId: numId,
            quoteObj: quote,
            justCreated: false,
        });
    }

    // =========================================================================
    // 1C. VOLUNTARY LEAD -> CUSTOMER CONVERSION PROMPT ON CLOSED_WON (3A)
    // =========================================================================
    function promptVoluntaryLeadConversion({ leadId, contactName, quoteNumber, resumeQuoteId = null } = {}) {
        const modal = document.getElementById('commerce-won-convert-modal');
        if (!modal || !leadId) return;
        if (wonConvertState.busy) return;
        wonConvertState.resumeQuoteId = resumeQuoteId;
        wonConvertState.leadId = Number(leadId);
        wonConvertState.contactName = contactName || `Cliente #${leadId}`;
        wonConvertState.quoteNumber = quoteNumber || '';
        wonConvertState.busy = false;

        const errBox = document.getElementById('cwc-error');
        if (errBox) {
            errBox.classList.add('hidden');
            errBox.innerText = '';
        }
        const subEl = document.getElementById('cwc-subtitle');
        if (subEl) {
            subEl.innerText = `${wonConvertState.quoteNumber ? `${wonConvertState.quoteNumber} · ` : ''}${wonConvertState.contactName}`;
        }
        const btn = document.getElementById('cwc-confirm-btn');
        if (btn) {
            btn.disabled = false;
            btn.innerText = resumeQuoteId ? 'Completar y continuar al cobro' : 'Completar expediente';
        }
        modal.classList.remove('hidden');
    }

    function closeCommerceWonConvertModal() {
        wonConvertState.resumeQuoteId = null;
        document.getElementById('commerce-won-convert-modal')?.classList.add('hidden');
    }

    async function confirmVoluntaryLeadConversionFromQuote() {
        if (wonConvertState.busy || !wonConvertState.leadId) return;
        const errBox = document.getElementById('cwc-error');
        const btn = document.getElementById('cwc-confirm-btn');
        if (errBox) errBox.classList.add('hidden');

        wonConvertState.busy = true;
        try {
            await NuraUI.withButtonLoading(btn, 'Guardando...', async () => {
                try {
                    const res = await fetch(`/api/leads/${Number(wonConvertState.leadId)}/convert`, {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: _headersJson(true),
                        body: JSON.stringify({}),
                    });
                    const data = await res.json().catch(() => ({}));
                    if (!res.ok) {
                        throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
                    }
                    const resume = wonConvertState.resumeQuoteId;
                    closeCommerceWonConvertModal();
                    Directory.refreshProfile();
                    if (resume && NuraSales.canCollect()) NuraSales.start(resume);
                    const custCode = data?.customer?.customer_number || '';
                    if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                        NuraUI.toast(
                            `Expediente completado${custCode ? ` (${custCode})` : ''}.`,
                            { type: 'success' }
                        );
                    }
                    if (typeof loadLeads === 'function') loadLeads();
                    if (typeof loadCustomers === 'function') loadCustomers(1);
                    if (typeof loadCommerceQuotes === 'function') loadCommerceQuotes();
                    if (typeof loadDailyQueue === 'function') loadDailyQueue();
                    if (typeof loadDashboardSummary === 'function') loadDashboardSummary();
                } catch (err) {
                    if (errBox) {
                        errBox.innerText = err.message || 'No se pudo completar el expediente.';
                        errBox.classList.remove('hidden');
                    }
                }
            });
        } finally {
            wonConvertState.busy = false;
        }
    }

    // =========================================================================
    // 2. MODAL: NUEVA COTIZACION
    // =========================================================================
    async function _fetchActiveCatalog() {
        const res = await fetch('/api/commerce/items', {
            credentials: 'same-origin',
            headers: _headersJson(false),
        });
        if (!res.ok) {
            commState.catalogItems = [];
            return [];
        }
        const data = await res.json().catch(() => ({ items: [] }));
        commState.catalogItems = Array.isArray(data.items) ? data.items : [];
        return commState.catalogItems;
    }

    function _populateCatalogPicker() {
        const picker = document.getElementById('cq-catalog-picker');
        if (!picker) return;
        picker.parentElement.classList.toggle('hidden', !commState.catalogItems.length);
        if (commState.catalogItems.length === 0) {
            picker.innerHTML = '<option value="">Catálogo vacío — agrega conceptos libres o crea ítems en Catálogo</option>';
            return;
        }
        picker.innerHTML = '<option value="">— Seleccionar del catálogo —</option>' + commState.catalogItems.map(it => {
            const typeLbl = it.item_type === 'product' ? 'Producto' : 'Servicio';
            return `<option value="${Number(it.id)}">${_esc(it.name)} — ${_esc(_fmtMXN(it.unit_price))} (${typeLbl})</option>`;
        }).join('');
    }

    const cq = key => document.getElementById('cq-' + key);
    let quoteSession = 0;
    let contactTimer;

    function contactOption(kind, record) {
        const customer = kind === 'customer';
        const code = customer ? record.customer_number : record.lead_number;
        const name = customer ? record.full_legal_name : record.full_name;
        return new Option([name, code].filter(Boolean).join(' · '),
            kind + ':' + record.id);
    }

    function eligible(kind, record) {
        return record?.id && (kind === 'customer' ? record.status === 'ACTIVE'
            : !['LOST', 'CONVERTED'].includes(record.stage));
    }

    function searchTerm(value) {
        const text = value.trim();
        return /^[+()\d .-]+$/.test(text)
            ? text.replace(/\D/g, '').replace(/^521?(?=\d{10}$)/, '') : text;
    }

    async function searchContacts(page = 1, preferred = null) {
        clearTimeout(contactTimer);
        const seq = ++commState.contactLoadSeq;
        const select = cq('contact-select');
        const term = cq('search').value.trim();
        if (page === 1) select.replaceChildren(new Option('Selecciona un cliente', ''));
        cq('more').textContent = 'Ver más resultados';
        cq('more').classList.add('hidden');
        cq('results').textContent = 'Buscando…';
        try {
            const result = await Directory.activeContacts(term, page, 25);
            if (seq !== commState.contactLoadSeq) return;
            for (const item of result.items) {
                select.add(new Option(item.name, item.contact_type + ':' + item.id));
            }
            cq('more').classList.toggle('hidden', !result.more);
            cq('more').onclick = () => searchContacts(page + 1);
            cq('results').textContent = select.length > 1 ? '' : 'Sin coincidencias activas en esta página.';
            if (preferred) {
                const {kind, id} = preferred;
                const value = kind + ':' + id;
                if (!Array.from(select.options).some(o => o.value === value)) {
                    const res = await fetch('/api/' + (kind === 'customer' ? 'customers/' : 'leads/') + id);
                    const record = res.ok && await res.json();
                    if (seq !== commState.contactLoadSeq || select.value) return;
                    if (!eligible(kind, record)) {
                        cq('results').textContent = 'Selecciona otro cliente activo.';
                        return;
                    }
                    select.add(contactOption(kind, record));
                }
                select.value = value;
                cq('results').textContent = '';
            }
        } catch {
            if (seq !== commState.contactLoadSeq) return;
            cq('results').textContent = 'No se pudieron cargar los clientes.';
            cq('more').textContent = 'Reintentar';
            cq('more').classList.remove('hidden');
            cq('more').onclick = () => searchContacts(page, preferred);
        }
    }

    function showContactEditor(editing) {
        cq('lookup').disabled = editing;
        cq('lookup').classList.toggle('hidden', editing);
        cq('create').disabled = !editing;
        cq('create').classList.toggle('hidden', !editing);
        cq('submit-btn').disabled = editing;
        cq('create-error').textContent = '';
    }

    function selectSavedContact(option, message) {
        clearTimeout(contactTimer);
        ++commState.contactLoadSeq;
        cq('search').value = '';
        cq('contact-select').replaceChildren(option);
        option.selected = true;
        cq('more').classList.add('hidden');
        cq('results').textContent = message;
        showContactEditor(false);
        for (const input of cq('create').querySelectorAll('input')) input.value = '';
        cq('contact-select').focus();
    }

    async function saveQuoteContact() {
        if (!_canWriteCommerce() || cq('create').disabled) return;
        for (const input of cq('create').querySelectorAll('input')) {
            input.value = input.value.trim();
            if (!input.reportValidity()) return;
        }
        const session = quoteSession;
        const kind = 'lead';
        const payload = {first_name: cq('first').value, last_name: cq('last').value,
            phone_primary: cq('phone').value, email: cq('email').value || null};
        const phone = searchTerm(payload.phone_primary);
        if (!/^\d{10,15}$/.test(phone)) {
            cq('create-error').textContent = 'Revisa el teléfono. Debe tener de 10 a 15 dígitos.';
            return;
        }
        cq('create').disabled = true;
        cq('create-error').textContent = 'Guardando…';
        try {
            const res = await fetch('/api/leads', {
                method: 'POST', credentials: 'same-origin', headers: _headersJson(true),
                body: JSON.stringify(payload),
            });
            const record = await res.json();
            if (session !== quoteSession) return;
            if (res.status === 409) {
                if (record.detail?.inactive) throw new Error('Este teléfono pertenece a un cliente inactivo. Revisa su ficha en Clientes.');
                const match = record.detail?.existing_contact;
                if (!match) throw new Error('El teléfono o correo ya existe. Vuelve a buscar al cliente.');
                cq('create').disabled = false;
                const alert = cq('create-error');
                alert.textContent = 'Este teléfono ya existe. ';
                const use = document.createElement('button');
                use.type = 'button';
                use.className = 'font-semibold text-brand-700 underline';
                use.textContent = 'Usar a ' + match.name + ' · ' + match.code;
                const original = cq('phone').value;
                use.onclick = () => {
                    if (session !== quoteSession || cq('phone').value !== original) return;
                    selectSavedContact(new Option([match.name,match.phone,match.code].filter(Boolean).join(' · '),
                        match.contact_type + ':' + match.id), 'Cliente seleccionado.');
                };
                alert.append(use);
                return;
            }
            if (!res.ok || !record.id) throw new Error('No se pudo guardar. Revisa los datos y tus permisos.');
            selectSavedContact(contactOption(kind, record), 'Cliente guardado y seleccionado.');
        } catch (err) {
            if (session !== quoteSession) return;
            cq('create').disabled = false;
            cq('create-error').textContent = err instanceof TypeError || err instanceof SyntaxError
                ? 'No se pudo confirmar el alta. Busca al cliente antes de volver a intentarlo.' : err.message;
        }
    }

    function setupQuoteContacts(kind, id) {
        showContactEditor(false);
        cq('add').classList.toggle('hidden', !_canWriteCommerce());
        cq('add').onclick = () => {
            showContactEditor(true);
            const term = searchTerm(cq('search').value);
            if (/^\d{10,15}$/.test(term)) cq('phone').value = term;
            cq('first').focus();
        };
        cq('back').onclick = () => {
            showContactEditor(false);
            if (cq('phone').value) cq('search').value = cq('phone').value;
            searchContacts();
            cq('search').focus();
        };
        cq('create').oninput = () => { cq('create-error').textContent = ''; };
        cq('save').onclick = saveQuoteContact;
        cq('search').oninput = () => {
            clearTimeout(contactTimer);
            ++commState.contactLoadSeq;
            cq('contact-select').replaceChildren(new Option('Buscando…', ''));
            cq('more').classList.add('hidden');
            contactTimer = setTimeout(searchContacts, 300);
        };
        cq('search').onkeydown = e => {
            if (e.key === 'Enter') { e.preventDefault(); searchContacts(); }
        };
        return searchContacts(1, id && Number.isSafeInteger(Number(id)) ? {kind, id: Number(id)} : null);
    }

    function _renderDraftLines() {
        const container = document.getElementById('cq-lines-container');
        if (!container) return;

        if (commState.draftLines.length === 0) {
            container.innerHTML = `
                <div class="py-5 px-4 text-center rounded-xl border border-dashed border-slate-200 bg-slate-50/50 text-xs text-slate-400">
                    Agrega al menos un producto o servicio del catálogo (o un concepto libre).
                </div>
            `;
            _recomputeDraftTotal();
            return;
        }

        container.innerHTML = commState.draftLines.map(ln => {
            const qtyNum = Math.max(0, Number(ln.quantity) || 0);
            const priceNum = Math.max(0, Number(ln.unit_price) || 0);
            const sub = qtyNum * priceNum;
            return `
                <div class="grid grid-cols-12 gap-2 items-center p-2.5 rounded-xl bg-slate-50/70 border border-slate-200/80" data-cq-line-uid="${ln.uid}">
                    <div class="col-span-12 sm:col-span-5">
                        <input type="text" value="${_esc(ln.description)}" maxlength="255" required placeholder="Concepto o servicio"
                            oninput="updateCommerceDraftLine(${ln.uid}, 'description', this.value)"
                            class="w-full fintech-input bg-white rounded-lg px-2.5 py-1.5 text-xs text-slate-900">
                    </div>
                    <div class="col-span-5 sm:col-span-2">
                        <label class="block text-slate-600 sm:sr-only" for="cq-qty-${ln.uid}">Cantidad</label>
                        <input inputmode="decimal" id="cq-qty-${ln.uid}" type="number" value="${_esc(ln.quantity)}" min="0.01" step="any" required placeholder="Cant."
                            oninput="updateCommerceDraftLine(${ln.uid}, 'quantity', this.value)"
                            class="w-full fintech-input bg-white rounded-lg px-2.5 py-1.5 text-xs tabular-nums text-slate-900 text-right">
                    </div>
                    <div class="col-span-7 sm:col-span-2">
                        <label class="block text-slate-600 sm:sr-only" for="cq-price-${ln.uid}">Precio unitario</label>
                        <input inputmode="decimal" id="cq-price-${ln.uid}" type="number" value="${_esc(ln.unit_price)}" min="0" step="0.01" required placeholder="Precio"
                            oninput="updateCommerceDraftLine(${ln.uid}, 'unit_price', this.value)"
                            class="w-full fintech-input bg-white rounded-lg px-2.5 py-1.5 text-xs tabular-nums text-slate-900 text-right">
                    </div>
                    <div class="col-span-9 sm:col-span-2 text-right">
                        <span id="cq-line-sub-${ln.uid}" class="text-xs font-semibold text-slate-800 tabular-nums">${_esc(_fmtMXN(sub))}</span>
                    </div>
                    <div class="col-span-3 sm:col-span-1 text-right">
                        <button type="button" onclick="removeCommerceDraftLine(${ln.uid})" aria-label="Quitar concepto" class="h-7 w-7 rounded-lg text-slate-400 hover:text-red-600 hover:bg-red-50 inline-flex items-center justify-center transition">✕</button>
                    </div>
                </div>
            `;
        }).join('');

        _recomputeDraftTotal();
    }

    function _recomputeDraftTotal() {
        let total = 0;
        commState.draftLines.forEach(ln => {
            const qty = Math.max(0, Number(ln.quantity) || 0);
            const price = Math.max(0, Number(ln.unit_price) || 0);
            const sub = Math.round(qty * price * 100) / 100;
            total += sub;
            const subEl = document.getElementById(`cq-line-sub-${ln.uid}`);
            if (subEl) subEl.innerText = _fmtMXN(sub);
        });
        const totalEl = document.getElementById('cq-live-total');
        if (totalEl) totalEl.innerText = _fmtMXN(total);
    }

    function addCommerceQuoteLineFromCatalog() {
        const picker = document.getElementById('cq-catalog-picker');
        const itemId = Number(picker?.value);
        if (!Number.isSafeInteger(itemId) || itemId <= 0) {
            addCommerceQuoteLine();
            return;
        }
        const cat = commState.catalogItems.find(it => Number(it.id) === itemId);
        if (!cat) return;
        commState.draftLines.push({
            uid: commState.nextDraftLineUid++,
            item_id: cat.id,
            description: cat.name,
            quantity: '1',
            unit_price: Number(cat.unit_price).toFixed(2),
        });
        if (picker) picker.value = '';
        _renderDraftLines();
    }

    function addCommerceQuoteLine() {
        commState.draftLines.push({
            uid: commState.nextDraftLineUid++,
            item_id: null,
            description: '',
            quantity: '1',
            unit_price: '0.00',
        });
        _renderDraftLines();
    }

    function updateCommerceDraftLine(uid, field, value) {
        const ln = commState.draftLines.find(x => x.uid === uid);
        if (!ln) return;
        ln[field] = value;
        _recomputeDraftTotal();
    }

    function removeCommerceDraftLine(uid) {
        commState.draftLines = commState.draftLines.filter(x => x.uid !== uid);
        _renderDraftLines();
    }

    function setCommerceQuoteNextActionPreset(days) {
        const input = document.getElementById('cq-next-action-at');
        if (input) input.value = _localDateTimeFromOffsetDays(days, 10);
    }

    let afterQuoteSave = null;
    async function openCommerceQuoteModal(defaultKind = 'lead', preselectContactId = null, options = {}) {
        const modal = document.getElementById('commerce-quote-modal');
        if (!modal || !_canWriteCommerce()) return;
        afterQuoteSave = options?.onSaved;
        const dupQuote = (options && options.duplicateFrom && typeof options.duplicateFrom === 'object')
            ? options.duplicateFrom
            : null;
        document.getElementById('cq-error')?.classList.add('hidden');
        document.getElementById('cq-form')?.reset();

        const titleEl = document.getElementById('commerce-quote-modal-title');
        if (titleEl) {
            titleEl.innerText = dupQuote
                ? `Duplicar Cotización (${dupQuote.quote_number || ''})`
                : 'Nueva Cotización';
        }

        commState.draftLines = [];
        commState.nextDraftLineUid = 1;

        const nextInput = document.getElementById('cq-next-action-at');
        if (nextInput) nextInput.value = _localDateTimeFromOffsetDays(1, 10);

        const session = ++quoteSession;
        const kind = defaultKind === 'customer' ? 'customer' : 'lead';
        cq('lines-container').replaceChildren();
        cq('form').querySelector('[onclick="addCommerceQuoteLine()"]').disabled = true;
        cq('valid').value = '';
        cq('terms').disabled = Boolean(dupQuote);
        cq('live-total').textContent = _fmtMXN(0);
        cq('picker-row').classList.add('hidden');
        cq('form').scrollTop = 0;
        modal.classList.remove('hidden');
        setupQuoteContacts(kind, preselectContactId);
        try {
            await _fetchActiveCatalog();
        } catch {
            if (session !== quoteSession) return;
            commState.catalogItems = [];
        }
        if (session !== quoteSession) return;
        cq('form').querySelector('[onclick="addCommerceQuoteLine()"]').disabled = false;
        cq('terms').disabled = false;
        _populateCatalogPicker();
        if (dupQuote && Array.isArray(dupQuote.items) && dupQuote.items.length > 0) {
            commState.draftLines = dupQuote.items.map(ln => ({
                uid: commState.nextDraftLineUid++,
                item_id: ln.item_id ?? null,
                description: String(ln.description || ''),
                quantity: String(ln.quantity ?? 1),
                unit_price: Number(ln.unit_price ?? 0).toFixed(2),
            }));
            // Keep agreed conditions editable, never copy the original team's follow-up.
            cq('terms').value = dupQuote.customer_terms || '';
            _renderDraftLines();
        } else if (commState.catalogItems.length === 0) {
            addCommerceQuoteLine();
        } else {
            _renderDraftLines();
        }

    }

    async function duplicateCommerceQuote(quoteId, btnEl) {
        const numId = Number(quoteId);
        if (!Number.isSafeInteger(numId) || numId <= 0) return;

        const _runDuplicate = async () => {
            try {
                let quote = commState.quotesById.get(numId) || null;
                if (!quote || !Array.isArray(quote.items) || quote.items.length === 0) {
                    const res = await fetch(`/api/commerce/quotes/${numId}`, {
                        credentials: 'same-origin',
                        headers: _headersJson(false),
                    });
                    if (res.status === 401) {
                        if (typeof mostrarAuthView === 'function') mostrarAuthView();
                        return;
                    }
                    if (!res.ok) {
                        const errData = await res.json().catch(() => ({}));
                        throw new Error(errData?.detail || `HTTP ${res.status}`);
                    }
                    quote = await res.json();
                    if (quote && quote.id) {
                        commState.quotesById.set(Number(quote.id), quote);
                    }
                }
                const kind = quote.contact_type === 'customer' ? 'customer' : 'lead';
                const contactId = kind === 'customer' ? quote.customer_id : quote.lead_id;
                await openCommerceQuoteModal(kind, contactId, { duplicateFrom: quote });
            } catch (err) {
                if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                    NuraUI.toast(err.message || 'No se pudo cargar la cotización para duplicar.', { type: 'error' });
                }
            }
        };

        if (btnEl && typeof NuraUI !== 'undefined' && typeof NuraUI.withButtonLoading === 'function') {
            await NuraUI.withButtonLoading(btnEl, 'Cargando...', _runDuplicate);
        } else {
            await _runDuplicate();
        }
    }

    function closeCommerceQuoteModal() {
        afterQuoteSave = null;
        clearTimeout(contactTimer);
        ++quoteSession;
        ++commState.contactLoadSeq;
        document.getElementById('commerce-quote-modal')?.classList.add('hidden');
    }

    async function handleCommerceQuoteSubmit(e) {
        e.preventDefault();
        const errBox = document.getElementById('cq-error');
        const submitBtn = document.getElementById('cq-submit-btn');
        errBox?.classList.add('hidden');

        if (cq('lookup').disabled) return;
        const refreshProfile = afterQuoteSave;
        const [contactKind, rawId] = cq('contact-select').value.split(':');
        const contactId = Number(rawId);
        const nextActionAt = (document.getElementById('cq-next-action-at')?.value || '').trim();
        const notes = (document.getElementById('cq-notes')?.value || '').trim();

        const showErr = (msg) => {
            if (errBox) {
                errBox.innerText = msg;
                errBox.classList.remove('hidden');
            }
        };

        if (!Number.isSafeInteger(contactId) || contactId <= 0) {
            showErr('Selecciona un cliente activo.');
            return;
        }
        if (commState.draftLines.length === 0) {
            showErr('Agrega al menos un concepto a la cotización.');
            return;
        }

        const preparedItems = [];
        for (const ln of commState.draftLines) {
            const desc = String(ln.description || '').trim();
            const qty = Number(ln.quantity);
            const price = Number(ln.unit_price);
            if (!desc) {
                showErr('Todos los conceptos deben tener una descripción.');
                return;
            }
            if (!Number.isFinite(qty) || qty <= 0) {
                showErr('La cantidad debe ser mayor a 0.');
                return;
            }
            if (!Number.isFinite(price) || price < 0) {
                showErr('El precio unitario no puede ser negativo.');
                return;
            }
            preparedItems.push({
                item_id: ln.item_id || null,
                description: desc,
                quantity: qty,
                unit_price: price,
            });
        }

        if (!nextActionAt) {
            showErr('Define una fecha de próxima acción para dar seguimiento a la cotización.');
            return;
        }

        const payload = {
            status: 'quoted',
            next_action_at: new Date(nextActionAt).toISOString(),
            notes: notes || null,
            valid_until: cq('valid').value || null,
            customer_terms: cq('terms').value.trim() || null,
            items: preparedItems,
        };
        if (contactKind === 'customer') {
            payload.customer_id = contactId;
        } else {
            payload.lead_id = contactId;
        }

        await NuraUI.withButtonLoading(submitBtn, 'Creando...', async () => {
            try {
                const res = await fetch('/api/commerce/quotes', {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: _headersJson(true),
                    body: JSON.stringify(payload),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
                }
                if (data && data.id) {
                    commState.quotesById.set(Number(data.id), data);
                }
                closeCommerceQuoteModal();
                refreshProfile?.();
                Activation.refresh();
                loadCommerceQuotes();
                if (typeof loadDashboardSummary === 'function') loadDashboardSummary();
                if (typeof loadDailyQueue === 'function') loadDailyQueue();
                NuraUI.toast(`Cotización ${data.quote_number || ''} creada correctamente`, { type: 'success' });
                if (data && data.id) {
                    openWhatsAppPrepareModal({
                        mode: 'commerce_quote',
                        quoteId: Number(data.id),
                        quoteObj: data,
                        justCreated: true,
                    });
                }
            } catch (err) {
                showErr(err.message || 'No se pudo crear la cotización.');
            }
        });
    }

    // =========================================================================
    // 3. MODAL: CAMBIAR ESTATUS DE COTIZACION
    // =========================================================================
    function syncCommerceStatusModalUI() {
        const st = document.getElementById('cs-status')?.value || 'quoted';
        const isOpen = st === 'quoted' || st === 'follow_up';
        const wrap = document.getElementById('cs-next-action-wrap');
        const input = document.getElementById('cs-next-action-at');
        if (wrap) wrap.classList.toggle('hidden', !isOpen);
        if (input) {
            input.required = isOpen;
            if (isOpen && !input.value) {
                input.value = _localDateTimeFromOffsetDays(1, 10);
            }
        }
    }

    function openCommerceStatusModal(quoteId, sale = false) {
        const quote = commState.quotesById.get(Number(quoteId));
        const modal = document.getElementById('commerce-status-modal');
        if (modal) modal.dataset.sale = sale ? '1' : '0';
        if (!quote || !modal) return;

        document.getElementById('cs-error')?.classList.add('hidden');
        document.getElementById('cs-quote-id').value = String(quote.id);
        document.getElementById('cs-subtitle').innerText = `${quote.quote_number} · ${quote.contact_name} · ${_fmtMXN(quote.total_amount)}`;
        document.getElementById('cs-status').value = quote.status || 'quoted';
        document.getElementById('cs-next-action-at').value = _isoToLocalInputValue(quote.next_action_at);
        document.getElementById('cs-notes').value = quote.notes || '';
        document.getElementById('cs-valid').value = quote.valid_until || '';
        document.getElementById('cs-terms').value = quote.customer_terms || '';
        for (const id of ['cs-status', 'cs-next-action-at', 'cs-notes', 'cs-terms', 'cs-valid']) {
            const el = document.getElementById(id);
            el.dataset.initial = el.value;
        }
        const statusField = document.getElementById('cs-status');
        const info = document.getElementById('cs-sale-info');
        const convert = quote.lead_id && !quote.converted_customer_id;
        info.hidden = !sale;
        info.textContent = 'Al continuar, la cotización quedará ganada aunque canceles el cobro. ' +
            (convert ? 'Primero tendrás que completar el expediente del cliente. ' : '') +
            'El pago se confirma por separado.';
        document.getElementById('commerce-status-modal-title').textContent = sale ? 'Registrar venta' : 'Estatus y notas';
        document.getElementById('cs-submit-btn').textContent = sale ? 'Marcar ganada y continuar' : 'Guardar cambios';
        statusField.parentElement.hidden = sale;
        document.getElementById('cs-terms').parentElement.hidden = sale;
        if (sale) statusField.value = 'closed_won';
        modal.firstElementChild.scrollTop = 0;
        syncCommerceStatusModalUI();
        modal.classList.remove('hidden');
    }

    function closeCommerceStatusModal() {
        document.getElementById('commerce-status-modal')?.classList.add('hidden');
    }

    async function handleCommerceStatusSubmit(e) {
        e.preventDefault();
        const errBox = document.getElementById('cs-error');
        const submitBtn = document.getElementById('cs-submit-btn');
        errBox?.classList.add('hidden');

        const quoteId = Number(document.getElementById('cs-quote-id')?.value);
        const resumeSale = document.getElementById('commerce-status-modal').dataset.sale === '1';
        const status = document.getElementById('cs-status')?.value || 'quoted';
        const nextAt = (document.getElementById('cs-next-action-at')?.value || '').trim();
        const notes = (document.getElementById('cs-notes')?.value || '').trim();
        const isOpen = status === 'quoted' || status === 'follow_up';

        if (isOpen && !nextAt) {
            if (errBox) {
                errBox.innerText = 'La fecha de próxima acción es obligatoria mientras la cotización siga abierta.';
                errBox.classList.remove('hidden');
            }
            return;
        }

        // Avoid overwriting untouched fields or shifting an existing follow-up time.
        const changed = id => {
            const el = document.getElementById(id);
            return el.value !== el.dataset.initial;
        };
        const payload = {};
        if (changed('cs-status')) payload.status = status;
        if (isOpen && changed('cs-next-action-at')) payload.next_action_at = new Date(nextAt).toISOString();
        if (changed('cs-notes')) payload.notes = notes || null;
        if (changed('cs-valid')) payload.valid_until = document.getElementById('cs-valid').value || null;
        if (changed('cs-terms')) payload.customer_terms = document.getElementById('cs-terms').value.trim() || null;
        if (!Object.keys(payload).length) {
            closeCommerceStatusModal();
            return;
        }

        await NuraUI.withButtonLoading(submitBtn, 'Guardando...', async () => {
            try {
                const res = await fetch(`/api/commerce/quotes/${quoteId}`, {
                    method: 'PATCH',
                    credentials: 'same-origin',
                    headers: _headersJson(true),
                    body: JSON.stringify(payload),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
                }
                commState.quotesById.set(quoteId, data);
                Directory.refreshProfile();
                closeCommerceStatusModal();
                await loadCommerceQuotes();
                if (typeof loadDashboardSummary === 'function') loadDashboardSummary();
                if (typeof loadDailyQueue === 'function') loadDailyQueue();
                NuraUI.toast(`Cotización actualizada (${data.quote_number || ''})`, { type: 'success' });
                if (
                    payload.status === 'closed_won' && data.status === 'closed_won' &&
                    data.contact_type === 'lead' &&
                    data.lead_id &&
                    data.lead_stage !== 'CONVERTED'
                ) {
                    promptVoluntaryLeadConversion({
                        resumeQuoteId: resumeSale && NuraSales.canCollect() ? quoteId : null,
                        leadId: data.lead_id,
                        contactName: data.contact_name,
                        quoteNumber: data.quote_number,
                    });
                } else if (resumeSale && payload.status === 'closed_won' && NuraSales.canCollect()) {
                    NuraSales.start(quoteId);
                }
            } catch (err) {
                if (errBox) {
                    errBox.innerText = err.message || 'No se pudo actualizar el estatus.';
                    errBox.classList.remove('hidden');
                }
            }
        });
    }

    // =========================================================================
    // 4. Catalog workspace. Only the add/edit form opens over the page.
    const cc = id => document.getElementById('cc-'+id);
    let catalogVersion=0, photoVersion=0, photoValue, kind='all';
    const photoUrl = item => '/api/commerce/items/'+Number(item.id)+'/photo?v='+encodeURIComponent(item.updated_at||'');
    function openCommerceCatalogFromNav() {
        closeMobileDrawer({restoreFocus:false});
        switchTab('commerce-catalog');
    }
    function showCatalogEditor(title) {
        if (!_canWriteCommerce() || !hasModule('COMMERCE')) return;
        document.getElementById('commerce-catalog-modal-title').textContent=title;
        document.getElementById('commerce-catalog-modal').classList.remove('hidden');
        cc('name').focus();
    }
    function openCommerceCatalogModal() {
        resetCommerceCatalogForm();
        showCatalogEditor('Nuevo producto o servicio');
    }
    function closeCommerceCatalogModal() {
        document.getElementById('commerce-catalog-modal').classList.add('hidden');
        resetCommerceCatalogForm();
    }
    function preview(src) {
        cc('preview').hidden=cc('clear').hidden=!src;
        if (src) cc('preview').src=src;
        else cc('preview').removeAttribute('src');
    }
    cc('clear').onclick=()=>{
        ++photoVersion;
        photoValue=null;
        cc('file').value='';
        preview(null);
        cc('error').classList.add('hidden');
        cc('submit-btn').disabled=false;
    };
    cc('file').onchange=async()=>{
        const file=cc('file').files[0];
        if (!file) return;
        const ticket=++photoVersion;
        cc('submit-btn').disabled=true;
        cc('error').classList.add('hidden');
        const url=URL.createObjectURL(file);
        try {
            if (file.size>12*1024*1024 || !['image/jpeg','image/png','image/webp'].includes(file.type)) throw Error();
            const img=new Image();
            img.src=url;
            await img.decode();
            if (ticket!==photoVersion) return;
            const scale=Math.min(1,960/Math.max(img.naturalWidth,img.naturalHeight));
            const canvas=document.createElement('canvas');
            canvas.width=Math.max(1,Math.round(img.naturalWidth*scale));
            canvas.height=Math.max(1,Math.round(img.naturalHeight*scale));
            const ctx=canvas.getContext('2d');
            ctx.fillStyle='white';
            ctx.fillRect(0,0,canvas.width,canvas.height);
            ctx.drawImage(img,0,0,canvas.width,canvas.height);
            const data=canvas.toDataURL('image/jpeg',0.86);
            if (!data.startsWith('data:image/jpeg;base64,')) throw Error();
            photoValue=data.split(',')[1];
            preview(data);
        } catch {
            if (ticket!==photoVersion) return;
            cc('file').value='';
            cc('error').textContent='No se cargó la foto. Usa JPG, PNG o WebP de hasta 12 MB.';
            cc('error').classList.remove('hidden');
        } finally {
            URL.revokeObjectURL(url);
            if (ticket===photoVersion) cc('submit-btn').disabled=false;
        }
    };

    function resetCommerceCatalogForm() {
        ++photoVersion;
        photoValue=undefined;
        preview(null);
        cc('submit-btn').disabled=false;
        commState.editingCatalogItemId = null;
        document.getElementById('cc-error')?.classList.add('hidden');
        document.getElementById('cc-form')?.reset();
        const typeEl = document.getElementById('cc-type');
        if (typeEl) typeEl.value = 'service';
        const btn = document.getElementById('cc-submit-btn');
        if (btn) btn.innerText = '+ Agregar al catálogo';
        document.getElementById('cc-cancel-edit-btn')?.classList.add('hidden');
    }

    function editCommerceCatalogItem(itemId) {
        const item = commState.catalogItems.find(it => Number(it.id) === Number(itemId));
        if (!item) return;
        resetCommerceCatalogForm();
        showCatalogEditor('Editar producto o servicio');
        if (item.has_photo) preview(photoUrl(item));
        commState.editingCatalogItemId = item.id;
        document.getElementById('cc-error')?.classList.add('hidden');
        document.getElementById('cc-name').value = item.name || '';
        document.getElementById('cc-type').value = item.item_type || 'service';
        document.getElementById('cc-price').value = Number(item.unit_price || 0).toFixed(2);
        document.getElementById('cc-desc').value = item.description || '';
        const btn = document.getElementById('cc-submit-btn');
        if (btn) btn.innerText = 'Guardar cambios';
        document.getElementById('cc-cancel-edit-btn')?.classList.remove('hidden');
        document.getElementById('cc-name')?.focus();
    }

    function focusCommerceCatalogCreate() { openCommerceCatalogModal(); }
    function renderCatalog() {
        const fold = value=>String(value||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
        const search=fold(cc('search').value.trim());
        const items=commState.catalogItems.filter(it=>(kind==='all'||kind===it.item_type) &&
            fold(it.name+' '+(it.description||'')).includes(search));
        for (const b of cc('filters').children) b.setAttribute('aria-pressed',String(b.dataset.type===kind));
        cc('count').textContent=items.length+' de '+commState.catalogItems.length+' en el catálogo';
        const canWrite=_canWriteCommerce();
        cc('items-list').innerHTML=items.map(it=>{
            const product=it.item_type==='product';
            const id=Number(it.id);
            const icon=product?'M3 7l9-4 9 4v10l-9 4-9-4z M3 7l9 4 9-4M12 11v10M8 5l9 4':
                'M3 12h18M12 3v18M6 6l12 12M6 18L18 6';
            return `<article>
                <div class="cc-media"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="${icon}"/></svg>
                    ${it.has_photo?`<img loading="lazy" alt="" src="${photoUrl(it)}" onerror="this.remove()">`:''}
                </div>
                <div class="cc-info">
                    <small>${product?'Producto':'Servicio'}</small>
                    <h2>${_esc(it.name)}</h2>
                    ${it.description?`<p>${_esc(it.description)}</p>`:''}
                    <strong>${_fmtMXN(it.unit_price)}</strong>
                </div>
                ${canWrite?`<footer><button type="button" onclick="editCommerceCatalogItem(${id})">Editar</button>
                    <button type="button" onclick="deactivateCommerceCatalogItem(${id},this)">Desactivar</button></footer>`:''}
            </article>`;
        }).join('') || '<p class="cc-empty">'+(commState.catalogItems.length?
            'Sin coincidencias. Prueba otro nombre o filtro.':'Tu catálogo está vacío.'+
            (canWrite?' Agrega tu primer producto o servicio.':''))+'</p>';
    }
    function resetCatalogPage() {
        ++catalogVersion;
        closeCommerceCatalogModal();
        kind='all';
        commState.catalogItems=[];
        cc('search').value='';
        cc('items-list').replaceChildren();
        cc('count').textContent='';
        cc('new').hidden=true;
    }
    window.resetCatalogPage=resetCatalogPage;
    window.loadCatalogPage=()=>{
        resetCatalogPage();
        cc('new').hidden=!_canWriteCommerce();
        return loadCommerceCatalogList();
    };
    async function loadCommerceCatalogList() {
        const ticket=++catalogVersion;
        cc('items-list').innerHTML='<p>Cargando catálogo…</p>';
        cc('search').disabled=true;
        cc('filters').inert=true;
        try {
            const res=await fetch('/api/commerce/items',{credentials:'same-origin',cache:'no-store'});
            if (!res.ok) throw Error();
            const data=await res.json();
            if (ticket!==catalogVersion) return;
            if (!Array.isArray(data.items)) throw Error();
            commState.catalogItems=data.items;
            _populateCatalogPicker();
            cc('search').disabled=false;
            cc('filters').inert=false;
            renderCatalog();
        } catch {
            if (ticket!==catalogVersion) return;
            cc('count').textContent='';
            cc('items-list').innerHTML='<p class="cc-empty">No se pudo cargar el catálogo. <button type="button">Reintentar</button></p>';
            cc('items-list').querySelector('button').onclick=loadCommerceCatalogList;
        }
    }
    cc('search').oninput=renderCatalog;
    cc('filters').onclick=e=>{
        if (!e.target.dataset.type) return;
        kind=e.target.dataset.type;
        renderCatalog();
    };

    async function handleCommerceCatalogSubmit(e) {
        e.preventDefault();
        const errBox = document.getElementById('cc-error');
        const submitBtn = document.getElementById('cc-submit-btn');
        errBox?.classList.add('hidden');

        const name = (document.getElementById('cc-name')?.value || '').trim();
        const item_type = document.getElementById('cc-type')?.value || 'service';
        const unit_price = Number(document.getElementById('cc-price')?.value);
        const description = (document.getElementById('cc-desc')?.value || '').trim() || null;

        if (!name || !Number.isFinite(unit_price) || unit_price < 0) {
            if (errBox) {
                errBox.innerText = 'Ingresa un nombre válido y un precio mayor o igual a $0.00.';
                errBox.classList.remove('hidden');
            }
            return;
        }

        const isEdit = Boolean(commState.editingCatalogItemId);
        const url = isEdit ? `/api/commerce/items/${commState.editingCatalogItemId}` : '/api/commerce/items';
        const method = isEdit ? 'PATCH' : 'POST';

        await NuraUI.withButtonLoading(submitBtn, 'Guardando...', async () => {
            try {
                const res = await fetch(url, {
                    method,
                    credentials: 'same-origin',
                    headers: _headersJson(true),
                    body: JSON.stringify({ name, item_type, unit_price, description, photo_base64:photoValue }),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
                }
                closeCommerceCatalogModal();
                if (!isEdit) { kind='all'; cc('search').value=''; }
                Activation.refresh();
                await loadCommerceCatalogList();
                NuraUI.toast(isEdit ? 'Ítem actualizado' : 'Ítem agregado al catálogo', { type: 'success' });
            } catch (err) {
                if (errBox) {
                    errBox.innerText = err.message || 'No se pudo guardar el ítem.';
                    errBox.classList.remove('hidden');
                }
            }
        });
    }

    const busyCatalogDeactivateIds = new Set();
    async function deactivateCommerceCatalogItem(itemId, btnEl) {
        const numId = Number(itemId);
        if (!Number.isSafeInteger(numId) || numId <= 0 || busyCatalogDeactivateIds.has(numId)) return;
        const item = commState.catalogItems.find(it => Number(it.id) === numId);
        const confirmed = typeof NuraUI !== 'undefined' && NuraUI.confirm
            ? await NuraUI.confirm({
                title: 'Quitar del catálogo',
                message: `¿Desactivar "${item ? item.name : 'este ítem'}" del catálogo? Las cotizaciones ya creadas conservarán su historial.`,
                confirmText: 'Desactivar',
                cancelText: 'Cancelar',
                variant: 'danger',
            })
            : true;
        if (!confirmed) return;

        busyCatalogDeactivateIds.add(numId);
        const _runDeactivate = async () => {
            try {
                const res = await fetch(`/api/commerce/items/${numId}`, {
                    method: 'DELETE',
                    credentials: 'same-origin',
                    headers: _headersJson(true),
                });
                if (!res.ok) {
                    const data = await res.json().catch(() => ({}));
                    throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
                }
                if (commState.editingCatalogItemId === numId) {
                    resetCommerceCatalogForm();
                }
                await loadCommerceCatalogList();
                NuraUI.toast('Ítem desactivado del catálogo', { type: 'success' });
            } catch (err) {
                if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                    NuraUI.toast(err.message || 'No se pudo desactivar el ítem', { type: 'error' });
                }
            }
        };
        try {
            if (btnEl && typeof NuraUI !== 'undefined' && typeof NuraUI.withButtonLoading === 'function') {
                await NuraUI.withButtonLoading(btnEl, 'Quitando...', _runDeactivate);
            } else {
                await _runDeactivate();
            }
        } finally {
            busyCatalogDeactivateIds.delete(numId);
        }
    }

    function rerenderCommerceViewsOnLangChange() {
        if (commState.quotesPayload) {
            renderCommerceQuotes(commState.quotesPayload);
        }
    }

    window.loadCommerceWorkspace = loadCommerceWorkspace;
    window.loadCommerceQuotes = loadCommerceQuotes;
    window.setCommerceStatusFilter = setCommerceStatusFilter;
    window.debounceCommerceQuoteSearch = debounceCommerceQuoteSearch;
    window.openCommerceQuoteWhatsApp = openCommerceQuoteWhatsApp;
    window.openWhatsAppPrepareModal = openWhatsAppPrepareModal;
    window.closeWhatsAppPrepareModal = closeWhatsAppPrepareModal;
    window.sharePreparedQuote = () => NuraSales.pdf('quotes', wapState.quoteId);
    window.handleWhatsAppPrintQuoteClick = handleWhatsAppPrintQuoteClick;
    window.handleWhatsAppCopyMessageClick = handleWhatsAppCopyMessageClick;
    window.handleWhatsAppOpenClick = handleWhatsAppOpenClick;
    window.handleWhatsAppConfirmSendClick = handleWhatsAppConfirmSendClick;
    window.focusCommerceCatalogCreate = focusCommerceCatalogCreate;
    window.promptVoluntaryLeadConversion = promptVoluntaryLeadConversion;
    window.closeCommerceWonConvertModal = closeCommerceWonConvertModal;
    window.confirmVoluntaryLeadConversionFromQuote = confirmVoluntaryLeadConversionFromQuote;
    window.buildCommerceQuotePrintHtml = buildCommerceQuotePrintHtml;
    window.printCommerceQuote = printCommerceQuote;
    window.addCommerceQuoteLineFromCatalog = addCommerceQuoteLineFromCatalog;
    window.addCommerceQuoteLine = addCommerceQuoteLine;
    window.updateCommerceDraftLine = updateCommerceDraftLine;
    window.removeCommerceDraftLine = removeCommerceDraftLine;
    window.setCommerceQuoteNextActionPreset = setCommerceQuoteNextActionPreset;
    window.openCommerceQuoteModal = openCommerceQuoteModal;
    window.duplicateCommerceQuote = duplicateCommerceQuote;
    window.closeCommerceQuoteModal = closeCommerceQuoteModal;
    window.handleCommerceQuoteSubmit = handleCommerceQuoteSubmit;
    window.syncCommerceStatusModalUI = syncCommerceStatusModalUI;
    window.profileQuoteAction = (quote, action) => {
        if (!_canWriteCommerce() || !hasModule('COMMERCE')) return;
        commState.quotesById.set(quote.id,quote);
        if (action === 'send') openCommerceQuoteWhatsApp(quote.id);
        if (action === 'sale' && NuraSales.canCollect()) openCommerceStatusModal(quote.id,true);
    };
    window.openCommerceStatusModal = openCommerceStatusModal;
    window.closeCommerceStatusModal = closeCommerceStatusModal;
    window.handleCommerceStatusSubmit = handleCommerceStatusSubmit;
    window.openCommerceCatalogModal = openCommerceCatalogModal;
    window.openCommerceCatalogFromNav = openCommerceCatalogFromNav;
    window.closeCommerceCatalogModal = closeCommerceCatalogModal;
    window.resetCommerceCatalogForm = resetCommerceCatalogForm;
    window.editCommerceCatalogItem = editCommerceCatalogItem;
    window.handleCommerceCatalogSubmit = handleCommerceCatalogSubmit;
    window.deactivateCommerceCatalogItem = deactivateCommerceCatalogItem;
    window.rerenderCommerceViewsOnLangChange = rerenderCommerceViewsOnLangChange;
})();
