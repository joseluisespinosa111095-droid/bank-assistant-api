/* Shared team history. Opening another app never inserts a message. */
const Inbox = (() => {
    const root = document.getElementById('tab-inbox');
    const $ = s => root.querySelector(s);
    const t = (es,en) => NuraI18n.currentLang === 'es' ? es : en;
    const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({
        '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
    })[c]);
    const channels = {whatsapp:'WhatsApp',email:'Email',instagram:'Instagram',messenger:'Messenger'};
    const states = () => ({pending:t('Por responder','Needs reply'),open:t('Abiertas','Open'),resolved:t('Resueltas','Resolved')});
    const directions = () => ({note:t('Nota interna','Internal note'),incoming:t('Recibido','Received'),outgoing:t('Enviado fuera de NURA','Sent outside NURA')});
    const options = dict => Object.entries(dict).map(([k,v])=>`<option value="${k}">${esc(v)}</option>`).join('');
    const date = value => new Date(value).toLocaleString(t('es-MX','en-US'),{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
    const btn = (id,label,css='') => `<button type="button" id="ib-${id}" class="${css}">${esc(label)}</button>`;
    const bind = (id,fn) => { const b=$('#ib-'+id); if(b) b.onclick=fn; };
    const icon = channel => {
        const path = {
            whatsapp:'<path d="M4 17a9 9 0 1 1 4 3l-5 1z"/><path d="M8 7q-1 7 8 10l1-3-3-1-1 1-3-3 1-1-1-3z"/>',
            instagram:'<rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17" cy="7" r=".6"/>',
            messenger:'<path d="M6 19a9 9 0 1 1 4 2l-4 1zM6 15l5-6 3 3 4-3-5 6-3-3z"/>',
            email:'<rect x="2" y="5" width="20" height="14" rx="3"/><path d="m3 6 9 7 9-7"/>'
        };
        return `<i class="${channel}" title="${channels[channel]}"><svg width="19" height="19" role="img" aria-label="${channels[channel]}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round">${path[channel]}</svg></i>`;
    };
    const drafts=new Map();
    let viewer, version=0, listToken=0, paneToken=0, timer, target, patterns, page=1;
    const allowed = () => !!viewer && ['OWNER_ADMIN','OPERATIONS_OFFICER','SALES_AGENT','CREDIT_ADVISOR'].includes(viewer.role);
    const owner = () => viewer?.role==='OWNER_ADMIN';
    function configure(user) {
        Integrations.configure(user);
        if(viewer!==user) drafts.clear();
        viewer=user && hasModule('CORE',user) ? user : null;
        document.getElementById('side-btn-inbox').classList.toggle('module-hidden',!allowed());
        target=null;
        navigate(root.classList.contains('active')?'inbox':'');
    }
    async function api(path, method='GET',data) {
        const v=version;
        const url=path.startsWith('/directory?')?'/api'+path:'/api/inbox'+path;
        const res=await fetch(url,{method,headers:{'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token')},
            body:data ? JSON.stringify(data) : undefined,cache:'no-store'});
        if(!res.ok) throw Error(String(res.status));
        const json=await res.json();
        if(v!==version) throw Error('stale');
        return json;
    }
    function error(e,box=$('#ib-error')) {
        if(!box || e.message==='stale') return;
        box.textContent=e.message==='409'?t('Conflicto. Actualiza la conversación o revisa el nombre de la plantilla.','Conflict. Refresh the conversation or check the template name.'):
            e.message==='422'?t('Revisa los campos y las variables.','Check fields and variables.'):
            t('No se completó la acción. Revisa la conexión y tus permisos.','Action failed. Check connection and permissions.');
    }
    function contact(p) {
        if(!allowed()) return;
        target={kind:p.kind,id:p.id};
        switchTab('inbox');
    }
    function navigate(tab) {
        Integrations.reset();
        version++; listToken++; paneToken++; clearTimeout(timer);
        root.replaceChildren();
        root.classList.remove('ib-focus');
        patterns=null; page=1;
        const requested=target;
        target=null;
        if(tab!=='inbox'||!allowed()) return;
        root.innerHTML=`<div class="ib-head"><h1>Inbox</h1>${owner()?btn('integrations',t('Integraciones','Integrations')):''}${owner()?btn('manage',t('Plantillas','Templates')):''}
            ${btn('new',t('+ Conversación','+ Conversation'),'ib-primary')}</div>
            <p id="ib-error" role="alert"></p>
            <div class="ib-frame"><aside class="ib-side">
            <input type="search" id="ib-search" maxlength="120" placeholder="${t('Buscar cliente','Find customer')}" aria-label="${t('Buscar cliente','Find customer')}">
            <div class="ib-line"><select aria-label="${t('Estado','Status')}" id="ib-state">${options({'':t('Todas','All'),...states()})}</select>
            <select aria-label="${t('Canal','Channel')}" id="ib-channel">${options({'':t('Canales','Channels'),...channels})}</select></div>
            <div id="ib-list"></div></aside><div id="ib-pane"></div></div><dialog id="ib-dialog"></dialog>`;
        bind('integrations',Integrations.open);
        bind('new',picker);
        bind('manage',()=>manage());
        $('#ib-search').oninput=()=>{clearTimeout(timer); listToken++; timer=setTimeout(()=>list(1),250);};
        $('#ib-state').onchange=$('#ib-channel').onchange=()=>list(1);
        list(1);
        idle();
        if(requested) choose(requested);
    }
    function idle(){
        paneToken++;
        root.classList.remove('ib-focus');
        $('#ib-pane').dataset.thread=''; highlight();
        $('#ib-pane').innerHTML=`<div class="ib-blank">${icon('email')}<h2>${t('Tu historial de conversaciones','Your conversation history')}</h2>
            <p>${t('Selecciona un cliente para registrar mensajes. Los canales aún no se sincronizan automáticamente.','Choose a customer to log messages. Channels do not sync automatically yet.')}</p>
            ${btn('start',t('Elegir cliente','Choose customer'))}</div>`;
        bind('start',picker);
    }
    function highlight(){
        root.querySelectorAll('[data-thread]').forEach(b=>b.setAttribute('aria-current',
            String(b.dataset.thread===$('#ib-pane').dataset.thread)));
    }
    async function list(n=page) {
        const token=++listToken, box=$('#ib-list');
        const query=new URLSearchParams({page:n,search:$('#ib-search').value});
        for(const key of ['state','channel']) if($('#ib-'+key).value) query.set(key,$('#ib-'+key).value);
        try{
            const r=await api('/threads?'+query);
            if(token!==listToken) return;
            page=n;
            box.innerHTML=r.items.map(x=>`<button type="button" class="ib-item" data-thread="${x.id}">
                ${icon(x.channel)}<span><strong>${esc(x.name)}</strong><span>${esc(x.preview)}</span>
                <small>${states()[x.state]} · ${date(x.updated)}</small></span>${x.state==='pending'?'<b>●</b>':''}</button>`).join('')||
                `<p>${t('Sin conversaciones en esta vista.','No conversations in this view.')}</p>`;
            box.querySelectorAll('[data-thread]').forEach(b=>b.onclick=()=>openThread(Number(b.dataset.thread)));
            highlight();
            if(n>1) box.insertAdjacentHTML('beforeend',btn('prev',t('Anterior','Previous')));
            if(r.more) box.insertAdjacentHTML('beforeend',btn('next',t('Siguiente','Next')));
            bind('prev',()=>list(n-1)); bind('next',()=>list(n+1));
        }catch(e){if(token===listToken) error(e,box);}
    }
    function dialog(title,content) {
        const d=$('#ib-dialog');
        d.innerHTML=`<div class="ib-line"><h2>${title}</h2>${btn('close',t('Cerrar','Close'))}</div>
            ${content}<p role="alert" id="ib-warning"></p>`;
        bind('close',()=>d.close());
        if(!d.open) d.showModal();
        return d;
    }
    function picker(){
        const d=dialog(t('Elegir cliente','Choose customer'),`<input id="ib-find" type="search" maxlength="120" aria-label="${t('Buscar','Search')}" placeholder="${t('Nombre, teléfono o correo','Name, phone or email')}"><div id="ib-results"></div>`);
        const input=$('#ib-find'), box=$('#ib-results');
        input.focus();
        let seq=0;
        input.oninput=()=>{
            clearTimeout(timer);
            const i=++seq;
            box.replaceChildren();
            if(!input.value.trim()) return;
            timer=setTimeout(async()=>{
                try{
                    const r=await api('/directory?search='+encodeURIComponent(input.value.trim()));
                    if(seq!==i||!box.isConnected) return;
                    box.innerHTML=r.items.map((p,j)=>btn('pick'+j,[p.name,p.code,p.phone].filter(Boolean).join(' · '))).join('')||t('Sin resultados','No matches');
                    r.items.forEach((p,j)=>bind('pick'+j,()=>{d.close();choose(p);}));
                }catch(e){error(e,box);}
            },220);
        };
    }
    async function choose(p){
        const i=paneToken;
        try{
            const r=await api('/contacts/'+p.kind+'/'+p.id);
            if(i!==paneToken) return;
            const d=dialog(esc(r.person.name),`<p>${t('Historial por canal','Channel history')}</p>`+
                r.threads.map((x,j)=>btn('old'+j,channels[x.channel]+' · '+date(x.updated))).join('')+
                `<p>${t('Iniciar o continuar','Start or continue')}</p>`+Object.keys(channels).map(c=>btn('via'+c,channels[c])).join(''));
            r.threads.forEach((x,j)=>bind('old'+j,()=>{d.close();openThread(x.id);}));
            Object.keys(channels).forEach(c=>bind('via'+c,()=>{
                d.close();
                const old=r.threads.find(x=>x.channel===c);
                openThread(old?.id,{person:r.person,channel:c,messages:[]});
            }));
        }catch(e){if(i===paneToken) error(e);}
    }
    async function openThread(id,empty) {
        const i=++paneToken;
        $('#ib-error').textContent='';
        try{
            const [r,library]=await Promise.all([id?api('/threads/'+id):empty,api('/templates')]);
            if(i!==paneToken) return;
            patterns=library;
            render(r);
        }catch(e){if(i===paneToken) error(e);}
    }
    function bubble(m){
        return `<article class="${m.direction}"><small>${directions()[m.direction]} · ${esc(m.author)} · ${date(m.created)}</small><p>${esc(m.body)}</p></article>`;
    }
    function render(r){
        const p=r.person,c=r.channel, commerce=hasModule('COMMERCE',viewer);
        const available=p.kind==='customer'?p.state==='ACTIVE':!['LOST','CONVERTED'].includes(p.state);
        const library=()=>patterns.items.filter(x=>['email','whatsapp'].includes(c)&&(x.channel==='both'||x.channel===c));
        root.classList.add('ib-focus');
        $('#ib-pane').dataset.thread=r.id||'';
        highlight();
        $('#ib-pane').innerHTML=`<div class="ib-chat"><div class="ib-line ib-bar">${btn('back','‹ Inbox')}${icon(c)}
            <strong>${esc(p.name)}</strong>${r.id?btn('toggle',r.state==='resolved'?t('Reabrir','Reopen'):t('Resolver','Resolve')):''}</div>
            <div class="ib-log">${r.more?btn('older',t('Ver anteriores','Load earlier')):''}${r.messages.map(bubble).join('')}</div>
            <div class="ib-compose"><div class="ib-line">
            <select aria-label="${t('Tipo de registro','Log type')}" id="ib-direction">${options(directions())}</select>
            ${['email','whatsapp'].includes(c)?btn('insert',t('Plantilla','Template')):''}</div>
            <textarea id="ib-body" maxlength="3000" rows="2" aria-label="${t('Mensaje','Message')}" placeholder="${t('Escribe aquí…','Write here…')}"></textarea>
            <div class="ib-line"><small>${t('Registro manual. Guardar no envía mensajes.','Manual log. Saving does not send messages.')}</small>
            <a id="ib-external" target="_blank" rel="noopener noreferrer" hidden></a>${btn('save',t('Guardar','Save'),'ib-primary')}</div>
            <p role="alert" id="ib-issue"></p></div></div>
            <aside class="ib-person"><strong>${esc(p.name)}</strong><p>${esc(p.phone)}</p><p>${esc(p.email)}</p>
            ${btn('profile',t('Ver perfil','Profile'))}
            ${available?btn('book',t('Agendar cita','Schedule')):''}
            ${available&&commerce&&viewer.role!=='OPERATIONS_OFFICER'?btn('quote',t('Cotizar','Quote')):''}
            ${available&&commerce&&NuraSales.canCollect()?btn('sale',t('Nueva venta','New sale')):''}</aside>`;
        bind('profile',()=>Directory.open(p.kind,p.id));
        bind('book',()=>openCalendarScheduleModal(null,p.kind,{directoryContact:p}));
        bind('quote',()=>openCommerceQuoteModal(p.kind,p.id));
        bind('sale',()=>NuraSales.direct(p));
        bind('back',idle);
        const log=$('.ib-log'),issue=$('#ib-issue'),body=$('#ib-body'),dir=$('#ib-direction');
        log.scrollTop=log.scrollHeight;
        let oldest=r.messages[0]?.id;
        bind('older',async e=>{
            const b=e.currentTarget;
            b.disabled=true;
            try{
                const prev=await api('/threads/'+r.id+'?before='+oldest);
                const old=log.scrollHeight;
                b.insertAdjacentHTML('afterend',prev.messages.map(bubble).join(''));
                oldest=prev.messages[0]?.id;
                if(!prev.more) b.remove();
                log.scrollTop=log.scrollHeight-old;
            }catch(err){error(err,issue);}finally{b.disabled=false;}
        });
        const link=$('#ib-external');
        const draftKey=[p.kind,p.id,c,r.id||0].join('/');
        function draft(){
            if(body.value) drafts.set(draftKey,{text:body.value,mode:dir.value});
            else drafts.delete(draftKey);
            link.hidden=true;
            link.removeAttribute('href');
            if(dir.value!=='outgoing'||!body.value.trim()) return;
            const text=encodeURIComponent(body.value);
            const digits=String(p.phone||'').replace(/\D/g,'');
            if(c==='whatsapp'&&/^\d{10,15}$/.test(digits)){
                link.href='https://wa.me/'+(digits.length===10&&!p.phone.startsWith('+')?'52':'')+digits+'?text='+text;
            }else if(c==='email'&&/^[^@\s?&#%]+@[^@\s?&#%]+$/.test(p.email||'')){
                link.href='mailto:'+encodeURIComponent(p.email)+'?body='+text;
            }else return;
            link.textContent=t('Abrir ','Open ')+channels[c]+' ↗';
            link.hidden=false;
        }
        body.oninput=dir.onchange=draft;
        const savedDraft=drafts.get(draftKey);
        if(savedDraft){body.value=savedDraft.text;dir.value=savedDraft.mode;draft();}
        bind('insert',()=>{
            if(library().length) insert(library(),p,body,dir,draft);
            else if(owner()) manage();
            else issue.textContent=t('Aún no hay plantillas para este canal.','No templates for this channel yet.');
        });
        let retry;
        const pane=$('.ib-chat');
        async function commit(button,path,method,data){
            if(!pane.isConnected) return;
            if(pane.dataset.busy) return;
            pane.dataset.busy='1';
            button.disabled=body.disabled=dir.disabled=true;
            try{
                const saved=await api(path,method,data);
                if(!pane.isConnected) return;
                if(method==='POST') {body.value='';retry=null;draft();}
                list(); await openThread(saved.id);
            }catch(e){error(e,issue);}finally{delete pane.dataset.busy;button.disabled=body.disabled=dir.disabled=false;}
        }
        bind('toggle',e=>commit(e.currentTarget,'/threads/'+r.id,'PATCH',
            {state:r.state==='resolved'?'open':'resolved',last_id:r.messages.at(-1).id}));
        bind('save',e=>{
            if(!body.value.trim()){body.focus();return;}
            if(dir.value==='outgoing'&&!confirm(t('¿Ya enviaste este mensaje fuera de NURA?','Did you already send this outside NURA?'))) return;
            if(!retry||retry.body!==body.value||retry.direction!==dir.value)
                retry={thread_id:r.id, request_key:crypto.randomUUID(),kind:p.kind,contact_id:p.id,channel:c,direction:dir.value,body:body.value};
            commit(e.currentTarget,'/messages','POST',retry);
        });
    }
    const variables=()=>({cliente:t('Cliente','Customer'),negocio:t('Negocio','Business'),servicio:t('Servicio','Service'),fecha:t('Fecha','Date'),hora:t('Hora','Time')});
    function insert(items,p,body,dir,draft){
        const d=dialog(t('Usar plantilla','Use template'),`<select id="ib-pattern" aria-label="Template">${options(Object.fromEntries(items.map((x,i)=>[i,x.name])))}</select>
            <form id="ib-fields"></form>`);
        const form=$('#ib-fields'), pick=$('#ib-pattern');
        pick.onchange=()=>{
            const template=items[pick.value].body;
            const auto={cliente:p.name,negocio:patterns.business};
            form.innerHTML=Object.entries(variables()).filter(([k])=>template.includes('{{'+k+'}}')).map(([k,label])=>
                `<label>${label}<input required maxlength="180" name="${k}" value="${esc(auto[k])}"></label>`).join('')+
                `<p class="ib-preview"></p><button class="ib-primary">${t('Usar borrador','Use draft')}</button>`;
            const preview=$('.ib-preview');
            form.oninput=()=>{
                const fields=new FormData(form);
                preview.textContent=template.replace(/{{(\w+)}}/g,(tag,k)=>fields.get(k)?.trim()||tag);
            };
            form.oninput();
            form.onsubmit=e=>{
                e.preventDefault();
                if(preview.textContent.length>3000||/{{\w+}}/.test(preview.textContent)){
                    $('#ib-warning').textContent=t('Revisa las variables y la longitud.','Check fields and length.');return;
                }
                if(body.value.trim()&&!confirm(t('¿Reemplazar el borrador?','Replace draft?')))return;
                body.value=preview.textContent;dir.value='outgoing';draft();d.close();body.focus();
            };
        };
        pick.onchange();
    }
    async function manage(){
        const v=version;
        try{
            patterns=await api('/templates');
            const d=dialog(t('Plantillas del negocio','Business templates'),
                `<select id="ib-edit" aria-label="Template">${options({'':t('+ Nueva plantilla','+ New template')})}${patterns.items.map(x=>`<option value="${x.id}">${esc(x.name)} · ${esc(x.channel)}</option>`).join('')}</select>
                <form id="ib-form">
                <label>${t('Nombre','Name')}<input id="ib-name" maxlength="80" required></label>
                <label>${t('Canal','Channel')}<select id="ib-type">${options({both:t('WhatsApp y correo','WhatsApp and email'),whatsapp:'WhatsApp',email:'Email'})}</select></label>
                <label>${t('Mensaje','Message')}<textarea id="ib-text" maxlength="3000" rows="5" required></textarea></label>
                <div>${Object.entries(variables()).map(([k,label])=>btn('var-'+k,'+ '+label)).join('')}</div>
                <div class="ib-line"><button class="ib-primary">${t('Guardar','Save')}</button>${btn('delete',t('Eliminar','Delete'))}</div>
                </form>`);
            const select=$('#ib-edit'), body=$('#ib-text'), name=$('#ib-name'), type=$('#ib-type'),form=$('#ib-form');
            for(const k of Object.keys(variables())) bind('var-'+k,()=>{
                body.setRangeText('{{'+k+'}}',body.selectionStart,body.selectionEnd,'end');body.focus();
            });
            select.onchange=()=>{
                const x=patterns.items.find(x=>x.id===Number(select.value));
                name.value=x?.name||'';body.value=x?.body||'';type.value=x?.channel||'both';
                $('#ib-delete').hidden=!x;
            };
            select.onchange();
            async function change(remove){
                if(remove&&!confirm(t('¿Eliminar plantilla?','Delete template?')))return;
                const warning=$('#ib-warning');
                const id=select.value;
                if(form.dataset.busy)return;
                form.dataset.busy='1';
                try{
                    await api('/templates'+(id?'/'+id:''),remove?'DELETE':id?'PUT':'POST',
                        remove?undefined:{name:name.value,channel:type.value,body:body.value});
                    if(v!==version||!form.isConnected)return;
                    d.close();
                    patterns=await api('/templates');
                    $('#ib-error').textContent=t('Plantillas actualizadas.','Templates updated.');
                }catch(e){error(e,warning);}finally{delete form.dataset.busy;}
            }
            form.onsubmit=e=>{e.preventDefault();change(false);};
            bind('delete',()=>change(true));
        }catch(e){error(e);}
    }
    return {configure,allowed,navigate,contact};
})();
