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
        quoteContactKind: 'lead', // 'lead' | 'customer'
        contactLoadSeq: 0,
        draftLines: [],
        nextDraftLineUid: 1,
        editingCatalogItemId: null,
    };

    const STATUS_META = {
        quoted: {
            label: 'Cotizado',
            badge: 'bg-blue-50 text-blue-700 border-blue-200',
        },
        follow_up: {
            label: 'Seguimiento',
            badge: 'bg-amber-50 text-amber-800 border-amber-200',
        },
        closed_won: {
            label: 'Ganado',
            badge: 'bg-emerald-50 text-emerald-700 border-emerald-200',
        },
        closed_lost: {
            label: 'Perdido',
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

    function _localDateTimeFromOffsetDays(days, fixedHour = null) {
        const d = new Date(Date.now() + Number(days) * 24 * 60 * 60 * 1000);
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

    function setCommerceStatusFilter(statusVal) {
        commState.statusFilter = statusVal || 'all';
        _syncStatusFilterPills();
        loadCommerceQuotes();
    }

    function debounceCommerceQuoteSearch() {
        clearTimeout(commState.searchTimer);
        commState.searchTimer = setTimeout(() => loadCommerceQuotes(), 240);
    }

    function _syncStatusFilterPills() {
        const statuses = ['all', 'quoted', 'follow_up', 'closed_won', 'closed_lost'];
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

        const searchVal = (document.getElementById('comm-quote-search')?.value || '').trim();
        const params = new URLSearchParams();
        if (commState.statusFilter && commState.statusFilter !== 'all') {
            params.set('status', commState.statusFilter);
        }
        if (searchVal) params.set('search', searchVal);

        const qs = params.toString() ? `?${params.toString()}` : '';
        try {
            const res = await fetch(`/api/commerce/quotes${qs}`, {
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

    function renderCommerceQuotes(data) {
        if (!data || typeof data !== 'object') return;
        commState.quotesById.clear();

        const openAmt = Number(data.open_pipeline_amount || 0);
        const openCount = Number(data.open_quotes_count || 0);
        const counts = data.counts || {};
        const items = Array.isArray(data.items) ? data.items : [];

        const kpiEl = document.getElementById('comm-kpi-open-pipeline');
        if (kpiEl) kpiEl.innerText = _fmtMXN(openAmt);

        const subEl = document.getElementById('comm-kpi-open-sub');
        if (subEl) {
            const qWord = openCount === 1 ? 'cotización abierta' : 'cotizaciones abiertas';
            subEl.innerText = `${openCount} ${qWord} (Cotizado y Seguimiento)`;
        }

        const setTxt = (id, val) => {
            const el = document.getElementById(id);
            if (el) el.innerText = String(val ?? 0);
        };
        setTxt('comm-kpi-quoted', counts.quoted || 0);
        setTxt('comm-kpi-followup', counts.follow_up || 0);
        setTxt('comm-kpi-won', counts.closed_won || 0);
        setTxt('comm-kpi-lost', counts.closed_lost || 0);

        setTxt('comm-cnt-all', counts.all || 0);
        setTxt('comm-cnt-quoted', counts.quoted || 0);
        setTxt('comm-cnt-follow_up', counts.follow_up || 0);
        setTxt('comm-cnt-closed_won', counts.closed_won || 0);
        setTxt('comm-cnt-closed_lost', counts.closed_lost || 0);

        _syncStatusFilterPills();

        const tbody = document.getElementById('comm-quotes-tbody');
        if (!tbody) return;

        if (items.length === 0) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="5" class="py-12 px-4 text-center">
                        <p class="text-sm font-semibold text-slate-700">Sin cotizaciones en esta vista</p>
                        <p class="text-xs text-slate-400 mt-1">Crea una nueva cotización para enviarla por WhatsApp y dar seguimiento.</p>
                    </td>
                </tr>
            `;
            return;
        }

        const nowMs = Date.now();
        const canWrite = _canWriteCommerce();

        tbody.innerHTML = items.map(q => {
            commState.quotesById.set(Number(q.id), q);
            const meta = STATUS_META[q.status] || { label: q.status, badge: 'bg-slate-100 text-slate-600 border-slate-200' };
            const isCustomer = q.contact_type === 'customer';
            const contactBadge = isCustomer
                ? '<span class="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-violet-50 text-violet-700 border border-violet-200">Cliente</span>'
                : '<span class="text-[10px] font-medium px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-200">Prospecto</span>';

            const lineCount = Array.isArray(q.items) ? q.items.length : 0;
            const lineLabel = lineCount === 1 ? '1 concepto' : `${lineCount} conceptos`;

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
                        ${q.notes ? `<p class="text-[11px] text-slate-400 truncate max-w-[240px] mt-0.5">${_esc(q.notes)}</p>` : ''}
                    </td>
                    <td class="py-3.5 px-4 align-middle">
                        <div class="flex items-center gap-1.5 flex-wrap">
                            <span class="text-xs font-semibold text-slate-900">${_esc(q.contact_name)}</span>
                            ${contactBadge}
                        </div>
                        <p class="text-[11px] text-slate-500 mt-0.5 font-mono">
                            ${q.contact_code ? _esc(q.contact_code) : ''}${q.contact_code && q.contact_phone ? ' · ' : ''}${q.contact_phone ? _esc(q.contact_phone) : 'Sin teléfono'}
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
                            <button type="button" onclick="openCommerceQuoteWhatsApp(${Number(q.id)})" class="py-1.5 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-semibold whitespace-nowrap transition">
                                Enviar WhatsApp
                            </button>
                            <button type="button" data-comm-print-btn="true" onclick="printCommerceQuote(${Number(q.id)})" class="py-1.5 px-2.5 rounded-lg bg-white border border-slate-200 hover:bg-slate-100 text-slate-700 text-[11px] font-medium whitespace-nowrap transition" title="Imprimir o guardar PDF">
                                Imprimir / PDF
                            </button>
                            ${canWrite ? `
                            <button type="button" onclick="openCommerceStatusModal(${Number(q.id)})" class="py-1.5 px-3 rounded-lg bg-white border border-slate-200 hover:bg-slate-100 text-slate-700 text-[11px] font-medium whitespace-nowrap transition">
                                Cambiar estatus
                            </button>
                            ` : ''}
                        </div>
                    </td>
                </tr>
            `;
        }).join('');
    }

    function buildCommerceQuotePrintHtml(quoteId) {
        const quote = commState.quotesById.get(Number(quoteId));
        if (!quote) return '';
        const meta = STATUS_META[quote.status] || { label: quote.status };
        const contactTypeLabel = quote.contact_type === 'customer' ? 'Cliente' : 'Prospecto';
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
                        ${quote.contact_phone ? `<p class="text-slate-600">Tel: ${_esc(quote.contact_phone)}</p>` : ''}
                    </div>
                    <div class="space-y-1 text-right">
                        <p class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Detalle de Cotización</p>
                        <p class="text-sm font-bold font-mono text-slate-900">${_esc(quote.quote_number || '')}</p>
                        <p class="text-slate-600">Estatus: <strong>${_esc(meta.label)}</strong></p>
                        ${quote.created_at ? `<p class="text-slate-500">Emitida: ${_esc(_fmtDateShort(quote.created_at))}</p>` : ''}
                    </div>
                </div>

                <div class="rounded-xl border border-slate-200 overflow-hidden">
                    <table class="w-full text-left border-collapse">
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

                ${quote.notes ? `
                <div class="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs space-y-1">
                    <p class="text-[10px] font-bold uppercase tracking-wider text-slate-500">Notas y Condiciones</p>
                    <p class="text-slate-700 whitespace-pre-line leading-relaxed">${_esc(quote.notes)}</p>
                </div>
                ` : ''}
            </div>
        `;
    }

    function printCommerceQuote(quoteId) {
        const quote = commState.quotesById.get(Number(quoteId));
        if (!quote) return;
        const html = buildCommerceQuotePrintHtml(quoteId);
        if (typeof executePrint === 'function') {
            executePrint('COTIZACIÓN COMERCIAL', quote.quote_number || `COT-${quote.id}`, html);
        } else {
            window.print();
        }
    }

    function openCommerceQuoteWhatsApp(quoteId) {
        const quote = commState.quotesById.get(Number(quoteId));
        if (!quote) return;

        const digits = _normalizeWhatsAppPhone(quote.contact_phone);
        if (!digits) {
            if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                NuraUI.toast('Este contacto no tiene un teléfono válido registrado para WhatsApp.', { type: 'warning' });
            }
            return;
        }

        const firstName = String(quote.contact_name || 'cliente').trim().split(/\s+/)[0] || 'cliente';
        const lines = Array.isArray(quote.items) ? quote.items : [];
        const linesText = lines.map(ln => {
            const qtyTxt = _fmtQty(ln.quantity);
            return `• ${ln.description} (x${qtyTxt}) — ${_fmtMXN(ln.subtotal)}`;
        }).join('\n');

        const parts = [
            `Hola ${firstName}, te comparto tu cotización ${quote.quote_number}:`,
            '',
            linesText || '• Cotización personalizada',
            '',
            `Total: ${_fmtMXN(quote.total_amount)}`,
        ];
        if (quote.notes && String(quote.notes).trim()) {
            parts.push('', `Notas: ${String(quote.notes).trim()}`);
        }
        parts.push('', 'Quedo atento a cualquier duda o comentario.');

        const url = `https://wa.me/${digits}?text=${encodeURIComponent(parts.join('\n'))}`;
        window.open(url, '_blank', 'noopener,noreferrer');
    }

    // =========================================================================
    // 2. MODAL: NUEVA COTIZACION
    // =========================================================================
    async function _fetchActiveCatalog() {
        const res = await fetch('/api/commerce/items', {
            credentials: 'same-origin',
            headers: _headersJson(false),
        });
        if (!res.ok) return [];
        const data = await res.json().catch(() => ({ items: [] }));
        commState.catalogItems = Array.isArray(data.items) ? data.items : [];
        return commState.catalogItems;
    }

    function _populateCatalogPicker() {
        const picker = document.getElementById('cq-catalog-picker');
        if (!picker) return;
        if (commState.catalogItems.length === 0) {
            picker.innerHTML = '<option value="">Catálogo vacío — agrega conceptos libres o crea ítems en Catálogo</option>';
            return;
        }
        picker.innerHTML = '<option value="">— Seleccionar del catálogo —</option>' + commState.catalogItems.map(it => {
            const typeLbl = it.item_type === 'product' ? 'Producto' : 'Servicio';
            return `<option value="${Number(it.id)}">${_esc(it.name)} — ${_esc(_fmtMXN(it.unit_price))} (${typeLbl})</option>`;
        }).join('');
    }

    async function setCommerceQuoteContactKind(kind) {
        const normalized = kind === 'customer' ? 'customer' : 'lead';
        commState.quoteContactKind = normalized;
        const seq = ++commState.contactLoadSeq;

        const leadBtn = document.getElementById('cq-kind-lead');
        const custBtn = document.getElementById('cq-kind-customer');
        const labelEl = document.getElementById('cq-contact-label');
        const selectEl = document.getElementById('cq-contact-select');

        const activeCls = 'py-1.5 px-3 rounded-lg text-xs font-semibold bg-white text-slate-900 shadow-sm transition';
        const inactiveCls = 'py-1.5 px-3 rounded-lg text-xs font-medium text-slate-600 hover:text-slate-900 transition';
        if (leadBtn) {
            leadBtn.className = normalized === 'lead' ? activeCls : inactiveCls;
            leadBtn.setAttribute('aria-selected', normalized === 'lead' ? 'true' : 'false');
        }
        if (custBtn) {
            custBtn.className = normalized === 'customer' ? activeCls : inactiveCls;
            custBtn.setAttribute('aria-selected', normalized === 'customer' ? 'true' : 'false');
        }
        if (labelEl) {
            labelEl.innerText = normalized === 'customer' ? 'CLIENTE *' : 'PROSPECTO *';
        }
        if (!selectEl) return;

        selectEl.innerHTML = `<option value="">${normalized === 'customer' ? 'Cargando clientes activos...' : 'Cargando prospectos activos...'}</option>`;
        try {
            if (normalized === 'customer') {
                const res = await fetch('/api/customers?page=1&page_size=100&status=ACTIVE');
                if (seq !== commState.contactLoadSeq) return;
                const data = res.ok ? await res.json() : { items: [] };
                const activeCusts = (data.items || []).filter(c => c && c.status === 'ACTIVE');
                selectEl.innerHTML = '<option value="">— Selecciona un cliente activo —</option>' +
                    activeCusts.map(c => `<option value="${Number(c.id)}">${_esc(c.customer_number)} — ${_esc(c.full_legal_name)}</option>`).join('');
            } else {
                const res = await fetch('/api/leads?page=1&page_size=100');
                if (seq !== commState.contactLoadSeq) return;
                const data = res.ok ? await res.json() : { items: [] };
                const openLeads = (data.items || []).filter(l => l && !['CONVERTED', 'LOST'].includes(l.stage));
                selectEl.innerHTML = '<option value="">— Selecciona un prospecto activo —</option>' +
                    openLeads.map(l => `<option value="${Number(l.id)}">${_esc(l.lead_number)} — ${_esc(l.full_name)}</option>`).join('');
            }
        } catch (_) {
            if (seq !== commState.contactLoadSeq) return;
            selectEl.innerHTML = `<option value="">No se pudieron cargar ${normalized === 'customer' ? 'clientes' : 'prospectos'}</option>`;
        }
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
                    <div class="col-span-4 sm:col-span-2">
                        <input type="number" value="${_esc(ln.quantity)}" min="0.01" step="any" required placeholder="Cant."
                            oninput="updateCommerceDraftLine(${ln.uid}, 'quantity', this.value)"
                            class="w-full fintech-input bg-white rounded-lg px-2.5 py-1.5 text-xs tabular-nums text-slate-900 text-right">
                    </div>
                    <div class="col-span-5 sm:col-span-2">
                        <input type="number" value="${_esc(ln.unit_price)}" min="0" step="0.01" required placeholder="Precio"
                            oninput="updateCommerceDraftLine(${ln.uid}, 'unit_price', this.value)"
                            class="w-full fintech-input bg-white rounded-lg px-2.5 py-1.5 text-xs tabular-nums text-slate-900 text-right">
                    </div>
                    <div class="col-span-2 sm:col-span-2 text-right">
                        <span id="cq-line-sub-${ln.uid}" class="text-xs font-semibold text-slate-800 tabular-nums">${_esc(_fmtMXN(sub))}</span>
                    </div>
                    <div class="col-span-1 text-right">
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

    async function openCommerceQuoteModal(defaultKind = 'lead', preselectContactId = null) {
        const modal = document.getElementById('commerce-quote-modal');
        if (!modal) return;
        document.getElementById('cq-error')?.classList.add('hidden');
        document.getElementById('cq-form')?.reset();

        commState.draftLines = [];
        commState.nextDraftLineUid = 1;

        const nextInput = document.getElementById('cq-next-action-at');
        if (nextInput) nextInput.value = _localDateTimeFromOffsetDays(1, 10);

        modal.classList.remove('hidden');

        await Promise.all([
            setCommerceQuoteContactKind(defaultKind === 'customer' ? 'customer' : 'lead'),
            _fetchActiveCatalog(),
        ]);
        if (preselectContactId && Number.isSafeInteger(Number(preselectContactId))) {
            const contactSel = document.getElementById('cq-contact-select');
            if (contactSel) contactSel.value = String(Number(preselectContactId));
        }
        _populateCatalogPicker();
        if (commState.catalogItems.length === 0) {
            addCommerceQuoteLine();
        } else {
            _renderDraftLines();
        }
    }

    function closeCommerceQuoteModal() {
        document.getElementById('commerce-quote-modal')?.classList.add('hidden');
    }

    async function handleCommerceQuoteSubmit(e) {
        e.preventDefault();
        const errBox = document.getElementById('cq-error');
        const submitBtn = document.getElementById('cq-submit-btn');
        errBox?.classList.add('hidden');

        const contactKind = commState.quoteContactKind === 'customer' ? 'customer' : 'lead';
        const contactId = Number(document.getElementById('cq-contact-select')?.value);
        const nextActionAt = (document.getElementById('cq-next-action-at')?.value || '').trim();
        const notes = (document.getElementById('cq-notes')?.value || '').trim();

        const showErr = (msg) => {
            if (errBox) {
                errBox.innerText = msg;
                errBox.classList.remove('hidden');
            }
        };

        if (!Number.isSafeInteger(contactId) || contactId <= 0) {
            showErr(contactKind === 'customer' ? 'Selecciona un cliente activo.' : 'Selecciona un prospecto activo.');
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
            next_action_at: nextActionAt,
            notes: notes || null,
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
                closeCommerceQuoteModal();
                await loadCommerceQuotes();
                if (typeof loadDashboardSummary === 'function') loadDashboardSummary();
                if (typeof loadDailyQueue === 'function') loadDailyQueue();
                NuraUI.toast(`Cotización ${data.quote_number || ''} creada correctamente`, { type: 'success' });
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

    function openCommerceStatusModal(quoteId) {
        const quote = commState.quotesById.get(Number(quoteId));
        const modal = document.getElementById('commerce-status-modal');
        if (!quote || !modal) return;

        document.getElementById('cs-error')?.classList.add('hidden');
        document.getElementById('cs-quote-id').value = String(quote.id);
        document.getElementById('cs-subtitle').innerText = `${quote.quote_number} · ${quote.contact_name} · ${_fmtMXN(quote.total_amount)}`;
        document.getElementById('cs-status').value = quote.status || 'quoted';
        document.getElementById('cs-next-action-at').value = _isoToLocalInputValue(quote.next_action_at);
        document.getElementById('cs-notes').value = quote.notes || '';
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

        const payload = {
            status,
            next_action_at: isOpen ? nextAt : (nextAt || null),
            notes: notes || null,
        };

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
                closeCommerceStatusModal();
                await loadCommerceQuotes();
                if (typeof loadDashboardSummary === 'function') loadDashboardSummary();
                if (typeof loadDailyQueue === 'function') loadDailyQueue();
                NuraUI.toast(`Estatus actualizado (${data.quote_number || ''})`, { type: 'success' });
            } catch (err) {
                if (errBox) {
                    errBox.innerText = err.message || 'No se pudo actualizar el estatus.';
                    errBox.classList.remove('hidden');
                }
            }
        });
    }

    // =========================================================================
    // 4. MODAL DISCRETO: CATALOGO LIGERO
    // =========================================================================
    async function openCommerceCatalogModal() {
        const modal = document.getElementById('commerce-catalog-modal');
        if (!modal) return;
        resetCommerceCatalogForm();
        modal.classList.remove('hidden');
        await loadCommerceCatalogList();
    }

    function closeCommerceCatalogModal() {
        document.getElementById('commerce-catalog-modal')?.classList.add('hidden');
    }

    function resetCommerceCatalogForm() {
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

    async function loadCommerceCatalogList() {
        const listEl = document.getElementById('cc-items-list');
        if (listEl) listEl.innerHTML = '<p class="py-6 text-center text-xs text-slate-400">Cargando catálogo...</p>';
        const items = await _fetchActiveCatalog();
        _populateCatalogPicker();
        if (!listEl) return;

        if (items.length === 0) {
            listEl.innerHTML = `
                <div class="py-8 text-center">
                    <p class="text-xs font-semibold text-slate-600">Tu catálogo aún está vacío</p>
                    <p class="text-[11px] text-slate-400 mt-0.5">Agrega tus productos o servicios arriba para cotizar en 2 clics.</p>
                </div>
            `;
            return;
        }

        const canWrite = _canWriteCommerce();
        listEl.innerHTML = items.map(it => {
            const isProd = it.item_type === 'product';
            const typeBadge = isProd
                ? '<span class="text-[10px] font-medium px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">Producto</span>'
                : '<span class="text-[10px] font-medium px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-200">Servicio</span>';
            return `
                <div class="py-3 px-3.5 flex items-center justify-between gap-3 hover:bg-slate-50/70 transition">
                    <div class="min-w-0">
                        <div class="flex items-center gap-2 flex-wrap">
                            <p class="text-xs font-semibold text-slate-900 truncate">${_esc(it.name)}</p>
                            ${typeBadge}
                        </div>
                        ${it.description ? `<p class="text-[11px] text-slate-500 truncate mt-0.5">${_esc(it.description)}</p>` : ''}
                    </div>
                    <div class="flex items-center gap-3 shrink-0">
                        <span class="text-xs font-bold text-slate-900 tabular-nums">${_esc(_fmtMXN(it.unit_price))}</span>
                        ${canWrite ? `
                        <div class="flex items-center gap-1">
                            <button type="button" onclick="editCommerceCatalogItem(${Number(it.id)})" class="py-1 px-2.5 rounded-lg bg-white border border-slate-200 hover:bg-slate-100 text-slate-700 text-[11px] font-medium transition">Editar</button>
                            <button type="button" onclick="deactivateCommerceCatalogItem(${Number(it.id)})" class="py-1 px-2.5 rounded-lg bg-white border border-slate-200 hover:bg-red-50 hover:text-red-700 hover:border-red-200 text-slate-500 text-[11px] font-medium transition">Quitar</button>
                        </div>
                        ` : ''}
                    </div>
                </div>
            `;
        }).join('');
    }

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
                    body: JSON.stringify({ name, item_type, unit_price, description }),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
                }
                resetCommerceCatalogForm();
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

    async function deactivateCommerceCatalogItem(itemId) {
        const item = commState.catalogItems.find(it => Number(it.id) === Number(itemId));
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

        try {
            const res = await fetch(`/api/commerce/items/${Number(itemId)}`, {
                method: 'DELETE',
                credentials: 'same-origin',
                headers: _headersJson(true),
            });
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
            }
            if (commState.editingCatalogItemId === Number(itemId)) {
                resetCommerceCatalogForm();
            }
            await loadCommerceCatalogList();
            NuraUI.toast('Ítem desactivado del catálogo', { type: 'success' });
        } catch (err) {
            if (typeof NuraUI !== 'undefined' && NuraUI.toast) {
                NuraUI.toast(err.message || 'No se pudo desactivar el ítem', { type: 'error' });
            }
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
    window.buildCommerceQuotePrintHtml = buildCommerceQuotePrintHtml;
    window.printCommerceQuote = printCommerceQuote;
    window.setCommerceQuoteContactKind = setCommerceQuoteContactKind;
    window.addCommerceQuoteLineFromCatalog = addCommerceQuoteLineFromCatalog;
    window.addCommerceQuoteLine = addCommerceQuoteLine;
    window.updateCommerceDraftLine = updateCommerceDraftLine;
    window.removeCommerceDraftLine = removeCommerceDraftLine;
    window.setCommerceQuoteNextActionPreset = setCommerceQuoteNextActionPreset;
    window.openCommerceQuoteModal = openCommerceQuoteModal;
    window.closeCommerceQuoteModal = closeCommerceQuoteModal;
    window.handleCommerceQuoteSubmit = handleCommerceQuoteSubmit;
    window.syncCommerceStatusModalUI = syncCommerceStatusModalUI;
    window.openCommerceStatusModal = openCommerceStatusModal;
    window.closeCommerceStatusModal = closeCommerceStatusModal;
    window.handleCommerceStatusSubmit = handleCommerceStatusSubmit;
    window.openCommerceCatalogModal = openCommerceCatalogModal;
    window.closeCommerceCatalogModal = closeCommerceCatalogModal;
    window.resetCommerceCatalogForm = resetCommerceCatalogForm;
    window.editCommerceCatalogItem = editCommerceCatalogItem;
    window.handleCommerceCatalogSubmit = handleCommerceCatalogSubmit;
    window.deactivateCommerceCatalogItem = deactivateCommerceCatalogItem;
    window.rerenderCommerceViewsOnLangChange = rerenderCommerceViewsOnLangChange;
})();
