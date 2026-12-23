"""No external email, credentials, or network calls."""
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from tests.test_commerce_delivery1 import d1_env, d1_template_db, main
from services.external import email
from models import PasswordResetTokenModel

ORIGIN = 'https://nura-crm-oregon.onrender.com'
RECIPIENT = 'ventas@tallernorte.mx'
REQUEST = '/api/auth/password-reset/request'
CONFIRM = '/api/auth/password-reset/confirm'
MODE = '/api/auth/recovery-mode'


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr(email, 'IS_PRODUCTION', True)
    for key, value in dict(EMAIL_PROVIDER='RESEND', RESEND_API_KEY='re_placeholder_test',
                           RESEND_FROM_EMAIL='acceso@example.com', PASSWORD_RESET_BASE_URL=ORIGIN).items():
        monkeypatch.setenv(key, value)
    post = Mock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {'id': 'example-id'}
    monkeypatch.setattr(email.requests, 'post', post)
    return post


@pytest.mark.parametrize('key,value', [
    ('EMAIL_PROVIDER', 'NONE'), ('RESEND_API_KEY', ''), ('RESEND_FROM_EMAIL', 'onboarding@resend.dev'),
    ('RESEND_FROM_EMAIL', 'a@example.com,b@example.com'), ('PASSWORD_RESET_BASE_URL', ''),
    ('PASSWORD_RESET_BASE_URL', 'http://example.com'), ('PASSWORD_RESET_BASE_URL', 'https://example.com@other.org'),
    ('PASSWORD_RESET_BASE_URL', 'https://example.com/?redirect='),
])
def test_incomplete_config_keeps_assisted_reset(provider, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    assert TestClient(main.app, base_url='http://localhost:8000').get(MODE).json() == {
        'email_delivery_enabled': False, 'admin_assisted_reset': True}
    assert not email.EmailDeliveryService.send_password_reset_email(RECIPIENT, 'example', ORIGIN)
    provider.assert_not_called()


def test_resend_flow_and_single_use(d1_env, provider):
    client = TestClient(main.app, base_url='http://localhost:8000')
    assert client.get(MODE).json()['email_delivery_enabled']
    unknown = client.post(REQUEST, json={'email':'absent@tallernorte.mx'})
    provider.assert_not_called()
    known = client.post(REQUEST, json={'email':RECIPIENT})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    provider.assert_called_once()
    args, opts = provider.call_args
    assert args == ('https://api.resend.com/emails',)
    assert opts['allow_redirects'] is False and opts['timeout']
    assert opts['headers']['Authorization'] == 'Bearer re_placeholder_test'
    body = opts['json']
    assert body['to'] == [RECIPIENT] and body['from'] == 'NURA CRM <acceso@example.com>'
    link = next(line for line in body['text'].splitlines() if line.startswith('https://'))
    assert link.startswith(ORIGIN+'/#reset_token=') and link in body['html']
    token = parse_qs(urlsplit(link).fragment)['reset_token'][0]
    assert token not in known.text
    with d1_env['SessionLocal']() as db:
        record = db.query(PasswordResetTokenModel).one()
        assert record.token_hash != token and record.used_at is None
    payload = {'token':token, 'new_password':'ExamplePassword456!'}
    assert client.post(CONFIRM, json=payload).is_success
    assert client.post(CONFIRM, json=payload).status_code == 400


@pytest.mark.parametrize('status', [200, 302, 403, 429, 500, None])
def test_provider_failure_rolls_back_no_secrets(d1_env, provider, status, monkeypatch):
    log = Mock()
    monkeypatch.setattr(email, 'logger', log)
    if status is None:
        provider.side_effect = email.requests.Timeout('sensitive-error')
    else:
        provider.return_value.status_code = status
        provider.return_value.json.return_value = {'error':'sensitive-error'}
    client = TestClient(main.app, base_url='http://localhost:8000')
    reply = client.post(REQUEST, json={'email':RECIPIENT})
    assert reply.status_code == 200
    provider.assert_called_once()
    with d1_env['SessionLocal']() as db:
        assert db.query(PasswordResetTokenModel).count() == 0
    for marker in ('sensitive-error','re_placeholder_test','reset_token=',RECIPIENT):
        assert marker not in str(log.mock_calls) + reply.text


def test_recovery_links_and_provider_fallback():
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""
    (async()=>{
        const get = id=>document.getElementById(id);
        for (const prefix of ['#','?']) {
            const token='example-token-for-test-12345';
            history.replaceState({},'',location.pathname+prefix+'reset_token='+token);
            if (!openResetFromLocation() || location.hash || location.search ||
                get('reset-token-input').value!==token || get('auth-reset-confirm-view').classList.contains('hidden'))
                return {ok:false};
        }
        window.fetch=async()=>Response.json({email_delivery_enabled:true});
        await syncPasswordRecoveryModeUI();
        const form=get('forgot-form');
        if (form.classList.contains('hidden')) return {ok:false};
        window.fetch=async()=>new Response('',{status:503});
        await syncPasswordRecoveryModeUI();
        return {ok:form.classList.contains('hidden') && !get('forgot-admin-notice').classList.contains('hidden')};
    })()
    """)
    assert result == {'ok': True}
