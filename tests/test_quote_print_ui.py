"""Mobile print preview can capture the document after window.print returns."""
from tests.test_broker_frontend import _run_cdp_eval


def test_delayed_quote_preview_from_whatsapp_and_simulator_isolation():
    result = _run_cdp_eval("""
    (async () => {
        const user = {role:'OWNER_ADMIN', enabled_modules:['CORE','COMMERCE','LENDING']};
        currentUser = user;
        applyShellMode(false, user);
        const quote = {id:5, quote_number:'COT-00005', total_amount:1500,
            notes:'PRIVADO', customer_terms:'Vigencia de siete días',
            items:[{description:'Limpieza', quantity:1, unit_price:1500, subtotal:1500}]};
        window.fetch = async () => new Response('{}');
        let calls = 0;
        window.print = () => { calls++; };
        await openWhatsAppPrepareModal({quoteId:5, quoteObj:quote, justCreated:true});
        document.getElementById('wap-print-btn').click();
        await new Promise(resolve => setTimeout(resolve, 30));
        const classes = document.body.classList;
        const doc = document.getElementById('print-view-container').textContent;
        const correct = classes.contains('printing-custom-doc') &&
            !classes.contains('printing-simulator') && doc.includes('COT-00005') &&
            doc.includes('Vigencia de siete días') && !doc.includes('PRIVADO') &&
            !doc.includes('15 días') && doc.includes('Limpieza') && doc.includes('1,500.00') && !doc.includes('SIM-');
        window.dispatchEvent(new Event('afterprint'));
        const released = !classes.contains('printing-custom-doc');
        closeWhatsAppPrepareModal();
        currentUser = {...user, enabled_modules:['CORE','LENDING']};
        applyShellMode(false, currentUser);
        printLoanSimulation();
        const simulator = classes.contains('printing-simulator');
        await printCommerceQuote(quote);
        const replaced = !classes.contains('printing-simulator') && classes.contains('printing-custom-doc');
        window.dispatchEvent(new Event('afterprint'));
        return {correct, released, simulator, replaced, calls};
    })()
    """)
    assert result == dict(correct=True, released=True, simulator=True, replaced=True, calls=3)


def test_quote_duplicate_omits_private_notes_and_delayed_message_cannot_replace_recipient():
    result = _run_cdp_eval("""
    (async () => {
        currentUser = {role:'OWNER_ADMIN', enabled_modules:['CORE','COMMERCE']};
        const quote = {id:1, quote_number:'COT-A', total_amount:25,
            notes:'PRIVADO', customer_terms:'Vigencia siete días',
            items:[{description:'Servicio',quantity:1,unit_price:25,subtotal:25}]};
        window.fetch = async () => new Response('{"items":[],"total":0}');
        await openCommerceQuoteModal('lead',null,{duplicateFrom:quote});
        const el = id => document.getElementById(id);
        const duplicate = [el('cq-terms').value, el('cq-notes').value];
        closeCommerceQuoteModal();
        let finish;
        window.fetch = url => url.includes('/1/')
            ? new Promise(resolve => { finish = resolve; })
            : Promise.resolve(new Response('{"message":"Segundo","quote_number":"COT-B"}'));
        const first = openWhatsAppPrepareModal({quoteId:1,quoteObj:quote});
        closeWhatsAppPrepareModal();
        await openWhatsAppPrepareModal({quoteId:2,quoteObj:{id:2,quote_number:'COT-B'}});
        finish(new Response('{"message":"Primero","quote_number":"COT-A"}'));
        await first;
        return {duplicate,message:el('wap-message').value,subtitle:el('wap-subtitle').innerText};
    })()
    """)
    assert result["duplicate"] == ["Vigencia siete días", ""]
    assert result["message"] == "Segundo"
    assert "COT-B" in result["subtitle"]
