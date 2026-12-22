"""Real shell and forms, isolated inventory responses."""
from tests.test_broker_frontend import _run_cdp_eval


def _estate_eval(script):
    # Let the static server's initial unauthenticated response reset the shell
    # before installing the test identity and mock responses.
    return _run_cdp_eval("""(async () => {
        const url = new URL('/api/auth/me', location.origin).href;
        for (let i = 0; i < 150 && !performance.getEntriesByName(url).length; i++)
            await new Promise(resolve => setTimeout(resolve, 20));
        await new Promise(resolve => requestAnimationFrame(resolve));
        return """ + script.strip() + """; })()""")


def test_private_inventory_navigation_and_inline_development():
    result = _estate_eval("""
    (async () => {
        const by = s => document.querySelector('#tab-estate '+s);
        const until = async fn => {
            for(let i=0; i<80; i++){
                if(fn())return;
                await new Promise(resolve=>setTimeout(resolve,25));
            }
            throw Error("Timed out waiting for "+fn);
        };
        const nav = document.getElementById('side-btn-estate');
        document.getElementById('app-view').classList.remove('hidden');
        NuraI18n.currentLang='es';
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE']};
        const calls=[],units=[],projects=[];
        window.fetch=async (url,opts={})=>{
            if(!url.startsWith('/api/real-estate/'))return Response.json({});
            calls.push(url);
            const list=url.includes('units')?units:projects;
            if(opts.method==='POST'){
                const row={...JSON.parse(opts.body),id:1,folio:'RE-00001',version:1,updated_at:new Date().toISOString()};
                list.push(row);
                return Response.json(row,{status:201});
            }
            return Response.json({items:list,total:list.length});
        };
        applyShellMode(false,currentUser);
        switchTab('estate');
        const blocked=nav.classList.contains('module-hidden')&&!calls.length;
        currentUser.enabled_modules.push('REAL_ESTATE');
        applyShellMode(false,currentUser);
        nav.click();
        await until(()=>calls.length>=2);
        by('[data-action=new]').click();
        const unit=by('dialog form');
        const dialog=unit.closest("dialog");
        if(dialog.scrollWidth>dialog.clientWidth+1)throw Error("Horizontal overflow at "+innerWidth);
        unit.elements.title.value='Casa Mar';
        unit.elements.price.value='350000.25';
        by('[data-action=create]').click();
        const dev=by('dialog:last-child form');
        dev.elements.name.value='Costa';
        dev.elements.city.value='Punta Mita';
        dev.elements.state.value='Nayarit';
        dev.requestSubmit();
        await until(()=>unit.elements.development_id.value==="1");
        unit.elements.unit_code.value='11A';
        unit.requestSubmit();
        await until(()=>by("article"));
        const card=by('article').textContent;
        currentUser.role='SALES_AGENT';
        NuraI18n.currentLang='en';
        applyShellMode(false,currentUser);
        await until(()=>by("article"));
        const readOnly=!by('[data-action=new]')&&!by('[data-action=edit-1]')&&nav.textContent.includes('Real estate');
        resetShellMode();
        return {blocked,card,unit:units[0],readOnly,cleared:!by('article')};
    })()
    """)
    assert result["blocked"] and result["readOnly"] and result["cleared"]
    assert "Casa Mar" in result["card"] and "Costa" in result["card"]
    assert result["unit"]["price_minor"] == 35000025
    assert result["unit"]["development_id"] == 1
    assert result["unit"]["city"] == "Punta Mita"


