        let platformNoticeTimer = null;

        function hidePlatformNotice() {
            if (platformNoticeTimer) {
                clearTimeout(platformNoticeTimer);
                platformNoticeTimer = null;
            }
            const banner = document.getElementById('platform-notice-banner');
            if (banner) banner.classList.add('hidden');
        }

        function showPlatformNotice(type, message) {
            const banner = document.getElementById('platform-notice-banner');
            const textEl = document.getElementById('platform-notice-text');
            if (!banner || !textEl) return;

            if (platformNoticeTimer) {
                clearTimeout(platformNoticeTimer);
                platformNoticeTimer = null;
            }

            const styles = {
                success: 'bg-emerald-50 border-emerald-200 text-emerald-800',
                error: 'bg-red-50 border-red-200 text-red-800',
                info: 'bg-blue-50 border-blue-200 text-blue-800',
                warning: 'bg-amber-50 border-amber-200 text-amber-800'
            };
            const tone = styles[type] || styles.info;

            banner.className = `mb-4 rounded-2xl border px-4 py-3 text-xs font-semibold flex items-center justify-between gap-3 shadow-sm no-print ${tone}`;
            textEl.innerText = String(message || '');
            banner.classList.remove('hidden');

            if (type === 'success' || type === 'info') {
                platformNoticeTimer = setTimeout(() => hidePlatformNotice(), 6000);
            }
        }

        async function platformFetch(url, options = {}) {
            const method = String(options.method || 'GET').toUpperCase();
            const isMutating = ['POST', 'PATCH', 'PUT', 'DELETE'].includes(method);
            const headers = Object.assign({ 'Accept': 'application/json' }, options.headers || {});

            let body = options.body;
            if (isMutating) {
                const csrfToken = getCookie('csrf_token');
                if (csrfToken && !headers['X-CSRF-Token']) {
                    headers['X-CSRF-Token'] = csrfToken;
                }
                if (body !== undefined && body !== null && !(body instanceof FormData)) {
                    if (typeof body !== 'string') {
                        body = JSON.stringify(body);
                    }
                    if (!headers['Content-Type']) {
                        headers['Content-Type'] = 'application/json';
                    }
                }
            }

            const fetchOptions = Object.assign({}, options, {
                method,
                credentials: 'same-origin',
                headers
            });
            if (body !== undefined) {
                fetchOptions.body = body;
            }

            let res;
            try {
                res = await fetch(url, fetchOptions);
            } catch (networkErr) {
                const err = new Error('Network error communicating with NURA Platform.');
                err.status = 0;
                err.detail = networkErr?.message || 'Network error';
                throw err;
            }

            let parsed = null;
            if (res.status !== 204) {
                const rawText = await res.text();
                if (rawText) {
                    try {
                        parsed = JSON.parse(rawText);
                    } catch (_) {
                        parsed = { detail: rawText };
                    }
                }
            }

            if (res.status === 401) {
                currentUser = null;
                mostrarAuthView();
                const err = new Error('Session expired. Please sign in again.');
                err.status = 401;
                err.detail = (parsed && parsed.detail) || 'Session expired';
                throw err;
            }

            if (!res.ok) {
                const detail = parsed ? (parsed.detail ?? parsed.message ?? parsed) : null;
                let message = '';
                if (typeof detail === 'string') {
                    message = detail;
                } else if (Array.isArray(detail)) {
                    message = detail.map(d => (d && d.msg ? d.msg : String(d))).join('; ');
                } else if (detail && typeof detail === 'object') {
                    message = JSON.stringify(detail);
                } else {
                    const fallbackByStatus = {
                        403: 'Access denied: platform superadmin privileges required.',
                        404: 'Requested platform resource was not found.',
                        409: 'Conflict: resource already exists or cannot be updated.',
                        422: 'Validation error: please review the submitted fields.',
                        500: 'Internal server error while processing platform request.'
                    };
                    message = fallbackByStatus[res.status] || `Request failed (${res.status})`;
                }
                const err = new Error(message);
                err.status = res.status;
                err.detail = detail;
                throw err;
            }

            return parsed;
        }

        function applyShellMode(platformMode, user) {
            hidePlatformNotice();

            const sideCommercial = document.getElementById('sidebar-commercial-nav');
            const sidePlatform = document.getElementById('sidebar-platform-nav');
            const topbarCommercial = document.getElementById('topbar-commercial-actions');
            const mobileCommercial = document.getElementById('mobile-commercial-nav');
            const mobilePlatform = document.getElementById('mobile-platform-nav');
            const floatingBtn = document.getElementById('floating-executive-btn');
            const sideSubtitle = document.getElementById('sidebar-brand-subtitle');
            const topbarContext = document.getElementById('topbar-context-label');
            const headerRoleBadge = document.getElementById('header-role-badge');
            const profileRoleBadge = document.getElementById('profile-role-badge');
            const profileTitle = document.getElementById('profile-section-title');
            const profileSubtitle = document.getElementById('profile-section-subtitle');
            const profileAdminHeader = document.getElementById('profile-admin-card-header');
            const teamBtn = document.getElementById('btn-team-management');
            const auditBtn = document.getElementById('btn-audit-logs');

            sideCommercial?.classList.toggle('hidden', platformMode);
            sidePlatform?.classList.toggle('hidden', !platformMode);
            topbarCommercial?.classList.toggle('hidden', platformMode);
            mobileCommercial?.classList.toggle('hidden', platformMode);
            mobilePlatform?.classList.toggle('hidden', !platformMode);
            floatingBtn?.classList.toggle('hidden', platformMode);

            if (platformMode) {
                const platformName = (user && user.tenant_name) ? user.tenant_name : 'NURA Platform';
                if (sideSubtitle) sideSubtitle.innerText = platformName;
                if (topbarContext) topbarContext.innerText = `${platformName} /`;
                if (headerRoleBadge) {
                    headerRoleBadge.innerText = 'SUPERADMIN';
                    headerRoleBadge.className = 'hidden sm:inline-flex bg-indigo-50 text-indigo-700 border border-indigo-200 text-[9px] font-bold px-2 py-0.5 rounded-full uppercase shrink-0';
                }
                if (profileRoleBadge) {
                    profileRoleBadge.innerText = 'SUPERADMIN';
                    profileRoleBadge.className = 'bg-indigo-50 text-indigo-700 border border-indigo-200/80 text-[10px] font-semibold px-2.5 py-1 rounded-full shrink-0';
                }
                if (profileTitle) profileTitle.innerText = (NuraI18n.currentLang === 'es') ? 'Cuenta y Seguridad' : 'Account & Security';
                if (profileSubtitle) profileSubtitle.innerText = (NuraI18n.currentLang === 'es') ? 'Administra tu información personal, idioma y contraseña de acceso' : 'Manage your personal details, language preferences, and account password';
                if (profileAdminHeader) profileAdminHeader.innerText = (NuraI18n.currentLang === 'es') ? 'Cuenta de Plataforma y Seguridad' : 'Platform Account & Security';
                teamBtn?.classList.add('hidden');
                auditBtn?.classList.add('hidden');
                document.getElementById('privacy-btn')?.classList.add('hidden', 'module-hidden');
                document.getElementById('tenant-branding-card')?.classList.add('hidden');
                if (typeof syncTenantBrandingUI === 'function') {
                    syncTenantBrandingUI(user, true);
                }
            } else {
                const orgName = (user && user.tenant_name) ? user.tenant_name : '';
                const hasLending = (typeof hasModule === 'function') ? hasModule('LENDING', user) : false;
                const hasBroker = (typeof hasModule === 'function') ? hasModule('BROKER', user) : false;
                const hasCommerce = (typeof hasModule === 'function') ? hasModule('COMMERCE', user) : false;
                const isEs = (typeof NuraI18n !== 'undefined' && NuraI18n.currentLang === 'es');

                if (sideSubtitle) {
                    const defaultSub = (hasLending && hasBroker)
                        ? (isEs ? 'Crédito y Broker' : 'Credit & Broker Ops')
                        : (hasLending
                            ? (isEs ? 'Operaciones de Crédito' : 'Credit Operations')
                            : (hasBroker
                                ? (isEs ? 'Broker de Crédito' : 'Credit Broker')
                                : (hasCommerce
                                    ? (isEs ? 'NURA Comercial' : 'NURA Commerce')
                                    : (isEs ? 'Espacio CRM' : 'CRM Workspace'))));
                    sideSubtitle.innerText = orgName || defaultSub;
                }
                if (topbarContext) topbarContext.innerText = orgName ? `${orgName} /` : 'NURA CRM /';
                if (headerRoleBadge) {
                    headerRoleBadge.innerText = user ? user.role : 'TEAM';
                    headerRoleBadge.className = 'hidden sm:inline-flex bg-blue-50 text-blue-700 border border-blue-200 text-[9px] font-bold px-2 py-0.5 rounded-full uppercase shrink-0';
                }
                if (profileRoleBadge) {
                    profileRoleBadge.innerText = user ? user.role : 'Active';
                    profileRoleBadge.className = 'bg-emerald-50 text-emerald-700 border border-emerald-200/60 text-[10px] font-semibold px-2.5 py-1 rounded-full shrink-0';
                }
                if (profileTitle) profileTitle.innerText = t('profile.title');
                if (profileSubtitle) profileSubtitle.innerText = t('profile.subtitle');
                if (profileAdminHeader) profileAdminHeader.innerText = t('profile.admin_header');

                const isOwnerAdmin = Boolean(user && user.role === 'OWNER_ADMIN');
                teamBtn?.classList.toggle('hidden', !isOwnerAdmin);
                auditBtn?.classList.toggle('hidden', !isOwnerAdmin);
                const brandingCard = document.getElementById('tenant-branding-card');
                if (brandingCard) brandingCard.classList.toggle('hidden', !isOwnerAdmin);
                if (typeof syncTenantBrandingUI === 'function') {
                    syncTenantBrandingUI(user, false);
                }

                // Toggle Lending-only UI across sidebar, topbar, mobile nav, dashboard, and customer profile
                document.querySelectorAll('.lending-only-ui').forEach(el => {
                    el.classList.toggle('module-hidden', !hasLending);
                    if (!el.hasAttribute('data-responsive-display')) {
                        el.classList.toggle('hidden', !hasLending);
                    }
                });
                // Toggle Broker-only UI across sidebar, topbar, mobile nav, dashboard, customer profile, and broker workspace
                document.querySelectorAll('.broker-only-ui').forEach(el => {
                    el.classList.toggle('module-hidden', !hasBroker);
                    if (!el.hasAttribute('data-responsive-display')) {
                        el.classList.toggle('hidden', !hasBroker);
                    }
                });
                // Toggle Commerce-only UI across sidebar and commerce workspace
                document.querySelectorAll('.commerce-only-ui').forEach(el => {
                    el.classList.toggle('module-hidden', !hasCommerce);
                    if (!el.hasAttribute('data-responsive-display')) {
                        el.classList.toggle('hidden', !hasCommerce);
                    }
                });

                // A1: Hide strictly credit/KYC UI (CURP, KYC columns/badges, credit product/amount filters)
                // whenever tenant has neither LENDING nor BROKER active.
                const hasCreditVertical = Boolean(hasLending || hasBroker);
                document.querySelectorAll('.credit-vertical-only').forEach(el => {
                    el.classList.toggle('module-hidden', !hasCreditVertical);
                    el.classList.toggle('hidden', !hasCreditVertical);
                });
                document.querySelectorAll('[data-credit-only-stage="true"], [data-credit-only-opt="true"]').forEach(opt => {
                    opt.hidden = !hasCreditVertical;
                    opt.disabled = !hasCreditVertical;
                });
                const leadsFilterBar = document.getElementById('leads-filter-bar');
                const leadSearchWrap = document.getElementById('lead-search-wrap');
                if (leadsFilterBar && leadSearchWrap) {
                    leadsFilterBar.classList.toggle('sm:grid-cols-4', hasCreditVertical);
                    leadsFilterBar.classList.toggle('sm:grid-cols-3', !hasCreditVertical);
                }
                const lsOptQualified = document.getElementById('ls-opt-qualified');
                if (lsOptQualified) {
                    if (hasLending) {
                        lsOptQualified.textContent = isEs ? 'Calificado (Requiere Monto > $0)' : 'QUALIFIED (Requires Amount > $0)';
                    } else {
                        lsOptQualified.textContent = isEs ? 'Calificado' : 'Qualified';
                    }
                }
                const custDirSubtitle = document.getElementById('cust-dir-subtitle');
                if (custDirSubtitle) {
                    if (!hasCreditVertical) {
                        custDirSubtitle.innerHTML = isEs
                            ? 'Clientes registrados (Personas Físicas y Morales) con identificadores únicos <code>CUST-XXXXX</code>'
                            : 'Registered customers (Individuals &amp; Businesses) with unique <code>CUST-XXXXX</code> identifiers';
                    } else {
                        custDirSubtitle.innerHTML = isEs
                            ? 'Acreditados registrados (Personas Físicas y Morales) con identificadores únicos <code>CUST-XXXXX</code>'
                            : 'Registered borrowers (Individuals &amp; Businesses) with unique <code>CUST-XXXXX</code> identifiers';
                    }
                }
                const custOptActive = document.getElementById('cust-opt-active');
                if (custOptActive) {
                    if (!hasCreditVertical) {
                        custOptActive.textContent = isEs ? 'Cliente Activo' : 'Active Customer';
                    } else {
                        custOptActive.textContent = isEs ? 'Acreditado Activo' : 'Active Borrower';
                    }
                }
                const custDocsTab = document.getElementById('ctab-btn-documents');
                if (custDocsTab) {
                    if (!hasCreditVertical) {
                        custDocsTab.innerText = isEs ? 'Documentos' : 'Documents';
                    } else {
                        custDocsTab.innerText = isEs ? 'E. Documentos (KYC)' : 'E. Documents (KYC)';
                    }
                }

                // B2: Mobile bottom nav adapted for COMMERCE daily flow (Panel, Tu Día, Cotizaciones, Prospectos, Menú)
                // while keeping LENDING-only / CORE-only / BROKER bottom nav 100% intact.
                const mobBtnHomeLabel = document.getElementById('mob-nav-home-label');
                const mobBtnDaily = document.getElementById('btn-daily-queue');
                const mobBtnComm = document.getElementById('btn-commerce');
                const mobBtnCust = document.getElementById('btn-customers');
                const mobBtnIa = document.getElementById('btn-ia');
                if (mobBtnDaily) {
                    mobBtnDaily.classList.toggle('hidden', !hasCommerce);
                    mobBtnDaily.classList.toggle('module-hidden', !hasCommerce);
                }
                if (mobBtnComm) {
                    mobBtnComm.classList.toggle('hidden', !hasCommerce);
                    mobBtnComm.classList.toggle('module-hidden', !hasCommerce);
                }
                if (mobBtnCust) {
                    mobBtnCust.classList.toggle('hidden', hasCommerce);
                    mobBtnCust.classList.toggle('module-hidden', hasCommerce);
                }
                if (mobBtnIa) {
                    mobBtnIa.classList.toggle('hidden', hasCommerce);
                    mobBtnIa.classList.toggle('module-hidden', hasCommerce);
                }
                if (mobBtnHomeLabel) {
                    mobBtnHomeLabel.innerText = hasCommerce
                        ? (isEs ? 'Inicio' : 'Home')
                        : (isEs ? 'Panel Principal' : 'Dashboard');
                }
                const isHybridCommerceLending = Boolean(hasCommerce && hasLending);
                const _setLabelText = (id, text) => {
                    const el = document.getElementById(id);
                    if (el && typeof text === 'string') el.innerText = text;
                };

                const privacyBtn = document.getElementById('privacy-btn');
                if (privacyBtn) {
                    const showPrivacy = Boolean(hasLending || hasBroker || hasCommerce);
                    privacyBtn.classList.toggle('module-hidden', !showPrivacy);
                    privacyBtn.classList.toggle('hidden', !showPrivacy);
                }
                const coreFunnelCard = document.getElementById('dash-core-funnel-card');
                if (coreFunnelCard) {
                    coreFunnelCard.classList.toggle('lg:col-span-5', hasLending);
                    coreFunnelCard.classList.toggle('lg:col-span-12', !hasLending);
                }
                const coreFunnelHeading = document.getElementById('dash-core-funnel-heading');
                if (coreFunnelHeading) {
                    if (hasLending && !hasCommerce) {
                        coreFunnelHeading.innerText = isEs ? 'EMBUDO DE CLIENTES Y ORIGINACIÓN' : 'Customers & Origination Funnel';
                    } else {
                        coreFunnelHeading.innerText = t('hybrid.dash.funnel_title');
                    }
                }

                // Softened commercial labels ONLY in hybrid COMMERCE + LENDING mode; pure LENDING keeps banking language
                _setLabelText(
                    'dash-lending-section-heading',
                    isHybridCommerceLending
                        ? t('hybrid.dash.lending_section')
                        : (isEs ? 'Cartera Propia' : 'Direct Lending Portfolio')
                );
                _setLabelText('dash-lending-hybrid-title', t('hybrid.dash.lending_section'));
                _setLabelText(
                    'dash-kpi-a-title',
                    isHybridCommerceLending ? t('hybrid.dash.kpi_a.title') : t('dash.kpi_a.title')
                );
                _setLabelText(
                    'dash-kpi-c-title',
                    isHybridCommerceLending ? t('hybrid.dash.kpi_c.title') : t('dash.kpi_c.title')
                );
                _setLabelText(
                    'dash-dist-title',
                    isHybridCommerceLending ? t('hybrid.dash.dist.title') : t('dash.dist.title')
                );
                _setLabelText(
                    'side-lending-section-label',
                    isHybridCommerceLending
                        ? t('hybrid.nav.section_lending')
                        : (isEs ? 'Crédito' : 'Lending')
                );
                _setLabelText(
                    'side-btn-loans-label',
                    isHybridCommerceLending ? t('hybrid.nav.loans') : t('nav.side.loans')
                );
                _setLabelText(
                    'side-btn-simulator-label',
                    isHybridCommerceLending ? t('hybrid.nav.simulator') : t('nav.side.simulator')
                );
                _setLabelText(
                    'dash-btn-simulator',
                    isHybridCommerceLending ? t('hybrid.dash.open_simulator') : t('dash.open_simulator')
                );

                const canQuote = ['OWNER_ADMIN', 'SALES_AGENT', 'CREDIT_ADVISOR'].includes(user?.role);
                document.getElementById('dash-new-quote')?.classList.toggle('module-hidden', !hasCommerce || !canQuote);
                _setLabelText('dash-new-quote', isEs ? '+ Nueva cotización' : '+ New quote');
                document.getElementById('dash-btn-simulator')?.classList.toggle('module-hidden', hasCommerce || !hasLending);

                // Visual priority: in hybrid COMMERCE + LENDING, place Resumen Comercial right below Citas de Hoy
                const tabHomeEl = document.getElementById('tab-home');
                const commSection = document.getElementById('dash-commerce-section');
                const todayCard = document.getElementById('dash-today-appointments-card');
                const coreLendingGrid = document.getElementById('dash-core-lending-grid');
                if (tabHomeEl && commSection) {
                    if (isHybridCommerceLending && todayCard && todayCard.parentNode === tabHomeEl) {
                        todayCard.insertAdjacentElement('afterend', commSection);
                    } else if (coreLendingGrid && coreLendingGrid.parentNode === tabHomeEl) {
                        coreLendingGrid.insertAdjacentElement('afterend', commSection);
                    }
                }

                if (typeof syncHybridLendingSectionUI === 'function') {
                    syncHybridLendingSectionUI(isHybridCommerceLending, hasLending);
                }
                if (typeof syncSimulatorForProfileMode === 'function') {
                    syncSimulatorForProfileMode(isHybridCommerceLending);
                }
                if (typeof syncLoansViewCopyForMode === 'function') {
                    syncLoansViewCopyForMode(isHybridCommerceLending);
                }

                const dashTitle = document.getElementById('dash-main-title');
                const dashSubtitle = document.getElementById('dash-main-subtitle');
                if (dashSubtitle) dashSubtitle.classList.toggle('hidden', hasCommerce);
                if (dashTitle) {
                    if (isHybridCommerceLending) {
                        dashTitle.innerText = t('hybrid.dash.title');
                    } else if (hasLending && hasBroker) {
                        dashTitle.innerText = isEs ? 'Panel Ejecutivo de Crédito y Broker' : 'Executive Credit & Broker Dashboard';
                    } else if (hasLending) {
                        dashTitle.innerText = isEs ? 'Panel Ejecutivo de Crédito' : 'Executive Credit Dashboard';
                    } else if (hasBroker) {
                        dashTitle.innerText = isEs ? 'Panel Ejecutivo de Broker' : 'Executive Broker Dashboard';
                    } else if (hasCommerce) {
                        dashTitle.innerText = t('hybrid.dash.title');
                    } else {
                        dashTitle.innerText = isEs ? 'Panel Ejecutivo CRM' : 'Executive CRM Dashboard';
                    }
                }
                if (dashSubtitle) {
                    if (isHybridCommerceLending) {
                        dashSubtitle.innerText = t('hybrid.dash.subtitle');
                    } else if (hasLending && hasBroker) {
                        dashSubtitle.innerText = isEs
                            ? 'Cartera propia, intermediación multi-financiera, comisiones y embudo comercial en tiempo real'
                            : 'Portfolio accounting, multi-lender brokerage pipeline, commissions, and CRM origination in real time';
                    } else if (hasLending) {
                        dashSubtitle.innerText = isEs
                            ? 'Indicadores contables de cartera en tiempo real, cobranza y embudo de originación'
                            : 'Real-time portfolio accounting indicators, collections tracking, and origination pipeline';
                    } else if (hasBroker) {
                        dashSubtitle.innerText = isEs
                            ? 'Expedientes de intermediación, ofertas de financieras, volumen fondeado y comisiones en tiempo real'
                            : 'Credit brokerage cases, multi-lender offers, funded volume, and commissions in real time';
                    } else if (hasCommerce) {
                        dashSubtitle.innerText = isEs
                            ? 'Cotizaciones abiertas, cierres del mes, prospectos, clientes y seguimiento diario en tiempo real'
                            : 'Open quotes, monthly wins, prospects, customers, and daily commercial follow-up in real time';
                    } else {
                        dashSubtitle.innerText = isEs
                            ? 'Resumen en tiempo real de prospectos, clientes, lista de llamadas y actividad reciente'
                            : 'Real-time leads pipeline, customers directory, call list queue, and recent CRM activity';
                    }
                }
            }
        }

        // =========================================================================
        // TENANT BRANDING (WHITE-LABEL LOGO + BUSINESS CONTACT) — CORE
        // =========================================================================
        let tenantBrandingDraftLogo = null;
        let tenantBrandingDraftInitialized = false;

        function resetTenantBrandingDraft() {
            tenantBrandingDraftLogo = null;
            tenantBrandingDraftInitialized = false;
            const fileEl = document.getElementById('tb-logo-file-input');
            if (fileEl) fileEl.value = '';
            document.getElementById('tb-error')?.classList.add('hidden');
        }

        function _renderTenantBrandingPreview(logoDataUrl) {
            const imgEl = document.getElementById('tb-logo-preview-img');
            const emptyEl = document.getElementById('tb-logo-preview-empty');
            const removeBtn = document.getElementById('tb-remove-logo-btn');
            const hasLogo = Boolean(logoDataUrl && String(logoDataUrl).startsWith('data:image/'));
            if (imgEl) {
                imgEl.src = hasLogo ? logoDataUrl : '';
                imgEl.classList.toggle('hidden', !hasLogo);
            }
            if (emptyEl) emptyEl.classList.toggle('hidden', hasLogo);
            if (removeBtn) removeBtn.classList.toggle('hidden', !hasLogo);
        }

        function syncTenantBrandingUI(userObj = null, platformMode = false) {
            const user = userObj !== null ? userObj : (typeof currentUser !== 'undefined' ? currentUser : null);
            const hasLogo = Boolean(!platformMode && user && user.logo_data_url && String(user.logo_data_url).startsWith('data:image/'));
            const logoUrl = hasLogo ? String(user.logo_data_url) : '';
            const tenantName = (!platformMode && user && user.tenant_name) ? String(user.tenant_name) : 'NURA CRM';
            const bizPhone = (!platformMode && user && user.business_phone) ? String(user.business_phone).trim() : '';
            const bizAddress = (!platformMode && user && user.business_address) ? String(user.business_address).trim() : '';

            // 1. Left Sidebar Logo
            const sideWrap = document.getElementById('sidebar-brand-logo-wrap');
            const sideSvg = document.getElementById('sidebar-brand-default-svg');
            const sideImg = document.getElementById('sidebar-brand-logo-img');
            if (sideSvg) sideSvg.classList.toggle('hidden', hasLogo);
            if (sideImg) {
                sideImg.src = logoUrl;
                sideImg.alt = tenantName;
                sideImg.classList.toggle('hidden', !hasLogo);
            }
            if (sideWrap) {
                sideWrap.classList.toggle('bg-white/95', hasLogo);
                sideWrap.classList.toggle('bg-slate-800', !hasLogo);
            }

            // 2. Profile Branding Form (populate once on session load / save)
            if (!platformMode && user && !tenantBrandingDraftInitialized) {
                tenantBrandingDraftLogo = hasLogo ? logoUrl : null;
                tenantBrandingDraftInitialized = true;
                _renderTenantBrandingPreview(tenantBrandingDraftLogo);
                const phoneInput = document.getElementById('tb-business-phone');
                const addrInput = document.getElementById('tb-business-address');
                if (phoneInput) phoneInput.value = bizPhone;
                if (addrInput) addrInput.value = bizAddress;
            } else if (!user) {
                _renderTenantBrandingPreview(null);
            }

            // 3. White-label Print Headers (Simulator & Global Print Container)
            const contactParts = [];
            const formattedBizPhone = bizPhone
                ? ((typeof formatPhoneDisplay === 'function' ? formatPhoneDisplay(bizPhone) : bizPhone) || bizPhone)
                : '';
            if (formattedBizPhone) contactParts.push(`Tel: ${formattedBizPhone}`);
            if (bizAddress) contactParts.push(bizAddress);
            const contactLine = contactParts.join(' · ');

            const simLogo = document.getElementById('print-sim-logo');
            const simTenant = document.getElementById('print-sim-tenant-name');
            const simContact = document.getElementById('print-sim-contact');
            if (simLogo) {
                simLogo.src = logoUrl;
                simLogo.alt = tenantName;
                simLogo.classList.toggle('hidden', !hasLogo);
            }
            if (simTenant) simTenant.innerText = tenantName;
            if (simContact) {
                simContact.innerText = contactLine;
                simContact.classList.toggle('hidden', !contactLine);
            }

            const globLogo = document.getElementById('print-global-logo');
            const globTenant = document.getElementById('print-global-tenant-name');
            const globContact = document.getElementById('print-global-contact');
            if (globLogo) {
                globLogo.src = logoUrl;
                globLogo.alt = tenantName;
                globLogo.classList.toggle('hidden', !hasLogo);
            }
            if (globTenant) globTenant.innerText = tenantName;
            if (globContact) {
                globContact.innerText = contactLine;
                globContact.classList.toggle('hidden', !contactLine);
            }
        }

        function _compressTenantLogoFile(file) {
            return new Promise((resolve, reject) => {
                const allowedTypes = ['image/png', 'image/jpeg', 'image/webp', 'image/svg+xml'];
                if (!file || !allowedTypes.includes(file.type)) {
                    reject(new Error('Formato no permitido. Usa PNG, JPG, WebP o SVG.'));
                    return;
                }
                const MAX_CLIENT_BYTES = 200 * 1024; // < 200 KB target

                const reader = new FileReader();
                reader.onerror = () => reject(new Error('No se pudo leer el archivo de imagen.'));

                if (file.type === 'image/svg+xml') {
                    reader.onload = () => {
                        const dataUrl = String(reader.result || '');
                        if (!dataUrl.startsWith('data:image/svg+xml;base64,')) {
                            reject(new Error('Archivo SVG inválido.'));
                            return;
                        }
                        if (new Blob([dataUrl]).size > MAX_CLIENT_BYTES) {
                            reject(new Error('El archivo SVG supera los 200 KB permitidos.'));
                            return;
                        }
                        resolve(dataUrl);
                    };
                    reader.readAsDataURL(file);
                    return;
                }

                reader.onload = () => {
                    const img = new Image();
                    img.onerror = () => reject(new Error('La imagen seleccionada está dañada o no es válida.'));
                    img.onload = () => {
                        const maxWidth = 400;
                        let targetW = img.naturalWidth || img.width || 400;
                        let targetH = img.naturalHeight || img.height || 400;
                        if (targetW > maxWidth) {
                            targetH = Math.max(1, Math.round((targetH * maxWidth) / targetW));
                            targetW = maxWidth;
                        }
                        const canvas = document.createElement('canvas');
                        canvas.width = targetW;
                        canvas.height = targetH;
                        const ctx = canvas.getContext('2d');
                        ctx.imageSmoothingEnabled = true;
                        ctx.imageSmoothingQuality = 'high';
                        ctx.drawImage(img, 0, 0, targetW, targetH);

                        const candidates = file.type === 'image/png'
                            ? [
                                ['image/png', undefined],
                                ['image/webp', 0.86],
                                ['image/webp', 0.72],
                                ['image/webp', 0.56],
                                ['image/jpeg', 0.80],
                                ['image/jpeg', 0.65],
                            ]
                            : [
                                ['image/webp', 0.86],
                                ['image/jpeg', 0.84],
                                ['image/webp', 0.72],
                                ['image/jpeg', 0.70],
                                ['image/jpeg', 0.55],
                            ];

                        for (const [mime, quality] of candidates) {
                            const out = quality === undefined ? canvas.toDataURL(mime) : canvas.toDataURL(mime, quality);
                            if (out.startsWith(`data:${mime};base64,`) && new Blob([out]).size <= MAX_CLIENT_BYTES) {
                                resolve(out);
                                return;
                            }
                        }
                        reject(new Error('No se pudo comprimir el logotipo por debajo de 200 KB. Intenta con una imagen más ligera.'));
                    };
                    img.src = String(reader.result || '');
                };
                reader.readAsDataURL(file);
            });
        }

        async function handleTenantLogoFileSelect(e) {
            const input = e?.target;
            const file = input?.files?.[0];
            if (!file) return;
            const errBox = document.getElementById('tb-error');
            errBox?.classList.add('hidden');
            try {
                const compressedDataUrl = await _compressTenantLogoFile(file);
                tenantBrandingDraftLogo = compressedDataUrl;
                _renderTenantBrandingPreview(compressedDataUrl);
            } catch (err) {
                if (errBox) {
                    errBox.innerText = err.message || 'No se pudo procesar la imagen.';
                    errBox.classList.remove('hidden');
                }
            } finally {
                if (input) input.value = '';
            }
        }

        function removeTenantLogoDraft() {
            tenantBrandingDraftLogo = null;
            const fileEl = document.getElementById('tb-logo-file-input');
            if (fileEl) fileEl.value = '';
            document.getElementById('tb-error')?.classList.add('hidden');
            _renderTenantBrandingPreview(null);
        }

        async function handleTenantBrandingSubmit(e) {
            e.preventDefault();
            const errBox = document.getElementById('tb-error');
            const btn = document.getElementById('tb-submit-btn');
            errBox?.classList.add('hidden');

            const phoneVal = (document.getElementById('tb-business-phone')?.value || '').trim();
            const addrVal = (document.getElementById('tb-business-address')?.value || '').trim();

            await NuraUI.withButtonLoading(btn, 'Guardando...', async () => {
                try {
                    const res = await fetch('/api/tenant/branding', {
                        method: 'PATCH',
                        headers: {
                            'Content-Type': 'application/json',
                            'X-CSRF-Token': typeof getCookie === 'function' ? getCookie('csrf_token') : '',
                        },
                        body: JSON.stringify({
                            logo_data_url: tenantBrandingDraftLogo,
                            business_phone: phoneVal || null,
                            business_address: addrVal || null,
                        }),
                    });
                    const data = await res.json().catch(() => ({}));
                    if (!res.ok) {
                        throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo guardar la identidad de la empresa.');
                    }
                    if (typeof currentUser !== 'undefined' && currentUser) {
                        currentUser.logo_data_url = data.logo_data_url || null;
                        currentUser.business_phone = data.business_phone || null;
                        currentUser.business_address = data.business_address || null;
                    }
                    tenantBrandingDraftLogo = data.logo_data_url || null;
                    tenantBrandingDraftInitialized = true;
                    _renderTenantBrandingPreview(tenantBrandingDraftLogo);
                    syncTenantBrandingUI(currentUser, false);
                    NuraUI.toast('Identidad de la empresa guardada', { type: 'success' });
                } catch (err) {
                    if (errBox) {
                        errBox.innerText = err.message || 'Error al guardar la identidad.';
                        errBox.classList.remove('hidden');
                    }
                }
            });
        }

        // Platform Console State (no credentials are ever stored in global state)
        const PLATFORM_SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
        let platformTenantsCache = [];
        let platformAuditLogsCache = [];
        let platformModulesCatalogCache = [];
        let platformSelectedTenant = null;
        let platformPendingStatusTenantId = null;
        let platformSlugManuallyEdited = false;

        function resetShellMode() {
            hidePlatformNotice();
            if (typeof resetTenantBrandingDraft === 'function') {
                resetTenantBrandingDraft();
            }
            if (typeof syncTenantBrandingUI === 'function') {
                syncTenantBrandingUI(null, false);
            }
            if (typeof resetHybridLendingSectionState === 'function') {
                resetHybridLendingSectionState();
            }
            if (typeof resetSimulatorProfileState === 'function') {
                resetSimulatorProfileState();
            }
            platformTenantsCache = [];
            platformAuditLogsCache = [];
            platformModulesCatalogCache = [];
            platformSelectedTenant = null;
            platformPendingStatusTenantId = null;
            platformSlugManuallyEdited = false;
            closePlatformCreateOrgModal();
            closePlatformOrgDetailModal();
            closePlatformStatusConfirmModal();

            const auditEventEl = document.getElementById('plat-audit-event-type');
            const auditResEl = document.getElementById('plat-audit-resource-id');
            const auditLimitEl = document.getElementById('plat-audit-limit');
            const auditTbody = document.getElementById('plat-audit-tbody');
            const auditCountLabel = document.getElementById('plat-audit-count-label');
            if (auditEventEl) auditEventEl.value = '';
            if (auditResEl) auditResEl.value = '';
            if (auditLimitEl) auditLimitEl.value = '50';
            if (auditTbody) auditTbody.innerHTML = NuraUI.tableSkeleton(7, 4);
            if (auditCountLabel) auditCountLabel.innerText = 'Loading...';

            document.getElementById('sidebar-platform-nav')?.classList.add('hidden');
            document.getElementById('mobile-platform-nav')?.classList.add('hidden');
            document.getElementById('sidebar-commercial-nav')?.classList.remove('hidden');
            document.getElementById('topbar-commercial-actions')?.classList.remove('hidden');
            document.getElementById('mobile-commercial-nav')?.classList.remove('hidden');
            document.getElementById('floating-executive-btn')?.classList.remove('hidden');
            document.getElementById('btn-team-management')?.classList.add('hidden');
            document.getElementById('btn-audit-logs')?.classList.add('hidden');

            const sideSubtitle = document.getElementById('sidebar-brand-subtitle');
            const topbarContext = document.getElementById('topbar-context-label');
            const headerRoleBadge = document.getElementById('header-role-badge');
            const profileRoleBadge = document.getElementById('profile-role-badge');
            if (sideSubtitle) sideSubtitle.innerText = 'Credit Operations';
            if (topbarContext) topbarContext.innerText = 'NURA CRM /';
            if (headerRoleBadge) {
                headerRoleBadge.innerText = 'TEAM';
                headerRoleBadge.className = 'bg-blue-50 text-blue-700 border border-blue-200 text-[9px] font-bold px-2 py-0.5 rounded-full uppercase';
            }
            if (profileRoleBadge) {
                profileRoleBadge.innerText = 'Active';
                profileRoleBadge.className = 'bg-emerald-50 text-emerald-700 border border-emerald-200/60 text-[10px] font-semibold px-2.5 py-1 rounded-full shrink-0';
            }

            document.querySelectorAll('.lending-only-ui').forEach(el => {
                el.classList.remove('module-hidden');
                if (!el.hasAttribute('data-responsive-display')) {
                    el.classList.remove('hidden');
                }
            });
            document.querySelectorAll('.broker-only-ui').forEach(el => {
                el.classList.remove('module-hidden');
                if (!el.hasAttribute('data-responsive-display')) {
                    el.classList.remove('hidden');
                }
            });
            document.getElementById('privacy-btn')?.classList.remove('module-hidden', 'hidden');
            if (typeof resetBrokerWorkspaceState === 'function') {
                resetBrokerWorkspaceState();
            }
            document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
            document.querySelectorAll('.nav-item').forEach(el => el.classList.remove('active'));
            document.querySelectorAll('.side-nav-item').forEach(el => el.classList.remove('active'));
        }

        /* =========================================================================
           2B. PLATFORM CONSOLE — ORGANIZATIONS, ONBOARDING, DETAIL & STATUS TOGGLE
           ========================================================================= */
        function generateSlugFromOrgName(rawName) {
            return String(rawName || '')
                .normalize('NFKD')
                .replace(/[\u0300-\u036f]/g, '')
                .toLowerCase()
                .replace(/[^a-z0-9]+/g, '-')
                .replace(/^-+|-+$/g, '')
                .replace(/-{2,}/g, '-')
                .slice(0, 80);
        }

        function updatePlatformOrgsKPIs(tenants) {
            const list = Array.isArray(tenants) ? tenants : [];
            const total = list.length;
            const active = list.filter(item => Boolean(item.is_active)).length;
            const suspended = total - active;
            const totalUsers = list.reduce((acc, item) => acc + (Number(item.users_count) || 0), 0);

            const elTotal = document.getElementById('plat-kpi-total');
            const elActive = document.getElementById('plat-kpi-active');
            const elSuspended = document.getElementById('plat-kpi-suspended');
            const elUsers = document.getElementById('plat-kpi-users');
            if (elTotal) elTotal.innerText = String(total);
            if (elActive) elActive.innerText = String(active);
            if (elSuspended) elSuspended.innerText = String(suspended);
            if (elUsers) elUsers.innerText = String(totalUsers);
        }

        function renderPlatformOrganizations() {
            const tbody = document.getElementById('plat-orgs-tbody');
            const countLabel = document.getElementById('plat-orgs-count-label');
            if (!tbody) return;

            const search = (document.getElementById('plat-orgs-search')?.value || '').trim().toLowerCase();
            const statusFilter = document.getElementById('plat-orgs-status-filter')?.value || 'ALL';

            const filtered = platformTenantsCache.filter(item => {
                if (statusFilter === 'ACTIVE' && !item.is_active) return false;
                if (statusFilter === 'SUSPENDED' && item.is_active) return false;
                if (search) {
                    const haystack = `${item.name || ''} ${item.legal_name || ''} ${item.slug || ''}`.toLowerCase();
                    if (!haystack.includes(search)) return false;
                }
                return true;
            });

            if (countLabel) {
                countLabel.innerText = `Showing ${filtered.length} of ${platformTenantsCache.length} organizations`;
            }

            if (filtered.length === 0) {
                tbody.innerHTML = NuraUI.tableEmptyState(6, 'No organizations found', {
                    subtitle: 'Adjust the search or status filter, or onboard a new organization.',
                    icon: 'briefcase'
                });
                return;
            }

            tbody.innerHTML = filtered.map(item => {
                const tenantId = Number(item.id);
                const isPlatformTenant = (item.slug === 'platform');
                const isActive = Boolean(item.is_active);
                const usersCount = Number(item.users_count) || 0;
                const customersCount = Number(item.customers_count) || 0;
                const loansCount = Number(item.loans_count) || 0;

                const statusBadge = isActive
                    ? '<span class="text-[10px] font-bold px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">Active</span>'
                    : '<span class="text-[10px] font-bold px-2.5 py-0.5 rounded-full bg-red-50 text-red-700 border border-red-200">Suspended</span>';

                const systemBadge = isPlatformTenant
                    ? '<span class="text-[9px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">System</span>'
                    : '';

                const statusActionHtml = isPlatformTenant
                    ? '<span class="text-[10px] font-semibold text-slate-400 px-2 py-1">Protected</span>'
                    : (isActive
                        ? `<button type="button" onclick="openPlatformStatusConfirmModal(${tenantId})" class="py-1.5 px-2.5 rounded-lg bg-red-50 hover:bg-red-100 text-red-700 border border-red-200 text-[11px] font-bold transition">Suspend</button>`
                        : `<button type="button" onclick="openPlatformStatusConfirmModal(${tenantId})" class="py-1.5 px-2.5 rounded-lg bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border border-emerald-200 text-[11px] font-bold transition">Activate</button>`
                    );

                const legalLine = item.legal_name
                    ? `<p class="text-[11px] text-slate-500 truncate max-w-[240px]">${escapeHtml(item.legal_name)}</p>`
                    : '';

                const enabledMods = Array.isArray(item.enabled_modules) ? item.enabled_modules : [];
                const modBadgesHtml = (!isPlatformTenant && enabledMods.length > 0)
                    ? `<div class="flex items-center gap-1 flex-wrap mt-1">${enabledMods.map(code => {
                        const cls = code === 'LENDING'
                            ? 'bg-blue-50 text-blue-700 border-blue-200'
                            : (code === 'BROKER'
                                ? 'bg-indigo-50 text-indigo-700 border-indigo-200'
                                : 'bg-slate-100 text-slate-600 border-slate-200');
                        return `<span class="text-[11px] font-extrabold uppercase tracking-wider px-1.5 py-0.5 rounded border ${cls}">${escapeHtml(code)}</span>`;
                    }).join('')}</div>`
                    : '';

                return `
                    <tr class="hover:bg-slate-50/80 transition">
                        <td class="py-3.5 px-4">
                            <p class="font-bold text-slate-900">${escapeHtml(item.name)}</p>
                            ${legalLine}
                            ${modBadgesHtml}
                        </td>
                        <td class="py-3.5 px-4">
                            <div class="flex items-center gap-1.5 flex-wrap">
                                <span class="font-mono text-[11px] font-semibold px-2 py-0.5 rounded-lg bg-slate-100 text-slate-700 border border-slate-200">${escapeHtml(item.slug)}</span>
                                ${systemBadge}
                            </div>
                        </td>
                        <td class="py-3.5 px-4">${statusBadge}</td>
                        <td class="py-3.5 px-4">
                            <div class="flex items-center gap-1.5 flex-wrap text-[11px] text-slate-600">
                                <span class="px-2 py-0.5 rounded-lg bg-slate-100 font-semibold">${usersCount} users</span>
                                <span class="px-2 py-0.5 rounded-lg bg-slate-100 font-semibold">${customersCount} customers</span>
                                <span class="px-2 py-0.5 rounded-lg bg-slate-100 font-semibold">${loansCount} loans</span>
                            </div>
                        </td>
                        <td class="py-3.5 px-4 text-[11px] text-slate-500 whitespace-nowrap">${escapeHtml(formatDateTimeShort(item.created_at))}</td>
                        <td class="py-3.5 px-4 text-right whitespace-nowrap">
                            <div class="inline-flex items-center gap-1.5">
                                <button type="button" onclick="openPlatformOrgDetailModal(${tenantId})" class="nura-table-action">View / Edit</button>
                                ${statusActionHtml}
                            </div>
                        </td>
                    </tr>
                `;
            }).join('');
        }

        async function loadPlatformOrganizations() {
            if (!isPlatformSuperadmin(currentUser)) return;
            const tbody = document.getElementById('plat-orgs-tbody');
            const countLabel = document.getElementById('plat-orgs-count-label');
            const refreshBtn = document.getElementById('btn-platform-refresh-orgs');

            if (tbody && platformTenantsCache.length === 0) {
                tbody.innerHTML = NuraUI.tableSkeleton(6, 4);
            }
            if (countLabel) countLabel.innerText = 'Loading...';
            if (refreshBtn) refreshBtn.disabled = true;

            try {
                const data = await platformFetch('/api/platform/tenants');
                platformTenantsCache = Array.isArray(data) ? data : [];
                updatePlatformOrgsKPIs(platformTenantsCache);
                renderPlatformOrganizations();
            } catch (err) {
                if (err.status !== 401) {
                    showPlatformNotice('error', err.message || 'Could not load organizations.');
                    if (tbody) {
                        tbody.innerHTML = `
                            <tr>
                                <td colspan="6" class="py-10 px-4 text-center space-y-2">
                                    <p class="text-xs font-bold text-red-700">Failed to load organizations</p>
                                    <p class="text-[11px] text-slate-500">${escapeHtml(err.message || 'Unexpected error')}</p>
                                    <button type="button" onclick="loadPlatformOrganizations()" class="mt-2 py-1.5 px-3 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-[11px] font-bold">Retry</button>
                                </td>
                            </tr>
                        `;
                    }
                    if (countLabel) countLabel.innerText = 'Error loading directory';
                }
            } finally {
                if (refreshBtn) refreshBtn.disabled = false;
            }
        }

        function clearPlatformCreatePasswordFields() {
            const pwInput = document.getElementById('plat-create-owner-password');
            const confirmInput = document.getElementById('plat-create-owner-password-confirm');
            const toggleBtn = document.getElementById('plat-create-pw-toggle');
            if (pwInput) {
                pwInput.value = '';
                pwInput.type = 'password';
            }
            if (confirmInput) {
                confirmInput.value = '';
                confirmInput.type = 'password';
            }
            if (toggleBtn) toggleBtn.innerText = 'Show';
        }

        function togglePlatformPasswordVisibility(inputId, btnEl) {
            const input = document.getElementById(inputId);
            if (!input) return;
            const reveal = (input.type === 'password');
            input.type = reveal ? 'text' : 'password';
            if (btnEl) btnEl.innerText = reveal ? 'Hide' : 'Show';
        }

        function handlePlatformOrgNameInput() {
            if (platformSlugManuallyEdited) return;
            const nameVal = document.getElementById('plat-create-name')?.value || '';
            const slugInput = document.getElementById('plat-create-slug');
            if (slugInput) {
                slugInput.value = generateSlugFromOrgName(nameVal);
            }
        }

        function handlePlatformOrgSlugManualInput() {
            const slugInput = document.getElementById('plat-create-slug');
            if (!slugInput) return;
            platformSlugManuallyEdited = slugInput.value.trim().length > 0;
        }

        async function loadPlatformModulesCatalog(force = false) {
            if (!isPlatformSuperadmin(currentUser)) return [];
            if (!force && Array.isArray(platformModulesCatalogCache) && platformModulesCatalogCache.length > 0) {
                return platformModulesCatalogCache;
            }
            const data = await platformFetch('/api/platform/modules');
            platformModulesCatalogCache = Array.isArray(data) ? data : [];
            return platformModulesCatalogCache;
        }

        function sortPlatformModulesCatalog(catalog) {
            const order = { CORE: 0, LENDING: 1, BROKER: 2, COMMERCE: 3, FINANCING: 4 };
            return [...(Array.isArray(catalog) ? catalog : [])].sort((a, b) => {
                const oa = order[a.code] ?? 99;
                const ob = order[b.code] ?? 99;
                return oa !== ob ? oa - ob : String(a.code || '').localeCompare(String(b.code || ''));
            });
        }

        function renderPlatformModuleCheckboxes(containerId, prefix, enabledSet, onToggleFnName) {
            const container = document.getElementById(containerId);
            if (!container) return;
            const sorted = sortPlatformModulesCatalog(platformModulesCatalogCache);
            if (sorted.length === 0) {
                container.innerHTML = '<p class="text-[11px] text-slate-400">No modules available in catalog.</p>';
                return;
            }

            container.innerHTML = sorted.map(mod => {
                const code = String(mod.code || '').toUpperCase();
                const isMandatory = Boolean(mod.is_core_mandatory);
                const isAssignable = Boolean(mod.is_assignable) && Boolean(mod.is_active);
                const isChecked = isMandatory || enabledSet.has(code);
                const isDisabled = isMandatory || !isAssignable;
                const deps = Array.isArray(mod.dependencies) && mod.dependencies.length > 0
                    ? `<span class="text-[10px] text-slate-400 font-mono">Requires: ${escapeHtml(mod.dependencies.join(', '))}</span>`
                    : '';

                let badgeHtml = '';
                if (isMandatory) {
                    badgeHtml = '<span class="text-[9px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">Mandatory / Obligatorio</span>';
                } else if (isAssignable) {
                    badgeHtml = '<span class="text-[9px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 border border-blue-200">Available</span>';
                } else {
                    badgeHtml = '<span class="text-[9px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200">Coming Soon / Próximamente</span>';
                }

                const onchangeAttr = (!isDisabled && onToggleFnName) ? `onchange="${onToggleFnName}()"` : '';
                const rowTone = !isAssignable ? 'bg-slate-100/70 border-slate-200/70 opacity-75' : 'bg-white border-slate-200/90';

                return `
                    <label class="flex items-start gap-3 p-3 rounded-xl border ${rowTone} ${isDisabled ? 'cursor-not-allowed' : 'cursor-pointer hover:border-blue-300'} transition">
                        <input
                            type="checkbox"
                            id="${prefix}-mod-${escapeHtml(code)}"
                            data-module-code="${escapeHtml(code)}"
                            data-assignable="${isAssignable ? 'true' : 'false'}"
                            ${isChecked ? 'checked' : ''}
                            ${isDisabled ? 'disabled' : ''}
                            ${onchangeAttr}
                            class="mt-0.5 h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500 disabled:opacity-60"
                        >
                        <div class="flex-1 min-w-0">
                            <div class="flex items-center gap-2 flex-wrap">
                                <span class="font-bold text-slate-900 text-xs">${escapeHtml(mod.name || code)}</span>
                                <span class="font-mono text-[10px] font-bold text-slate-500">${escapeHtml(code)}</span>
                                ${badgeHtml}
                            </div>
                            ${mod.description ? `<p class="text-[11px] text-slate-500 mt-0.5 leading-snug">${escapeHtml(mod.description)}</p>` : ''}
                            ${deps ? `<div class="mt-1">${deps}</div>` : ''}
                        </div>
                    </label>
                `;
            }).join('');
        }

        function togglePlatformCreateLenderField() {
            const lendingCheckbox = document.getElementById('plat-create-mod-LENDING');
            const cfgBox = document.getElementById('plat-create-lending-config-box');
            const isChecked = Boolean(lendingCheckbox && lendingCheckbox.checked);
            cfgBox?.classList.toggle('hidden', !isChecked);
        }

        function togglePlatformDetailLenderField() {
            const lendingCheckbox = document.getElementById('plat-detail-mod-LENDING');
            const cfgBox = document.getElementById('plat-detail-lending-config-box');
            const lenderInput = document.getElementById('plat-detail-lending-entity-name');
            const warnEl = document.getElementById('plat-detail-lender-unconfigured-hint');
            const isChecked = Boolean(lendingCheckbox && lendingCheckbox.checked);
            cfgBox?.classList.toggle('hidden', !isChecked);
            if (warnEl) {
                const hasVal = Boolean(lenderInput && lenderInput.value.trim());
                warnEl.classList.toggle('hidden', !isChecked || hasVal);
            }
        }

        async function openPlatformCreateOrgModal() {
            if (!isPlatformSuperadmin(currentUser)) return;
            const form = document.getElementById('platform-create-org-form');
            if (form) form.reset();
            clearPlatformCreatePasswordFields();
            platformSlugManuallyEdited = false;

            const errBox = document.getElementById('plat-create-org-error');
            if (errBox) {
                errBox.innerText = '';
                errBox.classList.add('hidden');
            }
            const submitBtn = document.getElementById('plat-create-org-submit');
            if (submitBtn) {
                submitBtn.disabled = false;
                submitBtn.innerText = 'Create Organization';
            }
            const lenderInput = document.getElementById('plat-create-lending-entity-name');
            if (lenderInput) lenderInput.value = '';
            document.getElementById('plat-create-lending-config-box')?.classList.add('hidden');
            const listEl = document.getElementById('plat-create-modules-list');
            if (listEl) listEl.innerHTML = '<p class="text-[11px] text-slate-400 py-2">Loading module catalog...</p>';

            document.getElementById('platform-create-org-modal')?.classList.remove('hidden');

            try {
                await loadPlatformModulesCatalog();
                renderPlatformModuleCheckboxes('plat-create-modules-list', 'plat-create', new Set(['CORE']), 'togglePlatformCreateLenderField');
                togglePlatformCreateLenderField();
            } catch (err) {
                if (listEl) {
                    listEl.innerHTML = `<p class="text-[11px] text-red-600">${escapeHtml(err.message || 'Could not load module catalog.')}</p>`;
                }
            }
        }

        function closePlatformCreateOrgModal() {
            clearPlatformCreatePasswordFields();
            document.getElementById('platform-create-org-modal')?.classList.add('hidden');
        }

        async function handlePlatformCreateOrgSubmit(e) {
            e.preventDefault();
            if (!isPlatformSuperadmin(currentUser)) return;

            const errBox = document.getElementById('plat-create-org-error');
            const submitBtn = document.getElementById('plat-create-org-submit');
            const showErr = (msg) => {
                if (errBox) {
                    errBox.innerText = msg;
                    errBox.classList.remove('hidden');
                }
            };
            if (errBox) errBox.classList.add('hidden');

            const name = (document.getElementById('plat-create-name')?.value || '').trim();
            const legalNameRaw = (document.getElementById('plat-create-legal-name')?.value || '').trim();
            const slug = (document.getElementById('plat-create-slug')?.value || '').trim().toLowerCase();
            const ownerFullNameRaw = (document.getElementById('plat-create-owner-name')?.value || '').trim();
            const ownerEmail = (document.getElementById('plat-create-owner-email')?.value || '').trim().toLowerCase();
            const ownerPassword = document.getElementById('plat-create-owner-password')?.value || '';
            const ownerPasswordConfirm = document.getElementById('plat-create-owner-password-confirm')?.value || '';

            const slugInput = document.getElementById('plat-create-slug');
            if (slugInput) slugInput.value = slug;

            if (name.length < 2) {
                showErr('Organization name must be at least 2 characters.');
                return;
            }
            if (!PLATFORM_SLUG_RE.test(slug) || slug.length < 2) {
                showErr("Invalid slug. Use lowercase letters, numbers, and hyphens only (e.g., 'acme-credit').");
                return;
            }
            if (!ownerEmail || !ownerEmail.includes('@')) {
                showErr('Please enter a valid email address for the initial OWNER_ADMIN.');
                return;
            }
            if (ownerPassword.trim().length < 8 || ownerPassword.length > 128) {
                showErr('Initial password must be between 8 and 128 characters.');
                return;
            }
            if (ownerPassword !== ownerPasswordConfirm) {
                showErr('Password confirmation does not match.');
                return;
            }

            const selectedModules = ['CORE'];
            document.querySelectorAll('#plat-create-modules-list input[type="checkbox"][data-assignable="true"]').forEach(cb => {
                const code = cb.getAttribute('data-module-code');
                if (cb.checked && code && !selectedModules.includes(code)) {
                    selectedModules.push(code);
                }
            });
            const hasLendingSelected = selectedModules.includes('LENDING');
            const lendingEntityRaw = (document.getElementById('plat-create-lending-entity-name')?.value || '').trim();

            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.innerText = 'Creating...';
            }

            try {
                const payload = {
                    name,
                    slug,
                    legal_name: legalNameRaw || null,
                    owner_email: ownerEmail,
                    owner_password: ownerPassword,
                    owner_full_name: ownerFullNameRaw || null,
                    modules: selectedModules
                };
                if (hasLendingSelected && lendingEntityRaw) {
                    payload.lending_entity_name = lendingEntityRaw;
                }
                const created = await platformFetch('/api/platform/tenants', {
                    method: 'POST',
                    body: JSON.stringify(payload)
                });
                clearPlatformCreatePasswordFields();
                closePlatformCreateOrgModal();
                const createdSlug = created?.tenant?.slug || slug;
                const createdEmail = created?.owner_admin?.email || ownerEmail;
                const createdMods = Array.isArray(created?.enabled_modules) ? created.enabled_modules.join(', ') : selectedModules.join(', ');
                showPlatformNotice('success', `Organization "${createdSlug}" created (${createdMods}) with initial OWNER_ADMIN ${createdEmail}.`);
                await loadPlatformOrganizations();
            } catch (err) {
                if (err.status !== 401) {
                    showErr(err.message || 'Could not create organization.');
                }
            } finally {
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.innerText = 'Create Organization';
                }
            }
        }

        function switchPlatformDetailTab(tabName) {
            const isOverview = (tabName !== 'users');
            const btnOverview = document.getElementById('plat-detail-tab-btn-overview');
            const btnUsers = document.getElementById('plat-detail-tab-btn-users');
            const paneOverview = document.getElementById('plat-detail-pane-overview');
            const paneUsers = document.getElementById('plat-detail-pane-users');

            if (btnOverview) {
                btnOverview.className = isOverview
                    ? 'px-3.5 py-1.5 rounded-xl text-xs font-bold bg-slate-900 text-white transition'
                    : 'px-3.5 py-1.5 rounded-xl text-xs font-bold bg-slate-100 text-slate-600 hover:bg-slate-200 transition';
                btnOverview.setAttribute('aria-selected', isOverview ? 'true' : 'false');
            }
            if (btnUsers) {
                btnUsers.className = !isOverview
                    ? 'px-3.5 py-1.5 rounded-xl text-xs font-bold bg-slate-900 text-white transition'
                    : 'px-3.5 py-1.5 rounded-xl text-xs font-bold bg-slate-100 text-slate-600 hover:bg-slate-200 transition';
                btnUsers.setAttribute('aria-selected', !isOverview ? 'true' : 'false');
            }
            paneOverview?.classList.toggle('hidden', !isOverview);
            paneUsers?.classList.toggle('hidden', isOverview);
        }

        function renderPlatformOrgDetail(detail, users) {
            platformSelectedTenant = detail;
            const isPlatformTenant = (detail.slug === 'platform');
            const isActive = Boolean(detail.is_active);

            const titleEl = document.getElementById('plat-detail-title');
            const slugBadge = document.getElementById('plat-detail-slug-badge');
            const statusBadge = document.getElementById('plat-detail-status-badge');
            const systemBadge = document.getElementById('plat-detail-system-badge');
            const createdAtEl = document.getElementById('plat-detail-created-at');

            if (titleEl) titleEl.innerText = detail.name || 'Organization';
            if (slugBadge) slugBadge.innerText = detail.slug || '—';
            if (statusBadge) {
                statusBadge.innerText = isActive ? 'Active' : 'Suspended';
                statusBadge.className = isActive
                    ? 'text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200'
                    : 'text-[10px] font-bold px-2 py-0.5 rounded-full bg-red-50 text-red-700 border border-red-200';
            }
            systemBadge?.classList.toggle('hidden', !isPlatformTenant);
            if (createdAtEl) createdAtEl.innerText = `Created: ${formatDateTimeShort(detail.created_at)}`;

            const setVal = (id, val) => {
                const el = document.getElementById(id);
                if (el) el.innerText = String(val);
            };
            setVal('plat-detail-kpi-users', Number(detail.users_count) || 0);
            setVal('plat-detail-kpi-active-users', Number(detail.active_users_count) || 0);
            setVal('plat-detail-kpi-customers', Number(detail.customers_count) || 0);
            setVal('plat-detail-kpi-leads', Number(detail.leads_count) || 0);
            setVal('plat-detail-kpi-loans', Number(detail.loans_count) || 0);

            const slugInput = document.getElementById('plat-edit-slug-readonly');
            const nameInput = document.getElementById('plat-edit-name');
            const legalInput = document.getElementById('plat-edit-legal-name');
            if (slugInput) slugInput.value = detail.slug || '';
            if (nameInput) nameInput.value = detail.name || '';
            if (legalInput) legalInput.value = detail.legal_name || '';

            const editErr = document.getElementById('plat-edit-org-error');
            if (editErr) {
                editErr.innerText = '';
                editErr.classList.add('hidden');
            }

            // Render Modules & Entitlements section (hidden for system platform tenant)
            const modSection = document.getElementById('platform-edit-modules-section');
            const modErr = document.getElementById('plat-edit-modules-error');
            if (modErr) {
                modErr.innerText = '';
                modErr.classList.add('hidden');
            }
            if (modSection) {
                if (isPlatformTenant) {
                    modSection.classList.add('hidden');
                } else {
                    modSection.classList.remove('hidden');
                    const enabledSet = new Set(Array.isArray(detail.enabled_modules) ? detail.enabled_modules : ['CORE']);
                    renderPlatformModuleCheckboxes('plat-detail-modules-list', 'plat-detail', enabledSet, 'togglePlatformDetailLenderField');

                    const lenderInput = document.getElementById('plat-detail-lending-entity-name');
                    if (lenderInput) {
                        let storedLender = detail.lending_entity_name || '';
                        if (!storedLender && Array.isArray(detail.modules)) {
                            const lendRow = detail.modules.find(m => m.module_code === 'LENDING');
                            if (lendRow && lendRow.config_json && typeof lendRow.config_json.lending_entity_name === 'string') {
                                storedLender = lendRow.config_json.lending_entity_name;
                            }
                        }
                        lenderInput.value = storedLender;
                    }
                    togglePlatformDetailLenderField();
                }
            }

            const statusBtn = document.getElementById('plat-detail-status-action-btn');
            if (statusBtn) {
                if (isPlatformTenant) {
                    statusBtn.classList.add('hidden');
                } else {
                    statusBtn.classList.remove('hidden');
                    if (isActive) {
                        statusBtn.innerText = 'Suspend Organization';
                        statusBtn.className = 'py-2 px-3.5 rounded-xl text-xs font-bold border transition bg-red-50 hover:bg-red-100 text-red-700 border-red-200';
                    } else {
                        statusBtn.innerText = 'Activate Organization';
                        statusBtn.className = 'py-2 px-3.5 rounded-xl text-xs font-bold border transition bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border-emerald-200';
                    }
                }
            }

            const userList = Array.isArray(users) ? users : [];
            const tabCount = document.getElementById('plat-detail-users-tab-count');
            if (tabCount) tabCount.innerText = `(${userList.length})`;

            const usersTbody = document.getElementById('plat-detail-users-tbody');
            if (usersTbody) {
                if (userList.length === 0) {
                    usersTbody.innerHTML = NuraUI.tableEmptyState(4, 'No users registered in this organization.', { icon: 'users' });
                } else {
                    usersTbody.innerHTML = userList.map(u => {
                        const uActive = Boolean(u.is_active);
                        const uStatus = uActive
                            ? '<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">Active</span>'
                            : '<span class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-red-50 text-red-700 border border-red-200">Inactive</span>';
                        return `
                            <tr class="hover:bg-slate-50/70">
                                <td class="py-2.5 px-3.5">
                                    <p class="font-bold text-slate-900">${escapeHtml(u.full_name || '—')}</p>
                                    <p class="text-[11px] text-slate-500">${escapeHtml(u.email)}</p>
                                </td>
                                <td class="py-2.5 px-3.5">
                                    <span class="font-mono text-[10px] font-bold px-2 py-0.5 rounded-lg bg-slate-100 text-slate-700 border border-slate-200">${escapeHtml(u.role)}</span>
                                </td>
                                <td class="py-2.5 px-3.5">${uStatus}</td>
                                <td class="py-2.5 px-3.5 text-[11px] text-slate-500 whitespace-nowrap">${escapeHtml(formatDateTimeShort(u.created_at))}</td>
                            </tr>
                        `;
                    }).join('');
                }
            }
        }

        async function openPlatformOrgDetailModal(tenantId) {
            if (!isPlatformSuperadmin(currentUser)) return;
            const idNum = Number(tenantId);
            if (!Number.isFinite(idNum) || idNum <= 0) return;

            const modal = document.getElementById('platform-org-detail-modal');
            const loadingEl = document.getElementById('plat-detail-loading');
            const errEl = document.getElementById('plat-detail-error');
            const bodyEl = document.getElementById('plat-detail-body');

            switchPlatformDetailTab('overview');
            if (errEl) {
                errEl.innerText = '';
                errEl.classList.add('hidden');
            }
            loadingEl?.classList.remove('hidden');
            bodyEl?.classList.add('hidden');
            modal?.classList.remove('hidden');

            try {
                const [detail, users] = await Promise.all([
                    platformFetch(`/api/platform/tenants/${idNum}`),
                    platformFetch(`/api/platform/tenants/${idNum}/users`),
                    loadPlatformModulesCatalog()
                ]);
                renderPlatformOrgDetail(detail, users);
                bodyEl?.classList.remove('hidden');
            } catch (err) {
                if (err.status !== 401) {
                    if (errEl) {
                        errEl.innerText = err.message || 'Could not load organization details.';
                        errEl.classList.remove('hidden');
                    }
                    showPlatformNotice('error', err.message || 'Could not load organization details.');
                }
            } finally {
                loadingEl?.classList.add('hidden');
            }
        }

        function closePlatformOrgDetailModal() {
            platformSelectedTenant = null;
            document.getElementById('platform-org-detail-modal')?.classList.add('hidden');
        }

        async function handlePlatformEditOrgSubmit(e) {
            e.preventDefault();
            if (!isPlatformSuperadmin(currentUser) || !platformSelectedTenant) return;

            const tenantId = Number(platformSelectedTenant.id);
            const errBox = document.getElementById('plat-edit-org-error');
            const submitBtn = document.getElementById('plat-edit-org-submit');
            if (errBox) errBox.classList.add('hidden');

            const name = (document.getElementById('plat-edit-name')?.value || '').trim();
            const legalName = (document.getElementById('plat-edit-legal-name')?.value || '').trim();

            if (name.length < 2) {
                if (errBox) {
                    errBox.innerText = 'Organization name must be at least 2 characters.';
                    errBox.classList.remove('hidden');
                }
                return;
            }

            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.innerText = 'Saving...';
            }

            try {
                const updated = await platformFetch(`/api/platform/tenants/${tenantId}`, {
                    method: 'PATCH',
                    body: JSON.stringify({
                        name,
                        legal_name: legalName
                    })
                });
                const merged = Object.assign({}, platformSelectedTenant, updated);
                const [freshDetail, freshUsers] = await Promise.all([
                    platformFetch(`/api/platform/tenants/${tenantId}`),
                    platformFetch(`/api/platform/tenants/${tenantId}/users`)
                ]);
                renderPlatformOrgDetail(freshDetail || merged, freshUsers);
                showPlatformNotice('success', `Organization "${updated.slug}" settings updated.`);
                await loadPlatformOrganizations();
            } catch (err) {
                if (err.status !== 401 && errBox) {
                    errBox.innerText = err.message || 'Could not update organization settings.';
                    errBox.classList.remove('hidden');
                }
            } finally {
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.innerText = 'Save Changes';
                }
            }
        }

        async function handlePlatformEditModulesSubmit(e) {
            e.preventDefault();
            if (!isPlatformSuperadmin(currentUser) || !platformSelectedTenant) return;
            if (platformSelectedTenant.slug === 'platform') return;

            const tenantId = Number(platformSelectedTenant.id);
            const errBox = document.getElementById('plat-edit-modules-error');
            const submitBtn = document.getElementById('plat-edit-modules-submit');
            if (errBox) errBox.classList.add('hidden');

            const moduleUpdates = [];
            document.querySelectorAll('#plat-detail-modules-list input[type="checkbox"][data-assignable="true"]').forEach(cb => {
                const code = cb.getAttribute('data-module-code');
                if (!code || code === 'CORE') return;
                const entry = {
                    module_code: code,
                    is_enabled: Boolean(cb.checked)
                };
                if (code === 'LENDING' && cb.checked) {
                    const lenderVal = (document.getElementById('plat-detail-lending-entity-name')?.value || '').trim();
                    entry.lending_entity_name = lenderVal || null;
                }
                moduleUpdates.push(entry);
            });

            if (moduleUpdates.length === 0) return;

            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.innerText = 'Saving Modules...';
            }

            try {
                await platformFetch(`/api/platform/tenants/${tenantId}/modules`, {
                    method: 'PATCH',
                    body: JSON.stringify({ modules: moduleUpdates })
                });
                const [freshDetail, freshUsers] = await Promise.all([
                    platformFetch(`/api/platform/tenants/${tenantId}`),
                    platformFetch(`/api/platform/tenants/${tenantId}/users`),
                    loadPlatformModulesCatalog()
                ]);
                renderPlatformOrgDetail(freshDetail, freshUsers);
                showPlatformNotice('success', `Modules updated for "${freshDetail.slug}" (${(freshDetail.enabled_modules || []).join(', ')}).`);
                await loadPlatformOrganizations();
            } catch (err) {
                if (err.status !== 401 && errBox) {
                    errBox.innerText = err.message || 'Could not update organization modules.';
                    errBox.classList.remove('hidden');
                }
            } finally {
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.innerText = 'Save Modules';
                }
            }
        }

        function openPlatformStatusConfirmFromDetail() {
            if (!platformSelectedTenant || platformSelectedTenant.slug === 'platform') return;
            openPlatformStatusConfirmModal(Number(platformSelectedTenant.id));
        }

        function openPlatformStatusConfirmModal(tenantId) {
            if (!isPlatformSuperadmin(currentUser)) return;
            const idNum = Number(tenantId);
            const tenant = platformTenantsCache.find(t => Number(t.id) === idNum)
                || (platformSelectedTenant && Number(platformSelectedTenant.id) === idNum ? platformSelectedTenant : null);

            // Hard guard: never open suspend/activate confirmation for the system platform tenant
            if (!tenant || tenant.slug === 'platform') return;

            platformPendingStatusTenantId = idNum;
            const willSuspend = Boolean(tenant.is_active);

            const kickerEl = document.getElementById('plat-confirm-kicker');
            const titleEl = document.getElementById('plat-confirm-title');
            const orgNameEl = document.getElementById('plat-confirm-org-name');
            const orgSlugEl = document.getElementById('plat-confirm-org-slug');
            const msgBox = document.getElementById('plat-confirm-message-box');
            const errBox = document.getElementById('plat-confirm-status-error');
            const submitBtn = document.getElementById('plat-confirm-submit-btn');

            if (orgNameEl) orgNameEl.innerText = tenant.name || 'Organization';
            if (orgSlugEl) orgSlugEl.innerText = tenant.slug || '—';
            if (errBox) {
                errBox.innerText = '';
                errBox.classList.add('hidden');
            }

            if (willSuspend) {
                if (kickerEl) {
                    kickerEl.innerText = 'High-Impact Action';
                    kickerEl.className = 'text-[10px] font-extrabold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-red-50 text-red-700 border border-red-200';
                }
                if (titleEl) titleEl.innerText = 'Suspend Organization?';
                if (msgBox) {
                    msgBox.className = 'p-3.5 rounded-2xl border bg-amber-50 border-amber-200 text-amber-900 text-xs leading-relaxed';
                    msgBox.innerText = 'Suspending this organization will immediately revoke all active user sessions and block all users in this tenant from signing in until the organization is reactivated.';
                }
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.innerText = 'Suspend Organization';
                    submitBtn.className = 'py-2.5 px-4 rounded-xl text-xs font-bold text-white bg-red-600 hover:bg-red-700 shadow-sm transition';
                }
            } else {
                if (kickerEl) {
                    kickerEl.innerText = 'Restore Access';
                    kickerEl.className = 'text-[10px] font-extrabold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200';
                }
                if (titleEl) titleEl.innerText = 'Activate Organization?';
                if (msgBox) {
                    msgBox.className = 'p-3.5 rounded-2xl border bg-emerald-50 border-emerald-200 text-emerald-900 text-xs leading-relaxed';
                    msgBox.innerText = 'Reactivating this organization will allow its active users to sign in and resume commercial CRM operations immediately.';
                }
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.innerText = 'Activate Organization';
                    submitBtn.className = 'py-2.5 px-4 rounded-xl text-xs font-bold text-white bg-emerald-600 hover:bg-emerald-700 shadow-sm transition';
                }
            }

            document.getElementById('platform-status-confirm-modal')?.classList.remove('hidden');
        }

        function closePlatformStatusConfirmModal() {
            platformPendingStatusTenantId = null;
            document.getElementById('platform-status-confirm-modal')?.classList.add('hidden');
        }

        async function executePlatformStatusToggle() {
            if (!isPlatformSuperadmin(currentUser) || !platformPendingStatusTenantId) return;
            const idNum = Number(platformPendingStatusTenantId);
            const tenant = platformTenantsCache.find(t => Number(t.id) === idNum)
                || (platformSelectedTenant && Number(platformSelectedTenant.id) === idNum ? platformSelectedTenant : null);

            if (!tenant || tenant.slug === 'platform') {
                closePlatformStatusConfirmModal();
                return;
            }

            const targetActive = !Boolean(tenant.is_active);
            const errBox = document.getElementById('plat-confirm-status-error');
            const submitBtn = document.getElementById('plat-confirm-submit-btn');
            if (errBox) errBox.classList.add('hidden');

            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.innerText = targetActive ? 'Activating...' : 'Suspending...';
            }

            try {
                const updated = await platformFetch(`/api/platform/tenants/${idNum}`, {
                    method: 'PATCH',
                    body: JSON.stringify({ is_active: targetActive })
                });
                closePlatformStatusConfirmModal();
                const actionLabel = targetActive ? 'activated' : 'suspended (active sessions revoked)';
                showPlatformNotice('success', `Organization "${updated.slug}" has been ${actionLabel}.`);
                await loadPlatformOrganizations();

                const detailModal = document.getElementById('platform-org-detail-modal');
                if (detailModal && !detailModal.classList.contains('hidden') && platformSelectedTenant && Number(platformSelectedTenant.id) === idNum) {
                    await openPlatformOrgDetailModal(idNum);
                }
            } catch (err) {
                if (err.status !== 401 && errBox) {
                    errBox.innerText = err.message || 'Could not update organization status.';
                    errBox.classList.remove('hidden');
                }
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.innerText = targetActive ? 'Activate Organization' : 'Suspend Organization';
                }
            }
        }

        /* =========================================================================
           2C. PLATFORM CONSOLE — PLATFORM AUDIT LOGS (/api/platform/audit-logs)
           ========================================================================= */
        const PLATFORM_AUDIT_SENSITIVE_KEY_RE = /(password|secret|token|hash|cookie|authorization)/i;

        function formatPlatformAuditDetails(details) {
            if (!details || typeof details !== 'object' || Array.isArray(details)) {
                return '<span class="text-slate-400">—</span>';
            }
            const entries = Object.entries(details).filter(([k, v]) => {
                if (PLATFORM_AUDIT_SENSITIVE_KEY_RE.test(String(k))) return false;
                return v !== null && v !== undefined && String(v).trim() !== '';
            });
            if (entries.length === 0) {
                return '<span class="text-slate-400">—</span>';
            }
            const chips = entries.map(([k, v]) => {
                const rawVal = (typeof v === 'object') ? JSON.stringify(v) : String(v);
                return `<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-100 border border-slate-200/80 text-[10px] text-slate-700"><span class="font-bold text-slate-500">${escapeHtml(k)}:</span><span class="font-mono break-all">${escapeHtml(rawVal)}</span></span>`;
            }).join(' ');
            return `<div class="flex flex-wrap gap-1 max-w-[320px]">${chips}</div>`;
        }

        function renderPlatformAuditLogs(logs) {
            const tbody = document.getElementById('plat-audit-tbody');
            const countLabel = document.getElementById('plat-audit-count-label');
            if (!tbody) return;

            const list = Array.isArray(logs) ? logs : [];
            if (countLabel) {
                countLabel.innerText = `Showing ${list.length} platform audit event${list.length === 1 ? '' : 's'}`;
            }

            if (list.length === 0) {
                tbody.innerHTML = NuraUI.tableEmptyState(7, 'No platform audit events found', {
                    subtitle: 'Try clearing the event type or resource ID filters.',
                    icon: 'shield'
                });
                return;
            }

            tbody.innerHTML = list.map(item => {
                const outcome = String(item.outcome || '').toUpperCase();
                let outcomeBadgeClass = 'bg-amber-50 text-amber-800 border-amber-200';
                if (outcome === 'SUCCESS') {
                    outcomeBadgeClass = 'bg-emerald-50 text-emerald-700 border-emerald-200';
                } else if (outcome === 'DENIED') {
                    outcomeBadgeClass = 'bg-red-50 text-red-700 border-red-200';
                }

                const actorRole = item.actor_role ? escapeHtml(item.actor_role) : 'SYSTEM';
                const actorIdText = (item.actor_user_id !== null && item.actor_user_id !== undefined)
                    ? `<span class="text-[10px] text-slate-400 font-mono">#${escapeHtml(String(item.actor_user_id))}</span>`
                    : '';

                const resType = item.resource_type ? escapeHtml(item.resource_type) : '—';
                const resId = (item.resource_id !== null && item.resource_id !== undefined && String(item.resource_id).trim() !== '')
                    ? `<p class="text-[10px] font-mono text-slate-500 truncate max-w-[180px]" title="${escapeHtml(item.resource_id)}">${escapeHtml(item.resource_id)}</p>`
                    : '';

                const ipDisplay = item.ip_address ? escapeHtml(item.ip_address) : '—';

                return `
                    <tr class="hover:bg-slate-50/80 transition align-top">
                        <td class="py-3 px-4 text-[11px] text-slate-600 whitespace-nowrap">${escapeHtml(formatDateTimeShort(item.created_at))}</td>
                        <td class="py-3 px-4 whitespace-nowrap">
                            <span class="font-mono text-[10px] font-bold px-2 py-0.5 rounded-lg bg-slate-100 text-slate-800 border border-slate-200">${escapeHtml(item.event_type || '—')}</span>
                        </td>
                        <td class="py-3 px-4 whitespace-nowrap">
                            <span class="text-[10px] font-bold px-2.5 py-0.5 rounded-full border ${outcomeBadgeClass}">${escapeHtml(outcome || '—')}</span>
                        </td>
                        <td class="py-3 px-4 whitespace-nowrap">
                            <div class="flex items-center gap-1.5">
                                <span class="text-[11px] font-semibold text-slate-800">${actorRole}</span>
                                ${actorIdText}
                            </div>
                        </td>
                        <td class="py-3 px-4">
                            <p class="text-[11px] font-semibold text-slate-700">${resType}</p>
                            ${resId}
                        </td>
                        <td class="py-3 px-4 font-mono text-[11px] text-slate-500 whitespace-nowrap">${ipDisplay}</td>
                        <td class="py-3 px-4">${formatPlatformAuditDetails(item.details)}</td>
                    </tr>
                `;
            }).join('');
        }

        async function loadPlatformAuditLogs() {
            if (!isPlatformSuperadmin(currentUser)) return;
            const tbody = document.getElementById('plat-audit-tbody');
            const countLabel = document.getElementById('plat-audit-count-label');
            const refreshBtn = document.getElementById('btn-platform-audit-refresh');
            const applyBtn = document.getElementById('btn-platform-audit-apply');

            const eventType = (document.getElementById('plat-audit-event-type')?.value || '').trim();
            const resourceId = (document.getElementById('plat-audit-resource-id')?.value || '').trim();
            const rawLimit = Number(document.getElementById('plat-audit-limit')?.value || 50);
            const safeLimit = [50, 100, 200].includes(rawLimit) ? rawLimit : 50;

            const params = new URLSearchParams({ limit: String(safeLimit) });
            if (eventType) params.set('event_type', eventType);
            if (resourceId) params.set('resource_id', resourceId);

            if (tbody) {
                tbody.innerHTML = NuraUI.tableSkeleton(7, 4);
            }
            if (countLabel) countLabel.innerText = 'Loading...';
            if (refreshBtn) refreshBtn.disabled = true;
            if (applyBtn) applyBtn.disabled = true;

            try {
                const data = await platformFetch(`/api/platform/audit-logs?${params.toString()}`);
                platformAuditLogsCache = Array.isArray(data) ? data : [];
                renderPlatformAuditLogs(platformAuditLogsCache);
            } catch (err) {
                if (err.status !== 401) {
                    showPlatformNotice('error', err.message || 'Could not load platform audit logs.');
                    if (tbody) {
                        tbody.innerHTML = `
                            <tr>
                                <td colspan="7" class="py-10 px-4 text-center space-y-2">
                                    <p class="text-xs font-bold text-red-700">Failed to load platform audit logs</p>
                                    <p class="text-[11px] text-slate-500">${escapeHtml(err.message || 'Unexpected error')}</p>
                                    <button type="button" onclick="loadPlatformAuditLogs()" class="mt-2 py-1.5 px-3 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-[11px] font-bold">Retry</button>
                                </td>
                            </tr>
                        `;
                    }
                    if (countLabel) countLabel.innerText = 'Error loading audit logs';
                }
            } finally {
                if (refreshBtn) refreshBtn.disabled = false;
                if (applyBtn) applyBtn.disabled = false;
            }
        }

        function handlePlatformAuditFilterSubmit(e) {
            e.preventDefault();
            loadPlatformAuditLogs();
        }

        function resetPlatformAuditFilters() {
            const eventEl = document.getElementById('plat-audit-event-type');
            const resEl = document.getElementById('plat-audit-resource-id');
            const limitEl = document.getElementById('plat-audit-limit');
            if (eventEl) eventEl.value = '';
            if (resEl) resEl.value = '';
            if (limitEl) limitEl.value = '50';
            loadPlatformAuditLogs();
        }
