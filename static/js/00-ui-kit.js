/**
 * NURA UI Kit (UX-1A)
 * Accessible global feedback primitives: Toast notifications, Confirm dialogs, and Prompt dialogs.
 * Vanilla JS, zero external dependencies. Exposes window.NuraUI.
 */
(function (global) {
    'use strict';

    const MAX_VISIBLE_TOASTS = 4;
    const FOCUSABLE_SELECTOR = [
        'button:not([disabled])',
        'input:not([disabled]):not([type="hidden"])',
        'select:not([disabled])',
        'textarea:not([disabled])',
        'a[href]',
        '[tabindex]:not([tabindex="-1"])'
    ].join(', ');

    function isSpanish() {
        try {
            if (global.NuraI18n && typeof global.NuraI18n.getLanguage === 'function') {
                return global.NuraI18n.getLanguage() === 'es';
            }
        } catch (_) {
            // Fall back to English defaults if i18n is not yet initialized.
        }
        return false;
    }

    function createSvgIcon(type) {
        const svgNS = 'http://www.w3.org/2000/svg';
        const svg = document.createElementNS(svgNS, 'svg');
        svg.setAttribute('viewBox', '0 0 24 24');
        svg.setAttribute('fill', 'none');
        svg.setAttribute('stroke', 'currentColor');
        svg.setAttribute('stroke-width', '2.2');
        svg.setAttribute('stroke-linecap', 'round');
        svg.setAttribute('stroke-linejoin', 'round');
        svg.setAttribute('aria-hidden', 'true');
        svg.setAttribute('class', 'w-4 h-4 shrink-0');

        const addEl = (tag, attrs) => {
            const el = document.createElementNS(svgNS, tag);
            Object.keys(attrs).forEach((k) => el.setAttribute(k, attrs[k]));
            svg.appendChild(el);
        };

        if (type === 'success') {
            addEl('path', { d: 'M22 11.08V12a10 10 0 1 1-5.93-9.14' });
            addEl('polyline', { points: '22 4 12 14.01 9 11.01' });
        } else if (type === 'error') {
            addEl('circle', { cx: '12', cy: '12', r: '10' });
            addEl('line', { x1: '15', y1: '9', x2: '9', y2: '15' });
            addEl('line', { x1: '9', y1: '9', x2: '15', y2: '15' });
        } else if (type === 'warning') {
            addEl('path', { d: 'M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z' });
            addEl('line', { x1: '12', y1: '9', x2: '12', y2: '13' });
            addEl('line', { x1: '12', y1: '17', x2: '12.01', y2: '17' });
        } else {
            addEl('circle', { cx: '12', cy: '12', r: '10' });
            addEl('line', { x1: '12', y1: '16', x2: '12', y2: '12' });
            addEl('line', { x1: '12', y1: '8', x2: '12.01', y2: '8' });
        }
        return svg;
    }

    function ensureToastContainer() {
        let container = document.getElementById('nura-toast-container');
        if (!container) {
            container = document.createElement('div');
            container.id = 'nura-toast-container';
            container.className = 'fixed top-4 right-4 left-4 sm:left-auto z-[130] flex flex-col items-stretch sm:items-end gap-2.5 w-auto sm:w-full sm:max-w-sm pointer-events-none no-print';
            document.body.appendChild(container);
        }
        return container;
    }

    function ensureDialogBackdrop() {
        let backdrop = document.getElementById('nura-dialog-backdrop');
        if (!backdrop) {
            backdrop = document.createElement('div');
            backdrop.id = 'nura-dialog-backdrop';
            backdrop.className = 'fixed inset-0 bg-slate-900/50 backdrop-blur-sm z-[140] hidden flex items-center justify-center p-4 no-print';
            document.body.appendChild(backdrop);
        }
        return backdrop;
    }

    // =========================================================================
    // TOAST SYSTEM
    // =========================================================================
    const activeToasts = [];

    const TOAST_STYLES = {
        success: {
            card: 'bg-emerald-50 border-emerald-200 text-emerald-900',
            icon: 'text-emerald-600'
        },
        error: {
            card: 'bg-red-50 border-red-200 text-red-900',
            icon: 'text-red-600'
        },
        warning: {
            card: 'bg-amber-50 border-amber-200 text-amber-900',
            icon: 'text-amber-600'
        },
        info: {
            card: 'bg-white border-slate-200 text-slate-900',
            icon: 'text-blue-600'
        }
    };

    function toast(message, options) {
        const opts = options && typeof options === 'object' ? options : {};
        const rawType = typeof opts.type === 'string' ? opts.type.toLowerCase() : 'info';
        const type = Object.prototype.hasOwnProperty.call(TOAST_STYLES, rawType) ? rawType : 'info';

        const hasExplicitPositiveDuration = typeof opts.duration === 'number' && opts.duration > 0;
        const isPersistent = opts.persistent === true
            || opts.duration === 0
            || (type === 'error' && opts.persistent !== false && !hasExplicitPositiveDuration);

        const resolvedDuration = isPersistent
            ? 0
            : (hasExplicitPositiveDuration
                ? opts.duration
                : (type === 'warning' ? 6500 : 5000));

        const container = ensureToastContainer();

        // Enforce maximum 4 visible toasts by dismissing the oldest active toast first
        while (activeToasts.length >= MAX_VISIBLE_TOASTS) {
            const oldest = activeToasts[0];
            if (oldest && typeof oldest.dismiss === 'function') {
                oldest.dismiss(true);
            } else {
                activeToasts.shift();
            }
        }

        const style = TOAST_STYLES[type];
        const toastEl = document.createElement('div');
        toastEl.className = `nura-toast pointer-events-auto w-full rounded-2xl border px-4 py-3 shadow-lg flex items-start gap-3 text-xs ${style.card}`;
        toastEl.setAttribute('role', type === 'error' ? 'alert' : 'status');
        toastEl.setAttribute('aria-live', type === 'error' ? 'assertive' : 'polite');
        toastEl.setAttribute('aria-atomic', 'true');

        const iconWrap = document.createElement('span');
        iconWrap.className = `mt-0.5 shrink-0 ${style.icon}`;
        iconWrap.appendChild(createSvgIcon(type));

        const textEl = document.createElement('p');
        textEl.className = 'flex-1 font-semibold leading-relaxed break-words';
        textEl.textContent = message == null ? '' : String(message);

        const closeBtn = document.createElement('button');
        closeBtn.type = 'button';
        closeBtn.className = 'nura-ui-focus shrink-0 -mr-1 -mt-0.5 rounded-lg p-1 text-current opacity-70 hover:opacity-100 transition-opacity font-bold leading-none';
        closeBtn.setAttribute('aria-label', isSpanish() ? 'Cerrar notificación' : 'Dismiss notification');
        closeBtn.textContent = '✕';

        toastEl.appendChild(iconWrap);
        toastEl.appendChild(textEl);
        toastEl.appendChild(closeBtn);

        let closed = false;
        let timerId = null;
        let remainingMs = resolvedDuration;
        let startedAt = 0;
        let isHovered = false;
        let isFocused = false;

        const record = {
            el: toastEl,
            dismiss: function (immediate) {
                if (closed) return;
                closed = true;
                if (timerId !== null) {
                    clearTimeout(timerId);
                    timerId = null;
                }
                const idx = activeToasts.indexOf(record);
                if (idx !== -1) activeToasts.splice(idx, 1);

                if (immediate) {
                    toastEl.remove();
                    return;
                }
                toastEl.classList.remove('nura-toast-visible');
                toastEl.classList.add('nura-toast-leaving');
                setTimeout(() => {
                    toastEl.remove();
                }, 180);
            }
        };

        const startTimer = () => {
            if (closed || isPersistent || remainingMs <= 0 || isHovered || isFocused) return;
            if (timerId !== null) clearTimeout(timerId);
            startedAt = Date.now();
            timerId = setTimeout(() => {
                timerId = null;
                record.dismiss(false);
            }, remainingMs);
        };

        const pauseTimer = () => {
            if (closed || isPersistent || timerId === null) return;
            clearTimeout(timerId);
            timerId = null;
            const elapsed = Date.now() - startedAt;
            remainingMs = Math.max(0, remainingMs - elapsed);
        };

        toastEl.addEventListener('mouseenter', () => {
            isHovered = true;
            pauseTimer();
        });
        toastEl.addEventListener('mouseleave', () => {
            isHovered = false;
            startTimer();
        });
        toastEl.addEventListener('focusin', () => {
            isFocused = true;
            pauseTimer();
        });
        toastEl.addEventListener('focusout', (e) => {
            if (e.relatedTarget && toastEl.contains(e.relatedTarget)) return;
            isFocused = false;
            startTimer();
        });

        closeBtn.addEventListener('click', () => record.dismiss(false));

        activeToasts.push(record);
        container.appendChild(toastEl);

        if (typeof global.requestAnimationFrame === 'function') {
            global.requestAnimationFrame(() => {
                if (!closed) toastEl.classList.add('nura-toast-visible');
            });
        } else {
            toastEl.classList.add('nura-toast-visible');
        }

        startTimer();
        return { dismiss: () => record.dismiss(false) };
    }

    // =========================================================================
    // ACCESSIBLE DIALOG SYSTEM (FIFO QUEUE: CONFIRM & PROMPT)
    // =========================================================================
    const dialogQueue = [];
    let activeDialog = null;
    let savedReturnFocus = null;

    const VARIANT_CONFIG = {
        primary: {
            confirmClass: 'nura-ui-focus nura-dialog-btn-primary py-2.5 px-4 rounded-xl text-xs font-semibold text-white transition',
            iconWrapClass: 'bg-blue-50 text-blue-600 border-blue-100',
            iconType: 'info'
        },
        warning: {
            confirmClass: 'nura-ui-focus bg-amber-600 hover:bg-amber-700 py-2.5 px-4 rounded-xl text-xs font-semibold text-white transition',
            iconWrapClass: 'bg-amber-50 text-amber-600 border-amber-200',
            iconType: 'warning'
        },
        danger: {
            confirmClass: 'nura-ui-focus bg-red-600 hover:bg-red-700 py-2.5 px-4 rounded-xl text-xs font-semibold text-white transition',
            iconWrapClass: 'bg-red-50 text-red-600 border-red-200',
            iconType: 'error'
        }
    };

    function getFocusableElements(root) {
        if (!root) return [];
        return Array.prototype.slice.call(root.querySelectorAll(FOCUSABLE_SELECTOR)).filter((el) => {
            if (el.disabled) return false;
            if (el.closest('.hidden')) return false;
            const style = global.getComputedStyle ? global.getComputedStyle(el) : null;
            if (style && (style.display === 'none' || style.visibility === 'hidden')) return false;
            return true;
        });
    }

    function enqueueDialog(spec) {
        return new Promise((resolve) => {
            dialogQueue.push({
                kind: spec.kind,
                title: spec.title,
                message: spec.message,
                defaultValue: spec.defaultValue,
                placeholder: spec.placeholder,
                confirmText: spec.confirmText,
                cancelText: spec.cancelText,
                variant: spec.variant,
                closeOnBackdrop: Boolean(spec.closeOnBackdrop),
                resolve
            });
            if (!activeDialog) {
                openNextDialog();
            }
        });
    }

    function openNextDialog() {
        if (activeDialog || dialogQueue.length === 0) return;

        const next = dialogQueue.shift();
        const es = isSpanish();
        const rawVariant = typeof next.variant === 'string' ? next.variant.toLowerCase() : 'primary';
        const variant = Object.prototype.hasOwnProperty.call(VARIANT_CONFIG, rawVariant) ? rawVariant : 'primary';
        const variantCfg = VARIANT_CONFIG[variant];

        // Capture originating focus only when transitioning from idle -> active dialog session
        if (!savedReturnFocus) {
            const currentActive = document.activeElement;
            if (currentActive && currentActive !== document.body && typeof currentActive.focus === 'function') {
                savedReturnFocus = currentActive;
            }
        }

        const backdrop = ensureDialogBackdrop();
        backdrop.innerHTML = '';

        const titleText = next.title
            ? String(next.title)
            : (next.kind === 'prompt'
                ? (es ? 'Ingresar información' : 'Input Required')
                : (es ? 'Confirmar acción' : 'Confirm Action'));
        const messageText = next.message == null ? '' : String(next.message);
        const confirmLabel = next.confirmText ? String(next.confirmText) : (es ? 'Confirmar' : 'Confirm');
        const cancelLabel = next.cancelText ? String(next.cancelText) : (es ? 'Cancelar' : 'Cancel');

        const panel = document.createElement('div');
        panel.id = 'nura-dialog-panel';
        panel.className = 'nura-dialog-panel bg-white rounded-3xl p-6 w-full max-w-[440px] max-h-[90vh] overflow-y-auto shadow-2xl border border-slate-200/80 space-y-4';
        panel.setAttribute('role', 'dialog');
        panel.setAttribute('aria-modal', 'true');
        panel.setAttribute('aria-labelledby', 'nura-dialog-title');
        panel.setAttribute('aria-describedby', 'nura-dialog-message');

        // Header with semantic icon + title
        const header = document.createElement('div');
        header.className = 'flex items-start gap-3';

        const iconBadge = document.createElement('div');
        iconBadge.className = `h-9 w-9 rounded-xl border flex items-center justify-center shrink-0 ${variantCfg.iconWrapClass}`;
        iconBadge.appendChild(createSvgIcon(variantCfg.iconType));

        const textWrap = document.createElement('div');
        textWrap.className = 'min-w-0 flex-1 space-y-1.5';

        const titleEl = document.createElement('h3');
        titleEl.id = 'nura-dialog-title';
        titleEl.className = 'text-sm font-extrabold text-slate-900 leading-snug';
        titleEl.textContent = titleText;

        const messageEl = document.createElement('p');
        messageEl.id = 'nura-dialog-message';
        messageEl.className = 'text-xs text-slate-600 leading-relaxed whitespace-pre-line break-words';
        messageEl.textContent = messageText;

        textWrap.appendChild(titleEl);
        textWrap.appendChild(messageEl);
        header.appendChild(iconBadge);
        header.appendChild(textWrap);
        panel.appendChild(header);

        let inputEl = null;
        if (next.kind === 'prompt') {
            const fieldWrap = document.createElement('div');
            fieldWrap.className = 'pt-1';

            inputEl = document.createElement('input');
            inputEl.id = 'nura-dialog-input';
            inputEl.type = 'text';
            inputEl.className = 'w-full fintech-input rounded-xl p-3 text-xs';
            inputEl.value = next.defaultValue == null ? '' : String(next.defaultValue);
            inputEl.placeholder = next.placeholder == null ? '' : String(next.placeholder);
            inputEl.setAttribute('aria-labelledby', 'nura-dialog-message');
            fieldWrap.appendChild(inputEl);
            panel.appendChild(fieldWrap);
        }

        // Actions
        const actions = document.createElement('div');
        actions.className = 'flex items-center justify-end gap-2 pt-2';

        const cancelBtn = document.createElement('button');
        cancelBtn.type = 'button';
        cancelBtn.id = 'nura-dialog-cancel-btn';
        cancelBtn.className = 'nura-ui-focus py-2.5 px-4 rounded-xl bg-white border border-slate-200 hover:bg-slate-50 text-slate-700 text-xs font-semibold transition';
        cancelBtn.textContent = cancelLabel;

        const confirmBtn = document.createElement('button');
        confirmBtn.type = 'button';
        confirmBtn.id = 'nura-dialog-confirm-btn';
        confirmBtn.className = variantCfg.confirmClass;
        confirmBtn.textContent = confirmLabel;

        actions.appendChild(cancelBtn);
        actions.appendChild(confirmBtn);
        panel.appendChild(actions);

        backdrop.appendChild(panel);
        backdrop.classList.remove('hidden');

        if (typeof global.requestAnimationFrame === 'function') {
            global.requestAnimationFrame(() => {
                backdrop.classList.add('nura-dialog-open');
            });
        } else {
            backdrop.classList.add('nura-dialog-open');
        }

        let settled = false;
        const allowBackdropClose = variant !== 'danger' && next.closeOnBackdrop === true;

        const finish = (value) => {
            if (settled) return;
            settled = true;

            document.removeEventListener('keydown', onKeyDown, true);
            backdrop.removeEventListener('mousedown', onBackdropMouseDown);

            backdrop.classList.remove('nura-dialog-open');
            backdrop.classList.add('hidden');
            backdrop.innerHTML = '';

            const resolver = next.resolve;
            activeDialog = null;

            if (dialogQueue.length > 0) {
                resolver(value);
                openNextDialog();
            } else {
                const toRestore = savedReturnFocus;
                savedReturnFocus = null;
                if (toRestore && toRestore.isConnected && typeof toRestore.focus === 'function') {
                    try {
                        toRestore.focus();
                    } catch (_) {
                        // Ignore focus errors if element became unfocusable.
                    }
                }
                resolver(value);
            }
        };

        const cancelValue = next.kind === 'prompt' ? null : false;
        const confirmValue = () => (next.kind === 'prompt' ? (inputEl ? inputEl.value : '') : true);

        const onBackdropMouseDown = (e) => {
            if (e.target === backdrop && allowBackdropClose) {
                e.preventDefault();
                finish(cancelValue);
            }
        };

        const onKeyDown = (e) => {
            if (!activeDialog || activeDialog.panel !== panel) return;

            if (e.key === 'Escape') {
                e.preventDefault();
                e.stopPropagation();
                finish(cancelValue);
                return;
            }

            if (e.key === 'Tab') {
                const focusables = getFocusableElements(panel);
                if (focusables.length === 0) {
                    e.preventDefault();
                    return;
                }
                const first = focusables[0];
                const last = focusables[focusables.length - 1];
                const current = document.activeElement;

                if (!panel.contains(current)) {
                    e.preventDefault();
                    (e.shiftKey ? last : first).focus();
                } else if (e.shiftKey && current === first) {
                    e.preventDefault();
                    last.focus();
                } else if (!e.shiftKey && current === last) {
                    e.preventDefault();
                    first.focus();
                }
            }
        };

        if (inputEl) {
            inputEl.addEventListener('keydown', (e) => {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    e.stopPropagation();
                    finish(confirmValue());
                }
            });
        }

        cancelBtn.addEventListener('click', () => finish(cancelValue));
        confirmBtn.addEventListener('click', () => finish(confirmValue()));
        backdrop.addEventListener('mousedown', onBackdropMouseDown);
        document.addEventListener('keydown', onKeyDown, true);

        activeDialog = {
            panel,
            finish
        };

        // Initial focus policy:
        // - prompt -> <input>
        // - danger confirm -> Cancel button
        // - primary / warning confirm -> Confirm button
        const initialFocusEl = next.kind === 'prompt'
            ? inputEl
            : (variant === 'danger' ? cancelBtn : confirmBtn);

        const applyInitialFocus = () => {
            if (settled || !initialFocusEl || !initialFocusEl.isConnected) return;
            try {
                initialFocusEl.focus();
                if (inputEl && initialFocusEl === inputEl && typeof inputEl.setSelectionRange === 'function') {
                    const len = inputEl.value.length;
                    inputEl.setSelectionRange(len, len);
                }
            } catch (_) {
                // Ignore focus failure in detached environments.
            }
        };

        applyInitialFocus();
        if (typeof global.requestAnimationFrame === 'function') {
            global.requestAnimationFrame(applyInitialFocus);
        }
    }

    function confirmDialog(options) {
        const opts = options && typeof options === 'object' ? options : { message: options };
        return enqueueDialog({
            kind: 'confirm',
            title: opts.title,
            message: opts.message,
            confirmText: opts.confirmText,
            cancelText: opts.cancelText,
            variant: opts.variant || 'primary',
            closeOnBackdrop: opts.closeOnBackdrop === true
        });
    }

    function promptDialog(options) {
        const opts = options && typeof options === 'object' ? options : { message: options };
        return enqueueDialog({
            kind: 'prompt',
            title: opts.title,
            message: opts.message,
            defaultValue: opts.defaultValue !== undefined ? opts.defaultValue : '',
            placeholder: opts.placeholder !== undefined ? opts.placeholder : '',
            confirmText: opts.confirmText,
            cancelText: opts.cancelText,
            variant: opts.variant || 'primary',
            closeOnBackdrop: opts.closeOnBackdrop === true
        });
    }

    // =========================================================================
    // GLOBAL ESCAPE HANDLER FOR APP MODALS (UX-3)
    // =========================================================================
    const MODAL_CLOSE_HANDLERS = Object.freeze({
        'lead-form-modal': 'closeLeadFormModal',
        'loan-origination-modal': 'closeLoanOriginationModal',
        'lead-stage-modal': 'closeLeadStageModal',
        'lead-interaction-modal': 'closeLeadInteractionModal',
        'lead-convert-modal': 'closeLeadConvertModal',
        'customer-form-modal': 'closeCustomerFormModal',
        'loan-approve-modal': 'closeLoanApproveModal',
        'loan-activate-modal': 'closeLoanActivateModal',
        'loan-cancel-modal': 'closeLoanCancelModal',
        'loan-payment-modal': 'closeLoanPaymentModal',
        'loan-reversal-modal': 'closeLoanReversalModal',
        'loan-default-modal': 'closeLoanDefaultModal',
        'loan-collection-modal': 'closeLoanCollectionModal',
        'profile-detail-modal': 'closeProfileSection',
        'team-modal': 'closeTeamModal',
        'audit-modal': 'closeAuditLogsModal',
        'info-modal': 'cerrarModalProximamente',
        'platform-create-org-modal': 'closePlatformCreateOrgModal',
        'platform-org-detail-modal': 'closePlatformOrgDetailModal',
        'platform-status-confirm-modal': 'closePlatformStatusConfirmModal',
        'broker-lender-modal': 'closeBrokerLenderModal',
        'broker-case-modal': 'closeBrokerCaseModal',
        'broker-submission-modal': 'closeBrokerSubmissionModal',
        'commerce-quote-modal': 'closeCommerceQuoteModal',
        'commerce-status-modal': 'closeCommerceStatusModal',
        'commerce-catalog-modal': 'closeCommerceCatalogModal',
        'whatsapp-prepare-modal': 'closeWhatsAppPrepareModal',
        'commerce-won-convert-modal': 'closeCommerceWonConvertModal',
        'daily-queue-result-modal': 'closeDailyQueueResultModal',
        'broker-fund-modal': 'closeBrokerFundModal',
        'broker-commission-modal': 'closeBrokerCommissionModal',
        'calendar-schedule-modal': 'closeCalendarScheduleModal',
        'calendar-disposition-modal': 'closeCalendarDispositionModal'
    });

    function getEffectiveModalZIndex(el) {
        if (!el) return 0;
        if (typeof global.getComputedStyle === 'function') {
            const parsed = parseInt(global.getComputedStyle(el).zIndex, 10);
            if (!Number.isNaN(parsed)) return parsed;
        }
        const cls = typeof el.className === 'string' ? el.className : '';
        const bracketMatch = cls.match(/\bz-\[(\d+)\]/);
        if (bracketMatch) return parseInt(bracketMatch[1], 10);
        const plainMatch = cls.match(/\bz-(\d+)\b/);
        if (plainMatch) return parseInt(plainMatch[1], 10);
        return 0;
    }

    document.addEventListener('keydown', (e) => {
        if (e.key !== 'Escape' || e.defaultPrevented) return;

        // 1. Always yield to active NuraUI dialog (z-[140]) or open mobile drawer
        if (activeDialog) return;
        const nuraBackdrop = document.getElementById('nura-dialog-backdrop');
        if (nuraBackdrop && !nuraBackdrop.classList.contains('hidden')) return;
        const sidebar = document.getElementById('app-sidebar');
        if (sidebar && sidebar.classList.contains('mobile-drawer-open')) return;

        // 2. Find topmost visible app modal by computed/declared z-index (tie-break by DOM order)
        const openModals = Array.prototype.slice.call(
            document.querySelectorAll('[id$="-modal"]:not(.hidden)')
        ).filter((el) => Object.prototype.hasOwnProperty.call(MODAL_CLOSE_HANDLERS, el.id));

        if (openModals.length === 0) return;

        let topmost = openModals[0];
        let highestZ = getEffectiveModalZIndex(topmost);
        for (let i = 1; i < openModals.length; i++) {
            const z = getEffectiveModalZIndex(openModals[i]);
            if (z >= highestZ) {
                highestZ = z;
                topmost = openModals[i];
            }
        }

        const closeFnName = MODAL_CLOSE_HANDLERS[topmost.id];
        if (closeFnName && typeof global[closeFnName] === 'function') {
            e.preventDefault();
            global[closeFnName]();
        }
    });

    // =========================================================================
    // TABLE LOADING SKELETON & EMPTY STATE HELPERS (UX-4)
    // =========================================================================
    function escapeHtmlText(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    const EMPTY_STATE_ICONS = Object.freeze({
        inbox: '<svg class="w-8 h-8 text-slate-300" fill="none" stroke="currentColor" stroke-width="1.6" viewBox="0 0 24 24" aria-hidden="true"><polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/></svg>',
        users: '<svg class="w-8 h-8 text-slate-300" fill="none" stroke="currentColor" stroke-width="1.6" viewBox="0 0 24 24" aria-hidden="true"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
        credit: '<svg class="w-8 h-8 text-slate-300" fill="none" stroke="currentColor" stroke-width="1.6" viewBox="0 0 24 24" aria-hidden="true"><rect width="20" height="14" x="2" y="5" rx="2"/><line x1="2" x2="22" y1="10" y2="10"/></svg>',
        briefcase: '<svg class="w-8 h-8 text-slate-300" fill="none" stroke="currentColor" stroke-width="1.6" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 21h18"/><path d="M5 21V7l8-4v18"/><path d="M19 21V11l-6-4"/><path d="M9 9h.01"/><path d="M9 13h.01"/><path d="M9 17h.01"/></svg>',
        shield: '<svg class="w-8 h-8 text-slate-300" fill="none" stroke="currentColor" stroke-width="1.6" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>',
        file: '<svg class="w-8 h-8 text-slate-300" fill="none" stroke="currentColor" stroke-width="1.6" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>'
    });

    function tableSkeleton(colspan, rows) {
        const safeCols = Math.max(1, parseInt(colspan, 10) || 1);
        const safeRows = Math.max(1, Math.min(10, parseInt(rows, 10) || 4));
        const widthPairs = [
            ['w-2/5', 'w-1/4'],
            ['w-1/2', 'w-1/5'],
            ['w-1/3', 'w-1/3'],
            ['w-3/5', 'w-1/6']
        ];
        const parts = [];
        for (let i = 0; i < safeRows; i++) {
            const pair = widthPairs[i % widthPairs.length];
            parts.push(
                `<tr><td colspan="${safeCols}" aria-busy="true" class="py-3.5 px-4">` +
                `<div class="flex items-center gap-3">` +
                `<span class="nura-skeleton-bar ${pair[0]}"></span>` +
                `<span class="nura-skeleton-bar ${pair[1]}"></span>` +
                `<span class="nura-skeleton-bar w-16 ml-auto"></span>` +
                `</div></td></tr>`
            );
        }
        return parts.join('');
    }

    function tableEmptyState(colspan, message, options) {
        const safeCols = Math.max(1, parseInt(colspan, 10) || 1);
        const opts = options && typeof options === 'object' ? options : {};
        const iconKey = (typeof opts.icon === 'string' && Object.prototype.hasOwnProperty.call(EMPTY_STATE_ICONS, opts.icon))
            ? opts.icon
            : 'inbox';
        const svgMarkup = EMPTY_STATE_ICONS[iconKey];
        const safeMessage = escapeHtmlText(message);
        const safeSubtitle = opts.subtitle ? escapeHtmlText(opts.subtitle) : '';
        return (
            `<tr><td colspan="${safeCols}" class="py-10 px-6 text-center">` +
            `<div class="nura-empty-state">` +
            svgMarkup +
            `<p class="text-xs sm:text-sm font-bold text-slate-700 mt-1">${safeMessage}</p>` +
            (safeSubtitle ? `<p class="text-xs text-slate-500">${safeSubtitle}</p>` : '') +
            `</div></td></tr>`
        );
    }

    const BUTTON_SPINNER_SVG = '<svg class="w-3.5 h-3.5 animate-spin shrink-0" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
        + '<circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="3"></circle>'
        + '<path class="opacity-90" fill="currentColor" d="M4 12a8 8 0 0 1 8-8v3a5 5 0 0 0-5 5H4z"></path>'
        + '</svg>';

    async function withButtonLoading(btn, loadingText, asyncFn) {
        if (typeof asyncFn !== 'function') return undefined;
        if (!btn) {
            return await asyncFn();
        }
        if (btn.disabled) {
            return undefined;
        }
        const originalHtml = btn.innerHTML;
        const safeLabel = escapeHtmlText(loadingText || (isSpanish() ? 'Guardando...' : 'Saving...'));
        btn.disabled = true;
        btn.setAttribute('aria-busy', 'true');
        btn.innerHTML = `<span class="inline-flex items-center justify-center gap-1.5">${BUTTON_SPINNER_SVG}<span>${safeLabel}</span></span>`;
        try {
            return await asyncFn();
        } finally {
            btn.innerHTML = originalHtml;
            btn.disabled = false;
            btn.removeAttribute('aria-busy');
        }
    }

    global.NuraUI = Object.freeze({
        toast,
        confirm: confirmDialog,
        prompt: promptDialog,
        tableSkeleton,
        tableEmptyState,
        withButtonLoading
    });
})(window);
