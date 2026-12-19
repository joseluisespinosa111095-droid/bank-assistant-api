const NuraEstate = (() => {
  const root = document.getElementById('tab-estate');
  const tr = (es, en) => (NuraI18n.currentLang === 'es' ? es : en);
  const title = () => tr('Inmuebles', 'Real estate');
  const allowed = (u) =>
    !!u && hasModule('REAL_ESTATE', u) && ['OWNER_ADMIN', 'SALES_AGENT'].includes(u.role);
  const admin = () => currentUser.role === 'OWNER_ADMIN';
  const statuses = () => ({
    AVAILABLE: tr('Disponible', 'Available'),
    ON_HOLD: tr('Apartado', 'On hold'),
    SOLD: tr('Vendido', 'Sold'),
  });
  const kinds = () => ({
    HOUSE: tr('Casa', 'House'),
    CONDO: tr('Departamento', 'Condo'),
    LAND: tr('Terreno', 'Land'),
    OTHER: tr('Otro', 'Other'),
  });
  const currencies = { USD: 'USD', MXN: 'MXN' };
  const el = (s) => root.querySelector(s);
  const esc = (x) => escapeHtml(x);
  const options = (map, value) =>
    Object.entries(map)
      .sort(([a], [b]) => Number(!b) - Number(!a))
      .map(
        ([k, v]) =>
          `<option value="${esc(k)}" ${String(value ?? '') === k ? 'selected' : ''}>${esc(v)}</option>`,
      )
      .join('');
  const button = (id, text, style = '') =>
    `<button type="button" class="${style}" data-action="${id}">${text}</button>`;
  const field = (label, name, value = '', attrs = '') =>
    `<label>${label}<input name="${name}" value="${esc(value)}" ${attrs}></label>`;
  const select = (label, name, map, value) =>
    `<label>${label}<select name="${name}">${options(map, value)}</select></label>`;
  const cents = (value) => Math.round(Number(value) * 100);
  const money = (row) =>
    new Intl.NumberFormat(NuraI18n.getLocale(), {
      style: 'currency',
      currency: row.currency,
      currencyDisplay: 'code',
      minimumFractionDigits: row.price_minor % 100 ? 2 : 0,
    }).format(row.price_minor / 100);
  let epoch = 0,
    offset = 0,
    projects = [],
    units = [],
    mode = 'units';
  function configure(user) {
    const nav = document.getElementById('side-btn-estate');
    nav.classList.toggle('module-hidden', !allowed(user));
    nav.querySelector('span').textContent = title();
    epoch++;
    root.querySelectorAll('dialog[open]').forEach((d) => d.close());
    root.replaceChildren();
    projects = [];
    units = [];
    offset = 0;
    mode = 'units';
    if (!allowed(user)) root.classList.remove('active');
    else if (root.classList.contains('active')) open();
  }
  async function api(path, body, method) {
    const init =
      method && (!body || body instanceof File)
        ? { method, headers: { 'X-CSRF-Token': getCookie('csrf_token') }, body }
        : body
          ? {
              method: method || (path.includes('/') ? 'PATCH' : 'POST'),
              headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': getCookie('csrf_token') },
              body: JSON.stringify(body),
            }
          : { cache: 'no-store' };
    const res = await fetch('/api/real-estate/' + path, init);
    if (res.ok) return res.json();
    const code = (await res.json().catch(() => ({}))).detail;
    if (code?.code === 'DUPLICATE_PHONE') {
      throw Error(tr('Ese teléfono ya existe. Busca el contacto por teléfono para vincularlo.',
        'Phone already registered. Search by phone to link the existing contact.'));
    }
    const messages = {
      INVALID_DATE: tr('Elige una fecha futura.', 'Choose a future date.'),
      REFERENCE_IN_USE: tr('Referencia ya registrada.', 'Reference already registered.'),
      OPEN_VISITS: tr(
        'Resuelve primero las visitas pendientes en Agenda.',
        'Resolve pending visits in Calendar first.',
      ),
      OPEN_INTEREST: tr(
        'Cierra las oportunidades desde Interesados.',
        'Close opportunities in Buyers first.',
      ),
      CLOSED_SALE: tr('Esta propiedad tiene una venta cerrada.', 'This property has a closed sale.'),
      DUPLICATE_INTEREST: tr('Este contacto ya está interesado.', 'Already linked to this property.'),
      INACTIVE: tr('Contacto o propiedad no disponible.', 'Contact or property unavailable.'),
      PHOTO_BUSY: tr('Intenta de nuevo en unos segundos.', 'Try again in a few seconds.'),
      PHOTO_SIZE: tr('Foto demasiado grande.', 'Photo too large.'),
      PHOTO_CONFLICT: tr('Foto repetida o galería modificada.', 'Duplicate or changed gallery.'),
      PHOTO_INVALID: tr('Usa JPG, PNG o WebP de hasta 25 MP.', 'Use JPG, PNG or WebP up to 25 MP.'),
      PHOTO_LIMIT: tr('Máximo 16 fotos.', 'Maximum 16 photos.'),
      STALE: tr(
        'El registro cambió. Cierra y actualiza antes de editar.',
        'Record changed. Close and refresh before editing.',
      ),
      HAS_UNITS: tr('Primero mueve o archiva sus unidades.', 'Move or archive its units first.'),
      CONFLICT: tr('Verifica que el código de unidad sea único.', 'Check that the unit code is unique.'),
      REASON: tr('Indica el motivo de la corrección.', 'Enter the reason for the correction.'),
      PRICE_RANGE: tr('Elige moneda y revisa el rango.', 'Choose currency and check the range.'),
    };
    throw Error(
      Object.hasOwn(messages, code)
        ? messages[code]
        : res.status === 422
          ? tr('Verifica los campos.', 'Check the fields.')
          : tr('No se pudo completar. Vuelve a intentarlo.', 'Could not complete. Try again.'),
    );
  }
  const projectMap = () => Object.fromEntries(projects.map((p) => [p.id, p.name + ' · ' + p.city]));
  const projectName = (row) => projects.find((p) => p.id === row.development_id)?.name;
  function open() {
    if (!allowed(currentUser)) return;
    offset = 0;
    mode = 'units';
    root.innerHTML = `<header><div><small>${tr('INVENTARIO PRIVADO', 'PRIVATE INVENTORY')}</small><h2>${title()}</h2></div>
   ${admin() ? button('new', tr('+ Nuevo inmueble', '+ New property'), 'primary') : ''}</header>
   <div class="re-row">${button('units', tr('Propiedades', 'Properties'))}${button('developments', tr('Desarrollos', 'Developments'))}${admin() ? button('results', tr('Resultados', 'Results')) : ''}${admin() ? button('ledger', tr('Referidos', 'Referrals')) : ''}${button('refresh', tr('Actualizar', 'Refresh'))}</div>
   <form id="re-filters" class="re-grid">
   ${field(tr('Buscar', 'Search'), 'q', '', 'maxlength="160" placeholder="' + tr('Ciudad, título o folio', 'City, title or ID') + '"')}
   ${select(tr('Disponibilidad', 'Availability'), 'status', { '': tr('Todas', 'All'), ...statuses() })}
   ${select(tr('Desarrollo', 'Development'), 'development_id', {})}
   ${select(tr('Moneda', 'Currency'), 'currency', { '': tr('Todas', 'All'), ...currencies })}
   ${field(tr('Precio mínimo', 'Min price'), 'min_price', '', 'type="number" min="0" step=".01"')}
   ${field(tr('Precio máximo', 'Max price'), 'max_price', '', 'type="number" min="0" step=".01"')}
   <button class="primary">${tr('Filtrar', 'Filter')}</button>${button('reset', tr('Limpiar', 'Clear'))}</form>
   <p role="status"></p><div class="re-cards"></div><div id="re-pages" class="re-row"></div>`;
    el('form').onsubmit = (e) => {
      e.preventDefault();
      offset = 0;
      load();
    };
    load(true);
  }
  async function load(reload = false) {
    const seq = ++epoch;
    const filters = el('#re-filters'),
      cards = el('.re-cards'),
      note = el('[role=status]');
    const isUnit = mode === 'units';
    filters.hidden = !isUnit;
    for (const id of ['units', 'developments'])
      el(`[data-action="${id}"]`).setAttribute('aria-pressed', mode === id);
    if (admin())
      el('[data-action=new]').textContent = isUnit
        ? tr('+ Nuevo inmueble', '+ New property')
        : tr('+ Desarrollo', '+ Development');
    note.textContent = tr('Cargando…', 'Loading…');
    cards.replaceChildren();
    el('#re-pages').replaceChildren();
    try {
      if (reload || !filters.elements.development_id.options.length) {
        let all = [],
          batch;
        do {
          batch = await api('developments?offset=' + all.length);
          if (seq !== epoch) return;
          all.push(...batch.items);
        } while (batch.items.length && all.length < batch.total);
        projects = all;
        const picker = filters.elements.development_id;
        picker.innerHTML = options({ '': tr('Todos', 'All'), ...projectMap() }, picker.value);
      }
      let rows = projects,
        total = projects.length;
      if (isUnit) {
        const params = new URLSearchParams({ offset, limit: 12 });
        for (const [k, v] of new FormData(filters)) if (v) params.set(k, k.endsWith('_price') ? cents(v) : v);
        const data = await api('units?' + params);
        if (seq !== epoch) return;
        if (!data.items.length && offset) {
          offset = 0;
          return load();
        }
        units = rows = data.items;
        total = data.total;
        el('#re-pages').innerHTML =
          (offset ? button('prev', tr('Anterior', 'Previous')) : '') +
          (total > offset + 12 ? button('next', tr('Siguiente', 'Next')) : '');
      }
      note.textContent = total
        ? `${isUnit ? offset + 1 : 1}–${isUnit ? offset + rows.length : total} / ${total}`
        : tr('Sin resultados.', 'No results.');
      cards.innerHTML = rows
        .map((row) => {
          const details = [
            row.area_m2 ? `${Number(row.area_m2)} m² · ${Math.round(row.area_m2 * 10.76391)} ft²` : '',
            row.bedrooms != null ? row.bedrooms + tr(' rec.', ' beds') : '',
            row.bathrooms != null ? Number(row.bathrooms) + tr(' baños', ' baths') : '',
          ]
            .filter(Boolean)
            .join(' · ');
          return `<article>${row.cover_id ? '<img class="re-cover" loading="lazy" alt="' + esc(row.title) + '" src="' + photoUrl(row.id, row.cover_id) + '?thumb=true">' : ''}${isUnit ? `<div class="re-row"><small>${esc(row.folio)}</small><b class="${row.status}">${statuses()[row.status]}</b></div>` : ''}
       <h3>${esc(isUnit ? row.title : row.name)}</h3><p>${esc(row.city)}, ${esc(row.state)}</p>
       ${
         isUnit
           ? `<p>${esc([kinds()[row.kind], projectName(row), row.unit_code].filter(Boolean).join(' · '))}</p>
       <strong class="privacy-metric">${money(row)}</strong><p>${details}</p>`
           : ''
       }
       <small>${tr('Actualizado', 'Updated')} · ${esc(formatDateTimeShort(row.updated_at))}</small>
       <div class="re-row">${admin() ? button('edit-' + row.id, tr('Editar', 'Edit')) : ''}${isUnit ? button('interests-' + row.id, tr('Interesados', 'Buyers')) : ''}${isUnit ? button('photos-' + row.id, tr('Fotos', 'Photos')) : ''}${!isUnit ? button('show-' + row.id, tr('Ver unidades', 'View units')) : ''}</div></article>`;
        })
        .join('');
    } catch (e) {
      if (seq === epoch) note.textContent = e.message;
    }
  }
  root.onclick = (e) => {
    const action = e.target.closest('[data-action]')?.dataset.action;
    if (!action || e.target.closest('dialog')) return;
    const [key, id] = action.split('-');
    if (key === 'results' && admin()) return results();
    if (key === 'ledger' && admin()) return ledger();
    if (key === 'interests') return interests(units.find((x) => x.id === Number(id)));
    if (key === 'photos') return gallery(units.find((x) => x.id === Number(id)));
    if (key === 'new') return edit(mode);
    if (key === 'edit')
      return edit(
        mode,
        (mode === 'units' ? units : projects).find((x) => x.id === Number(id)),
      );
    if (key === 'refresh') return load(true);
    if (key === 'prev' || key === 'next') offset += key === 'prev' ? -12 : 12;
    else offset = 0;
    if (key === 'reset' || key === 'show') {
      el('form').reset();
      el('form').elements.development_id.value = id || '';
      mode = 'units';
    }
    if (['units', 'developments'].includes(key)) mode = key;
    load();
  };
  function referralPanel(deal, refresh, run) {
    const ref = deal.referral;
    const panel = document.createElement('details');
    const amounts = (minor) => money({ currency: ref.currency, price_minor: minor });
    const labels = {
      ESTIMATE: tr('Estimación', 'Estimate'),
      PENDING: tr('Pendiente', 'Pending'),
      RECEIVED: tr('Recibido', 'Received'),
      CANCELLED: tr('Descartado', 'Lost'),
    };
    const path = 'interests/' + deal.id;
    panel.innerHTML =
      '<summary>' +
      tr('Referido', 'Referral') +
      (ref ? ' · ' + labels[ref.status] + ' · ' + esc(ref.reference) : '') +
      '</summary>';
    if (ref) {
      panel.insertAdjacentHTML(
        'beforeend',
        '<p>' +
          esc(ref.partner) +
          ' · ' +
          esc(ref.folio) +
          '</p><p>' +
          tr('Base', 'Basis') +
          ' ' +
          amounts(ref.basis_minor) +
          ' × ' +
          ref.rate_bps / 100 +
          '% × ' +
          ref.share_bps / 100 +
          '%</p><strong>' +
          tr('Estimado', 'Estimate') +
          ' · ' +
          amounts(ref.expected_minor) +
          '</strong>',
      );
      if (ref.status === 'RECEIVED') {
        panel.insertAdjacentHTML(
          'beforeend',
          '<p>' +
            tr('Recibido', 'Received') +
            ' · ' +
            amounts(ref.received_minor) +
            ' · ' +
            esc(ref.receipt) +
            ' · ' +
            esc(formatDateTimeShort(ref.received_at)) +
            '</p>',
        );
        return panel;
      }
      if (ref.status === 'CANCELLED') return panel;
    }
    const edit = document.createElement('form');
    edit.className = 're-grid';
    const percent = 'type="number" min="0" max="100" step=".01" required';
    edit.innerHTML =
      field(tr('Socio', 'Partner'), 'partner', ref?.partner, 'required maxlength="120"') +
      field(
        tr('Referencia del acuerdo', 'Agreement reference'),
        'reference',
        ref?.reference,
        'required maxlength="120"',
      ) +
      field(tr('Comisión total (%)', 'Total fee (%)'), 'rate', ref ? ref.rate_bps / 100 : '', percent) +
      field(
        tr('Tu parte de la comisión (%)', 'Your share of fee (%)'),
        'share',
        ref ? ref.share_bps / 100 : '',
        percent,
      ) +
      '<button>' +
      tr('Guardar referido', 'Save referral') +
      '</button>';
    edit.onsubmit = (e) => {
      e.preventDefault();
      const f = edit.elements;
      run(async () => {
        await api(
          path + '/referral',
          {
            version: ref?.version || 0,
            reference: f.reference.value,
            partner: f.partner.value,
            rate_bps: cents(f.rate.value),
            share_bps: cents(f.share.value),
          },
          'PUT',
        );
        await refresh();
        return tr('Referido guardado.', 'Referral saved.');
      });
    };
    panel.append(edit);
    if (ref?.status === 'PENDING') {
      const form = document.createElement('form');
      form.innerHTML =
        '<p>' +
        tr(
          'Registra únicamente el importe final recibido fuera de NURA. Una vez confirmado, se bloquea la edición.',
          'Record the final amount received outside NURA. Confirmation locks editing.',
        ) +
        '</p>' +
        field(
          tr('Importe recibido', 'Amount received') + ' (' + ref.currency + ')',
          'amount',
          '',
          'type="number" min=".01" step=".01" required',
        ) +
        field(tr('Folio del comprobante', 'Receipt ID'), 'receipt', '', 'required maxlength="120"') +
        '<label class="re-archive"><input type="checkbox" required>' +
        tr('Confirmo que recibí el pago.', 'I confirm receipt.') +
        '</label><button>' +
        tr('Registrar cobro', 'Record receipt') +
        '</button>';
      form.onsubmit = (e) => {
        e.preventDefault();
        run(async () => {
          await api(
            path + '/receipt',
            {
              version: ref.version,
              currency: ref.currency,
              received_minor: cents(form.elements.amount.value),
              receipt: form.elements.receipt.value,
            },
            'POST',
          );
          await refresh();
          return tr('Cobro registrado.', 'Receipt saved.');
        });
      };
      panel.append(form);
    }
    return panel;
  }
  function ledger() {
    const dlg = document.createElement('dialog');
    dlg.setAttribute('aria-label', tr('Referidos', 'Referrals'));
    dlg.innerHTML =
      '<header><h3>' +
      tr('Referidos', 'Referrals') +
      '</h3>' +
      button('close', tr('Cerrar', 'Close')) +
      '</header><p role="status"></p><div class="re-deals"></div><footer class="re-row"></footer>';
    root.append(dlg);
    dlg.showModal();
    const note = dlg.querySelector('p'),
      items = dlg.querySelector('.re-deals');
    let page = 0,
      waiting = false;
    const run = async (job) => {
      if (waiting) return;
      waiting = true;
      note.textContent = tr('Cargando…', 'Loading…');
      try {
        note.textContent = (await job()) || '';
      } catch (e) {
        note.textContent = e.message;
      } finally {
        waiting = false;
        note.scrollIntoView({ block: 'nearest' });
      }
    };
    const refresh = async () => {
      const data = await api('referrals?limit=20&offset=' + page * 20);
      items.replaceChildren();
      for (const ref of data.items) {
        const article = document.createElement('article');
        article.append(referralPanel({ id: ref.opportunity_id, referral: ref }, refresh, run));
        items.append(article);
      }
      dlg.querySelector('footer').innerHTML =
        (page ? button('prev', tr('Anterior', 'Previous')) : '') +
        ((page + 1) * 20 < data.total ? button('next', tr('Siguiente', 'Next')) : '');
      return data.total
        ? tr('Total de registros', 'Total records') + ' · ' + data.total
        : tr('Sin referidos', 'No referrals');
    };
    dlg.onclick = (e) => {
      const action = e.target.dataset.action;
      if (action === 'close') dlg.close();
      if (!waiting && ['prev', 'next'].includes(action)) {
        page += action === 'prev' ? -1 : 1;
        run(refresh);
      }
    };
    dlg.onclose = () => dlg.remove();
    run(refresh);
  }
  const crmZone = () => currentUser.crm_timezone || Intl.DateTimeFormat().resolvedOptions().timeZone;
  async function fromQueue(unitId, dealId) {
    const session = currentUser;
    if (!allowed(session)) return;
    try {
      const row = await api('units/' + unitId);
      if (
        session !== currentUser ||
        !document.getElementById('tab-daily-queue')?.classList.contains('active')
      )
        return;
      switchTab('estate');
      await interests(row, dealId);
    } catch {
      if (session === currentUser)
        NuraUI.toast(tr('Actualiza tus pendientes.', 'Refresh your tasks.'), { type: 'warning' });
    }
  }
  function followup(deal, send, expanded) {
    const part = document.createElement('details');
    part.open = expanded;
    const task = deal.followup;
    const header = document.createElement('summary');
    header.textContent = task
      ? tr('Seguimiento · ', 'Follow-up · ') + task.action + ' · ' + crmDate(task.due_at)
      : tr('Programar seguimiento', 'Schedule follow-up');
    part.append(header);
    const owner = document.createElement('p');
    owner.textContent =
      tr('Responsable · ', 'Assigned to · ') + (deal.owner_name || tr('Reasignar', 'Reassign'));
    part.append(owner);
    if (deal.last_result) {
      const info = document.createElement('p');
      info.textContent = crmDate(deal.last_result.at) + ' · ' + deal.last_result.result;
      part.append(info);
    }
    if (admin()) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.textContent = tr('Reasignar', 'Reassign');
      btn.onclick = async () => {
        btn.disabled = true;
        try {
          const team = await api('assignees');
          const form = document.createElement('form');
          form.innerHTML =
            select(
              tr('Responsable', 'Assignee'),
              'assigned',
              Object.fromEntries(team.map((u) => [u.id, u.name])),
              deal.owner_user_id,
            ) +
            '<button>' +
            tr('Guardar responsable', 'Save assignee') +
            '</button>';
          form.onsubmit = (e) => {
            e.preventDefault();
            send({ mode: 'ASSIGN', owner_user_id: Number(form.elements.assigned.value) });
          };
          btn.replaceWith(form);
        } catch {
          btn.disabled = false;
          btn.textContent = tr('Reintentar', 'Retry');
        }
      };
      part.append(btn);
    }
    if (!deal.can_follow) return part;
    const form = document.createElement('form');
    form.className = 're-follow';
    form.innerHTML =
      (task
        ? select(tr('Acción', 'Action'), 'mode', {
            DONE: tr('Registrar resultado', 'Record outcome'),
            PLAN: tr('Reprogramar sin contacto', 'Reschedule without contact'),
          }) + field(tr('Resultado', 'Outcome'), 'result', '', 'maxlength="300" required')
        : '') +
      field(tr('Próxima acción', 'Next action'), 'next', '', 'maxlength="240"') +
      field(
        tr('Fecha y hora', 'Date and time') + ' · ' + crmZone(),
        'due',
        '',
        'type="datetime-local"',
      ) +
      '<small></small><button class="primary">' +
      tr('Guardar seguimiento', 'Save follow-up') +
      '</button>';
    const f = form.elements;
    function toggle() {
      const planning = !task || f.mode.value === 'PLAN';
      if (task) {
        f.result.disabled = f.result.parentElement.hidden = planning;
        if (planning && !f.next.value) f.next.value = task.action;
      }
      f.next.required = planning || !!f.due.value;
      f.due.required = planning || !!f.next.value;
      form.querySelector('small').textContent = planning
        ? tr('Indica qué harás y cuándo.', 'Enter an action and time.')
        : tr('La próxima acción es opcional.', 'The next action is optional.');
    }
    form.oninput = toggle;
    toggle();
    form.onsubmit = (e) => {
      e.preventDefault();
      const body = { mode: task ? f.mode.value : 'PLAN' };
      if (body.mode === 'DONE') body.result = f.result.value.trim();
      if (f.due.value) {
        body.action = f.next.value.trim();
        if (currentUser.crm_timezone) {
          body.due_at = f.due.value;
          body.crm_local = true;
        } else {
          body.due_at = new Date(f.due.value).toISOString();
        }
      }
      send(body);
    };
    part.append(form);
    return part;
  }
  function results() {
    const dlg = document.createElement('dialog');
    dlg.setAttribute('aria-label', tr('Resultados inmobiliarios', 'Property results'));
    dlg.innerHTML =
      '<header><h3>' +
      tr('Resultados inmobiliarios', 'Property results') +
      '</h3>' +
      button('close', tr('Cerrar', 'Close')) +
      '</header>' +
      select(
        tr('Periodo', 'Period'),
        'period',
        {
          today: tr('Hoy', 'Today'),
          '7d': tr('Últimos 7 días', 'Last 7 days'),
          '30d': tr('Últimos 30 días', 'Last 30 days'),
          month: tr('Este mes', 'This month'),
        },
        '7d',
      ) +
      '<div role="status"></div><small>' +
      tr(
        'Las ventas usan la fecha de cierre. Puntualidad compara acciones realizadas a tiempo con compromisos vencidos. Reprogramar no cuenta como contacto.',
        'Sales use closing dates. Timeliness compares on-time actions with due commitments. Rescheduling is not contact.',
      ) +
      '</small>';
    root.append(dlg);
    dlg.showModal();
    const target = dlg.querySelector('[role=status]'),
      picker = dlg.querySelector('select');
    let seq = 0;
    const draw = async () => {
      const request = ++seq;
      target.textContent = tr('Cargando…', 'Loading…');
      try {
        const data = await api('results?period=' + picker.value);
        if (seq !== request || !dlg.isConnected) return;
        const lines = [
          [tr('Abiertas ahora', 'Open now'), data.active],
          [tr('Nuevas oportunidades', 'New opportunities'), data.opened],
          [tr('Visitas agendadas', 'Visits booked'), data.scheduled],
          [tr('Visitas atendidas', 'Visits attended'), data.attended],
          [tr('Ventas cerradas', 'Sales closed'), data.sales],
          ...Object.entries(data.amounts).map(([currency, price_minor]) => [
            tr('Importe vendido', 'Sales value'),
            money({ currency, price_minor }),
          ]),
          [
            tr('Seguimientos a tiempo', 'On-time follow-ups'),
            data.due
              ? data.on_time + ' / ' + data.due + ' · ' + data.percent + '%'
              : tr('Sin vencimientos', 'None due'),
          ],
        ];
        const cohort = data.conversion;
        if (cohort) {
          lines.push([
            tr('Primera visita → oferta en 45 días', 'First visit → offer in 45 days'),
            cohort.visits
              ? cohort.offers + ' / ' + cohort.visits + ' · ' + cohort.percent + '%'
              : tr('Sin visitas evaluables', 'No eligible visits'),
          ]);
          lines.push([
            tr('Visitas del periodo desplazado 45 días', 'First visits in period shifted back 45 days'),
            new Date(cohort.start).toLocaleDateString(NuraI18n.getLocale()) +
              ' – ' +
              new Date(cohort.end).toLocaleDateString(NuraI18n.getLocale()),
          ]);
        }
        target.innerHTML = lines
          .map(
            ([name, value]) =>
              '<div class="re-row"><span>' +
              esc(name) +
              '</span><b class="privacy-metric">' +
              esc(value) +
              '</b></div>',
          )
          .join('');
      } catch {
        if (request === seq) {
          target.innerHTML = button('retry', tr('Reintentar', 'Retry'));
          target.firstChild.onclick = draw;
        }
      }
    };
    dlg.querySelector('button').onclick = () => dlg.close();
    dlg.onclose = () => dlg.remove();
    picker.onchange = draw;
    draw();
  }
  function crmDate(iso) {
    const timeZone = crmZone();
    return new Date(iso).toLocaleString(NuraI18n.getLocale(), {
      dateStyle: 'medium', timeStyle: 'short', timeZone,
    }) + ' · ' + timeZone;
  }
  async function interests(row, focusId = null) {
    const fromTasks = !!focusId;
    const path = 'units/' + row.id + '/interests';
    const dlg = document.createElement('dialog');
    const stages = {
      INTEREST: tr('Interés', 'Interest'),
      OFFER: tr('Oferta', 'Offer'),
      NEGOTIATION: tr('Negociación', 'Negotiation'),
      LOST: tr('Descartada', 'Lost'),
      WON: tr('Venta cerrada', 'Won'),
    };
    const contactTypes = { lead: tr('Prospecto', 'Lead'), customer: tr('Cliente', 'Customer') };
    dlg.setAttribute('aria-label', tr('Interesados', 'Buyers'));
    dlg.innerHTML =
      '<header><h3>' +
      esc(row.title) +
      '</h3>' +
      button('close', tr('Cerrar', 'Close')) +
      '</header>' +
      (row.status === 'SOLD'
        ? ''
        : '<form class="re-row">' +
          select(tr('Contacto', 'Contact'), 'kind', contactTypes) +
          field(tr('Nombre o teléfono', 'Name or phone'), 'q', '', 'maxlength="120" required') +
          '<button>' +
          tr('Buscar', 'Search') +
          '</button>' + button('new', tr('+ Nuevo interesado', '+ New buyer'), 'primary') +
          '</form><div hidden class="re-create"><form class="re-follow">' +
          field(tr('Nombre', 'First name'), 'first_name', '', 'required maxlength="50" autocomplete="given-name"') +
          field(tr('Apellidos', 'Last name'), 'last_name', '', 'required maxlength="75" autocomplete="family-name"') +
          field(tr('Teléfono', 'Phone'), 'phone_primary', '', 'required type="tel" minlength="10" maxlength="25"') +
          '<div class="re-row"><button class="primary">' + tr('Crear y vincular', 'Create and link') +
          '</button>' + button('cancel', tr('Cancelar', 'Cancel')) + '</div></form></div>') +
      '<div class="re-results"></div><p role="status"></p><div class="re-deals"></div>';
    root.append(dlg);
    dlg.showModal();
    const note = dlg.querySelector('p'),
      results = dlg.querySelector('.re-results'),
      list = dlg.querySelector('.re-deals'),
      search = dlg.querySelector('form');
    let records = [],
      choices = [],
      kind,
      dirty = false,
      busy = false;
    const run = async (work) => {
      if (busy) return;
      busy = true;
      note.textContent = tr('Cargando…', 'Loading…');
      try {
        note.textContent = (await work()) || '';
      } catch (err) {
        note.textContent = err.message;
        note.scrollIntoView({ block: 'nearest' });
      } finally {
        busy = false;
      }
    };
    const render = async () => {
      records = await api(path);
      list.replaceChildren();
      if (!records.length) return tr('Sin interesados registrados.', 'No buyers yet.');
      if (focusId) records.sort((a, b) => Number(b.id === focusId) - Number(a.id === focusId));
      records.forEach((deal) => {
        const article = document.createElement('article');
        const closed = ['LOST', 'WON'].includes(deal.stage);
        const allowedStages = { ...stages };
        if (!admin()) delete allowedStages.WON;
        article.innerHTML =
          '<strong>' +
          esc(deal.contact_name) +
          '</strong><p>' +
          stages[deal.stage] +
          (deal.price_minor ? ' · ' + money(deal) : '') +
          '</p>' +
          deal.visits
            .map((at) => '<p>' + tr('Visita', 'Visit') + ' · ' + esc(crmDate(at)) + '</p>')
            .join('');
        if (!closed) {
          const form = document.createElement('form');
          form.innerHTML =
            select(tr('Etapa', 'Stage'), 'stage', allowedStages, deal.stage) +
            '<fieldset hidden disabled>' +
            field(
              tr('Precio final', 'Closing price'),
              'price',
              '',
              'type="number" min=".01" step=".01" required',
            ) +
            select(tr('Moneda', 'Currency'), 'currency', currencies, row.currency) +
            '<p>' +
            tr(
              'Se marcará como vendida y se descartarán los demás interesados en esta propiedad.',
              'Marks this property sold and closes other interests in it.',
            ) +
            '</p></fieldset>' +
            '<div class="re-row"><button class="primary">' +
            tr('Guardar etapa', 'Save stage') +
            '</button>' +
            (deal.active ? button('visit-' + deal.id, tr('Agendar visita', 'Schedule visit')) : '') +
            '</div>';
          const box = form.querySelector('fieldset'),
            f = form.elements;
          f.stage.onchange = () => {
            const won = f.stage.value === 'WON';
            box.hidden = box.disabled = !won;
            form.querySelector('button.primary').textContent = won
              ? tr('Confirmar cierre y descartar otros interesados', 'Confirm sale and close other interests')
              : tr('Guardar etapa', 'Save stage');
          };
          form.onsubmit = (e) => {
            e.preventDefault();
            const body = { version: deal.version, stage: f.stage.value };
            if (body.stage === 'WON') {
              body.price_minor = cents(f.price.value);
              body.currency = f.currency.value;
            }
            run(async () => {
              await api(path + '/' + deal.id, body);
              dirty = true;
              return render();
            });
          };
          article.append(
            followup(
              deal,
              (body) =>
                run(async () => {
                  await api(path + '/' + deal.id + '/followup', { ...body, version: deal.version }, 'POST');
                  focusId = deal.id;
                  await render();
                  return tr('Seguimiento guardado.', 'Follow-up saved.');
                }),
              deal.id === focusId || records.length === 1,
            ),
          );
          const stage = document.createElement('details');
          const label = document.createElement('summary');
          label.textContent = tr('Cambiar etapa', 'Change stage');
          stage.append(label, form);
          const visit = form.querySelector('[data-action^="visit-"]');
          if (visit) {
            visit.className = 'primary';
            article.insertBefore(visit, article.querySelector('details'));
          }
          article.append(stage);
        }
        if (admin() && (deal.stage !== 'LOST' || deal.referral))
          article.append(referralPanel(deal, render, run));
        list.append(article);
      });
    };
    const create = dlg.querySelector('.re-create form');
    const showCreate = (open) => {
      create.parentElement.hidden = !open;
      results.replaceChildren();
      note.textContent = '';
      (open ? create.elements.first_name : search.elements.q).focus();
    };
    if (create) create.onsubmit = (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(create));
      if (!/^\d{10,15}$/.test(data.phone_primary.replace(/\D/g, ''))) {
        note.textContent = tr('El teléfono requiere de 10 a 15 dígitos.', 'Enter 10 to 15 digits.');
        return;
      }
      run(async () => {
        const saved = await api(path, { new_lead: data }, 'POST');
        focusId = saved.id;
        dirty = true;
        create.reset();
        showCreate(false);
        await render();
        return tr('Interesado vinculado.', 'Buyer linked.');
      });
    };
    if (search)
      search.onsubmit = (e) => {
        e.preventDefault();
        run(async () => {
          results.replaceChildren();
          create.parentElement.hidden = true;
          kind = search.elements.kind.value;
          const params = new URLSearchParams({ search: search.elements.q.value.trim(), page_size: 12 });
          params.set(kind === 'lead' ? 'stage' : 'status', kind === 'lead' ? 'OPEN' : 'ACTIVE');
          const res = await fetch('/api/' + kind + 's?' + params);
          if (!res.ok) throw Error(tr('Error de búsqueda', 'Search failed'));
          choices = (await res.json()).items;
          results.innerHTML = choices
            .map((x) =>
              button(
                'add-' + x.id,
                '+ ' +
                  esc(
                    [x.full_name || x.full_legal_name, x.lead_number || x.customer_number, x.phone_primary]
                      .filter(Boolean)
                      .join(' · '),
                  ),
              ),
            )
            .join('');
          if (!choices.length) return tr('Sin coincidencias.', 'No matches.');
        });
      };
    dlg.onclick = (e) => {
      const action = e.target.closest('[data-action]')?.dataset.action;
      if (!action || busy) return;
      const [key, id] = action.split('-');
      if (key === 'close') dlg.close();
      if (key === 'new' || key === 'cancel') showCreate(key === 'new');
      if (key === 'add')
        run(async () => {
          await api(path, { [kind + '_id']: Number(id) }, 'POST');
          results.replaceChildren();
          return render();
        });
      if (key === 'visit') {
        const viewer = currentUser;
        const deal = records.find((r) => r.id === Number(id));
        dlg.onclose = () => dlg.remove();
        dlg.close();
        openCalendarScheduleModal(null, 'lead', { ...deal, estate_id: deal.id, quote_number: row.folio + ' · ' + row.title }, () => {
          if (root.classList.contains('active') && currentUser === viewer) interests(row, deal.id);
        });
      }
    };
    dlg.onclose = () => {
      const active = dlg.isConnected;
      dlg.remove();
      if (active && fromTasks && root.classList.contains('active')) switchTab('daily-queue');
      else if (active && dirty && el('#re-filters')) load();
    };
    await run(render);
  }
  const photoUrl = (unit, photo) => '/api/real-estate/units/' + unit + '/photos/' + photo;
  function gallery(row) {
    const dlg = document.createElement('dialog');
    const path = 'units/' + row.id + '/photos';
    const manage = admin();
    const label = tr('Fotos', 'Photos');
    dlg.setAttribute('aria-label', label);
    dlg.innerHTML =
      '<header><h3>' +
      esc(row.title) +
      '</h3>' +
      button('close', tr('Cerrar', 'Close')) +
      '</header>' +
      '<div class="re-viewer"></div><p role="status"></p>' +
      (manage
        ? '<form><label>' +
          tr(
            'JPG, PNG o WebP · Hasta 16 fotos, 12 MB por archivo',
            'JPG, PNG or WebP · Up to 16 photos, 12 MB each',
          ) +
          '<input type="file" multiple required accept="image/jpeg,image/png,image/webp"></label><label class="re-archive"><input required type="checkbox">' +
          tr(
            'Tengo autorización para usar estas fotos en el CRM.',
            'I have permission to use these photos in the CRM.',
          ) +
          '</label><button class="primary">' +
          tr('Subir fotos', 'Upload photos') +
          '</button></form>'
        : '');
    root.append(dlg);
    const viewer = dlg.querySelector('.re-viewer'),
      note = dlg.querySelector('p'),
      form = dlg.querySelector('form');
    let items = [],
      busy = false,
      dirty = false,
      selected = 0;
    const draw = () => {
      viewer.replaceChildren();
      if (!items.length) {
        viewer.textContent = tr('Aún no hay fotos.', 'No photos yet.');
        return;
      }
      const id = items[selected].id;
      const img = document.createElement('img');
      img.alt = row.title + ' · ' + (selected + 1);
      img.src = photoUrl(row.id, id);
      img.onerror = () => {
        if (img.isConnected) note.textContent = tr('Imagen no disponible.', 'Image unavailable.');
      };
      viewer.append(img);
      const controls = document.createElement('div');
      controls.className = 're-row';
      controls.innerHTML =
        button('prev', '←') +
        '<span>' +
        (selected + 1) +
        ' / ' +
        items.length +
        (selected === 0 ? tr(' · Portada', ' · Cover') : '') +
        '</span>' +
        button('next', '→');
      controls.firstChild.setAttribute('aria-label', tr('Anterior', 'Previous'));
      controls.lastChild.setAttribute('aria-label', tr('Siguiente', 'Next'));
      viewer.append(controls);
      if (manage) {
        const actions = document.createElement('div');
        actions.className = 're-row';
        actions.innerHTML =
          (selected ? button('cover', tr('Usar como portada', 'Set cover')) : '') +
          button('remove', tr('Eliminar', 'Delete'));
        viewer.append(actions);
      }
    };
    async function run(work) {
      if (busy) return;
      busy = true;
      dlg.querySelectorAll('button,input').forEach((x) => (x.disabled = true));
      note.textContent = tr('Cargando…', 'Loading…');
      try {
        const message = await work();
        if (!dlg.isConnected) return;
        items = await api(path);
        selected = Math.min(selected, Math.max(0, items.length - 1));
        draw();
        note.textContent = message || '';
      } catch (e) {
        note.textContent = e.message;
      } finally {
        busy = false;
        dlg.querySelectorAll('button,input').forEach((x) => (x.disabled = false));
      }
    }
    dlg.oncancel = (e) => {
      if (busy) e.preventDefault();
    };
    dlg.onclose = () => {
      const refresh = dirty && dlg.isConnected && el('#re-filters');
      dlg.remove();
      if (refresh) load();
    };
    dlg.onclick = (e) => {
      const action = e.target.closest('[data-action]')?.dataset.action;
      if (!action || busy) return;
      if (action === 'close') return dlg.close();
      if (['prev', 'next', 'cancel'].includes(action)) {
        selected =
          (selected + (action === 'prev' ? -1 : action === 'next' ? 1 : 0) + items.length) % items.length;
        return draw();
      }
      if (!manage) return;
      if (action === 'remove') {
        e.target.parentElement.innerHTML =
          button('confirm', tr('Eliminar definitivamente', 'Permanently delete')) +
          button('cancel', tr('Cancelar', 'Cancel'));
        return;
      }
      run(async () => {
        const cover = action === 'cover';
        await api(
          path + '/' + items[selected].id + (cover ? '/cover' : ''),
          null,
          cover ? 'PATCH' : 'DELETE',
        );
        dirty = true;
        selected = 0;
      });
    };
    if (form)
      form.onsubmit = (e) => {
        e.preventDefault();
        const files = Array.from(form.querySelector('input').files);
        if (files.length + items.length > 16) {
          note.textContent = tr('Máximo 16 fotos.', 'Maximum 16 photos.');
          return;
        }
        run(async () => {
          let saved = 0;
          const errors = [];
          for (const file of files) {
            if (!dlg.isConnected) return;
            note.textContent =
              tr('Subiendo ', 'Uploading ') + (saved + errors.length + 1) + ' / ' + files.length;
            try {
              if (file.size > 12 * 1024 * 1024) throw Error(tr('Supera 12 MB', 'Over 12 MB'));
              await api(path + '?usage_confirmed=true', file, 'POST');
              dirty = true;
              saved++;
            } catch (e) {
              errors.push(file.name + ' · ' + e.message);
            }
          }
          form.reset();
          return tr('Fotos guardadas: ', 'Photos saved: ') + saved + '. ' + errors.join(' / ');
        });
      };
    dlg.showModal();
    run(async () => {});
  }
  function edit(type, row = {}, onCreated) {
    if (!admin()) return;
    const unit = type === 'units';
    const dlg = document.createElement('dialog');
    const heading = unit ? tr('Inmueble', 'Property') : tr('Desarrollo', 'Development');
    const numeric = 'type="number" min="0"';
    dlg.setAttribute('aria-label', heading);
    dlg.innerHTML = `<form><header><h3>${heading}</h3>${button('close', tr('Cerrar', 'Close'))}</header>
   <div class="re-grid">${
     unit
       ? `
    ${field(tr('Título', 'Title'), 'title', row.title, 'required maxlength="160"')}
    ${select(tr('Tipo', 'Type'), 'kind', kinds(), row.kind)}
    ${select(tr('Desarrollo', 'Development'), 'development_id', { '': tr('Independiente', 'Standalone'), ...projectMap() }, row.development_id)}
    ${button('create', tr('+ Crear desarrollo', '+ Add development'))}
    ${field(tr('Código de unidad', 'Unit code'), 'unit_code', row.unit_code, 'maxlength="40"')}
    `
       : field(tr('Nombre', 'Name'), 'name', row.name, 'required maxlength="140"')
   }
    ${field(tr('Estado', 'State'), 'state', row.state, 'required maxlength="80"')}
    ${field(tr('Ciudad', 'City'), 'city', row.city, 'required maxlength="100"')}
    ${
      unit
        ? `${select(tr('Moneda', 'Currency'), 'currency', currencies, row.currency)}
    ${field(tr('Precio', 'Price'), 'price', row.id ? row.price_minor / 100 : '', 'required type="number" step=".01" min=".01" max="999999999999.99"')}
    ${field(tr('Superficie (m²)', 'Area (m²)'), 'area_m2', row.area_m2, 'type="number" min=".01" step=".01"')}
    ${field(tr('Recámaras', 'Bedrooms'), 'bedrooms', row.bedrooms, numeric + ' max="999"')}
    ${field(tr('Baños', 'Bathrooms'), 'bathrooms', row.bathrooms, numeric + ' step=".5"')}
    ${select(tr('Disponibilidad', 'Availability'), 'status', statuses(), row.status)}
    ${row.status === 'SOLD' ? field(tr('Motivo si corriges la venta', 'Reason if reversing sale'), 'reason', '', 'maxlength="200"') : ''}`
        : ''
    }
    </div>
    ${row.id ? `<label class="re-archive"><input type="checkbox" name="archived"> ${tr('Archivar al guardar y retirar del inventario activo', 'Archive on save and remove from active inventory')}</label>` : ''}
    <p role="alert"></p><button class="primary">${tr('Guardar', 'Save')}</button></form>`;
    root.append(dlg);
    const form = dlg.querySelector('form'),
      f = form.elements;
    dlg.onclose = () => dlg.remove();
    dlg.querySelector('[data-action=close]').onclick = () => dlg.close();
    if (unit) {
      const sync = () => {
        const parent = projects.find((p) => p.id === Number(f.development_id.value));
        f.unit_code.required = !!parent;
        f.unit_code.parentElement.hidden = !parent;
        f.state.readOnly = f.city.readOnly = !!parent;
        if (parent) {
          f.city.value = parent.city;
          f.state.value = parent.state;
        }
      };
      sync();
      f.development_id.onchange = sync;
      dlg.querySelector('[data-action=create]').onclick = () =>
        edit('developments', {}, (p) => {
          projects.unshift(p);
          for (const pick of [f.development_id, el('#re-filters').elements.development_id])
            pick.add(new Option(p.name + ' · ' + p.city, p.id));
          f.development_id.value = p.id;
          sync();
          f.unit_code.focus();
        });
    }
    form.onsubmit = async (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(form));
      if (unit) {
        for (const key of ['development_id', 'area_m2', 'bedrooms', 'bathrooms'])
          data[key] = data[key] ? Number(data[key]) : null;
        if (!data.development_id) data.unit_code = null;
        if (!data.reason) delete data.reason;
        data.price_minor = cents(data.price);
        delete data.price;
      }
      if (row.id) {
        data.version = row.version;
        data.archived = f.archived.checked;
      }
      const submit = form.querySelector('.primary');
      if (submit.disabled) return;
      submit.disabled = true;
      const alert = form.querySelector('[role=alert]');
      alert.textContent = tr('Guardando…', 'Saving…');
      try {
        const result = await api(type + (row.id ? '/' + row.id : ''), data);
        if (!dlg.isConnected) return;
        dlg.close();
        if (onCreated) return onCreated(result);
        if (!row.id) offset = 0;
        await load(true);
      } catch (err) {
        alert.textContent = err.message;
        submit.disabled = false;
      }
    };
    dlg.showModal();
  }
  return { open, configure, title, allowed, fromQueue };
})();
