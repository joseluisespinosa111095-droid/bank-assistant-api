import hashlib
import hmac
import json
import time

import pytest
import requests

from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db
from models import UserModel

ROOT = "/api/wa-pilot"
HOOK = ROOT+"/webhook"
PEER = "525550001111"
SECRET = "mock-app-secret-for-unit-test"
VERIFY = "mock-verification-for-unit-test"


@pytest.fixture
def pilot(d1_env, monkeypatch):
    monkeypatch.setenv("WA_APP_SECRET",SECRET)
    monkeypatch.setenv("WA_VERIFY_TOKEN",VERIFY)
    monkeypatch.setenv("WA_PILOT_ENABLED","true")
    monkeypatch.setenv("WA_GRAPH_VERSION","v23.0")
    monkeypatch.delenv("WA_PILOT_SEND",raising=False)
    row = dict(tenant_id=d1_env["t_a"], phone_id="123456", waba_id="654321", peer=PEER,
               send=True, token="mock-access-credential")
    monkeypatch.setenv("WA_PILOT_BINDINGS",json.dumps([row]))
    return _login("ventas@tallernorte.mx")


def hook(c, msg=None, event=None, sender="123456", account="654321", secret=SECRET):
    value = dict(messaging_product="whatsapp",metadata=dict(phone_number_id=sender),
                 messages=[msg] if msg else [], statuses=[event] if event else [])
    body = json.dumps(dict(object="whatsapp_business_account",
                           entry=[dict(id=account,changes=[dict(field="messages",value=value)])])).encode()
    sig = hmac.new(secret.encode(),body,hashlib.sha256).hexdigest()
    return c.post(HOOK,content=body,headers={"Content-Type":"application/json","X-Hub-Signature-256":"sha256="+sig})


def incoming(mid="wamid.test",peer=PEER,age=0):
    return {"id":mid,"timestamp":str(int(time.time())-age),"from":peer,"type":"text","text":{"body":"Prueba A"}}


def test_pilot_verification_scope_and_replays(pilot,monkeypatch):
    c,h=pilot
    query={"hub.mode":"subscribe","hub.challenge":"456","hub.verify_token":VERIFY}
    assert c.get(HOOK,params=query).text=="456"
    assert c.get(HOOK,params={**query,"hub.verify_token":"wrong"}).status_code==403
    assert hook(c,incoming(),secret="bad").status_code==403
    assert hook(c,incoming(),sender="123455").status_code==200
    assert hook(c,incoming(),account="111111").status_code==200
    assert hook(c,incoming(peer="525551112222")).status_code==200
    assert not c.get(ROOT).json()["items"]
    for _ in range(2):
        res=hook(c,incoming())
        assert res.status_code==200,res.text
    status=c.get(ROOT)
    assert len(status.json()["items"])==1 and not status.json()["sending"]
    assert all(x not in status.text for x in (PEER,SECRET,VERIFY,"mock-access-credential"))
    other,oh=_login("ventas@clinicasur.mx")
    assert other.get(ROOT).json()=={"enabled":False}
    payload=dict(reply_to=status.json()["items"][0]["id"],body="Reply",confirm=True)
    assert other.post(ROOT+"/reply",headers=oh,json=payload).status_code==403
    assert c.post(ROOT+"/reply",headers=h,json=payload).status_code==403
    assert c.get("/api/inbox/threads").json()["items"]==[]
    monkeypatch.setenv("WA_PILOT_BINDINGS","broken")
    assert c.get(ROOT).json()=={"enabled":False}
    assert hook(c,incoming()).status_code==404


