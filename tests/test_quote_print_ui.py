"""Mobile print preview can capture the document after window.print returns."""
from tests.test_broker_frontend import _run_cdp_eval


def test_delayed_quote_preview_from_whatsapp_and_simulator_isolation():
    result = _run_cdp_eval("""
    (async () => {
        const user = {role:'OWNER_ADMIN', enabled_modules:['CORE','COMMERCE','LENDING']};
        currentUser = user;
        applyShellMode(false, user);
        const quote = {id:5, quote_number:'COT-00005', total_amount:1500,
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
            doc.includes('Limpieza') && doc.includes('1,500.00') && !doc.includes('SIM-');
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