def test_gallery_file_consent_cover_and_delete():
    result = _estate_eval("""
    (async()=>{
      currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','REAL_ESTATE']};
      const by=s=>document.querySelector('#tab-estate '+s);
      const wait=async fn=>{
        for(let i=0;i<100;i++){if(fn())return;await new Promise(r=>setTimeout(r,20))}
        throw Error('Gallery timeout '+fn);
      };
      let photos=[{id:2}],uploaded=false;
      const row={id:1,title:'Casa',folio:'RE-1',price_minor:15000,currency:'USD',kind:'HOUSE',status:'AVAILABLE',updated_at:new Date().toISOString()};
      window.fetch=async (url,opts={})=>{
        if(url.includes('/photos')){
          if(opts.method==='POST'){
            uploaded=opts.body instanceof File&&url.includes('usage_confirmed=true');
            photos.push({id:3});
          }
          if(opts.method==='PATCH')photos.reverse();
          if(opts.method==='DELETE')photos.shift();
          return Response.json(photos);
        }
        const items=url.includes('units')?[row]:[];
        return Response.json({total:items.length,items});
      };
      document.getElementById('app-view').classList.remove('hidden');
      applyShellMode(false,currentUser);
      switchTab('estate');
      await wait(()=>by('article'));
      by('[data-action=photos-1]').click();
      await wait(()=>by('dialog img'));
      const form=by('dialog form');
      const files=new DataTransfer();
      files.items.add(new File(['example'],'one.jpg',{type:'image/jpeg'}));
      form.querySelector('[type=file]').files=files.files;
      const blocked=!form.checkValidity();
      form.querySelector('[type=checkbox]').checked=true;
      form.requestSubmit();
      await wait(()=>photos.length===2&&!by('dialog button').disabled);
      by('dialog [data-action=next]').click();
      by('dialog [data-action=cover]').click();
      await wait(()=>photos[0].id===3&&!by('dialog button').disabled);
      by('dialog [data-action=remove]').click();
      by('dialog [data-action=confirm]').click();
      await wait(()=>photos.length===1&&!by('dialog button').disabled);
      const dlg=by('dialog');
      return {uploaded,blocked,remaining:photos[0].id,overflow:dlg.scrollWidth>dlg.clientWidth+1};
    })()
    """)
    assert result == {"uploaded": True, "blocked": True, "remaining": 2, "overflow": False}


def test_estate_visit_opens_linked_calendar():
    result = _estate_eval("""
    (async()=>{
      currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','REAL_ESTATE']};
      const by=s=>document.querySelector('#tab-estate '+s);
      const wait=async fn=>{
        for(let i=0;i<100;i++){if(fn())return;await new Promise(r=>setTimeout(r,20))}
        throw Error('Timeout '+fn);
      };
      let buyers=[],payload;
      const row={id:1,title:'Casa',folio:'RE-1',price_minor:15000,currency:'USD',kind:'HOUSE',status:'AVAILABLE',updated_at:new Date().toISOString()};
      window.fetch=async (url,opts={})=>{
        if(url==='/api/leads/calendar'&&opts.method==='POST'){
            payload=JSON.parse(opts.body);
            return Response.json({},{status:201});
        }
        if(url.startsWith('/api/directory?'))return Response.json({total:2,items:[{id:8,kind:'customer',name:'Ana',code:'C8'},{id:8,kind:'lead',name:'Ana',code:'L8'}]});
        if(url.includes('/interests')){
          if(opts.method==='POST')buyers.push({...JSON.parse(opts.body),id:15,stage:'INTEREST',contact_name:'Ana',active:true,visits:[]});
          return Response.json(buyers);
        }
        const items=url.includes('units')?[row]:[];
        return Response.json({total:items.length,items});
      };
      document.getElementById('app-view').classList.remove('hidden');
      applyShellMode(false,currentUser);
      switchTab('estate');
      await wait(()=>by('article'));
      by('[data-action=interests-1]').click();
      await wait(()=>by('dialog [role=status]').textContent.includes('Sin')||by('dialog [role=status]').textContent.includes('No '));
      const form=by('dialog form');
      form.elements.q.value='Ana';
      form.requestSubmit();
      await wait(()=>by('[data-action=add-1]'));
      by('[data-action=add-1]').click();
      await wait(()=>by('[data-action=visit-15]'));
      by('[data-action=visit-15]').click();
      const when=document.getElementById('csf-datetime');
      when.value='2035-05-15T12:00';
      when.form.requestSubmit();
      await wait(()=>payload);
      return payload;
    })()
    """)
    assert result["lead_id"] == 8 and result["estate_id"] == 15
    assert result["activity_type"] == "MEETING" and "quote_id" not in result


