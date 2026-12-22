        /* =========================================================================
           3. STAGE 2 LIVE LEADS & PIPELINE, CALL LIST, INTERACTIONS & CONVERSION
           ========================================================================= */
        function debounceLeadSearch() {
            clearTimeout(leadSearchTimer);
            leadSearchTimer = setTimeout(() => loadLeads(1), 280);
        }

        function getStageBadgeStyle(stage) {
            const styles = {
                NEW: 'bg-blue-50 text-blue-700 border-blue-200',
                CONTACT_ATTEMPTED: 'bg-amber-50 text-amber-800 border-amber-200',
                CONTACTED: 'bg-indigo-50 text-indigo-700 border-indigo-200',
                QUALIFIED: 'bg-purple-50 text-purple-700 border-purple-200',
                APPLICATION_STARTED: 'bg-cyan-50 text-cyan-800 border-cyan-200',
                UNDER_REVIEW: 'bg-amber-100 text-amber-900 border-amber-300',
                APPROVED: 'bg-emerald-50 text-emerald-700 border-emerald-200',
                CONVERTED: 'bg-emerald-100 text-emerald-900 border-emerald-300',
                NURTURE: 'bg-slate-100 text-slate-700 border-slate-200',
                LOST: 'bg-red-50 text-red-700 border-red-200'
            };
            return styles[stage] || 'bg-slate-100 text-slate-700 border-slate-200';
        }

        async function loadLeads(page = 1) {
            currentLeadsPage = page;
            const search = document.getElementById('lead-search-input')?.value.trim() || '';
            const stage = document.getElementById('lead-stage-filter')?.value || 'ALL';
            const product = document.getElementById('lead-product-filter')?.value || 'ALL';
            const tbody = document.getElementById('leads-table-tbody');

            const params = new URLSearchParams({ page: String(page), page_size: '20' });
            if (search) params.set('search', search);
            if (stage && stage !== 'ALL') params.set('stage', stage);
            if (product && product !== 'ALL') params.set('product_interest', product);

            if (tbody) tbody.innerHTML = NuraUI.tableSkeleton(8, 4);

            try {
                const res = await fetch(`/api/leads?${params.toString()}`);
                if (!res.ok) throw new Error("Could not load leads");
                const data = await res.json();
                currentLeadsTotal = data.total || 0;

                // Update Dashboard & Call List Counters
                const counts = data.call_list_counts || { open_total: 0, overdue: 0, today: 0, upcoming: 0 };
                const dashLeadsEl = document.getElementById('dash-leads-count');
                const dashCallsEl = document.getElementById('dash-calls-today-count');
                if (dashLeadsEl) dashLeadsEl.innerText = String(counts.open_total);
                if (dashCallsEl) dashCallsEl.innerText = String(counts.today + counts.overdue);

                document.getElementById('calllist-overdue-count').innerText = String(counts.overdue);
                document.getElementById('calllist-today-count').innerText = String(counts.today);
                document.getElementById('calllist-upcoming-count').innerText = String(counts.upcoming);

                const hasCreditVertical = Boolean(
                    typeof hasModule === 'function' && (hasModule('LENDING') || hasModule('BROKER'))
                );
                const leadColSpan = hasCreditVertical ? 8 : 6;
                const isEsLeadList = (typeof NuraI18n !== 'undefined' && NuraI18n.currentLang === 'es');

                tbody.innerHTML = '';
                if (!data.items || data.items.length === 0) {
                    tbody.innerHTML = NuraUI.tableEmptyState(
                        leadColSpan,
                        isEsLeadList ? 'Sin oportunidades' : 'No opportunities found',
                        {
                            subtitle: isEsLeadList
                                ? 'Usa "+ Nuevo cliente" para registrar uno.'
                                : 'Select "+ New customer" to add a customer.',
                            icon: 'users'
                        }
                    );
                } else {
                    data.items.forEach(l => {
                        const tr = document.createElement('tr');
                        tr.className = 'hover:bg-slate-50/90 transition cursor-pointer';
                        tr.onclick = () => Directory.open('lead',l.id,'opportunity');

                        const badgeClass = getStageBadgeStyle(l.stage);
                        const isEsLead = (typeof NuraI18n !== 'undefined' && NuraI18n.currentLang === 'es');
                        const phoneLinkHtml = (typeof renderPhoneLink === 'function')
                            ? renderPhoneLink(l.phone_primary, 'Sin teléfono')
                            : escapeHtml((typeof formatPhoneDisplay === 'function') ? (formatPhoneDisplay(l.phone_primary) || l.phone_primary || 'Sin teléfono') : (l.phone_primary || 'Sin teléfono'));
                        const followUpText = l.next_follow_up_at
                            ? formatDateTimeShort(l.next_follow_up_at)
                            : (l.last_interaction_outcome ? `${isEsLead ? 'Último' : 'Last'}: ${tEnum(l.last_interaction_outcome)}` : (isEsLead ? 'Sin llamada programada' : 'No call scheduled'));

                        tr.innerHTML = `
                            <td class="py-3.5 px-4 font-mono font-bold text-blue-700">${escapeHtml(l.lead_number)}</td>
                            <td class="py-3.5 px-4">
                                <p class="font-bold text-slate-900">${escapeHtml(l.full_name)}</p>
                                <p class="text-[10px] text-slate-500">${escapeHtml(tEnum(l.entity_type))} • ${isEsLead ? 'Prioridad' : 'Priority'}: ${escapeHtml(tEnum(l.priority))}</p>
                            </td>
                            <td class="py-3.5 px-4">
                                <p class="font-medium text-slate-800">${phoneLinkHtml}</p>
                                <p class="text-[10px] text-slate-500">${escapeHtml(tEnum(l.source))}</p>
                            </td>
                            <td class="py-3.5 px-4 font-semibold text-slate-700 ${hasCreditVertical ? '' : 'hidden module-hidden'}">${escapeHtml(tEnum(l.product_interest))}</td>
                            <td class="py-3.5 px-4 text-right font-mono font-bold text-slate-900 ${hasCreditVertical ? '' : 'hidden module-hidden'}">${NuraFinancialEngine.formatMXNFromCents(l.requested_amount_cents)}</td>
                            <td class="py-3.5 px-4">
                                <span class="text-[10px] font-bold px-2.5 py-0.5 rounded-full border ${badgeClass}">${escapeHtml(tEnum(l.stage))}</span>
                            </td>
                            <td class="py-3.5 px-4 text-[11px] text-slate-600">${escapeHtml(followUpText)}</td>
                            <td class="py-3.5 px-4 text-right">
                                <button type="button" class="nura-table-action">${isEsLead ? 'Abrir →' : 'Open →'}</button>
                            </td>
                        `;
                        tbody.appendChild(tr);
                    });
                }

                const startIdx = currentLeadsTotal === 0 ? 0 : (page - 1) * data.page_size + 1;
                const endIdx = Math.min(page * data.page_size, currentLeadsTotal);
                document.getElementById('leads-pagination-info').innerText = isEsLeadList
                    ? `Mostrando ${startIdx}–${endIdx} de ${currentLeadsTotal} oportunidades`
                    : `Showing ${startIdx}–${endIdx} of ${currentLeadsTotal} opportunities`;
                document.getElementById('lead-prev-btn').disabled = page <= 1;
                document.getElementById('lead-next-btn').disabled = endIdx >= currentLeadsTotal;
            } catch (err) {
                tbody.innerHTML = `<tr><td colspan="8" class="py-8 text-center text-red-600">${escapeHtml(err.message)}</td></tr>`;
            }
        }

        function changeLeadPage(delta) {
            const next = currentLeadsPage + delta;
            if (next >= 1) loadLeads(next);
        }

        async function setCallListBucketFilter(bucket) {
            activeCallListBucket = bucket;
            const labels = {
                OVERDUE: 'Queue: Overdue Calls (Requires Immediate Follow-up)',
                TODAY: "Today's follow-ups",
                UPCOMING: 'Queue: Upcoming Scheduled Calls'
            };
            document.getElementById('calllist-active-label').innerText = labels[bucket] || 'Call Queue';

            ['TODAY', 'OVERDUE', 'UPCOMING'].forEach(b => {
                const btn = document.getElementById('cl-btn-' + b);
                if (!btn) return;
                btn.className = (b === bucket)
                    ? 'px-3.5 py-1.5 rounded-xl font-semibold bg-slate-900 text-white'
                    : 'px-3.5 py-1.5 rounded-xl font-semibold bg-slate-100 text-slate-700 hover:bg-slate-200';
            });

            const container = document.getElementById('calllist-cards-container');
            container.innerHTML = '<p class="text-xs text-slate-400 col-span-2 py-6 text-center">Loading call queue...</p>';

            try {
                const res = await fetch(`/api/leads?call_bucket=${encodeURIComponent(bucket)}&page_size=50`);
                if (!res.ok) throw new Error("Failed to load call list");
                const data = await res.json();
                container.innerHTML = '';

                if (!data.items || data.items.length === 0) {
                    container.innerHTML = `
                        <div class="col-span-2 fintech-card p-8 bg-white text-center space-y-1.5">
                            <p class="text-sm font-bold text-slate-900">No calls pending</p>
                            <p class="text-xs text-slate-500">All scheduled calls for this bucket are clear.</p>
                        </div>
                    `;
                    return;
                }

                const hasCreditVertical = Boolean(
                    typeof hasModule === 'function' && (hasModule('LENDING') || hasModule('BROKER'))
                );
                data.items.forEach(l => {
                    const card = document.createElement('div');
                    card.className = 'fintech-card p-4 bg-white space-y-3 flex flex-col justify-between';
                    const phoneLinkHtml = (typeof renderPhoneLink === 'function')
                        ? renderPhoneLink(l.phone_primary, 'Sin teléfono')
                        : escapeHtml((typeof formatPhoneDisplay === 'function') ? (formatPhoneDisplay(l.phone_primary) || l.phone_primary || 'Sin teléfono') : (l.phone_primary || 'Sin teléfono'));
                    const telHrefClean = (typeof sanitizeTelHref === 'function') ? sanitizeTelHref(l.phone_primary) : String(l.phone_primary || '').replace(/[^\d+]/g, '');
                    const followStr = l.next_follow_up_at ? formatDateTimeShort(l.next_follow_up_at) : 'Primer contacto pendiente';
                    card.innerHTML = `
                        <div class="flex items-start justify-between gap-2">
                            <div>
                                <div class="flex items-center gap-1.5">
                                    <span class="font-mono text-[11px] font-bold text-blue-700">${escapeHtml(l.lead_number)}</span>
                                    <span class="text-[10px] font-bold px-2 py-0.5 rounded-full border ${getStageBadgeStyle(l.stage)}">${escapeHtml(tEnum(l.stage))}</span>
                                </div>
                                <h4 class="text-sm font-bold text-slate-900 mt-1">${escapeHtml(l.full_name)}</h4>
                                <p class="text-xs text-slate-600 font-medium">${phoneLinkHtml}${hasCreditVertical ? ` • ${escapeHtml(tEnum(l.product_interest))}` : ''}</p>
                            </div>
                            <div class="text-right">
                                ${hasCreditVertical ? `<p class="text-xs font-extrabold font-mono text-slate-900">${NuraFinancialEngine.formatMXNFromCents(l.requested_amount_cents)}</p>` : ''}
                                <p class="text-[10px] text-amber-700 font-semibold mt-0.5">${escapeHtml(followStr)}</p>
                            </div>
                        </div>
                        <div class="grid grid-cols-3 gap-2 pt-2 border-t border-slate-100 text-xs">
                            <a href="tel:${escapeHtml(telHrefClean || l.phone_primary)}" onclick="event.stopPropagation()" class="py-2 px-3 rounded-xl bg-emerald-50 hover:bg-emerald-100 text-emerald-700 font-bold text-center">📞 Llamar</a>
                            <button type="button" class="btn-quick-log py-2 px-3 rounded-xl bg-blue-50 hover:bg-blue-100 text-blue-700 font-bold">Registrar Llamada</button>
                            <button type="button" class="btn-open-lead py-2 px-3 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold">Detalles →</button>
                        </div>
                    `;
                    const quick = card.querySelector('.btn-quick-log');
                    quick.hidden = !['OWNER_ADMIN','SALES_AGENT','CREDIT_ADVISOR'].includes(currentUser?.role);
                    quick.onclick = () => Directory.open('lead',l.id,'opportunity',true);
                    card.querySelector('.btn-open-lead').onclick = () => Directory.open('lead',l.id,'opportunity');
                    container.appendChild(card);
                });
            } catch (err) {
                container.innerHTML = `<p class="text-xs text-red-600 col-span-2">${escapeHtml(err.message)}</p>`;
            }
        }

        async function openLeadDetail(leadId, valid = () => true) {
            try {
                const res = await fetch(`/api/leads/${leadId}`);
                if (!res.ok) throw new Error("Could not load lead detail");
                const l = await res.json();
                if (!valid() || Number(l.id)!==Number(leadId) || l.converted_customer_id) return false;
                currentSelectedLead = l;

                const fmtPhone = (typeof formatPhoneDisplay === 'function') ? formatPhoneDisplay(l.phone_primary) : l.phone_primary;

                document.getElementById('detail-lead-number-crumb').innerText = l.lead_number;
                document.getElementById('detail-lead-title').innerText = l.full_name;
                document.getElementById('detail-lead-stage-badge').innerText = tEnum(l.stage);
                document.getElementById('detail-lead-stage-badge').className = `text-[10px] font-extrabold px-2.5 py-0.5 rounded-full border uppercase ${getStageBadgeStyle(l.stage)}`;
                document.getElementById('detail-lead-priority-badge').innerText = `PRIORIDAD: ${tEnum(l.priority)}`;

                document.getElementById('ldet-number').innerText = l.lead_number;
                document.getElementById('ldet-entity').innerText = l.entity_type === 'BUSINESS'
                    ? `Persona Moral (Rep: ${l.legal_representative_name || 'N/D'})`
                    : 'Persona Física';
                document.getElementById('ldet-product').innerText = tEnum(l.product_interest);
                document.getElementById('ldet-amount').innerText = NuraFinancialEngine.formatMXNFromCents(l.requested_amount_cents);
                document.getElementById('ldet-phone').innerHTML = (typeof renderPhoneLink === 'function')
                    ? renderPhoneLink(l.phone_primary, 'No Proporcionado')
                    : escapeHtml(fmtPhone || l.phone_primary || 'No Proporcionado');
                document.getElementById('ldet-email').innerText = l.email || 'No Proporcionado';
                document.getElementById('ldet-source').innerText = tEnum(l.source);
                const hasCreditVertical = Boolean(
                    typeof hasModule === 'function' && (hasModule('LENDING') || hasModule('BROKER'))
                );
                document.getElementById('ldet-product-card')?.classList.toggle('hidden', !hasCreditVertical);
                document.getElementById('ldet-product-card')?.classList.toggle('module-hidden', !hasCreditVertical);
                document.getElementById('ldet-amount-card')?.classList.toggle('hidden', !hasCreditVertical);
                document.getElementById('ldet-amount-card')?.classList.toggle('module-hidden', !hasCreditVertical);
                const curpCard = document.getElementById('ldet-curp-card');
                if (curpCard) {
                    const hideCurp = !hasCreditVertical || l.entity_type === 'BUSINESS';
                    curpCard.classList.toggle('hidden', hideCurp);
                    curpCard.classList.toggle('module-hidden', !hasCreditVertical);
                }
                const curpEl = document.getElementById('ldet-curp');
                if (curpEl) curpEl.innerText = l.entity_type === 'BUSINESS' ? 'N/A' : (l.curp || 'No Proporcionado');
                const fTypeIcon = l.next_follow_up_type === 'MEETING' ? '🤝 ' : (l.next_follow_up_at ? '📞 ' : '');
                document.getElementById('ldet-followup').innerText = l.next_follow_up_at
                    ? `${fTypeIcon}${formatDateTimeShort(l.next_follow_up_at)}`
                    : 'Sin programar';
                document.getElementById('ldet-notes').innerText = l.summary_notes || 'Sin notas registradas.';

                const isConverted = (l.stage === 'CONVERTED' && l.converted_customer_id);
                const isLost = (l.stage === 'LOST');
                const canWrite = ['OWNER_ADMIN', 'SALES_AGENT', 'CREDIT_ADVISOR'].includes(currentUser?.role);
                const hasCommerce = (typeof hasModule === 'function') && hasModule('COMMERCE');
                document.getElementById('lead-converted-banner').classList.toggle('hidden', !isConverted);
                document.getElementById('btn-lead-convert').classList.toggle('hidden', isConverted || !canWrite);
                document.getElementById('btn-lead-change-stage').classList.toggle('hidden', isConverted || !canWrite);
                document.getElementById('btn-lead-edit').classList.toggle('hidden', isConverted || !canWrite);
                document.getElementById('btn-lead-log-call').classList.toggle('hidden', !canWrite);
                const leadQuoteBtn = document.getElementById('btn-lead-create-quote');
                if (leadQuoteBtn) {
                    const showLeadQuote = hasCommerce && canWrite && !isConverted && !isLost;
                    leadQuoteBtn.classList.toggle('hidden', !showLeadQuote);
                    leadQuoteBtn.classList.toggle('module-hidden', !hasCommerce);
                }

                if (isConverted) {
                    document.getElementById('btn-view-converted-customer').onclick = () => {
                        Directory.open('customer',l.converted_customer_id);
                    };
                }

                // Render Stage History
                const histEl = document.getElementById('ldet-stage-history');
                histEl.innerHTML = '';
                (l.stage_history || []).forEach(h => {
                    const div = document.createElement('div');
                    div.className = 'p-2.5 rounded-xl bg-slate-50 border border-slate-100';
                    div.innerHTML = `
                        <div class="flex justify-between items-center">
                            <span class="font-bold text-slate-800">${escapeHtml(h.from_stage ? tEnum(h.from_stage) : 'INICIO')} → ${escapeHtml(tEnum(h.to_stage))}</span>
                            <span class="text-[10px] text-slate-400">${escapeHtml(formatDateTimeShort(h.changed_at))}</span>
                        </div>
                        <p class="text-[11px] text-slate-600 mt-0.5">${escapeHtml(h.reason_or_note || '')} • Por ${escapeHtml(h.changed_by_name)}</p>
                    `;
                    histEl.appendChild(div);
                });

                // Render Interactions
                const intEl = document.getElementById('ldet-interactions-list');
                intEl.innerHTML = '';
                if (!l.interactions || l.interactions.length === 0) {
                    intEl.innerHTML = '<p class="text-slate-400 py-6 text-center">Aún no hay llamadas ni notas registradas.</p>';
                } else {
                    l.interactions.forEach(i => {
                        const item = document.createElement('div');
                        item.className = 'p-3.5 rounded-2xl bg-slate-50 border border-slate-200/70 space-y-1';
                        item.innerHTML = `
                            <div class="flex items-center justify-between gap-2">
                                <div class="flex items-center gap-1.5">
                                    <span class="text-[10px] font-extrabold px-2 py-0.5 rounded bg-blue-100 text-blue-800">${escapeHtml(tEnum(i.interaction_type))}</span>
                                    ${i.outcome ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded bg-emerald-100 text-emerald-800">${escapeHtml(tEnum(i.outcome))}</span>` : ''}
                                </div>
                                <span class="text-[10px] text-slate-400">${escapeHtml(formatDateTimeShort(i.created_at))}</span>
                            </div>
                            <p class="text-xs text-slate-800 whitespace-pre-wrap pt-1">${escapeHtml(i.content)}</p>
                            <p class="text-[10px] text-slate-500 pt-1">Registrado por <strong>${escapeHtml(i.created_by_name)}</strong> (${escapeHtml(tEnum(i.created_by_role))})</p>
                        `;
                        intEl.appendChild(item);
                    });
                }

                document.getElementById('btn-lead-convert').classList.toggle('hidden', isConverted || isLost || !canWrite);
                document.getElementById('lead-detail-view').classList.remove('hidden');
                return true;
            } catch (err) {
                NuraUI.toast(err.message, { type: 'error' });
            }
        }

        function closeLeadDetailView() {
            document.getElementById('lead-detail-view').classList.add('hidden');
            document.getElementById('leads-master-view').classList.remove('hidden');
        }

        function toggleLeadModalEntityFields() {
            const isBiz = document.getElementById('lf-entity-type').value === 'BUSINESS';
            const hasCreditVertical = Boolean(
                typeof hasModule === 'function' && (hasModule('LENDING') || hasModule('BROKER'))
            );
            document.getElementById('lf-business-group')?.classList.toggle('hidden', !isBiz);
            document.getElementById('lf-business-name-group')?.classList.toggle('hidden', !isBiz);
            document.getElementById('lf-individual-name-group')?.classList.toggle('hidden', isBiz);
            document.getElementById('lf-curp-group')?.classList.toggle('hidden', isBiz || !hasCreditVertical);
            document.getElementById('lf-curp-group')?.classList.toggle('module-hidden', !hasCreditVertical);
            document.getElementById('lf-rfc-group')?.classList.toggle('hidden', !hasCreditVertical);
            document.getElementById('lf-rfc-group')?.classList.toggle('module-hidden', !hasCreditVertical);

            const firstEl = document.getElementById('lf-first-name');
            const lastEl = document.getElementById('lf-last-name');
            const fullEl = document.getElementById('lf-full-name');
            const curpEl = document.getElementById('lf-curp');
            if (firstEl) firstEl.required = !isBiz;
            if (lastEl) lastEl.required = !isBiz;
            if (curpEl) curpEl.required = false;
            if (fullEl) fullEl.required = isBiz;
        }

        let leadFormSubmitAction = 'save';
        let leadDuplicateContactCache = null;

        function clearLeadDuplicatePhoneAlert() {
            leadDuplicateContactCache = null;
            const box = document.getElementById('lead-dup-phone-alert');
            if (box) box.classList.add('hidden');
        }

        function showLeadDuplicatePhoneAlert(existingContact) {
            leadDuplicateContactCache = existingContact || null;
            const box = document.getElementById('lead-dup-phone-alert');
            const msgEl = document.getElementById('lead-dup-phone-msg');
            const quoteBtn = document.getElementById('lead-dup-phone-quote-btn');
            if (!box || !existingContact) return;
            const kindLbl = 'Cliente';
            const fmtDupPhone = (typeof formatPhoneDisplay === 'function')
                ? (formatPhoneDisplay(existingContact.phone) || existingContact.phone)
                : existingContact.phone;
            if (msgEl) {
                msgEl.innerText = `Ya existe ${kindLbl.toLowerCase()} "${existingContact.name}" (${existingContact.code}) con el teléfono ${fmtDupPhone}.`;
            }
            const hasCommerce = (typeof hasModule === 'function') && hasModule('COMMERCE') && typeof openCommerceQuoteModal === 'function';
            if (quoteBtn) {
                quoteBtn.classList.toggle('hidden', !hasCommerce);
            }
            box.classList.remove('hidden');
        }

        function useDuplicateContactAndQuote() {
            const existing = leadDuplicateContactCache;
            if (!existing) return;
            closeLeadFormModal();
            if (typeof openCommerceQuoteModal === 'function') {
                openCommerceQuoteModal(existing.contact_type === 'customer' ? 'customer' : 'lead', Number(existing.id));
            }
        }

        function submitLeadAndQuote() {
            leadFormSubmitAction = 'save_and_quote';
            const form = document.getElementById('lead-form');
            if (form) {
                if (typeof form.requestSubmit === 'function') {
                    form.requestSubmit();
                } else {
                    form.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                }
            }
        }

        function openCommerceQuoteForCurrentLead() {
            if (!currentSelectedLead || typeof openCommerceQuoteModal !== 'function') return;
            openCommerceQuoteModal('lead', Number(currentSelectedLead.id));
        }

        let editingLead = null;
        let afterLeadEdit = null;
        function openLeadFormModal(mode, onSaved = null, record = currentSelectedLead) {
            editingLead = mode === 'edit' ? record : null;
            afterLeadEdit = onSaved;
            leadFormMode = mode;
            leadFormSubmitAction = 'save';
            document.getElementById('lead-form-error').classList.add('hidden');
            clearLeadDuplicatePhoneAlert();
            document.getElementById('lead-form').reset();
            document.getElementById('lf-legacy-name-hint')?.classList.add('hidden');

            const hasCommerce = (typeof hasModule === 'function') && hasModule('COMMERCE');
            const hasLending = (typeof hasModule === 'function') && hasModule('LENDING');
            const creditFields = hasLending || (typeof hasModule === 'function' && hasModule('BROKER'));
            const finWrap = document.getElementById('lf-financial-fields-wrap');
            const saveQuoteBtn = document.getElementById('lf-submit-quote-btn');

            if (mode === 'edit' && editingLead) {
                const l = editingLead;
                document.getElementById('lead-modal-title').innerText = `Editar cliente ${l.lead_number}`;
                document.getElementById('lf-entity-type').value = l.entity_type || 'INDIVIDUAL';
                document.getElementById('lf-source').value = l.source || 'DIRECT_OUTREACH';
                document.getElementById('lf-priority').value = l.priority || 'MEDIUM';
                document.getElementById('lf-full-name').value = l.entity_type === 'BUSINESS' ? (l.full_name || '') : '';
                if (document.getElementById('lf-first-name')) document.getElementById('lf-first-name').value = l.first_name || '';
                if (document.getElementById('lf-middle-name')) document.getElementById('lf-middle-name').value = l.middle_name || '';
                if (document.getElementById('lf-last-name')) document.getElementById('lf-last-name').value = l.last_name || '';
                if (l.entity_type !== 'BUSINESS' && !l.first_name && !l.last_name && l.full_name) {
                    const hint = document.getElementById('lf-legacy-name-hint');
                    if (hint) {
                        const isEs = (typeof NuraI18n !== 'undefined' && NuraI18n.currentLang === 'es');
                        hint.innerText = isEs
                            ? `Nombre actual registrado: ${l.full_name}. Captúralo separado en nombre y apellidos.`
                            : `Name currently on file: ${l.full_name}. Please enter it split into first and last name.`;
                        hint.classList.remove('hidden');
                    }
                }
                if (document.getElementById('lf-curp')) document.getElementById('lf-curp').value = l.curp || '';
                document.getElementById('lf-legal-rep').value = l.legal_representative_name || '';
                document.getElementById('lf-trade-name').value = l.trade_name || '';
                document.getElementById('lf-phone').value = l.phone_primary || '';
                document.getElementById('lf-email').value = l.email || '';
                document.getElementById('lf-product').value = l.product_interest || ((hasCommerce || !creditFields) ? 'General' : 'Personal Loan');
                document.getElementById('lf-amount-pesos').value = l.requested_amount_cents > 0 ? ((l.requested_amount_cents || 0) / 100).toFixed(2) : '';
                document.getElementById('lf-rfc').value = l.tax_id_rfc || '';
                document.getElementById('lf-notes').value = l.summary_notes || '';
                if (l.next_follow_up_at) {
                    document.getElementById('lf-followup').value = l.next_follow_up_at.slice(0, 16);
                }
                if (document.getElementById('lf-followup-type')) {
                    document.getElementById('lf-followup-type').value = l.next_follow_up_type || 'CALL';
                }
                if (finWrap) finWrap.classList.toggle('hidden', !creditFields);
                if (saveQuoteBtn) saveQuoteBtn.classList.add('hidden');
            } else {
                document.getElementById('lead-modal-title').innerText = 'Nuevo cliente';
                document.getElementById('lf-amount-pesos').value = '';
                document.getElementById('lf-product').value = (hasCommerce || !creditFields) ? 'General' : 'Personal Loan';
                if (document.getElementById('lf-followup-type')) {
                    document.getElementById('lf-followup-type').value = 'CALL';
                }
                // In COMMERCE-enabled tenants (pure COMMERCE or hybrid), keep quick creation frictionless (Nombre + Teléfono).
                if (finWrap) finWrap.classList.toggle('hidden', !creditFields || hasCommerce);
                if (saveQuoteBtn) {
                    saveQuoteBtn.classList.toggle('hidden', !hasCommerce);
                    saveQuoteBtn.classList.toggle('module-hidden', !hasCommerce);
                }
            }

            toggleLeadModalEntityFields();
            document.getElementById('lead-form-modal').classList.remove('hidden');
            requestAnimationFrame(() => {
                const isBizFocus = document.getElementById('lf-entity-type')?.value === 'BUSINESS';
                document.getElementById(isBizFocus ? 'lf-full-name' : 'lf-first-name')?.focus();
            });
        }

        function closeLeadFormModal() {
            editingLead = null;
            afterLeadEdit = null;
            leadFormSubmitAction = 'save';
            clearLeadDuplicatePhoneAlert();
            document.getElementById('lead-form-modal').classList.add('hidden');
        }

        async function handleLeadFormSubmit(e) {
            const returnToProfile = afterLeadEdit;
            e.preventDefault();
            const errBox = document.getElementById('lead-form-error');
            const submitAction = leadFormSubmitAction;
            leadFormSubmitAction = 'save';
            const btn = submitAction === 'save_and_quote'
                ? (document.getElementById('lf-submit-quote-btn') || document.getElementById('lf-submit-btn'))
                : document.getElementById('lf-submit-btn');
            const isEs = (typeof NuraI18n !== 'undefined' && NuraI18n.currentLang === 'es');
            errBox.classList.add('hidden');
            clearLeadDuplicatePhoneAlert();

            const entityType = document.getElementById('lf-entity-type').value;
            const isBiz = (entityType === 'BUSINESS');
            const curpVal = (document.getElementById('lf-curp')?.value || '').trim().toUpperCase();

            if (!isBiz && curpVal) {
                const curpRe = /^[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d$/;
                if (curpVal.length !== 18 || !curpRe.test(curpVal)) {
                    errBox.innerText = isEs
                        ? 'Formato de CURP inválido. Debe tener 18 caracteres con sintaxis estándar (ej. GODE561231HDFRRL09).'
                        : 'Invalid CURP syntax. Expected 18 characters matching standard CURP format (e.g., GODE561231HDFRRL09).';
                    errBox.classList.remove('hidden');
                    return;
                }
            }

            const isEdit = (leadFormMode === 'edit' && editingLead);
            const hasCommerce = (typeof hasModule === 'function') && hasModule('COMMERCE');
            const curpPayload = isBiz
                ? null
                : (curpVal || (isEdit && editingLead?.curp ? '' : null));

            const followUpDt = document.getElementById('lf-followup').value || null;
            const followUpType = followUpDt
                ? (document.getElementById('lf-followup-type')?.value || 'CALL')
                : null;

            const rawProd = document.getElementById('lf-product')?.value || '';
            const rawAmt = document.getElementById('lf-amount-pesos')?.value;
            const parsedAmt = parseFloat(rawAmt || '0');

            const payload = {
                entity_type: entityType,
                source: document.getElementById('lf-source').value,
                priority: document.getElementById('lf-priority').value,
                full_name: isBiz ? (document.getElementById('lf-full-name').value.trim() || null) : null,
                first_name: isBiz ? null : (document.getElementById('lf-first-name')?.value.trim() || ''),
                middle_name: isBiz ? null : (document.getElementById('lf-middle-name')?.value.trim() || null),
                last_name: isBiz ? null : (document.getElementById('lf-last-name')?.value.trim() || ''),
                curp: curpPayload,
                legal_representative_name: document.getElementById('lf-legal-rep').value.trim() || null,
                trade_name: document.getElementById('lf-trade-name').value.trim() || null,
                phone_primary: document.getElementById('lf-phone').value.trim(),
                email: document.getElementById('lf-email').value.trim() || null,
                product_interest: (hasCommerce && !isEdit && !rawProd) ? 'General' : (rawProd || 'General'),
                requested_amount_pesos: Number.isFinite(parsedAmt) && parsedAmt >= 0 ? parsedAmt : 0,
                next_follow_up_at: followUpDt,
                next_follow_up_type: followUpType,
                tax_id_rfc: document.getElementById('lf-rfc').value.trim() || null,
                summary_notes: document.getElementById('lf-notes').value.trim() || null
            };

            // Hidden finance fields must never overwrite existing values during a CRM edit.
            if (isEdit && document.getElementById('lf-financial-fields-wrap')?.classList.contains('hidden')) {
                delete payload.product_interest;
                delete payload.requested_amount_pesos;
            }
            const url = isEdit ? `/api/leads/${editingLead.id}` : '/api/leads';
            const method = isEdit ? 'PATCH' : 'POST';

            const submitBtnEl = document.getElementById('lf-submit-btn');
            const quoteBtnEl = document.getElementById('lf-submit-quote-btn');
            const siblingBtn = (btn === quoteBtnEl) ? submitBtnEl : quoteBtnEl;
            if ((submitBtnEl && submitBtnEl.disabled) || (quoteBtnEl && quoteBtnEl.disabled)) {
                return;
            }
            if (siblingBtn) siblingBtn.disabled = true;

            try {
                await NuraUI.withButtonLoading(btn, isEs ? 'Guardando...' : 'Saving...', async () => {
                    try {
                        const res = await fetch(url, {
                            method,
                            headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': getCookie('csrf_token') },
                            body: JSON.stringify(payload)
                        });
                        const data = await res.json().catch(() => ({}));
                        if (res.status === 409 && data && data.detail && typeof data.detail === 'object' && data.detail.code === 'DUPLICATE_PHONE' && data.detail.existing_contact) {
                            showLeadDuplicatePhoneAlert(data.detail.existing_contact);
                            return;
                        }
                        if (!res.ok) {
                            const msg = typeof data.detail === 'string'
                                ? data.detail
                                : (data.detail && data.detail.message ? data.detail.message : JSON.stringify(data.detail || `HTTP ${res.status}`));
                            throw new Error(msg);
                        }
                        closeLeadFormModal();
                        if (isEdit && returnToProfile) {
                            returnToProfile();
                            return;
                        }
                        await loadLeads(currentLeadsPage);
                        if (typeof loadDashboardSummary === 'function') loadDashboardSummary();
                        if (typeof loadDailyQueue === 'function') loadDailyQueue();

                        if (!isEdit && submitAction === 'save_and_quote' && typeof openCommerceQuoteModal === 'function') {
                            NuraUI.toast(isEs ? 'Cliente guardado. Prepara su cotización.' : 'Customer saved. Ready to quote.', { type: 'success' });
                            openCommerceQuoteModal('lead', Number(data.id));
                            return;
                        }

                        await Directory.open('lead',data.id);
                        if (isEdit) {
                            NuraUI.toast(isEs ? 'Cliente actualizado' : 'Customer updated', { type: 'success' });
                        }
                    } catch (err) {
                        errBox.innerText = err.message;
                        errBox.classList.remove('hidden');
                    }
                });
            } finally {
                if (siblingBtn) siblingBtn.disabled = false;
            }
        }

        function openLeadStageModal() {
            if (!currentSelectedLead) return;
            document.getElementById('lead-stage-error').classList.add('hidden');
            document.getElementById('ls-new-stage').value = currentSelectedLead.stage === 'CONVERTED' ? 'APPROVED' : currentSelectedLead.stage;
            document.getElementById('ls-lost-reason').value = currentSelectedLead.lost_reason || '';
            document.getElementById('ls-note').value = '';
            toggleStageModalRequirements();
            document.getElementById('lead-stage-modal').classList.remove('hidden');
        }

        function closeLeadStageModal() {
            document.getElementById('lead-stage-modal').classList.add('hidden');
        }

        function toggleStageModalRequirements() {
            const st = document.getElementById('ls-new-stage').value;
            document.getElementById('ls-lost-group').classList.toggle('hidden', st !== 'LOST');
            document.getElementById('ls-followup-group').classList.toggle('hidden', st !== 'NURTURE');
        }

        async function handleLeadStageSubmit(e) {
            e.preventDefault();
            if (!currentSelectedLead) return;
            const errBox = document.getElementById('lead-stage-error');
            const btn = document.getElementById('ls-submit-btn');
            const isEs = (typeof NuraI18n !== 'undefined' && NuraI18n.currentLang === 'es');
            errBox.classList.add('hidden');

            const newStage = document.getElementById('ls-new-stage').value;
            const payload = {
                stage: newStage,
                lost_reason: document.getElementById('ls-lost-reason').value.trim() || null,
                stage_change_note: document.getElementById('ls-note').value.trim() || null
            };
            const followVal = document.getElementById('ls-followup').value;
            if (followVal) payload.next_follow_up_at = followVal;

            await NuraUI.withButtonLoading(btn, isEs ? 'Actualizando...' : 'Updating...', async () => {
                try {
                    const res = await fetch(`/api/leads/${currentSelectedLead.id}`, {
                        method: 'PATCH',
                        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': getCookie('csrf_token') },
                        body: JSON.stringify(payload)
                    });
                    const data = await res.json();
                    if (!res.ok) throw new Error(data.detail || "Failed to update stage");
                    closeLeadStageModal();
                    await loadLeads(currentLeadsPage);
                    await Directory.open('lead',currentSelectedLead.id,'opportunity');
                    NuraUI.toast(isEs ? 'Etapa actualizada' : 'Lead stage updated', { type: 'success' });
                } catch (err) {
                    errBox.innerText = err.message;
                    errBox.classList.remove('hidden');
                }
            });
        }

        function openLeadInteractionModal() {
            if (!currentSelectedLead) return;
            document.getElementById('lead-int-error').classList.add('hidden');
            document.getElementById('li-type').value = 'CALL';
            document.getElementById('li-outcome').value = 'INTERESTED';
            document.getElementById('li-followup').value = '';
            document.getElementById('li-content').value = '';
            document.getElementById('lead-interaction-modal').classList.remove('hidden');
        }

        function closeLeadInteractionModal() {
            document.getElementById('lead-interaction-modal').classList.add('hidden');
        }

        async function handleLeadInteractionSubmit(e) {
            e.preventDefault();
            if (!currentSelectedLead) return;
            const errBox = document.getElementById('lead-int-error');
            const btn = document.getElementById('li-submit-btn');
            const isEs = (typeof NuraI18n !== 'undefined' && NuraI18n.currentLang === 'es');
            errBox.classList.add('hidden');

            const followUpDt = document.getElementById('li-followup').value || null;
            const payload = {
                interaction_type: document.getElementById('li-type').value,
                direction: 'OUTBOUND',
                visibility: 'INTERNAL',
                outcome: document.getElementById('li-outcome').value || null,
                content: document.getElementById('li-content').value.trim(),
                next_follow_up_at: followUpDt,
                next_follow_up_type: followUpDt ? (document.getElementById('li-followup-type')?.value || 'CALL') : null
            };

            await NuraUI.withButtonLoading(btn, isEs ? 'Guardando...' : 'Saving...', async () => {
                try {
                    const res = await fetch(`/api/leads/${currentSelectedLead.id}/interactions`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': getCookie('csrf_token') },
                        body: JSON.stringify(payload)
                    });
                    const data = await res.json();
                    if (!res.ok) throw new Error(data.detail || "Could not log interaction");
                    closeLeadInteractionModal();
                    await loadLeads(currentLeadsPage);
                    await Directory.open('lead',currentSelectedLead.id,'opportunity');
                    NuraUI.toast(isEs ? 'Interacción registrada' : 'Interaction logged', { type: 'success' });
                } catch (err) {
                    errBox.innerText = err.message;
                    errBox.classList.remove('hidden');
                }
            });
        }

        function toggleConvertModalFields() {
            const isBiz = document.getElementById('lc-entity-type').value === 'BUSINESS';
            document.getElementById('lc-business-group').classList.toggle('hidden', !isBiz);
            document.getElementById('lc-legal-rep').required = isBiz;
        }

        function openLeadConvertModal() {
            if (!currentSelectedLead) return;
            document.getElementById('lead-convert-error').classList.add('hidden');
            document.getElementById('lc-entity-type').value = currentSelectedLead.entity_type || 'INDIVIDUAL';
            document.getElementById('lc-legal-rep').value = currentSelectedLead.legal_representative_name || '';
            document.getElementById('lc-trade-name').value = currentSelectedLead.trade_name || '';
            document.getElementById('lc-rfc').value = currentSelectedLead.tax_id_rfc || '';
            document.getElementById('lc-address').value = '';
            document.getElementById('lc-notes').value = '';
            toggleConvertModalFields();
            document.getElementById('lead-convert-modal').classList.remove('hidden');
        }

        function closeLeadConvertModal() {
            document.getElementById('lead-convert-modal').classList.add('hidden');
        }

        async function handleLeadConvertSubmit(e) {
            e.preventDefault();
            if (!currentSelectedLead) return;
            const errBox = document.getElementById('lead-convert-error');
            const btn = document.getElementById('lc-submit-btn');
            const isEs = (typeof NuraI18n !== 'undefined' && NuraI18n.currentLang === 'es');
            errBox.classList.add('hidden');

            const payload = {
                entity_type: document.getElementById('lc-entity-type').value,
                legal_representative_name: document.getElementById('lc-legal-rep').value.trim() || null,
                trade_name: document.getElementById('lc-trade-name').value.trim() || null,
                tax_id_rfc: document.getElementById('lc-rfc').value.trim() || null,
                address_full: document.getElementById('lc-address').value.trim() || null,
                notes: document.getElementById('lc-notes').value.trim() || null
            };

            await NuraUI.withButtonLoading(btn, isEs ? 'Guardando...' : 'Saving...', async () => {
                try {
                    const res = await fetch(`/api/leads/${currentSelectedLead.id}/convert`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': getCookie('csrf_token') },
                        body: JSON.stringify(payload)
                    });
                    const data = await res.json();
                    if (!res.ok) throw new Error(data.detail || "Conversion failed");
                    closeLeadConvertModal();
                    await Promise.all([loadLeads(currentLeadsPage), loadCustomers(1)]);
                    await Directory.open('customer',data.customer.id,'personal');
                } catch (err) {
                    errBox.innerText = err.message;
                    errBox.classList.remove('hidden');
                }
            });
        }

        function switchLeadsSubView(subView) {
            closeLeadDetailView();
            const effective = (subView === 'call-list' || subView === 'calendar') ? subView : 'pipeline';
            document.getElementById('leads-pipeline-view')?.classList.toggle('hidden', effective !== 'pipeline');
            document.getElementById('leads-calllist-view')?.classList.toggle('hidden', effective !== 'call-list');
            document.getElementById('leads-calendar-view')?.classList.toggle('hidden', effective !== 'calendar');

            const btns = {
                pipeline: document.getElementById('seg-pipeline-btn'),
                'call-list': document.getElementById('seg-calllist-btn'),
                calendar: document.getElementById('seg-leads-calendar-btn'),
            };
            Object.entries(btns).forEach(([k, btn]) => {
                if (!btn) return;
                const isSelected = (k === effective);
                btn.className = isSelected
                    ? 'py-2 px-4 rounded-xl text-xs font-semibold transition-all bg-white text-slate-900 shadow-sm'
                    : 'py-2 px-4 rounded-xl text-xs font-semibold transition-all text-slate-500 hover:text-slate-800';
                btn.setAttribute('aria-selected', isSelected ? 'true' : 'false');
            });

            if (effective === 'pipeline') {
                loadLeads(currentLeadsPage);
            } else if (effective === 'call-list') {
                setCallListBucketFilter(activeCallListBucket);
            } else if (effective === 'calendar' && typeof loadCrmCalendar === 'function') {
                loadCrmCalendar('leads-calendar-root');
            }
        }
