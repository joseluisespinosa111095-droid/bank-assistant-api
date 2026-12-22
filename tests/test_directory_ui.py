from tests.test_broker_frontend import _run_cdp_eval


def test_directory_navigation_and_duplicate_recovery():
    result = _run_cdp_eval("""
    (async () => {
        const get = s => document.querySelector(s);
        const wait = async s => {
            for (let n=0; n<100; n++) {
                if (get(s)) return get(s);
                await new Promise(r => setTimeout(r,30));
            }
            throw Error('Missing '+s);
        };
        const person = {kind:'customer',id:1,code:'CL-5',name:'Ana <em>Sol</em>',
            phone:'5512341234',state:'ACTIVE',activity:[],shared_phone:true};
        const user = {role:'OWNER_ADMIN',preferred_language:'es',enabled_modules:['CORE']};
        window.fetch = async (url,opts={}) => {
            if (url.startsWith('/api/directory?')) return Response.json({total:1,items:[person]});
            if (url === '/api/directory/customer/1') return Response.json(person);
            if (url === '/api/leads' && opts.method==='POST')
                return Response.json({detail:{existing_contact:{...person,contact_type:'customer'}}},{status:409});
            return Response.json({});
        };
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        currentUser=user;
        NuraI18n.currentLang='es';
        applyShellMode(false,user);
        get('#side-btn-customers').click();
        const row=await wait('.d-person');
        const safe=!row.querySelector('em') && !!row.querySelector('.d-warning');
        get('#directory-search').click();
        (await wait('dialog .d-person')).click();
        await wait('#dir-panel');
        const core = !get('#tab-directory').textContent.includes('Cotizaciones');
        get('[data-do=list]').click();
        get('#tab-directory [data-do=add]').click();
        const form=get('#directory-modal form');
        form.elements.first_name.value='Ana';
        form.elements.last_name.value='Sol';
        form.elements.phone_primary.value=person.phone;
        form.requestSubmit();
        (await wait('#directory-modal [role=alert] button')).click();
        await wait('#dir-panel');
        const linked = get('.d-name').textContent.includes('CL-5');
        applyShellMode(false,{...user,role:'OPERATIONS_OFFICER'});
        const restricted = !get('#tab-directory [data-do=add]');
        Directory.configure(null);
        return {safe,core,linked,restricted,cleared:!get('#tab-directory').textContent};
    })()
    """)
    assert all(result[key] for key in ("safe", "core", "linked", "restricted", "cleared"))

