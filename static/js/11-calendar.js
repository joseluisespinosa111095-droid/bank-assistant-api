/* =========================================================================
   11. VISUAL CRM & BROKER ACTIVITY CALENDAR (CALLS vs IN-PERSON APPOINTMENTS)
   Displays scheduled person names inside each day cell with clear visual
   distinction between Phone Calls (CALL) and In-Person Appointments (MEETING).
   ========================================================================= */
(function () {
    'use strict';

    const nowInit = new Date();
    const calState = {
        year: nowInit.getFullYear(),
        month: nowInit.getMonth() + 1, // 1..12
        filter: 'ALL', // ALL | CALL | MEETING
        events: [],
        counts: { total: 0, calls: 0, meetings: 0 },
        mountedRoots: new Set(),
        loading: false,
        todayEvents: [],
        todayLoaded: false,
        eventsByKey: new Map(),
        dispositionTarget: null,
        dispositionOutcome: 'attended',
        scheduleContactKind: 'lead', // 'lead' | 'customer'
        contactLoadSeq: 0,
        mobileGrid: false,
    };

    const MONTHS_EN = [
        'January', 'February', 'March', 'April', 'May', 'June',
        'July', 'August', 'September', 'October', 'November', 'December',
    ];
    const MONTHS_ES = [
        'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
        'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre',
    ];
    const WEEKDAYS_EN = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    const WEEKDAYS_ES = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'];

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

    function _pad2(n) {
        return String(n).padStart(2, '0');
    }

    function _todayLocalIso() {
        const d = new Date();
        return `${d.getFullYear()}-${_pad2(d.getMonth() + 1)}-${_pad2(d.getDate())}`;
    }

    const CALENDAR_ALLOWED_ROLES = new Set(['OWNER_ADMIN', 'SALES_AGENT', 'CREDIT_ADVISOR', 'OPERATIONS_OFFICER']);

    function _canAccessCalendar() {
        if (typeof currentUser === 'undefined' || !currentUser || !currentUser.role) return true;
        return CALENDAR_ALLOWED_ROLES.has(currentUser.role);
    }

    function _formatTime12h(timeHm, isEs) {
        const parts = String(timeHm || '').split(':');
        if (parts.length < 2) return String(timeHm || '—');
        const h24 = Number(parts[0]);
        const mins = Number(parts[1]);
        if (!Number.isFinite(h24) || !Number.isFinite(mins)) return String(timeHm || '—');
        const isPm = h24 >= 12;
        const h12 = (h24 % 12) || 12;
        const suffix = isEs ? (isPm ? 'p.m.' : 'a.m.') : (isPm ? 'PM' : 'AM');
        return `${h12}:${_pad2(mins)} ${suffix}`;
    }

    function _normalizeWaDigits(rawPhone) {
        const digits = String(rawPhone || '').replace(/\D/g, '');
        if (digits.length < 10 || digits.length > 15) return null;
        if (digits.length === 10) return `52${digits}`;
        return digits;
    }

    function _buildTodayApptWhatsAppUrl(ev, timeLabel, isEs) {
        const digits = _normalizeWaDigits(ev.phone_primary);
        if (!digits) return null;
        const name = (ev.person_name || '').trim() || (isEs ? 'cliente' : 'client');
        const isMeeting = ev.activity_type === 'MEETING';
        const msg = isEs
            ? (isMeeting
                ? `Hola ${name}, te confirmo nuestra cita de hoy a las ${timeLabel}. ¡Nos vemos pronto!`
                : `Hola ${name}, te recuerdo nuestra llamada programada para hoy a las ${timeLabel}.`)
            : (isMeeting
                ? `Hi ${name}, confirming our in-person appointment today at ${timeLabel}. See you soon!`
                : `Hi ${name}, friendly reminder of our scheduled call today at ${timeLabel}.`);
        return `https://wa.me/${digits}?text=${encodeURIComponent(msg)}`;
    }

    function _registerCalEvent(ev) {
        const contactType = (ev.contact_type === 'customer' || ev.entity_kind === 'CUSTOMER') ? 'customer' : 'lead';
        const contactId = contactType === 'customer' ? Number(ev.customer_id || 0) : Number(ev.lead_id || 0);
        const key = `${ev.id || 'ev'}|${contactType}|${contactId}|${ev.date || ''}|${ev.time || ''}`;
        calState.eventsByKey.set(key, ev);
        return key;
    }

    function _tomorrowLocalDateTime(hour = 10) {
        const d = new Date(Date.now() + 24 * 60 * 60 * 1000);
        d.setHours(hour, 0, 0, 0);
        return `${d.getFullYear()}-${_pad2(d.getMonth() + 1)}-${_pad2(d.getDate())}T${_pad2(d.getHours())}:${_pad2(d.getMinutes())}`;
    }

    function _filterTodayEvents(events) {
        const todayIso = _todayLocalIso();
        return (Array.isArray(events) ? events : [])
            .filter(ev => ev && !ev.outcome && ev.date === todayIso)
            .sort((a, b) => {
                const ta = String(a.time || '99:99');
                const tb = String(b.time || '99:99');
                if (ta !== tb) return ta.localeCompare(tb);
                return String(a.person_name || '').localeCompare(String(b.person_name || ''));
            });
    }

    function renderDashboardTodayAppointments() {
        const listEl = document.getElementById('dash-today-appts-list');
        if (!listEl) return;

        const isEs = _isEs();
        const titleEl = document.getElementById('dash-today-appts-title');
        const countEl = document.getElementById('dash-today-appts-count');
        const addBtn = document.getElementById('dash-btn-schedule-appt');
        const agendaLink = document.getElementById('dash-link-view-agenda');

        if (titleEl) titleEl.innerText = isEs ? 'Citas de hoy' : "Today's Appointments";
        if (addBtn) {
            const canSched = _canAccessCalendar();
            addBtn.classList.toggle('hidden', !canSched);
            const sp = addBtn.querySelector('span');
            if (sp) sp.innerText = isEs ? '+ Agendar' : '+ Schedule';
        }
        if (agendaLink) agendaLink.innerText = isEs ? 'Ver agenda completa →' : 'View full calendar →';

        const items = _filterTodayEvents(calState.todayEvents);
        if (countEl) {
            countEl.innerText = String(items.length);
            countEl.className = items.length > 0
                ? 'inline-flex items-center justify-center min-w-[20px] h-5 px-1.5 rounded-full bg-brand-50 text-brand-700 border border-brand-200/70 text-[11px] font-bold tabular-nums'
                : 'inline-flex items-center justify-center min-w-[20px] h-5 px-1.5 rounded-full bg-slate-100 text-slate-600 text-[11px] font-bold tabular-nums';
        }

        if (items.length === 0) {
            listEl.innerHTML = `<p class="text-xs text-slate-500 py-1">${isEs ? 'Sin citas programadas para hoy.' : 'No appointments scheduled for today.'}</p>`;
            return;
        }

        listEl.onclick = event => {
            const button = event.target.closest('[data-appt-more], [data-outcome]');
            if (!button) return;
            const row = button.closest('[data-today-appt-row]');
            const expand = button.hasAttribute('data-appt-more') && button.getAttribute('aria-expanded') !== 'true';
            listEl.querySelectorAll('[data-appt-more]').forEach(toggle => {
                const open = expand && toggle === button;
                toggle.setAttribute('aria-expanded', String(open));
                document.getElementById(toggle.getAttribute('aria-controls')).hidden = !open;
            });
            if (button.dataset.outcome) openCalendarDispositionModal(row.dataset.eventKey, button.dataset.outcome);
            if (expand) row.querySelector('.appt-details').scrollIntoView({block:'nearest'});
        };
        listEl.innerHTML = items.map((ev, index) => {
            const isMeeting = ev.activity_type === 'MEETING';
            const isCustomer = (ev.contact_type === 'customer' || ev.entity_kind === 'CUSTOMER');
            const timeLabel = _formatTime12h(ev.time, isEs);
            const typeLabel = isMeeting
                ? (isEs ? 'Cita en Persona' : 'In-Person')
                : (isEs ? 'Llamada' : 'Call');
            const notesClean = String(ev.notes || '').trim();
            const clickHandler = !isCustomer && ev.lead_id
                ? `openCalendarEventTarget('LEAD', ${Number(ev.lead_id)})`
                : (ev.customer_id ? `openCalendarEventTarget('CUSTOMER', ${Number(ev.customer_id)})` : '');
            const waUrl = _buildTodayApptWhatsAppUrl(ev, timeLabel, isEs);
            const evKey = _registerCalEvent(ev);
            const canDisp = _canAccessCalendar();

            const name = _esc(ev.person_name || '—');
            const icon = isMeeting
                ? '<path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="3"/>'
                : '<path d="M3 3h5l2 5-3 2q2 5 7 7l2-3 5 2v5C11 22 2 13 3 3Z"/>';
            return `
                <div data-today-appt-row="true" data-contact-type="${isCustomer ? 'customer' : 'lead'}" data-activity-type="${_esc(ev.activity_type || 'CALL')}" data-event-key="${_esc(evKey)}">
                    <span class="appt-time">${_esc(timeLabel)}</span>
                    <button type="button" class="appt-person" ${clickHandler ? `onclick="${clickHandler}"` : 'disabled'}>
                        <strong>${name}</strong>
                        <span><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" role="img" aria-label="${typeLabel}">${icon}</svg>${_esc(notesClean || typeLabel)}</span>
                    </button>
                    <div class="appt-actions">
                        ${waUrl ? `<a href="${_esc(waUrl)}" target="_blank" rel="noopener noreferrer"><svg class="w-3.5 h-3.5 shrink-0" fill="currentColor" viewBox="0 0 24 24" aria-hidden="true"><path d="M12.03 2C6.5 2 2 6.49 2 12c0 1.77.46 3.49 1.34 5.01L2 22l5.13-1.34A9.97 9.97 0 0 0 12.03 22C17.56 22 22 17.51 22 12S17.56 2 12.03 2Zm5.82 14.18c-.25.7-1.45 1.33-2.01 1.42-.52.08-1.18.11-1.91-.12-.44-.14-1-.33-1.72-.64-3.03-1.31-5-4.38-5.15-4.58-.15-.2-1.23-1.64-1.23-3.13 0-1.49.78-2.22 1.06-2.52.28-.3.61-.38.81-.38.2 0 .41 0 .59.01.19.01.44-.07.69.53.25.6.86 2.09.93 2.24.08.15.13.33.03.53-.1.2-.15.33-.3.5-.15.18-.32.4-.45.53-.15.15-.31.31-.13.61.18.3.79 1.3 1.7 2.1 1.17 1.04 2.15 1.37 2.45 1.52.3.15.48.13.66-.08.18-.2.75-.88.95-1.18.2-.3.41-.25.68-.15.28.1 1.77.83 2.07.98.3.15.5.23.58.35.07.13.07.73-.18 1.43Z"/></svg> WhatsApp</a>` : ''}
                        ${canDisp ? `<button type="button" data-today-registrar-btn="true" data-outcome="attended">${isEs ? 'Registrar' : 'Record'}</button>` : ''}
                        <button type="button" data-appt-more aria-expanded="false" aria-controls="appt-details-${index}" aria-label="${isEs ? 'Más opciones' : 'More options'} · ${name}">•••</button>
                    </div>
                    <div class="appt-details" id="appt-details-${index}" hidden>
                        <strong>${name} · ${typeLabel}</strong>
                        ${notesClean ? `<p>${_esc(notesClean)}</p>` : ''}
                        ${canDisp ? `<button type="button" data-outcome="rescheduled">${isEs ? 'Reprogramar' : 'Reschedule'}</button>
                            <button type="button" data-outcome="cancelled">${isEs ? 'Cancelar cita' : 'Cancel appointment'}</button>` : ''}
                    </div>
                </div>
            `;
        }).join('');
    }

    async function loadDashboardTodayAppointments() {
        const listEl = document.getElementById('dash-today-appts-list');
        if (!listEl) return;
        if (!_canAccessCalendar()) {
            calState.todayEvents = [];
            calState.todayLoaded = true;
            renderDashboardTodayAppointments();
            return;
        }
        const viewer = currentUser;
        try {
            const now = new Date();
            const year = now.getFullYear();
            const month = now.getMonth() + 1;
            const res = await fetch(`/api/leads/calendar?year=${year}&month=${month}`);
            if (viewer !== currentUser) return;
            if (res.status === 401) {
                if (typeof mostrarAuthView === 'function') mostrarAuthView();
                return;
            }
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            if (viewer !== currentUser) return;
            const evs = Array.isArray(data?.events) ? data.events : [];
            calState.todayEvents = _filterTodayEvents(evs);
            calState.todayLoaded = true;
            renderDashboardTodayAppointments();
        } catch (err) {
            if (viewer !== currentUser) return;
            calState.todayEvents = [];
            calState.todayLoaded = false;
            document.getElementById('dash-today-appts-count').textContent = '—';
            const retry = document.createElement('button');
            retry.type = 'button';
            retry.className = 'text-brand-700 font-semibold';
            retry.textContent = _isEs() ? 'No se pudo cargar la agenda. Reintentar' : 'Agenda unavailable. Retry';
            retry.onclick = loadDashboardTodayAppointments;
            listEl.replaceChildren(retry);
        }
    }

    async function loadCrmCalendar(targetRootId = null) {
        if (targetRootId) calState.mountedRoots.add(targetRootId);
        calState.loading = true;
        renderAllMountedCalendars();

        try {
            const res = await fetch(`/api/leads/calendar?year=${calState.year}&month=${calState.month}&include_history=true`);
            if (res.status === 401) {
                if (typeof mostrarAuthView === 'function') mostrarAuthView();
                return;
            }
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            const past = Array.isArray(data.history) ? data.history : [];
            const scheduled = Array.isArray(data.events) ? data.events : [];
            calState.events = [...scheduled, ...past].sort((a,b)=>String(a.time).localeCompare(String(b.time)));
            calState.counts = {
                total:calState.events.length,
                calls:scheduled.filter(e=>e.activity_type==='CALL').length,
                meetings:calState.events.filter(e=>e.activity_type==='MEETING').length
            };
            const nowToday = new Date();
            if (calState.year === nowToday.getFullYear() && calState.month === nowToday.getMonth() + 1) {
                calState.todayEvents = _filterTodayEvents(calState.events);
                calState.todayLoaded = true;
                renderDashboardTodayAppointments();
            }
        } catch (err) {
            console.error('Calendar load error:', err);
            calState.events = [];
            calState.counts = { total: 0, calls: 0, meetings: 0 };
            if (typeof NuraUI !== 'undefined') {
                NuraUI.toast(_isEs() ? 'No se pudo cargar el calendario' : 'Could not load calendar', { type: 'error' });
            }
        } finally {
            calState.loading = false;
            renderAllMountedCalendars();
        }
    }

    function renderAllMountedCalendars() {
        const rootIds = calState.mountedRoots.size > 0
            ? Array.from(calState.mountedRoots)
            : ['main-calendar-root', 'broker-calendar-root', 'leads-calendar-root'];
        rootIds.forEach(id => {
            const el = document.getElementById(id);
            if (el) renderCalendarInto(el);
        });
    }

    function renderCalendarInto(rootEl) {
        const isEs = _isEs();
        const monthLabel = `${(isEs ? MONTHS_ES : MONTHS_EN)[calState.month - 1]} ${calState.year}`;
        const weekdays = isEs ? WEEKDAYS_ES : WEEKDAYS_EN;
        const todayIso = _todayLocalIso();

        const filteredEvents = calState.events.filter(ev => {
            if (calState.filter === 'CALL') return ev.activity_type === 'CALL';
            if (calState.filter === 'MEETING') return ev.activity_type === 'MEETING';
            return true;
        });

        const byDate = {};
        filteredEvents.forEach(ev => {
            if (!byDate[ev.date]) byDate[ev.date] = [];
            byDate[ev.date].push(ev);
        });

        const firstDayOfMonth = new Date(calState.year, calState.month - 1, 1);
        const daysInMonth = new Date(calState.year, calState.month, 0).getDate();
        // Monday = 0 .. Sunday = 6
        const leadingBlanks = (firstDayOfMonth.getDay() + 6) % 7;
        const totalCells = Math.ceil((leadingBlanks + daysInMonth) / 7) * 7;

        const cellsHtml = [];
        for (let idx = 0; idx < totalCells; idx++) {
            const dayNum = idx - leadingBlanks + 1;
            if (dayNum < 1 || dayNum > daysInMonth) {
                cellsHtml.push('<div class="min-h-[104px] bg-slate-50/70 border-b border-r border-slate-100 p-2"></div>');
                continue;
            }
            const dateIso = `${calState.year}-${_pad2(calState.month)}-${_pad2(dayNum)}`;
            const isToday = (dateIso === todayIso);
            const dayEvents = byDate[dateIso] || [];

            const itemsHtml = dayEvents.map(ev => {
                const isMeeting = ev.activity_type === 'MEETING';
                const isCustomer = (ev.contact_type === 'customer' || ev.entity_kind === 'CUSTOMER');
                const pillCls = isMeeting
                    ? 'bg-emerald-50 hover:bg-emerald-100 text-emerald-900 border-emerald-200'
                    : 'bg-blue-50 hover:bg-blue-100 text-blue-900 border-blue-200';
                const icon = isMeeting ? '🤝' : '📞';
                const typeLabel = isMeeting
                    ? (isEs ? 'Cita en persona' : 'In-Person Appointment')
                    : (isEs ? 'Llamada' : 'Phone Call');
                const contactLabel = isEs ? 'Cliente' : 'Customer';
                const contactBadgeCls = 'bg-violet-100/90 text-violet-800';
                const clickHandler = !isCustomer && ev.lead_id
                    ? `openCalendarEventTarget('LEAD', ${Number(ev.lead_id)})`
                    : (ev.customer_id ? `openCalendarEventTarget('CUSTOMER', ${Number(ev.customer_id)})` : '');
                if (ev.outcome) {
                    const status = Directory.outcomeLabel(ev.outcome);
                    return `<button type="button" data-cal-history="true" onclick="${clickHandler}"
                        class="w-full text-left p-1.5 rounded-lg bg-slate-50 border border-slate-200 text-xs text-slate-700">
                        <span class="block truncate">${_esc(ev.time)} · ${_esc(ev.person_name)}</span>
                        <strong class="${ev.outcome==='ATTENDED'?'text-emerald-700':'text-slate-600'}">${_esc(status)}</strong>
                    </button>`;
                }
                const evKey = _registerCalEvent(ev);
                const canDisp = _canAccessCalendar();
                return `
                    <div data-cal-activity-type="${_esc(ev.activity_type)}" data-cal-contact-type="${isCustomer ? 'customer' : 'lead'}" title="${_esc(contactLabel)} • ${_esc(typeLabel)} • ${_esc(ev.time)} — ${_esc(ev.person_name)} (${_esc(ev.record_number || '')})"
                        class="w-full text-left px-1.5 py-1 rounded-lg border text-[10px] leading-tight transition flex flex-col gap-1 ${pillCls}">
                        <button type="button" ${clickHandler ? `onclick="${clickHandler}"` : ''} class="w-full text-left flex items-center gap-1 min-w-0 hover:underline">
                            <span class="shrink-0">${icon}</span>
                            <span class="font-bold truncate">${_esc(ev.person_name)}</span>
                            <span class="ml-auto font-mono text-[10px] opacity-75 shrink-0">${_esc(ev.time)}</span>
                        </button>
                        <div class="flex items-center justify-between gap-1 min-w-0">
                            <span class="text-[9px] font-semibold px-1.5 py-px rounded shrink-0 ${contactBadgeCls}">${_esc(contactLabel)}</span>
                            ${canDisp ? `<button type="button" data-cal-registrar-btn="true" onclick="openCalendarDispositionModal('${_esc(evKey)}')" class="text-[9px] font-semibold px-1.5 py-px rounded bg-white/85 hover:bg-white text-slate-700 border border-slate-300/70 transition shrink-0" title="${isEs ? 'Registrar resultado de cita' : 'Record outcome'}">✓ ${isEs ? 'Registrar' : 'Record'}</button>` : (ev.record_number ? `<span class="font-mono text-[9px] opacity-65 truncate">${_esc(ev.record_number)}</span>` : '')}
                        </div>
                    </div>
                `;
            }).join('');

            cellsHtml.push(`
                <div data-cal-date="${dateIso}" data-cal-listed="${isToday || dayEvents.length > 0}" class="min-h-[104px] bg-white border-b border-r border-slate-200/70 p-1.5 flex flex-col gap-1 ${isToday ? 'ring-2 ring-inset ring-indigo-500/60 bg-indigo-50/20' : ''}">
                    <div class="flex items-center justify-between px-0.5">
                        <strong class="cal-list-date">${weekdays[idx % 7]} ${dayNum} ${isToday ? (isEs ? '· Hoy' : '· Today') : ''}</strong>
                        <span class="cal-grid-date text-[11px] font-extrabold ${isToday ? 'inline-flex items-center justify-center h-5 w-5 rounded-full bg-indigo-600 text-white' : 'text-slate-700'}">${dayNum}</span>
                        <button type="button" onclick="openCalendarScheduleModal('${dateIso}')" title="${isEs ? 'Programar actividad este día' : 'Schedule activity on this day'}" class="text-[10px] font-bold text-slate-400 hover:text-indigo-600 px-1 rounded">+</button>
                    </div>
                    <div class="space-y-1 overflow-y-auto max-h-[104px] pr-0.5">
                        ${itemsHtml}
                    </div>
                </div>
            `);
        }

        const pillCls = (active) => active
            ? 'px-3 py-1.5 rounded-xl text-[11px] font-bold bg-slate-900 text-white shadow-sm'
            : 'px-3 py-1.5 rounded-xl text-[11px] font-bold bg-slate-100 hover:bg-slate-200 text-slate-700';

        rootEl.innerHTML = `
            <div class="fintech-card p-4 bg-white space-y-4">
                <div class="flex flex-col md:flex-row md:items-center md:justify-between gap-3 border-b border-slate-100 pb-3">
                    <div class="flex items-center gap-2 flex-wrap">
                        <button type="button" onclick="changeCrmCalendarMonth(-1)" class="py-1.5 px-3 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-bold text-xs">‹</button>
                        <h3 class="text-sm sm:text-base font-extrabold text-slate-900 min-w-[155px] text-center">${_esc(monthLabel)}</h3>
                        <button type="button" onclick="changeCrmCalendarMonth(1)" class="py-1.5 px-3 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-bold text-xs">›</button>
                        <button type="button" onclick="goCrmCalendarToday()" class="py-1.5 px-3 rounded-xl bg-white border border-slate-200 hover:bg-slate-50 text-slate-700 font-semibold text-xs">${isEs ? 'Hoy' : 'Today'}</button>
                    </div>

                    <div class="flex flex-wrap items-center gap-2">
                        <div class="flex items-center gap-1.5">
                            <button type="button" onclick="setCrmCalendarFilter('ALL')" class="${pillCls(calState.filter === 'ALL')}">${isEs ? 'Todas' : 'All'} (${Number(calState.counts.total || 0)})</button>
                            <button type="button" onclick="setCrmCalendarFilter('CALL')" class="${pillCls(calState.filter === 'CALL')}">📞 ${isEs ? 'Llamadas' : 'Calls'} (${Number(calState.counts.calls || 0)})</button>
                            <button type="button" onclick="setCrmCalendarFilter('MEETING')" class="${pillCls(calState.filter === 'MEETING')}">🤝 ${isEs ? 'Citas en persona' : 'In-Person'} (${Number(calState.counts.meetings || 0)})</button>
                        </div>
                        <button type="button" onclick="openCalendarScheduleModal()" class="btn-primary py-1.5 px-3.5 rounded-xl text-xs shadow-sm">
                            ${isEs ? '+ Programar Llamada / Cita' : '+ Schedule Call / Appointment'}
                        </button>
                    </div>
                </div>

                <!-- Legend -->
                <div class="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
                    <div class="flex items-center gap-3 flex-wrap">
                        <span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-blue-50 text-blue-800 border border-blue-200 font-bold">
                            <span>📞</span><span>${isEs ? 'Llamada programada' : 'Scheduled Call'}</span>
                        </span>
                        <span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-800 border border-emerald-200 font-bold">
                            <span>🤝</span><span>${isEs ? 'Cita en persona' : 'In-Person Appointment'}</span>
                        </span>
                    </div>
                    <span class="text-[10px] text-slate-400">
                        ${calState.loading
                            ? (isEs ? 'Actualizando calendario...' : 'Refreshing calendar...')
                            : (isEs ? 'Haz clic en cualquier nombre para abrir su expediente' : 'Click any person name to open their record')}
                    </span>
                </div>

                <button type="button" class="cal-switch sm:hidden font-bold text-brand-700">
                    ${calState.mobileGrid ? (isEs ? 'Ver lista' : 'List view') : (isEs ? 'Ver calendario mensual' : 'Month view')}
                </button>
                <div class="${calState.mobileGrid ? 'cal-month' : 'cal-list'} overflow-x-auto rounded-2xl border border-slate-200/90">
                    ${!filteredEvents.length && !calState.loading && !calState.mobileGrid
                        ? '<p class="sm:hidden p-3">' + (isEs ? 'Sin actividades para este filtro.' : 'No matching activities.') + '</p>' : ''}
                    <div class="cal-days min-w-[720px]">
                        <div class="grid grid-cols-7 bg-slate-50 border-b border-slate-200">
                            ${weekdays.map(w => `<div class="py-2 px-2 text-center text-[10px] font-extrabold uppercase tracking-wider text-slate-500">${_esc(w)}</div>`).join('')}
                        </div>
                        <div class="grid grid-cols-7 border-l border-t border-slate-100">
                            ${cellsHtml.join('')}
                        </div>
                    </div>
                </div>
            </div>
        `;
        rootEl.querySelector('.cal-switch').onclick = () => {
            calState.mobileGrid = !calState.mobileGrid;
            renderAllMountedCalendars();
        };
    }

    function changeCrmCalendarMonth(delta) {
        let m = calState.month + delta;
        let y = calState.year;
        if (m < 1) { m = 12; y -= 1; }
        if (m > 12) { m = 1; y += 1; }
        calState.month = m;
        calState.year = y;
        loadCrmCalendar();
    }

    function goCrmCalendarToday() {
        const now = new Date();
        calState.year = now.getFullYear();
        calState.month = now.getMonth() + 1;
        loadCrmCalendar();
    }

    function setCrmCalendarFilter(filterVal) {
        calState.filter = filterVal;
        renderAllMountedCalendars();
    }

    async function openCalendarEventTarget(entityKind, id) {
        if (entityKind === 'LEAD' || entityKind === 'CUSTOMER')
            return Directory.open(entityKind.toLowerCase(), id);
    }

    const field = id => document.getElementById('csf-' + id);
    const scheduleModal = document.getElementById('calendar-schedule-modal');
    const scheduleForm = document.getElementById('cal-sched-form');
    let searchTimer, selectedContact, scheduleOpener;
    let saving = false;

    function canCreateLead() {
        return typeof currentUser !== 'undefined' &&
            ['OWNER_ADMIN', 'SALES_AGENT', 'CREDIT_ADVISOR'].includes(currentUser?.role);
    }

    function clearFeedback() {
        document.getElementById('cal-sched-error').classList.add('hidden');
        field('notice').hidden = true;
        field('action').onclick = null;
    }

    function scheduleError(message) {
        const box = document.getElementById('cal-sched-error');
        box.textContent = message;
        box.classList.remove('hidden');
        box.scrollIntoView({ block: 'nearest' });
    }

    function offerAction(message, label, action) {
        field('notice-text').textContent = message;
        field('action').textContent = label;
        field('action').onclick = action;
        field('notice').hidden = false;
        field('notice').scrollIntoView({ block: 'nearest' });
    }

    function scheduleMode(mode, contact = null) {
        clearFeedback();
        clearTimeout(searchTimer);
        ++calState.contactLoadSeq;
        selectedContact = contact;
        field('picker').hidden = mode !== 'search';
        field('selected').hidden = mode !== 'selected';
        field('create').hidden = field('create').disabled = mode !== 'new';
        field('name').textContent = contact?.name || '';
        field('submit-btn').textContent = mode === 'new' ? 'Crear y agendar' : 'Agendar';
        field('new').hidden = !canCreateLead();
        if (mode === 'search') return searchContacts();
    }

    function chooseContact(contact) {
        calState.scheduleContactKind = contact.contact_type;
        scheduleMode('selected', contact);
        field('change').focus({ preventScroll: true });
    }

    function resultButton(label, onClick) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = label;
        button.onclick = onClick;
        return button;
    }

    async function searchContacts(page = 1) {
        const seq = ++calState.contactLoadSeq;
        const results = field('results');
        const status = field('status');
        const input = field('search').value.trim();
        if (page === 1) results.replaceChildren();
        status.textContent = 'Buscando…';
        try {
            const data = await Directory.activeContacts(input, page, 12);
            if (seq !== calState.contactLoadSeq) return;
            for (const contact of data.items) {
                results.append(resultButton(contact.name, () => chooseContact(contact)));
            }
            status.textContent = data.total ? (data.total === 1 ? '1 cliente' : data.total + ' clientes') : 'Sin coincidencias';
            if (data.more) {
                const more = resultButton('Ver más', () => {
                    more.remove();
                    searchContacts(page + 1);
                });
                results.append(more);
            }
        } catch {
            if (seq !== calState.contactLoadSeq) return;
            status.textContent = 'No se pudieron cargar los clientes.';
            const retry = resultButton('Reintentar', () => {
                retry.remove();
                searchContacts(page);
            });
            results.append(retry);
        }
    }

    if (scheduleForm) {
        scheduleForm.addEventListener('input', clearFeedback);
        field('search').oninput = () => {
            clearTimeout(searchTimer);
            ++calState.contactLoadSeq;
            field('results').replaceChildren();
            field('status').textContent = 'Buscando…';
            searchTimer = setTimeout(searchContacts, 250);
        };
        field('search').onkeydown = event => {
            if (event.key === 'Enter') {
                event.preventDefault();
                clearTimeout(searchTimer);
                searchContacts();
            }
        };
        field('new').onclick = () => {
            if (!canCreateLead()) return;
            const q = field('search').value.trim();
            if (!field('phone').value && /^[+\d ()-]+$/.test(q)) field('phone').value = q;
            scheduleMode('new');
            field('first').focus();
        };
        field('back').onclick = field('change').onclick = () => {
            scheduleMode('search');
            field('search').focus();
        };
    }

    let linkedQuote = null, linkedEstate = null, onReturn = null, fromQueue = false;
    function openCalendarScheduleModal(prefillDateIso = null, defaultKind = 'lead', quote = null, returnToBuyer = null) {
        if (!scheduleModal || saving || !_canAccessCalendar()) return;
        scheduleOpener = document.activeElement;
        scheduleForm.reset();
        field('datetime').value = (prefillDateIso || _todayLocalIso()) + 'T10:00';
        scheduleModal.classList.remove('hidden');
        scheduleModal.firstElementChild.scrollTop = 0;
        fromQueue = quote?.fromDailyQueue === true;
        linkedEstate = quote?.estate_id || null;
        const person = quote?.directoryContact;
        onReturn = linkedEstate || person ? returnToBuyer : null;
        document.getElementById('calendar-schedule-modal-title').textContent = linkedEstate
          ? (_isEs() ? 'Agendar visita' : 'Schedule visit')
          : fromQueue || person ? (_isEs() ? 'Agendar cita' : 'Schedule appointment')
          : (_isEs() ? 'Agendar llamada o cita' : 'Schedule call or appointment');
        document.getElementById('csf-zone').textContent = currentUser?.crm_timezone || '';
        linkedQuote = linkedEstate ? null : quote?.id || null;
        const linked = !!(person || fromQueue || linkedEstate || linkedQuote);
        field('activity-type').disabled = linked;
        field('change').hidden = linked;
        if (!linked) return scheduleMode('search');
        const customer = person ? (person.kind==='customer' && person.id) : quote.customer_id || quote.converted_customer_id;
        calState.scheduleContactKind = customer ? 'customer' : 'lead';
        scheduleMode('selected', {id:customer || person?.id || quote.lead_id, contact_type:calState.scheduleContactKind,
            name:person ? person.name : quote.contact_name+' · '+quote.quote_number});
        field('activity-type').value = 'MEETING';
        field('datetime').value = '';
        field('datetime').focus();
    }

    function closeCalendarScheduleModal() {
        if (saving) return;
        clearTimeout(searchTimer);
        ++calState.contactLoadSeq;
        scheduleModal.classList.add('hidden');
        scheduleForm.reset();
        field('results').replaceChildren();
        field('name').textContent = '';
        selectedContact = null;
        clearFeedback();
        scheduleOpener?.focus?.({ preventScroll: true });
        const resume = onReturn;
        onReturn = null;
        resume?.();
    }

    async function handleCalendarScheduleSubmit(e, confirmed = false) {
        e?.preventDefault();
        if (saving || !scheduleForm.reportValidity()) return;
        clearFeedback();
        const dt = field('datetime').value;
        const payload = {
            activity_type: field('activity-type').value,
            scheduled_at: dt,
            notes: field('notes').value.trim() || null,
            check_conflicts: !confirmed,
        };
        if (fromQueue) payload.from_daily_queue = true;
        if (linkedQuote) payload.quote_id = linkedQuote;
        if (linkedEstate) payload.estate_id = linkedEstate;
        if (!field('create').disabled && canCreateLead()) {
            const phone = field('phone').value.trim();
            if (!/^\d{10,15}$/.test(phone.replace(/\D/g, ''))) {
                return scheduleError('Revisa el teléfono. Debe tener entre 10 y 15 dígitos.');
            }
            payload.new_lead = {
                first_name: field('first').value.trim(),
                last_name: field('last').value.trim(),
                phone_primary: phone,
            };
            if (!payload.new_lead.first_name || !payload.new_lead.last_name) {
                return scheduleError('Completa el nombre y los apellidos.');
            }
        } else if (selectedContact) {
            payload[selectedContact.contact_type === 'customer' ? 'customer_id' : 'lead_id'] = selectedContact.id;
        } else {
            return scheduleError('Selecciona un cliente para agendar.');
        }

        saving = true;
        scheduleForm.inert = true;
        let saved = false;
        try {
            await NuraUI.withButtonLoading(field('submit-btn'), 'Agendando…', async () => {
                const res = await fetch('/api/leads/calendar', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': getCookie('csrf_token') },
                    body: JSON.stringify(payload),
                });
                const data = await res.json().catch(() => ({}));
                const detail = data.detail;
                if (res.status === 409 && detail?.code === 'DUPLICATE_PHONE' && detail.existing_contact) {
                    if (detail.inactive) return scheduleError('Este teléfono pertenece a un cliente inactivo. Revisa su ficha en Clientes.');
                    const existing = detail.existing_contact;
                    return offerAction('Este teléfono pertenece a ' + existing.name + ' (' + existing.code + ').',
                        'Usar este cliente', () => chooseContact(existing));
                }
                if (res.status === 409 && detail?.code === 'SLOT_OCCUPIED') {
                    return offerAction('Ya hay otra actividad a esa hora. Revisa la disponibilidad.',
                        'Agendar de todos modos', () => handleCalendarScheduleSubmit(null, true));
                }
                if (!res.ok) return scheduleError(typeof detail === 'string' ? detail : 'Revisa los datos de la cita.');
                saved = true;
            });
        } catch {
            scheduleError('No se pudo confirmar el guardado. Revisa la agenda antes de reintentar.');
        } finally {
            saving = false;
            scheduleForm.inert = false;
        }
        if (!saved) return;
        closeCalendarScheduleModal();
        Activation.refresh();
        calState.year = Number(dt.slice(0, 4));
        calState.month = Number(dt.slice(5, 7));
        NuraUI.toast(payload.new_lead ? 'Cliente creado y cita agendada' : 'Actividad agendada', { type: 'success' });
        const refresh = [loadCrmCalendar, loadDashboardTodayAppointments];
        if (payload.from_daily_queue && linkedQuote) refresh.push(() => loadCommerceQuotes());
        if (typeof loadDailyQueue === 'function') refresh.push(() => loadDailyQueue());
        if (!payload.customer_id && typeof loadLeads === 'function') {
            refresh.push(() => loadLeads(typeof currentLeadsPage === 'number' ? currentLeadsPage : 1));
        }
        if (typeof loadDashboardSummary === 'function') refresh.push(() => loadDashboardSummary());
        const updates = await Promise.allSettled(refresh.map(fn => Promise.resolve().then(fn)));
        if (updates.some(result => result.status === 'rejected')) {
            NuraUI.toast('Actividad guardada. Actualiza la agenda para ver los cambios.', { type: 'warning' });
        }
    }

    function selectCalendarDispositionOutcome(outcome) {
        const valid = ['attended', 'no_show', 'rescheduled', 'cancelled'];
        const chosen = valid.includes(outcome) ? outcome : 'attended';
        calState.dispositionOutcome = chosen;

        const styles = {
            attended: 'border-emerald-500 bg-emerald-50 text-emerald-900 ring-1 ring-emerald-500/30',
            no_show: 'border-amber-500 bg-amber-50 text-amber-900 ring-1 ring-amber-500/30',
            rescheduled: 'border-brand-600 bg-blue-50 text-blue-900 ring-1 ring-brand-600/30',
            cancelled: 'border-slate-500 bg-slate-100 text-slate-900 ring-1 ring-slate-400/40',
        };
        const inactive = 'border-slate-200 bg-white hover:bg-slate-50 text-slate-700';

        valid.forEach(opt => {
            const btn = document.getElementById(`cdm-opt-${opt}`);
            if (!btn) return;
            const isSel = opt === chosen;
            btn.className = `p-3 rounded-xl border text-left transition flex items-center gap-2 font-semibold ${isSel ? styles[opt] : inactive}`;
            btn.setAttribute('aria-checked', isSel ? 'true' : 'false');
        });

        const resWrap = document.getElementById('cdm-reschedule-wrap');
        const resInput = document.getElementById('cdm-next-action-at');
        const isResched = chosen === 'rescheduled';
        if (resWrap) resWrap.classList.toggle('hidden', !isResched);
        if (resInput) {
            resInput.required = isResched;
            if (isResched && !resInput.value) {
                resInput.value = _tomorrowLocalDateTime(10);
            }
        }
    }

    function openCalendarDispositionModal(eventKey, initialOutcome = 'attended') {
        const ev = calState.eventsByKey.get(eventKey);
        const modal = document.getElementById('calendar-disposition-modal');
        if (!ev || !modal) return;

        const isEs = _isEs();
        const isCustomer = (ev.contact_type === 'customer' || ev.entity_kind === 'CUSTOMER');
        const contactType = isCustomer ? 'customer' : 'lead';
        const contactId = isCustomer ? Number(ev.customer_id) : Number(ev.lead_id);
        if (!Number.isSafeInteger(contactId) || contactId <= 0) return;

        calState.dispositionTarget = {
            contact_type: contactType,
            contact_id: contactId,
            interaction_id: ev.interaction_id ? Number(ev.interaction_id) : null,
            activity_type: ev.activity_type || 'CALL',
            person_name: ev.person_name || '',
            date: ev.date || '',
            time: ev.time || '',
            phone_primary: ev.phone_primary || '',
        };

        const nameEl = document.getElementById('cdm-contact-name');
        const badgeEl = document.getElementById('cdm-contact-badge');
        const metaEl = document.getElementById('cdm-meta-line');
        const noteEl = document.getElementById('cdm-note');
        const resInput = document.getElementById('cdm-next-action-at');
        const errBox = document.getElementById('cdm-error');

        if (nameEl) nameEl.innerText = ev.person_name || '—';
        if (badgeEl) {
            badgeEl.innerText = isEs ? 'Cliente' : 'Customer';
            badgeEl.className = isCustomer
                ? 'inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold bg-violet-50 text-violet-700 border border-violet-200/70 shrink-0'
                : 'inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold bg-slate-100 text-slate-600 border border-slate-200/70 shrink-0';
        }
        if (metaEl) {
            const typeLbl = ev.activity_type === 'MEETING'
                ? (isEs ? 'Cita en Persona' : 'In-Person')
                : (isEs ? 'Llamada' : 'Call');
            const timeLbl = _formatTime12h(ev.time, isEs);
            metaEl.innerText = `${typeLbl} · ${timeLbl}${ev.date ? ` · ${ev.date}` : ''}`;
        }

        if (noteEl) noteEl.value = '';
        if (resInput) resInput.value = _tomorrowLocalDateTime(10);
        if (errBox) errBox.classList.add('hidden');

        document.getElementById('cdm-form-view')?.classList.remove('hidden');
        document.getElementById('cdm-post-view')?.classList.add('hidden');

        selectCalendarDispositionOutcome(initialOutcome);
        modal.classList.remove('hidden');
    }

    function closeCalendarDispositionModal() {
        document.getElementById('calendar-disposition-modal')?.classList.add('hidden');
        calState.dispositionTarget = null;
    }

    function launchCommerceQuoteFromDisposition() {
        const target = calState.dispositionTarget;
        closeCalendarDispositionModal();
        if (!target || typeof openCommerceQuoteModal !== 'function') return;
        if (target.quoteCustomerId) openCommerceQuoteModal('customer',target.quoteCustomerId);
        else openCommerceQuoteModal(target.contact_type, target.contact_id);
    }

    async function handleCalendarDispositionSubmit(e) {
        e.preventDefault();
        const target = calState.dispositionTarget;
        if (!target) return;

        const errBox = document.getElementById('cdm-error');
        const btn = document.getElementById('cdm-submit-btn');
        errBox?.classList.add('hidden');

        const outcome = calState.dispositionOutcome || 'attended';
        const note = (document.getElementById('cdm-note')?.value || '').trim();
        const nextActionAt = (document.getElementById('cdm-next-action-at')?.value || '').trim();

        if (outcome === 'rescheduled' && !nextActionAt) {
            if (errBox) {
                errBox.innerText = 'Selecciona la nueva fecha y hora para reprogramar.';
                errBox.classList.remove('hidden');
            }
            return;
        }

        const payload = {
            contact_type: target.contact_type,
            contact_id: target.contact_id,
            outcome,
            note: note || null,
            next_action_at: outcome === 'rescheduled' ? nextActionAt : null,
            interaction_id: target.interaction_id || null,
            activity_type: target.activity_type || null,
        };

        await NuraUI.withButtonLoading(btn, 'Guardando...', async () => {
            try {
                const res = await fetch('/api/leads/calendar/disposition', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRF-Token': typeof getCookie === 'function' ? getCookie('csrf_token') : '',
                    },
                    body: JSON.stringify(payload),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo registrar el resultado.');
                }

                target.quoteCustomerId = data.quote_customer_id;
                if (target !== calState.dispositionTarget) return;
                Directory.refreshProfile();
                // Refresh Today's Appointments, Agenda, Dashboard Recent Activity, and Daily Queue live
                await Promise.all([
                    loadDashboardTodayAppointments(),
                    loadCrmCalendar(),
                    typeof loadDashboardSummary === 'function' ? loadDashboardSummary() : Promise.resolve(),
                    typeof loadDailyQueue === 'function' ? loadDailyQueue() : Promise.resolve(),
                ]);
                if (target !== calState.dispositionTarget) return;
                if (target.contact_type === 'lead' && typeof loadLeads === 'function') {
                    loadLeads(typeof currentLeadsPage !== 'undefined' ? (currentLeadsPage || 1) : 1);
                }

                const hasCommerce = typeof hasModule === 'function' && hasModule('COMMERCE') && typeof openCommerceQuoteModal === 'function';

                if (outcome === 'attended' && hasCommerce) {
                    _showDispositionPostActions({
                        tone: 'emerald',
                        title: 'Resultado registrado: Asistió',
                        subtitle: `La actividad de ${target.person_name} se guardó en el historial. Puedes continuar desde su perfil.`,
                        showCreateQuote: true,
                        waUrl: null,
                        waPreview: null,
                    });
                    NuraUI.toast('Cita marcada como completada', { type: 'success' });
                    return;
                }

                if (outcome === 'no_show') {
                    _showDispositionPostActions({
                        tone: 'amber',
                        title: 'Resultado registrado: No asistió',
                        subtitle: data.whatsapp_url
                            ? `La inasistencia de ${target.person_name} quedó en el historial. Puedes enviarle un WhatsApp para reagendar:`
                            : `La inasistencia de ${target.person_name} quedó en el historial. Este contacto no tiene teléfono registrado para WhatsApp.`,
                        showCreateQuote: false,
                        waUrl: data.whatsapp_url || null,
                        waPreview: data.whatsapp_message || null,
                    });
                    NuraUI.toast('Inasistencia registrada en el historial', { type: 'info' });
                    return;
                }

                closeCalendarDispositionModal();
                const toastMsg = outcome === 'attended'
                    ? 'Cita marcada como completada'
                    : (outcome === 'rescheduled'
                        ? 'Cita reprogramada correctamente'
                        : 'Cita cancelada y registrada en el historial');
                NuraUI.toast(toastMsg, { type: 'success' });
            } catch (err) {
                if (errBox) {
                    errBox.innerText = err.message || 'Error al guardar el resultado.';
                    errBox.classList.remove('hidden');
                }
            }
        });
    }

    function _showDispositionPostActions({ tone, title, subtitle, showCreateQuote, waUrl, waPreview }) {
        document.getElementById('cdm-form-view')?.classList.add('hidden');
        document.getElementById('cdm-post-view')?.classList.remove('hidden');

        const banner = document.getElementById('cdm-post-banner');
        const titleEl = document.getElementById('cdm-post-title');
        const subEl = document.getElementById('cdm-post-subtitle');
        const waBox = document.getElementById('cdm-post-wa-preview');
        const quoteBtn = document.getElementById('cdm-post-create-quote-btn');
        const waLink = document.getElementById('cdm-post-wa-link');

        if (banner) {
            banner.className = tone === 'amber'
                ? 'rounded-2xl p-3.5 border bg-amber-50/70 border-amber-200 space-y-1'
                : 'rounded-2xl p-3.5 border bg-emerald-50/70 border-emerald-200 space-y-1';
        }
        if (titleEl) titleEl.innerText = title || 'Resultado registrado';
        if (subEl) subEl.innerText = subtitle || '';

        if (waBox) {
            if (waPreview) {
                waBox.innerText = `“${waPreview}”`;
                waBox.classList.remove('hidden');
            } else {
                waBox.classList.add('hidden');
            }
        }
        const pay = document.getElementById('cdm-post-pay');
        const target = calState.dispositionTarget;
        pay.hidden = !(showCreateQuote && target && NuraSales.canCollect());
        pay.textContent = _isEs() ? 'Registrar pago' : 'Record payment';
        pay.onclick = pay.hidden ? null : () => {
            closeCalendarDispositionModal();
            Directory.open(target.contact_type,target.contact_id,'payment');
        };
        if (quoteBtn) quoteBtn.classList.toggle('hidden', !showCreateQuote);
        if (waLink) {
            if (waUrl) {
                waLink.href = waUrl;
                waLink.classList.remove('hidden');
            } else {
                waLink.href = '#';
                waLink.classList.add('hidden');
            }
        }
    }

    function rerenderCalendarOnLangChange() {
        renderAllMountedCalendars();
        renderDashboardTodayAppointments();
    }

    window.loadCrmCalendar = loadCrmCalendar;
    window.loadDashboardTodayAppointments = loadDashboardTodayAppointments;
    window.renderDashboardTodayAppointments = renderDashboardTodayAppointments;
    window.changeCrmCalendarMonth = changeCrmCalendarMonth;
    window.goCrmCalendarToday = goCrmCalendarToday;
    window.setCrmCalendarFilter = setCrmCalendarFilter;
    window.openCalendarEventTarget = openCalendarEventTarget;
    window.openCalendarScheduleModal = openCalendarScheduleModal;
    window.closeCalendarScheduleModal = closeCalendarScheduleModal;
    window.handleCalendarScheduleSubmit = handleCalendarScheduleSubmit;
    window.manageProfileAppointment = (event, outcome) => {
        const key = _registerCalEvent(event);
        openCalendarDispositionModal(key);
        calState.eventsByKey.delete(key);
        selectCalendarDispositionOutcome(outcome);
    };
    window.openCalendarDispositionModal = openCalendarDispositionModal;
    window.closeCalendarDispositionModal = closeCalendarDispositionModal;
    window.selectCalendarDispositionOutcome = selectCalendarDispositionOutcome;
    window.handleCalendarDispositionSubmit = handleCalendarDispositionSubmit;
    window.launchCommerceQuoteFromDisposition = launchCommerceQuoteFromDisposition;
    window.rerenderCalendarOnLangChange = rerenderCalendarOnLangChange;
})();