def test_reply_and_receipts(pilot,monkeypatch):
    c,h=pilot
    monkeypatch.setenv("WA_PILOT_SEND","true")
    sent=[]
    class Accepted:
        status_code=200
        def json(self):
            return {"messages":[{"id":"wamid.out"}]}
    def fake(url,**kwargs):
        sent.append(kwargs["json"])
        assert url=="https://graph.facebook.com/v23.0/123456/messages"
        assert not kwargs["allow_redirects"]
        return Accepted()
    monkeypatch.setattr(requests,"post",fake)
    hook(c,incoming(age=90000))
    assert c.get(ROOT).json()["reply_to"] is None
    hook(c,incoming("wamid.fresh"))
    data=dict(reply_to=c.get(ROOT).json()["reply_to"],body="Hola",confirm=True)
    url=ROOT+"/reply"
    assert c.post(url,json=data).status_code==403
    assert c.post(url,json={**data,"confirm":False},headers=h).status_code==403
    assert c.post(url,json={**data,"to":"123"},headers=h).status_code==422
    assert c.post(url,json=data,headers=h).json()=={"state":"accepted"}
    assert c.post(url,json=data,headers=h).status_code==409
    assert len(sent)==1 and sent[0]["to"]==PEER
    for state in ("sent","read","delivered"):
        event=dict(id="wamid.out",recipient_id=PEER,status=state)
        assert hook(c,event=event).status_code==200
    assert c.get(ROOT).json()["items"][-1]["state"]=="read"


def test_unknown_delivery_no_double_send_and_owner_only(pilot,monkeypatch,d1_env):
    c,h=pilot
    monkeypatch.setenv("WA_PILOT_SEND","true")
    traces=[]
    def timeout(url,**kwargs):
        traces.append(kwargs["json"]["biz_opaque_callback_data"])
        raise requests.Timeout()
    monkeypatch.setattr(requests,"post",timeout)
    hook(c,incoming())
    data=dict(reply_to=c.get(ROOT).json()["reply_to"],body="Hola",confirm=True)
    assert c.post(ROOT+"/reply",json=data,headers=h).json()=={"state":"unknown"}
    assert c.post(ROOT+"/reply",json=data,headers=h).status_code==409
    assert len(traces)==1
    hook(c,event=dict(id="wamid.late",recipient_id=PEER,status="delivered",biz_opaque_callback_data=traces[0]))
    assert c.get(ROOT).json()["items"][-1]["state"]=="delivered"
    with d1_env["SessionLocal"]() as db:
        db.get(UserModel,d1_env["u_a"]).role="SALES_AGENT"
        db.commit()
    assert c.get(ROOT).status_code==403
    assert c.post(ROOT+"/reply",json=data,headers=h).status_code==403


def test_mobile_integrations_and_session_reset():
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=id=>document.getElementById(id);
        const wait=()=>new Promise(resolve=>setTimeout(resolve,60));
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],full_name:'Admin'};
        NuraI18n.currentLang='es';
        get('auth-view').classList.add('hidden');
        get('app-view').classList.remove('hidden');
        let data={enabled:false},posts=0;
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST')posts++;
            return Response.json(url==='/api/wa-pilot'?data:{items:[]});
        };
        applyShellMode(false,currentUser);
        switchTab('inbox');
        get('ib-integrations').click();
        await wait();
        const checks={open:get('wa-dialog').open,off:get('wa-form').hidden&&!get('wa-settings').hidden};
        data={enabled:true,sending:true,reply_to:1,peer:'1111',
            items:[{id:1,body:'<b>Test</b>',created:'2026-01-02T00:00:00Z',state:'received'}]};
        get('wa-refresh').click();
        await wait();
        checks.safe=!get('wa-history').querySelector('b')&&get('wa-history').textContent.includes('<b>Test</b>');
        checks.layout=get('wa-dialog').scrollWidth<=get('wa-dialog').clientWidth+1;
        checks.active=!get('wa-form').hidden;
        get('wa-message').value='Hola';
        window.confirm=()=>false;
        get('wa-form').requestSubmit();
        checks.cancelled=posts===0;
        Inbox.configure({role:'SALES_AGENT',enabled_modules:['CORE']});
        checks.clean=!get('wa-dialog').open&&!get('wa-history').textContent&&!get('wa-message').value;
        checks.restricted=get('wa-settings').hidden&&!get('ib-integrations');
        return checks;
    })()""",viewport_width=390)
    assert result and all(result.values()),result
