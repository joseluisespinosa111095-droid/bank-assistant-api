from uuid import uuid4

from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db

ROOT = "/api/inbox"


def test_manual_log_isolation_retry_and_status(d1_env):
    c,h = _login("ventas@tallernorte.mx")
    other,oh = _login("ventas@clinicasur.mx")
    cid = d1_env["cust_a_id"]
    data = dict(kind="customer", contact_id=cid, channel="whatsapp", direction="incoming",
                body="Consulta <privada>", request_key=str(uuid4()))
    url = ROOT+"/messages"
    assert c.post(url,json=data).status_code == 403
    assert other.post(url,headers=oh,json=data).status_code == 404
    r = c.post(url,headers=h,json=data)
    assert r.status_code == 200, r.text
    key = r.json()["id"]
    assert c.post(url,headers=h,json=data).json() == r.json()
    assert c.post(url,headers=h,json={**data,"body":"otro"}).status_code == 409
    path = ROOT+f"/threads/{key}"
    a = c.get(path).json()
    assert len(a["messages"]) == 1 and a["state"] == "pending"
    assert other.get(path).status_code == 404
    assert not other.get(ROOT+"/threads").json()["items"]
    assert c.get(ROOT+"/threads?state=pending").json()["items"][0]["preview"] == data["body"]
    assert c.get(ROOT+f"/contacts/customer/{cid}").json()["threads"][0]["id"] == key
    patch = dict(last_id=a["messages"][0]["id"],state="resolved")
    assert other.patch(path,headers=oh,json=patch).status_code == 404
    assert c.patch(path,headers=h,json=patch).status_code == 200
    assert c.get(path).json()["state"] == "resolved"
    data.update(thread_id=key,request_key=str(uuid4()))
    assert c.post(url,headers=h,json=data).status_code == 200
    assert c.patch(path,headers=h,json=patch).status_code == 409
    assert c.get(path).json()["state"] == "pending"
    assert c.post(url,headers=h,json={**data,"channel":"email"}).status_code == 409


def test_agent_can_use_but_cannot_edit_shared_templates(d1_env):
    from models import UserModel
    with d1_env["SessionLocal"]() as db:
        db.get(UserModel, d1_env["u_a"]).role = "SALES_AGENT"
        db.commit()
    c,h = _login("ventas@tallernorte.mx")
    url = ROOT+"/templates"
    assert c.get(url).status_code == 200
    data = dict(name="Saludo",body="Hola {{cliente}}",channel="both")
    assert c.post(url,headers=h,json=data).status_code == 403
    assert c.put(url+"/1",headers=h,json=data).status_code == 403
    assert c.delete(url+"/1",headers=h).status_code == 403


def test_templates(d1_env):
    c,h = _login("ventas@tallernorte.mx")
    other,oh = _login("ventas@clinicasur.mx")
    url = ROOT+"/templates"
    data = dict(name="Saludo",body="Hola {{cliente}} de {{negocio}}",channel="both")
    assert c.post(url,headers=h,json={**data,"body":"{{clave}}"}).status_code == 422
    r = c.post(url,headers=h,json=data)
    assert r.status_code == 200, r.text
    path = url+"/"+str(r.json()["id"])
    assert c.post(url,headers=h,json=data).status_code == 409
    assert not other.get(url).json()["items"]
    assert other.put(path,headers=oh,json=data).status_code == 404
    assert other.delete(path,headers=oh).status_code == 404
    assert c.put(path,headers=h,json={**data,"name":"Otra"}).status_code == 200
    assert c.get(url).json()["items"][0]["name"] == "Otra"
    assert c.delete(path,headers=h).status_code == 200
    assert not c.get(url).json()["items"]



def test_inbox_mobile_drafts_templates_and_logout():
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), click=s=>get(s).click();
        const wait=()=>new Promise(resolve=>setTimeout(resolve,60));
        const person={id:6,kind:'customer',name:'Ana <b>Test</b>',phone:'5551234567',state:'ACTIVE'};
        const items=[{id:12,channel:'whatsapp',name:person.name,preview:'<em>hello</em>',state:'pending',
            updated:'2026-01-01T00:00:00Z'}];
        const thread={...items[0],person,messages:[{id:1,direction:'incoming',body:items[0].preview,
            author:'Equipo',created:items[0].updated}]};
        const writes=[];
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST') writes.push(url);
            return Response.json(url.endsWith('/templates')?{business:'Taller',items:[
                {channel:'both',name:'Hola',body:'Hola {{cliente}}, {{negocio}} · {{hora}}'}]}:
                url.endsWith('/threads/12')?thread:{items});
        };
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],full_name:'Ana'};
        NuraI18n.currentLang='es';
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        applyShellMode(false,currentUser);
        switchTab('inbox');
        await wait();
        click('[data-thread]');
        await wait();
        const checks={
            escape:!get('.ib-log em')&&!get('.ib-person b'),
            actions:!!get('#ib-sale')&&!!get('#ib-quote')&&!!get('#ib-book'),
            layout:get('.ib-frame').scrollWidth<=get('.ib-frame').clientWidth+1 && !get('.ib-side').getClientRects().length
        };
        click('#ib-insert');
        const hour=get('#ib-fields input[name=hora]');
        hour.value='10:30';
        hour.dispatchEvent(new Event('input',{bubbles:true}));
        get('#ib-fields').requestSubmit();
        checks.preview=get('#ib-body').value==='Hola Ana <b>Test</b>, Taller · 10:30';
        checks.wa=get('#ib-external').href.startsWith('https://wa.me/525551234567?');
        click('#ib-back');
        click('[data-thread]');
        await wait();
        checks.kept=get('#ib-body').value.endsWith('10:30');
        window.confirm=()=>false;
        click('#ib-save');
        checks.noSend=!writes.length;
        Inbox.configure(null);
        checks.cleared=!get('#tab-inbox').textContent && !Inbox.allowed();
        return checks;
    })()""",viewport_width=390)
    assert result and all(result.values()), result
