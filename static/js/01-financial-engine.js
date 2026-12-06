        /* =========================================================================
           1. DECOUPLED DETERMINISTIC FINANCIAL ENGINE (EXACT INTEGER CENTS IN MXN)
           ========================================================================= */
        const NuraFinancialEngine = {
            formatMXNFromCents(cents) {
                const sign = cents < 0 ? '-' : '';
                const abs = Math.abs(Math.round(Number(cents) || 0));
                const pesos = Math.floor(abs / 100);
                const centavos = String(abs % 100).padStart(2, '0');
                return `${sign}$${pesos.toLocaleString('en-US')}.${centavos} MXN`;
            },

            monthsToWeeks(months) {
                const m = Math.max(1, Math.min(24, parseInt(months, 10) || 1));
                if (m <= 4) return m * 4;
                return Math.min(104, Math.round((m * 52) / 12));
            },

            normalizePaymentFrequency(paymentFrequency) {
                const f = String(paymentFrequency || 'weekly').trim().toLowerCase();
                if (f === 'monthly' || f === 'biweekly') return f;
                return 'weekly';
            },

            monthsToInstallments(months, paymentFrequency = 'weekly') {
                const freq = this.normalizePaymentFrequency(paymentFrequency);
                if (freq === 'monthly') {
                    return Math.max(1, Math.min(60, parseInt(months, 10) || 1));
                }
                if (freq === 'biweekly') {
                    return Math.max(1, Math.min(60, parseInt(months, 10) || 1)) * 2;
                }
                return this.monthsToWeeks(months);
            },

            addDaysISO(isoDateStr, daysToAdd) {
                const parts = isoDateStr.split('-').map(Number);
                const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
                dt.setUTCDate(dt.getUTCDate() + daysToAdd);
                return dt.toISOString().split('T')[0];
            },

            addMonthsISO(isoDateStr, monthsToAdd) {
                const parts = String(isoDateStr || '').split('-').map(Number);
                if (parts.length < 3 || parts.some(n => !Number.isFinite(n))) return isoDateStr;
                const totalMonths = (parts[0] * 12 + (parts[1] - 1)) + (parseInt(monthsToAdd, 10) || 0);
                const targetYear = Math.floor(totalMonths / 12);
                const targetMonth = (((totalMonths % 12) + 12) % 12) + 1;
                const lastDay = new Date(Date.UTC(targetYear, targetMonth, 0)).getUTCDate();
                const targetDay = Math.min(parts[2], lastDay);
                return `${targetYear}-${String(targetMonth).padStart(2, '0')}-${String(targetDay).padStart(2, '0')}`;
            },

            defaultFirstPaymentDateISO(startDateISO, paymentFrequency = 'weekly') {
                const freq = this.normalizePaymentFrequency(paymentFrequency);
                if (freq === 'monthly') return this.addMonthsISO(startDateISO, 1);
                if (freq === 'biweekly') return this.addDaysISO(startDateISO, 15);
                return this.addDaysISO(startDateISO, 7);
            },

            calculateFlatSchedule({
                principalPesos,
                monthlyRatePercent,
                assumedInterestMonths,
                termWeeks,
                firstPaymentDateISO,
                interestCalculationMethod,
                paymentFrequency = 'weekly'
            }) {
                let resolvedMethod = interestCalculationMethod;
                if (!resolvedMethod) {
                    const origModal = document.getElementById('loan-origination-modal');
                    const isOrigOpen = origModal && !origModal.classList.contains('hidden');
                    resolvedMethod = isOrigOpen
                        ? (document.getElementById('lo-interest-method')?.value || 'FLAT_ORIGINAL_PRINCIPAL')
                        : (document.getElementById('sim-interest-method')?.value || 'FLAT_ORIGINAL_PRINCIPAL');
                }
                const method = String(resolvedMethod).trim().toUpperCase() === 'DECLINING_BALANCE'
                    ? 'DECLINING_BALANCE'
                    : 'FLAT_ORIGINAL_PRINCIPAL';
                const freq = this.normalizePaymentFrequency(paymentFrequency);

                const principalCents = Math.max(0, Math.round(Number(principalPesos) * 100));
                const rateBasisPoints = Math.max(0, Math.round(Number(monthlyRatePercent) * 100));
                const monthsCount = Math.max(1, parseInt(assumedInterestMonths, 10) || 4);
                const parsedTerm = parseInt(termWeeks, 10);
                const installmentsCount = Number.isFinite(parsedTerm) && parsedTerm >= 1
                    ? parsedTerm
                    : this.monthsToInstallments(monthsCount, freq);

                const dueDateForStep = (stepIndex) => {
                    if (freq === 'monthly') return this.addMonthsISO(firstPaymentDateISO, stepIndex);
                    if (freq === 'biweekly') return this.addDaysISO(firstPaymentDateISO, stepIndex * 15);
                    return this.addDaysISO(firstPaymentDateISO, stepIndex * 7);
                };

                const schedule = [];
                let remainingPrincipalCents = principalCents;
                let accumulatedPrincipalCents = 0;
                let accumulatedInterestCents = 0;
                let monthlyInterestCents = 0;
                let totalInterestCents = 0;
                let totalRepaymentCents = 0;

                if (method === 'DECLINING_BALANCE' && rateBasisPoints > 0 && principalCents > 0) {
                    const periodicRate = freq === 'monthly'
                        ? (rateBasisPoints / 10000.0)
                        : (freq === 'biweekly'
                            ? (rateBasisPoints / 20000.0)
                            : ((rateBasisPoints * monthsCount) / (10000.0 * installmentsCount)));
                    const factor = Math.pow(1.0 + periodicRate, installmentsCount);
                    const regularPaymentCents = Math.round(principalCents * (periodicRate * factor) / (factor - 1.0));

                    for (let i = 1; i <= installmentsCount; i++) {
                        const isFinal = (i === installmentsCount);
                        const dueDate = dueDateForStep(i - 1);
                        const beginningPrincipalCents = remainingPrincipalCents;

                        const interestComponentCents = Math.round(beginningPrincipalCents * periodicRate);
                        const principalComponentCents = isFinal
                            ? beginningPrincipalCents
                            : Math.max(0, Math.min(beginningPrincipalCents, regularPaymentCents - interestComponentCents));

                        const scheduledPaymentCents = principalComponentCents + interestComponentCents;
                        const endingPrincipalCents = beginningPrincipalCents - principalComponentCents;

                        accumulatedPrincipalCents += principalComponentCents;
                        accumulatedInterestCents += interestComponentCents;
                        remainingPrincipalCents = endingPrincipalCents;

                        schedule.push({
                            installmentNumber: i,
                            dueDate,
                            beginningPrincipalCents,
                            principalComponentCents,
                            interestComponentCents,
                            scheduledPaymentCents,
                            endingPrincipalCents
                        });
                    }

                    totalInterestCents = accumulatedInterestCents;
                    totalRepaymentCents = principalCents + totalInterestCents;
                    monthlyInterestCents = Math.round(totalInterestCents / monthsCount);
                } else {
                    monthlyInterestCents = Math.round((principalCents * rateBasisPoints) / 10000);
                    totalInterestCents = monthlyInterestCents * monthsCount;
                    totalRepaymentCents = principalCents + totalInterestCents;

                    const regularPrincipalCents = Math.floor(principalCents / installmentsCount);
                    const regularInterestCents = Math.floor(totalInterestCents / installmentsCount);

                    for (let i = 1; i <= installmentsCount; i++) {
                        const isFinal = (i === installmentsCount);
                        const dueDate = dueDateForStep(i - 1);
                        const beginningPrincipalCents = remainingPrincipalCents;

                        const principalComponentCents = isFinal
                            ? (principalCents - accumulatedPrincipalCents)
                            : regularPrincipalCents;

                        const interestComponentCents = isFinal
                            ? (totalInterestCents - accumulatedInterestCents)
                            : regularInterestCents;

                        const scheduledPaymentCents = principalComponentCents + interestComponentCents;
                        const endingPrincipalCents = beginningPrincipalCents - principalComponentCents;

                        accumulatedPrincipalCents += principalComponentCents;
                        accumulatedInterestCents += interestComponentCents;
                        remainingPrincipalCents = endingPrincipalCents;

                        schedule.push({
                            installmentNumber: i,
                            dueDate,
                            beginningPrincipalCents,
                            principalComponentCents,
                            interestComponentCents,
                            scheduledPaymentCents,
                            endingPrincipalCents
                        });
                    }
                }

                return {
                    interestCalculationMethod: method,
                    paymentFrequency: freq,
                    principalCents,
                    monthlyRatePercent: Number(monthlyRatePercent),
                    monthlyInterestCents,
                    monthsCount,
                    installmentsCount,
                    totalInterestCents,
                    totalRepaymentCents,
                    regularPaymentCents: schedule[0].scheduledPaymentCents,
                    finalPaymentCents: schedule[schedule.length - 1].scheduledPaymentCents,
                    firstPaymentDateISO,
                    estimatedPayoffDate: schedule[schedule.length - 1].dueDate,
                    schedule
                };
            }
        };
