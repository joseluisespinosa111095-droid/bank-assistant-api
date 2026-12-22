"""Exercise the actual quote form with isolated API responses."""
from tests.test_broker_frontend import _run_cdp_eval


def test_quote_contact_search_create_conflict_and_permissions():
    result = _run_cdp_eval("""
    (async () => {
        const el = key => document.getElementById('cq-' + key);
        const tick = () => new Promise(resolve => setTimeout(resolve, 20));
        const user = {role:'OWNER_ADMIN', enabled_modules:['CORE','COMMERCE','LENDING']};
        currentUser = user;
        applyShellMode(false, user);
        const hidden = id => document.getElementById(id).classList.contains('module-hidden');
        const actions = [hidden('dash-btn-simulator'), hidden('dash-new-quote')];
        const calls = [];
        window.fetch = async (url, opts={}) => {
            calls.push(url);
            if (opts.method === 'POST') {
                if (url !== '/api/leads') throw Error('Unexpected create');
                if (JSON.parse(opts.body).phone_primary === '6641234567')
                    return Response.json({detail:{existing_contact:{
                        id:107,contact_type:'customer',code:'CL-107',name:'Ana Ruiz'
                    }}},{status:409});
                return Response.json({id:108,full_name:'Ana Ruiz'});
            }
            if (url.startsWith('/api/directory?') && url.includes('active_only=true'))
                return Response.json({total:26,items:url.includes('page=2&')
                    ? [{id:106,kind:'customer',name:'D'}]
                    : [{id:3,kind:'customer',name:'A'},{id:3,kind:'lead',name:'B'}]});
            return new Response('{"items":[],"total":0}');
        };
        await openCommerceQuoteModal();
        await tick();
        el('search').value = 'Ana';
        el('search').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter'}));
        await tick();
        el('more').click();
        await tick();
        const options = Array.from(el('contact-select').options, o => o.value);
        el('notes').value = 'Revisión';
        const date = el('next-action-at').value;
        el('price-1').value = '250';
        el('price-1').dispatchEvent(new Event('input'));
        el('add').click();
        el('first').value = 'Ana';
        el('last').value = 'Ruiz';
        el('phone').value = '6641234567';
        el('save').click();
        await tick();
        const conflict = el('create-error').textContent;
        if (el('type')) throw Error('Unexpected type picker');
        el('create-error').querySelector('button').click();
        const existing = el('contact-select').value;
        el('add').click();
        el('first').value = 'Ana';
        el('last').value = 'Ruiz';
        el('phone').value = '6641234568';
        el('save').click();
        await tick();
        const selection = el('contact-select').value;
        const draft = [el('notes').value, el('next-action-at').value === date, el('price-1').value];
        closeCommerceQuoteModal();
        currentUser = {...user, role:'OPERATIONS_OFFICER'};
        applyShellMode(false,currentUser);
        return {actions, options, conflict, existing, selection, draft,
            search:calls.some(s => s.includes('page=2&') && s.includes('search=Ana')),
            restricted:hidden('dash-new-quote')};
    })()
    """)
    assert result["actions"] == [True, False]
    assert result["options"] == ["", "customer:3", "lead:3", "customer:106"]
    assert result["search"] and result["restricted"]
    assert "ya existe" in result["conflict"]
    assert result["existing"] == "customer:107"
    assert result["selection"] == "lead:108"
    assert result["draft"] == ["Revisión", True, "250"]
