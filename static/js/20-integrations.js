/* The pilot is intentionally separate from live contacts and manual Inbox entries. */
const Integrations = (() => {
    const url='/api/wa-pilot';
    const el=id=>document.getElementById('wa-'+id);
    const modal=el('dialog');
    const t=(es,en)=>NuraI18n.currentLang==='es'?es:en;
    let enabled=false, ticket=0, reply=null;
    function clear(){
        ticket++;
        reply=null;
        el('history').replaceChildren();
        el('message').value='';
        el('report').textContent='';
        el('status').textContent='';
        el('hint').textContent='';
        el('form').hidden=true;
        el('send').disabled=false;
        el('refresh').disabled=false;
    }
    function reset(){
        if(modal.open) modal.close();
        clear();
    }
    function configure(user){
        reset();
        enabled=!!user && user.role==='OWNER_ADMIN' && hasModule('CORE',user);
        el('settings').hidden=!enabled;
        el('settings-title').textContent=t('Integraciones','Integrations');
        el('settings-hint').textContent=t('WhatsApp · Entorno de prueba','WhatsApp · Test environment');
        el('open').textContent=t('Administrar','Manage');
    }
    const label=state=>({
        received:t('Recibido','Received'),pending:t('En proceso','Processing'),accepted:t('Aceptado por Meta','Accepted by Meta'),
        unknown:t('Sin confirmar','Unconfirmed'),failed:t('Fallido','Failed'),sent:t('Enviado','Sent'),
        delivered:t('Entregado','Delivered'),read:t('Leído','Read')
    })[state]||'—';
    async function refresh(){
        if(!enabled||!modal.open)return;
        const seq=++ticket;
        const prev=reply;
        reply=null;
        el('refresh').disabled=true;
        el('form').hidden=true;
        el('status').textContent=t('Consultando…','Loading…');
        el('history').replaceChildren();
        el('hint').textContent='';
        try{
            const res=await fetch(url,{cache:'no-store'});
            if(!res.ok) throw Error();
            const data=await res.json();
            if(seq!==ticket || !modal.open)return;
            const status=el('status');
            status.dataset.mode=!data.enabled?'off':data.sending?'reply':'read';
            if(!data.enabled){
                status.textContent=t('Sin configurar','Not configured');
                el('hint').textContent=t('Se necesita un número de prueba de Meta y configurar el servidor. Tu WhatsApp actual no cambia.','A Meta test number and server configuration are required. Your current WhatsApp stays unchanged.');
                return;
            }
            status.textContent=(data.sending?t('Respuestas habilitadas','Replies enabled'):t('Solo recepción','Receive only'))+' · •••• '+data.peer;
            const box=el('history');
            for(const m of data.items){
                const item=document.createElement('article');
                item.className=m.state==='received'?'wa-in':'wa-out';
                const when=document.createElement('small');
                when.textContent=label(m.state)+' · '+new Date(m.created).toLocaleString(t('es-MX','en-US'));
                const body=document.createElement('p');
                body.textContent=m.body;
                item.append(when,body);
                box.append(item);
            }
            reply=data.reply_to;
            if(prev!==reply)el('message').value='';
            el('form').hidden=!reply;
            el('hint').textContent=reply?t('Una respuesta por mensaje de prueba. Solo durante las primeras 24 horas.','One reply per test message within 24 hours.'):
                data.sending?t('Escribe desde el teléfono autorizado al número de prueba y pulsa Actualizar.','Message the test number from the approved phone, then refresh.'):
                t('Los envíos están desactivados. Pulsa Actualizar para consultar mensajes.','Sending is off. Refresh to check messages.');
            box.scrollTop=box.scrollHeight;
        }catch{
            if(seq===ticket) el('status').textContent=t('No se pudo consultar la conexión.','Unable to check the connection.');
        }finally{if(seq===ticket)el('refresh').disabled=false;}
    }
    function open(){
        if(!enabled)return;
        reset();
        el('title').textContent=t('Integraciones','Integrations');
        el('close').textContent=t('Cerrar','Close');
        el('refresh').textContent=t('Actualizar','Refresh');
        el('intro').textContent=t('Solo pruebas · Sin acceso a clientes ni al historial personal.','Testing only · No access to customers or personal history.');
        el('message').placeholder=t('Respuesta de prueba','Test reply');
        el('message').setAttribute('aria-label',el('message').placeholder);
        el('send').textContent=t('Enviar prueba','Send test');
        el('report').textContent='';
        modal.showModal();
        refresh();
    }
    el('form').onsubmit=async event=>{
        event.preventDefault();
        const body=el('message').value.trim();
        if(!enabled||!reply||!body||el('send').disabled)return;
        if(!confirm(t('¿Enviar este mensaje real al teléfono de prueba autorizado?','Send this real message to the approved test phone?')))return;
        const seq=++ticket;
        const data={reply_to:reply,body,confirm:true};
        reply=null;
        el('send').disabled=el('refresh').disabled=true;
        el('form').hidden=true;
        el('report').textContent=t('Consultando a Meta…','Contacting Meta…');
        try{
            const res=await fetch(url+'/reply',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token')},body:JSON.stringify(data)});
            if(!res.ok) throw Error();
            const result=await res.json();
            if(seq===ticket) el('report').textContent=label(result.state);
        }catch{
            if(seq===ticket)el('report').textContent=t('No se confirmó el envío. Revisa el historial antes de continuar.','Send not confirmed. Check history before continuing.');
        }finally{
            if(seq===ticket){el('send').disabled=false;await refresh();}
        }
    };
    el('open').onclick=open;
    el('refresh').onclick=()=>{el('report').textContent='';refresh();};
    el('close').onclick=reset;
    modal.oncancel=clear;
    return {configure,open,reset};
})();