def test_owner_ledger_and_external_receipt_confirmation():
    result = _estate_eval("""
    (async()=>{
      currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','REAL_ESTATE']};
      const by=s=>document.querySelector('#tab-estate '+s);
      const wait=async fn=>{
        for(let i=0;i<100;i++){if(fn())return;await new Promise(r=>setTimeout(r,20))}
        throw Error('Timeout '+fn);
      };
      const referral={opportunity_id:7,status:'PENDING',version:1,currency:'USD',folio:'RE-1',
        expected_minor:1250000,basis_minor:50000000,reference:'F-123',partner:'Socio',rate_bps:500,share_bps:5000};
      let payload;
      window.fetch=async (url,opts={})=>{
        if(url.endsWith('/receipt')){
            payload=JSON.parse(opts.body);
            return Response.json(payload);
        }
        const items=url.includes('/referrals')?[referral]:[];
        return Response.json({total:items.length,items});
      };
      document.getElementById('app-view').classList.remove('hidden');
      applyShellMode(false,currentUser);
      switchTab('estate');
      by('[data-action=ledger]').click();
      await wait(()=>by('dialog summary'));
      by('dialog summary').click();
      const form=by('details form:last-child');
      form.elements.amount.value='12000';
      form.elements.receipt.value='RC-1';
      const blocked=!form.checkValidity();
      form.querySelector('[type=checkbox]').checked=true;
      form.requestSubmit();
      await wait(()=>payload);
      currentUser.role='SALES_AGENT';
      applyShellMode(false,currentUser);
      return {blocked,amount:payload.received_minor,hidden:!by('[data-action=ledger]')};
    })()
    """)
    assert result == {"blocked": True, "amount": 1200000, "hidden": True}


def test_followup_from_queue_and_owner_report():
    result = _estate_eval("""
    (async()=>{
      const by=s=>document.querySelector(s);
      const wait=async fn=>{
        for(let i=0;i<120;i++){if(fn())return;await new Promise(r=>setTimeout(r,20))}
        throw Error('Timeout '+fn);
      };
      NuraI18n.currentLang='es';
      currentUser={role:'OWNER_ADMIN',id:1,enabled_modules:['CORE','REAL_ESTATE']};
      const row={id:3,title:'Casa Mar',folio:'RE-3',price_minor:15000,currency:'USD',kind:'HOUSE',status:'AVAILABLE',updated_at:new Date().toISOString()};
      const first={id:4,stage:'OFFER',version:1,contact_name:'Ana',active:true,visits:[],can_follow:true,owner_name:'Alex'};
      let body;
      window.fetch=async (url,opts={})=>{
        if(url==='/api/daily-queue')return Response.json({enabled_modules:currentUser.enabled_modules,due_today:body?[]:[{unit_id:3,entity_type:'estate',entity_id:5,last_note:'Enviar propuesta',title:row.title,reference_code:row.folio,owner_name:'Alex',client_name:'José'}]});
        if(url.endsWith('/units/3'))return Response.json(row);
        if(url.endsWith('/interests'))return Response.json([first,{...first,id:5,contact_name:'José',followup:body?null:{action:'Enviar propuesta',due_at:new Date().toISOString()}}]);
        if(url.endsWith('/5/followup')){body=JSON.parse(opts.body);return Response.json({version:2});}
        if(url.includes('real-estate/results?'))return Response.json({active:2,opened:2,scheduled:1,attended:0,sales:1,amounts:{MXN:100000,USD:200000},due:4,on_time:3,percent:75});
        const items=url.includes('units')?[row]:[];
        return Response.json({total:items.length,items});
      };
      document.getElementById('app-view').classList.remove('hidden');
      applyShellMode(false,currentUser);
      switchTab('daily-queue');
      await wait(()=>by('#dq-due-today-list article button'));
      by('#dq-due-today-list article button').click();
      await wait(()=>by('dialog details[open] .re-follow'));
      const form=by('dialog details[open] .re-follow');
      const firstCard=by('dialog article strong').textContent;
      const dlg=form.closest('dialog');
      const overflow=dlg.scrollWidth>dlg.clientWidth+1;
      form.elements.result.value='Contestó';
      form.requestSubmit();
      await wait(()=>body&&dlg.textContent.includes('Seguimiento guardado'));
      dlg.querySelector('[data-action=close]').click();
      await wait(()=>by('#tab-daily-queue.active')&&!by('#dq-due-today-list article'));
      switchTab('estate');
      by('#tab-estate [data-action=results]').click();
      await wait(()=>by('dialog')?.textContent.includes('75%'));
      return {body,firstCard,overflow,split:by('dialog').textContent.includes('USD')&&by('dialog').textContent.includes('MXN')};
    })()
    """)
    assert result["body"] == {"mode":"DONE","version":1,"result":"Contestó"}
    assert result["firstCard"] == "José" and result["split"] and not result["overflow"]


