        /* =========================================================================
           2. APPLICATION STATE & AUTHENTICATION
           ========================================================================= */
        let currentConversationId = null;
        let currentUser = null;
        let isPrivacyOn = false;
        let currentSimulationId = 'SIM-2026-0001';
        let currentSimulationResult = null;
        let savedComparisonScenarios = [];

        // Customers State
        let currentCustomersPage = 1;
        let currentCustomersTotal = 0;
        let currentSelectedCustomer = null;
        let customerFormMode = 'create';
        let customerSearchTimer = null;

        // Leads & Call List State
        let currentLeadsPage = 1;
        let currentLeadsTotal = 0;
        let currentSelectedLead = null;
        let leadFormMode = 'create';
        let leadSearchTimer = null;
        let activeCallListBucket = 'TODAY';

        const PLATFORM_TABS = new Set(['platform-orgs', 'platform-audit', 'perfil']);
        const COMMERCIAL_TABS = new Set(['home', 'inbox', 'daily-queue', 'calendar', 'directory', 'leads', 'customers', 'loans', 'simulator', 'estate', 'broker', 'commerce', 'commerce-catalog', 'results', 'perfil', 'ia']);
        const LENDING_TABS = new Set(['loans', 'simulator']);
        const BROKER_TABS = new Set(['broker']);
        const COMMERCE_TABS = new Set(['commerce','commerce-catalog','results']);

        function isPlatformSuperadmin(user) {
            return Boolean(user && user.is_superadmin === true && user.tenant_slug === 'platform');
        }

        function getEnabledModules(user) {
            const target = user !== undefined ? user : currentUser;
            if (!target || !Array.isArray(target.enabled_modules)) return [];
            return target.enabled_modules;
        }

        function hasModule(moduleCode, user) {
            const code = String(moduleCode || '').trim().toUpperCase();
            return getEnabledModules(user).includes(code);
        }

        const SECTION_TITLES = {
            inbox: 'Inbox',
            get home() { return t('section.home'); },
            get 'daily-queue'() { return t('section.daily-queue'); },
            get calendar() { return t('section.calendar'); },
            get leads() { return t('section.leads'); },
            get customers() { return t('section.customers'); },
            get loans() { return (hasModule('COMMERCE') && hasModule('LENDING')) ? t('hybrid.nav.loans') : t('section.loans'); },
            get simulator() { return (hasModule('COMMERCE') && hasModule('LENDING')) ? t('sim.title.hybrid') : t('section.simulator'); },
            get estate() { return NuraEstate.title(); },
            get broker() { return t('section.broker'); },
            get results() { return NuraI18n.currentLang === 'es' ? 'Resultados' : 'Results'; },
            get 'commerce-catalog'() { return NuraI18n.currentLang==='es'?'Catálogo':'Catalog'; },
            get commerce() { return t('section.commerce'); },
            get perfil() { return isPlatformSuperadmin(currentUser) ? t('section.platform-account') : t('section.perfil'); },
            get ia() { return t('section.ia'); },
            get 'platform-orgs'() { return t('section.platform-orgs'); },
            get 'platform-audit'() { return t('section.platform-audit'); }
        };

        function escapeHtml(str) {
            return String(str ?? '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;');
        }

        function formatDateTimeShort(isoStr) {
            if (!isoStr) return '—';
            try {
                const d = new Date(isoStr);
                return d.toLocaleString(NuraI18n.getLocale(), { month: 'short', day: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
            } catch (e) {
                return isoStr;
            }
        }

        function getCookie(name) {
            const value = `; ${document.cookie}`;
            const parts = value.split(`; ${name}=`);
            if (parts.length === 2) return parts.pop().split(';').shift();
            return null;
        }

        window.addEventListener('DOMContentLoaded', async () => {
            if (typeof initializeSimulatorDates === 'function') initializeSimulatorDates();
            if (typeof runLoanSimulation === 'function') runLoanSimulation();

            if (!openResetFromLocation()) await checkAuthStatus();
        });

        function openResetFromLocation() {
            const urlParams = new URLSearchParams(window.location.search);
            const fragment = new URLSearchParams(window.location.hash.slice(1));
            const tokenParam = fragment.get('reset_token') || urlParams.get('reset_token');
            if (tokenParam && tokenParam.trim().length > 15) {
                document.getElementById('auth-view').classList.remove('hidden');
                document.getElementById('app-view').classList.add('hidden');
                showAuthSubView('reset-confirm');
                document.getElementById('reset-token-input').value = tokenParam.trim();
                window.history.replaceState({}, document.title, window.location.pathname);
                return true;
            }
            return false;
        }

        async function syncPasswordRecoveryModeUI() {
            const adminNotice = document.getElementById('forgot-admin-notice');
            const forgotForm = document.getElementById('forgot-form');
            const subtitle = document.getElementById('forgot-subtitle');
            forgotForm?.classList.add('hidden');
            adminNotice?.classList.remove('hidden');
            if (subtitle) subtitle.innerText = 'Puedes solicitar un enlace temporal a tu administrador.';
            try {
                const res = await fetch('/api/auth/recovery-mode', { cache:'no-store', headers: { 'Accept': 'application/json' } });
                if (!res.ok) return;
                const data = await res.json();
                const emailEnabled = Boolean(data && data.email_delivery_enabled);
                if (adminNotice) adminNotice.classList.toggle('hidden', emailEnabled);
                if (forgotForm) forgotForm.classList.toggle('hidden', !emailEnabled);
                if (subtitle) {
                    subtitle.innerText = emailEnabled
                        ? 'Ingresa el correo de tu cuenta para recibir instrucciones seguras de recuperación.'
                        : 'El restablecimiento de acceso se realiza mediante enlace temporal emitido por tu administrador.';
                }
            } catch (_) {}
        }

        function showAuthSubView(viewName) {
            const loginForm = document.getElementById('auth-form');
            const forgotView = document.getElementById('auth-forgot-view');
            const resetView = document.getElementById('auth-reset-confirm-view');
            const errBox = document.getElementById('auth-error');
            if (errBox) errBox.classList.add('hidden');

            loginForm.classList.add('hidden');
            forgotView.classList.add('hidden');
            resetView.classList.add('hidden');

            if (viewName === 'login') {
                loginForm.classList.remove('hidden');
            } else if (viewName === 'forgot') {
                document.getElementById('forgot-form').reset();
                document.getElementById('forgot-alert-box').classList.add('hidden');
                forgotView.classList.remove('hidden');
                syncPasswordRecoveryModeUI();
            } else if (viewName === 'reset-confirm') {
                document.getElementById('reset-confirm-form').reset();
                document.getElementById('reset-confirm-error').classList.add('hidden');
                resetView.classList.remove('hidden');
                requestAnimationFrame(() => document.getElementById('reset-new-pw')?.focus());
            }
        }

        function togglePasswordVisibility(inputId, btnEl) {
            const input = document.getElementById(inputId);
            if (!input || !btnEl) return;
            const willShow = (input.type === 'password');
            input.type = willShow ? 'text' : 'password';
            btnEl.setAttribute('aria-pressed', willShow ? 'true' : 'false');
            btnEl.setAttribute('aria-label', willShow ? 'Hide password' : 'Show password');
            btnEl.innerHTML = willShow
                ? '<svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><line x1="1" y1="1" x2="23" y2="23"/></svg>'
                : '<svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24" aria-hidden="true"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>';
        }

        function setAuthButtonLoading(btn, loadingText) {
            if (!btn) return () => {};
            const originalHtml = btn.innerHTML;
            btn.disabled = true;
            btn.innerHTML = `<svg class="w-3.5 h-3.5 animate-spin shrink-0" fill="none" viewBox="0 0 24 24" aria-hidden="true"><circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle><path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 0 1 8-8v4a4 4 0 0 0-4 4H4z"></path></svg><span>${escapeHtml(loadingText)}</span>`;
            return () => {
                btn.innerHTML = originalHtml;
                btn.disabled = false;
            };
        }

        async function handlePasswordResetRequest(e) {
            e.preventDefault();
            const email = document.getElementById('forgot-email').value;
            const alertBox = document.getElementById('forgot-alert-box');
            const submitBtn = document.getElementById('forgot-submit-btn');
            alertBox.classList.add('hidden');
            const restoreBtn = setAuthButtonLoading(submitBtn, 'Enviando...');

            try {
                const res = await fetch('/api/auth/password-reset/request', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ email })
                });
                if (!res.ok) throw Error();
                // Always displays identical generic message to prevent account enumeration
                alertBox.innerText = "Si tu cuenta está activa, revisa tu correo y la carpeta de spam. Si no llega el enlace, contacta a tu administrador.";
                alertBox.classList.remove('hidden');
                document.getElementById('forgot-form').reset();
            } catch (err) {
                alertBox.innerText = "No se pudo completar la solicitud. Inténtalo más tarde o contacta a tu administrador.";
                alertBox.classList.remove('hidden');
            } finally {
                restoreBtn();
            }
        }

        async function handlePasswordResetConfirm(e) {
            e.preventDefault();
            const token = document.getElementById('reset-token-input').value;
            const new_password = document.getElementById('reset-new-pw').value;
            const confirm_pw = document.getElementById('reset-confirm-pw').value;
            const errBox = document.getElementById('reset-confirm-error');
            const submitBtn = document.getElementById('reset-confirm-submit-btn');
            errBox.classList.add('hidden');

            if (new_password !== confirm_pw) {
                errBox.innerText = "Las contraseñas nuevas no coinciden.";
                errBox.classList.remove('hidden');
                return;
            }
            if (new_password.length < 8) {
                errBox.innerText = "La contraseña debe tener al menos 8 caracteres.";
                errBox.classList.remove('hidden');
                return;
            }

            const restoreBtn = setAuthButtonLoading(submitBtn, 'Actualizando...');
            try {
                const res = await fetch('/api/auth/password-reset/confirm', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ token, new_password })
                });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail || "No se pudo actualizar la contraseña.");
                
                NuraUI.toast("Contraseña actualizada correctamente. Inicia sesión con tu nueva contraseña.", { type: 'success' });
                showAuthSubView('login');
            } catch (err) {
                errBox.innerText = (typeof translateApiError === 'function') ? translateApiError(err.message) : err.message;
                errBox.classList.remove('hidden');
            } finally {
                restoreBtn();
            }
        }

        async function checkAuthStatus() {
            try {
                const res = await fetch('/api/auth/me');
                if (res.ok) {
                    const data = await res.json();
                    currentUser = data;
                    const accountLang = (data.preferred_language === 'es') ? 'es' : 'en';
                    await NuraI18n.setLanguage(accountLang, { persist: false });

                    const initials = data.email.substring(0, 2).toUpperCase();
                    const displayName = data.full_name || data.email.split('@')[0].toUpperCase();

                    document.getElementById('user-email-display').innerText = data.email;
                    document.getElementById('user-initials').innerText = initials;

                    const sideInitials = document.getElementById('sidebar-user-initials');
                    const sideName = document.getElementById('sidebar-user-name');
                    const sideEmail = document.getElementById('sidebar-user-email');
                    if (sideInitials) sideInitials.innerText = initials;
                    if (sideName) sideName.innerText = displayName;
                    if (sideEmail) sideEmail.innerText = data.email;

                    document.getElementById('profile-user-initials').innerText = initials;
                    document.getElementById('profile-user-name').innerText = displayName;
                    document.getElementById('profile-user-email').innerText = data.email;

                    const platformMode = isPlatformSuperadmin(data);
                    applyShellMode(platformMode, data);

                    document.getElementById('auth-view').classList.add('hidden');
                    document.getElementById('app-view').classList.remove('hidden');

                    if (platformMode) {
                        // SUPERADMIN Platform Console: zero commercial API calls
                        switchTab('platform-orgs');
                    } else {
                        const canWriteOrigination = ['OWNER_ADMIN', 'SALES_AGENT', 'CREDIT_ADVISOR'].includes(data.role);
                        const canManageLenders = ['OWNER_ADMIN', 'CREDIT_ADVISOR'].includes(data.role);
                        const hasLending = hasModule('LENDING', data);
                        const hasBroker = hasModule('BROKER', data);
                        const hasCommerce = hasModule('COMMERCE', data);
                        document.getElementById('btn-new-customer')?.classList.toggle('hidden', !canWriteOrigination);
                        document.getElementById('btn-edit-customer')?.classList.toggle('hidden', !canWriteOrigination);
                        document.getElementById('btn-new-lead')?.classList.toggle('hidden', !canWriteOrigination);
                        document.getElementById('top-btn-new-lead')?.classList.toggle('module-hidden', !canWriteOrigination);
                        document.getElementById('top-btn-new-customer')?.classList.toggle('module-hidden', !canWriteOrigination);
                        document.getElementById('btn-new-loan')?.classList.toggle('hidden', !(canWriteOrigination && hasLending));
                        document.getElementById('btn-customer-new-loan')?.classList.toggle('hidden', !(canWriteOrigination && hasLending));
                        document.getElementById('top-btn-new-broker-case')?.classList.toggle('module-hidden', !(canWriteOrigination && hasBroker));
                        document.getElementById('btn-new-broker-case')?.classList.toggle('hidden', !(canWriteOrigination && hasBroker));
                        document.getElementById('btn-customer-new-broker-case')?.classList.toggle('hidden', !(canWriteOrigination && hasBroker));
                        document.getElementById('btn-new-broker-lender')?.classList.toggle('hidden', !(canManageLenders && hasBroker));
                        document.getElementById('top-btn-new-commerce-quote')?.classList.toggle('module-hidden', !(canWriteOrigination && hasCommerce));
                        document.getElementById('btn-new-commerce-quote')?.classList.toggle('hidden', !(canWriteOrigination && hasCommerce));
                        document.getElementById('cc-form-card')?.classList.toggle('hidden', !(canWriteOrigination && hasCommerce));

                        switchTab('home');
                        const initialLoads = [loadDashboardSummary(), cargarConversaciones(), loadCustomers(1), loadLeads(1)];
                        if (hasLending && typeof loadLoans === 'function') {
                            initialLoads.push(loadLoans(1));
                        }
                        if (hasBroker && typeof loadBrokerWorkspace === 'function') {
                            initialLoads.push(loadBrokerWorkspace());
                        }
                        await Promise.all(initialLoads);
                    }
                } else {
                    mostrarAuthView();
                }
            } catch (e) {
                mostrarAuthView();
            }
        }

        function mostrarAuthView() {
            Inbox.configure(null);
            Directory.configure(null);
            Activation.reset();
            NuraHome.configure(null);
            window.NuraSales?.reset();
            window.resetCatalogPage?.();
            currentUser = null;
            resetShellMode();
            if (typeof NuraI18n !== 'undefined' && NuraI18n.currentLang !== 'en') {
                NuraI18n.setLanguage('en', { persist: false });
            }
            document.getElementById('app-view').classList.add('hidden');
            document.getElementById('auth-view').classList.remove('hidden');
            currentConversationId = null;
        }

        async function handleAuthSubmit(e) {
            e.preventDefault();
            const email = document.getElementById('auth-email').value;
            const password = document.getElementById('auth-password').value;
            const errBox = document.getElementById('auth-error');
            const submitBtn = document.getElementById('auth-submit-btn');
            errBox.classList.add('hidden');
            const restoreBtn = setAuthButtonLoading(submitBtn, 'Signing in...');

            try {
                const res = await fetch('/api/auth/login', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ email, password })
                });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail || "Authentication error");
                await checkAuthStatus();
            } catch (err) {
                errBox.innerText = err.message;
                errBox.classList.remove('hidden');
            } finally {
                restoreBtn();
            }
        }

        async function cerrarSesion() {
            try {
                await fetch('/api/auth/logout', {
                    method: 'POST',
                    headers: { 'X-CSRF-Token': getCookie('csrf_token') }
                });
            } catch (e) {
                console.error("Error signing out", e);
            } finally {
                currentUser = null;
                mostrarAuthView();
            }
        }

        /* =========================================================================
           5. NAVIGATION, MOBILE DRAWER & SUB-VIEWS
           ========================================================================= */
        let mobileDrawerOpen = false;

        function openMobileDrawer() {
            const sidebar = document.getElementById('app-sidebar');
            const backdrop = document.getElementById('mobile-drawer-backdrop');
            const openBtn = document.getElementById('mobile-drawer-open-btn');
            const menuBtn = document.getElementById('btn-mobile-menu');
            const closeBtn = document.getElementById('mobile-drawer-close-btn');
            if (!sidebar) return;

            mobileDrawerOpen = true;
            sidebar.classList.remove('-translate-x-full');
            sidebar.classList.add('mobile-drawer-open');
            backdrop?.classList.remove('hidden');
            openBtn?.setAttribute('aria-expanded', 'true');
            menuBtn?.setAttribute('aria-expanded', 'true');
            document.body.classList.add('overflow-hidden');

            if (closeBtn && typeof closeBtn.focus === 'function') {
                closeBtn.focus();
            }
        }

        function closeMobileDrawer(options) {
            const opts = options && typeof options === 'object' ? options : {};
            const wasOpen = mobileDrawerOpen;
            const sidebar = document.getElementById('app-sidebar');
            const backdrop = document.getElementById('mobile-drawer-backdrop');
            const openBtn = document.getElementById('mobile-drawer-open-btn');
            const menuBtn = document.getElementById('btn-mobile-menu');

            mobileDrawerOpen = false;
            sidebar?.classList.add('-translate-x-full');
            sidebar?.classList.remove('mobile-drawer-open');
            backdrop?.classList.add('hidden');
            openBtn?.setAttribute('aria-expanded', 'false');
            menuBtn?.setAttribute('aria-expanded', 'false');
            document.body.classList.remove('overflow-hidden');

            if (wasOpen && opts.restoreFocus !== false && openBtn && openBtn.isConnected && typeof openBtn.focus === 'function') {
                openBtn.focus();
            }
        }

        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && mobileDrawerOpen) {
                const dialogBackdrop = document.getElementById('nura-dialog-backdrop');
                if (dialogBackdrop && !dialogBackdrop.classList.contains('hidden')) return;
                e.preventDefault();
                closeMobileDrawer({ restoreFocus: true });
            }
        });

        function switchTab(tabId) {
            if (tabId === "inbox" && !Inbox.allowed()) return;
            closeMobileDrawer({ restoreFocus: false });
            const platformMode = isPlatformSuperadmin(currentUser);
            if (platformMode && !PLATFORM_TABS.has(tabId)) {
                return;
            }
            if (!platformMode && String(tabId).startsWith('platform-')) {
                return;
            }
            if (!platformMode && LENDING_TABS.has(tabId) && !hasModule('LENDING')) {
                return;
            }
            if (!platformMode && BROKER_TABS.has(tabId) && !hasModule('BROKER')) {
                return;
            }
            if (!platformMode && COMMERCE_TABS.has(tabId) && !hasModule('COMMERCE')) {
                return;
            }

            if (tabId === 'estate' && !NuraEstate.allowed(currentUser)) return;
            const targetTab = document.getElementById('tab-' + tabId);
            if (!targetTab) return;

            if (tabId === 'leads') switchLeadsSubView('pipeline');
            if (tabId === 'customers') loadCustomers(currentCustomersPage);
            const returningHome = tabId === 'home' && !targetTab.classList.contains('active');
            document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
            document.querySelectorAll('.nav-item').forEach(el => el.classList.remove('active'));
            document.querySelectorAll('.side-nav-item').forEach(el => el.classList.remove('active'));

            targetTab.classList.add('active');
            Inbox.navigate(tabId);
            Directory.navigate(tabId);
            Activation.navigate(tabId);
            if (returningHome && !platformMode && hasModule('COMMERCE')) loadDashboardSummary();
            if (platformMode && tabId === 'perfil') {
                document.getElementById('btn-platform-account')?.classList.add('active');
                document.getElementById('side-btn-platform-account')?.classList.add('active');
            } else {
                const mobBtn = document.getElementById('btn-' + (['directory','customers'].includes(tabId) ? 'customers' : tabId));
                const mobBtnVisible = Boolean(
                    mobBtn &&
                    !mobBtn.classList.contains('hidden') &&
                    !mobBtn.classList.contains('module-hidden')
                );
                if (mobBtnVisible) {
                    mobBtn.classList.add('active');
                } else if (!platformMode && ['inbox', 'daily-queue', 'calendar', 'leads', 'customers', 'ia', 'loans', 'simulator', 'estate', 'broker', 'commerce', 'commerce-catalog', 'results', 'perfil'].includes(tabId)) {
                    document.getElementById('btn-mobile-menu')?.classList.add('active');
                }
                document.getElementById('side-btn-' + (['directory','customers'].includes(tabId) ? 'customers' : tabId))?.classList.add('active');
            }

            const titleEl = document.getElementById('topbar-section-title');
            if (titleEl && SECTION_TITLES[tabId]) {
                titleEl.innerText = SECTION_TITLES[tabId];
            }

            const floatingBtn = document.getElementById('floating-executive-btn');
            if (floatingBtn) {
                floatingBtn.classList.toggle('hidden', platformMode || tabId === 'ia' || tabId === 'estate');
            }
            if (tabId === 'estate') {
                NuraEstate.open();
            } else if (platformMode && tabId === 'platform-orgs') {
                loadPlatformOrganizations();
            } else if (platformMode && tabId === 'platform-audit') {
                loadPlatformAuditLogs();
            } else if (!platformMode && tabId === 'daily-queue' && typeof loadDailyQueue === 'function') {
                loadDailyQueue();
            } else if (!platformMode && tabId === 'calendar' && typeof loadCrmCalendar === 'function') {
                loadCrmCalendar('main-calendar-root');
            } else if (!platformMode && tabId === 'broker' && hasModule('BROKER') && typeof loadBrokerWorkspace === 'function') {
                loadBrokerWorkspace();
            } else if (!platformMode && tabId === 'commerce-catalog') {
                window.loadCatalogPage();
            } else if (!platformMode && tabId === 'commerce' && hasModule('COMMERCE') && typeof loadCommerceWorkspace === 'function') {
                loadCommerceWorkspace();
            } else if (!platformMode && tabId === 'simulator' && typeof syncSimulatorForProfileMode === 'function') {
                syncSimulatorForProfileMode();
            }
            window.scrollTo({ top: 0, behavior: 'smooth' });
        }