def test_create_buyer_and_return_from_calendar():
    result = _estate_eval("""
    (async()=>{
      currentUser={role:'SALES_AGENT',enabled_modules:['CORE','REAL_ESTATE'],crm_timezone:'America/Los_Angeles'};
      const by=s=>document.querySelector('#tab-estate '+s);
      const wait=async fn=>{
        for(let i=0;i<100;i++){if(fn())return;await new Promise(r=>setTimeout(r,20))}
        throw Error('Timeout '+fn);
      };
      let buyers=[],created=[],visit;
      const row={id:1,title:'Casa',folio:'RE-1',price_minor:15000,currency:'USD',kind:'HOUSE',status:'AVAILABLE',updated_at:new Date().toISOString()};
      window.fetch=async (url,opts={})=>{
        if(url==='/api/leads/calendar'&&opts.method==='POST'){
          visit=JSON.parse(opts.body);
          buyers[0].visits=['2030-02-08T18:00:00Z'];
          return Response.json({},{status:201});
        }
        if(url.includes('/interests')){
          if(opts.method==='POST'){
            created.push(JSON.parse(opts.body));
            buyers.push({lead_id:8,id:15,stage:'INTEREST',contact_name:'Ana Demo',active:true,can_follow:true,visits:[]});
            return Response.json({id:15});
          }
          return Response.json(buyers);
        }
        const items=url.includes('units')?[row]:[];
        return Response.json({total:items.length,items});
      };
      document.getElementById('app-view').classList.remove('hidden');
      applyShellMode(false,currentUser);
      switchTab('estate');
      await wait(()=>by('[data-action=interests-1]'));
      by('[data-action=interests-1]').click();
      await wait(()=>by('dialog [role=status]').textContent.match(/Sin|No /));
      by('[data-action=new]').click();
      const form=by('.re-create form');
      form.elements.first_name.value='Ana';
      form.elements.last_name.value='Demo';
      form.elements.phone_primary.value='5588664422';
      form.requestSubmit();
      form.requestSubmit();
      await wait(()=>by('[data-action=visit-15]'));
      by('[data-action=visit-15]').click();
      const when=document.getElementById('csf-datetime');
      when.value='2030-02-08T10:00';
      when.form.requestSubmit();
      await wait(()=>by('dialog[open] article')?.textContent.includes('10:00'));
      return {created,visit,zone:document.getElementById('csf-zone').textContent,
              summary:by('dialog[open] article').textContent};
    })()
    """)
    assert len(result["created"]) == 1
    assert result["created"][0]["new_lead"]["first_name"] == "Ana"
    assert result["visit"]["estate_id"] == 15
    assert result["zone"] == "America/Los_Angeles" and result["zone"] in result["summary"]


def test_commerce_direct_actions_and_customer_details():
    result = _estate_eval("""
    (async()=>{
      currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE','LENDING']};
      const by=s=>document.querySelector(s);
      const q={id:12,contact_type:'customer',customer_id:4,contact_name:'Ana',quote_number:'COT-12',
        status:'quoted',total_amount:1500,items:[]};
      window.fetch=async()=>Response.json({items:[q]});
      openCustomerFormModal('create');
      const compact=getComputedStyle(by('#cf-rfc').parentElement).display==='none';
      by('#cf-expand').click();
      const expanded=getComputedStyle(by('#cf-rfc').parentElement).display!=='none';
      closeCustomerFormModal();
      await loadCommerceQuotes();
      const sale=()=>by('#comm-quotes-tbody button[onclick*="openCommerceStatusModal"][onclick*="true"]');
      const pdf=by('#comm-quotes-tbody a[download]').getAttribute('href');
      sale().click();
      const won=by('#cs-status').value;
      closeCommerceStatusModal();
      openCommerceStatusModal(12);
      const reset=by('#cs-status').value;
      currentUser.role='SALES_AGENT';
      await loadCommerceQuotes();
      return {compact,expanded,pdf,won,reset,restricted:!sale()};
    })()
    """)
    assert result == dict(compact=True, expanded=True, pdf="/api/commerce/quotes/12/pdf",
                          won="closed_won", reset="quoted", restricted=True)
