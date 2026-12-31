/**
 * checkout.js — Checkout address selection, signed summary refresh, and simulated
 * payment modal. Loaded exclusively on /orders/checkout/.
 */

(function () {
    "use strict";

    const EDITORIAL_EASING = "cubic-bezier(0.23, 1, 0.32, 1)";
    let pendingCheckout = null;

    function isReducedMotion() {
        if (window.OBS && typeof window.OBS.prefersReducedMotion === "function") {
            return window.OBS.prefersReducedMotion();
        }
        return Boolean(
            window.matchMedia &&
                window.matchMedia("(prefers-reduced-motion: reduce)").matches
        );
    }

    function syncCheckoutAddressPanel() {
        const panel = document.getElementById("checkout-new-address-panel");
        const selected = document.querySelector('input[name="address_choice"]:checked');
        if (!panel || !selected) return;

        const wasHidden = panel.classList.contains("is-hidden");
        const isNew = selected.value === "new";
        panel.classList.toggle("is-hidden", !isNew);
        if (wasHidden && isNew && !isReducedMotion() && typeof panel.animate === "function") {
            panel.animate(
                [
                    { opacity: 0, transform: "translateY(-4px)" },
                    { opacity: 1, transform: "translateY(0)" },
                ],
                { duration: 180, easing: EDITORIAL_EASING }
            );
        }

        panel.querySelectorAll("input, textarea, select").forEach((el) => {
            el.disabled = !isNew;
        });
        const requiredNames = ["recipient_name", "phone_number", "address_line", "city", "state", "pincode"];
        requiredNames.forEach((fieldName) => {
            const input = panel.querySelector(`[name="${fieldName}"]`);
            if (input) input.required = isNew;
        });
    }

    function syncCheckoutButtonLabel() {
        const form = document.getElementById("checkout-form");
        const submitBtn = document.getElementById("checkout-submit-btn");
        const methodInput = document.querySelector('input[name="payment_method"]:checked');
        if (!form || !submitBtn || !methodInput) return;

        const amount = form.dataset.payableAmount || "0.00";
        submitBtn.textContent =
            methodInput.value === "COD"
                ? `Place Order \u2014 \u20B9${amount}`
                : `Simulate Payment \u2014 \u20B9${amount}`;
    }

    function resetGatewayModalState(mode) {
        const normalized = mode === "CARD" ? "CARD" : "UPI";
        const upiPanel = document.getElementById("gateway-panel-upi");
        const cardPanel = document.getElementById("gateway-panel-card");
        const processing = document.getElementById("gateway-processing-state");
        if (processing) processing.classList.add("is-hidden");
        if (upiPanel) {
            upiPanel.classList.toggle("is-active", normalized === "UPI");
            upiPanel.hidden = normalized !== "UPI";
        }
        if (cardPanel) {
            cardPanel.classList.toggle("is-active", normalized === "CARD");
            cardPanel.hidden = normalized !== "CARD";
        }

        document.querySelectorAll('[data-action="authorize-gateway-payment"]').forEach((btn) => {
            btn.disabled = false;
        });

        document.querySelectorAll('[data-action="switch-gateway-tab"]').forEach((tab) => {
            const active = tab.dataset.mode === normalized;
            tab.classList.toggle("is-active", active);
            tab.setAttribute("aria-selected", String(active));
            tab.tabIndex = active ? 0 : -1;
        });

        const radio = document.querySelector(`input[name="payment_method"][value="${normalized}"]`);
        if (radio) radio.checked = true;
        syncCheckoutButtonLabel();
    }

    function openPaymentGatewayModal(mode) {
        const modal = document.getElementById("payment-gateway-modal");
        if (!modal) return;
        resetGatewayModalState(mode);
        if (typeof modal.showModal === "function" && !modal.open) {
            modal.showModal();
        }
    }

    function setCheckoutSubmitEnabled(enabled) {
        const form = document.getElementById("checkout-form");
        const submitBtn = document.getElementById("checkout-submit-btn");
        if (form && enabled) {
            delete form.dataset.submitting;
        }
        if (submitBtn) {
            submitBtn.disabled = !enabled;
        }
    }

    function checkoutError(message, errors = {}) {
        const form = document.getElementById("checkout-form");
        const summary = document.getElementById("checkout-feedback");
        summary.hidden = false;
        summary.textContent = message;
        let first;
        for (const [name, messages] of Object.entries(errors)) {
            const input = form.querySelector('[name="' + CSS.escape(name) + '"]:not([type=hidden]):enabled');
            if (!input) continue;
            const error = document.createElement("p");
            error.id = "checkout-error-" + name;
            error.className = "field-error";
            error.textContent = messages.join(" ");
            input.setAttribute("aria-invalid", "true");
            input.setAttribute("aria-describedby", error.id);
            (input.closest(".form-field") || input.parentElement).append(error);
            first ||= input;
        }
        (first || summary).focus();
    }

    async function refreshSummary() {
        const next = await window.OBS.performAjaxSwap(location.href, { cache: "no-store" }, "#checkout-summary", "h2");
        if (!next) return false;
        const form = document.getElementById("checkout-form");
        const { quote, total, code, count } = next.dataset;
        form.elements.quote.value = quote;
        form.elements.coupon_code.value = code;
        form.elements.expected_total.value = total;
        form.dataset.payableAmount = total;
        document.querySelectorAll("[data-payment-amount]").forEach((el) => {
            el.textContent = total;
        });
        if (window.OBSOrders && typeof window.OBSOrders.updateNavCartBadge === "function") {
            window.OBSOrders.updateNavCartBadge(Number(count));
        }
        syncCheckoutButtonLabel();
        return true;
    }

    async function submitCheckoutAjax(form) {
        if (!form || pendingCheckout || (window.OBSOrders && window.OBSOrders.isCartBusy())) return;
        form.querySelectorAll('[aria-invalid="true"]').forEach((input) => {
            input.removeAttribute("aria-invalid");
            input.removeAttribute("aria-describedby");
        });
        form.querySelectorAll(".field-error:not(#checkout-feedback), .form-errors-box").forEach((node) => node.remove());
        document.getElementById("checkout-feedback").hidden = true;
        const controller = new AbortController();
        pendingCheckout = controller;
        const modal = document.getElementById("payment-gateway-modal");
        const stop = document.getElementById("stop-checkout");
        stop.hidden = modal.open;
        form.dataset.submitting = "true";
        setCheckoutSubmitEnabled(false);
        form.setAttribute("aria-busy", "true");
        modal.querySelectorAll('[role="tab"]').forEach((tab) => {
            tab.disabled = true;
        });
        const timeout = setTimeout(() => controller.abort(), 30000);
        try {
            const data = await window.OBS.apiFetch(form.action, {
                method: "POST",
                body: new FormData(form),
                signal: controller.signal,
            });
            if (!data.redirect_url) throw new Error("Missing order confirmation");
            window.location.replace(data.redirect_url);
        } catch (error) {
            if (modal.open) modal.close();
            if (error.payload?.refresh && error.status === 422) await refreshSummary();
            const message = error.status
                ? error.message
                : "Confirmation interrupted. Check My Orders before retrying. Your order may have been placed.";
            checkoutError(message, error.payload?.field_errors);
        } finally {
            clearTimeout(timeout);
            pendingCheckout = null;
            stop.hidden = true;
            form.removeAttribute("aria-busy");
            modal.querySelectorAll('[role="tab"]').forEach((tab) => {
                tab.disabled = false;
            });
            setCheckoutSubmitEnabled(true);
        }
    }

    function authorizeGatewayPayment(mode) {
        const form = document.getElementById("checkout-form");
        const upiPanel = document.getElementById("gateway-panel-upi");
        const cardPanel = document.getElementById("gateway-panel-card");
        const processing = document.getElementById("gateway-processing-state");
        if (!form) return;

        const selected = form.querySelector('input[name="payment_method"][value="' + mode + '"]');
        if (!selected || form.dataset.submitting === "true") return;
        selected.checked = true;
        if (upiPanel) upiPanel.hidden = true;
        if (cardPanel) cardPanel.hidden = true;
        if (processing) processing.classList.remove("is-hidden");
        submitCheckoutAjax(form);
    }

    document.addEventListener("cancel", (event) => {
        if (event.target.id === "payment-gateway-modal") pendingCheckout?.abort();
    }, true);

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-action]");
        if (!trigger) return;
        const action = trigger.dataset.action;
        if (action === "stop-checkout") {
            pendingCheckout?.abort();
        } else if (action === "switch-gateway-tab") {
            resetGatewayModalState(trigger.dataset.mode || "UPI");
        } else if (action === "close-payment-modal") {
            const modal = document.getElementById("payment-gateway-modal");
            pendingCheckout?.abort();
            if (modal && modal.open) modal.close();
        } else if (action === "authorize-gateway-payment") {
            authorizeGatewayPayment(trigger.dataset.mode || "UPI");
        }
    });

    document.addEventListener("keydown", (event) => {
        const tab = event.target.closest('.payment-modal-tab[role="tab"]');
        if (!tab) return;
        const tabs = Array.from(document.querySelectorAll('.payment-modal-tab[role="tab"]'));
        const idx = tabs.indexOf(tab);
        if (idx === -1 || !tabs.length) return;
        let nextIdx = -1;
        if (event.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
        else if (event.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
        else if (event.key === "Home") nextIdx = 0;
        else if (event.key === "End") nextIdx = tabs.length - 1;
        if (nextIdx >= 0) {
            event.preventDefault();
            const nextTab = tabs[nextIdx];
            resetGatewayModalState(nextTab.dataset.mode || "UPI");
            nextTab.focus();
        }
    });

    document.addEventListener("change", (event) => {
        if (event.target.matches('input[name="address_choice"]')) {
            syncCheckoutAddressPanel();
        } else if (event.target.matches('input[name="payment_method"]')) {
            syncCheckoutButtonLabel();
        }
    });

    document.addEventListener("submit", (event) => {
        const form = event.target;
        if (form.id !== "checkout-form") return;
        event.preventDefault();
        if (!form.reportValidity()) {
            setCheckoutSubmitEnabled(true);
            return;
        }
        const methodInput = form.querySelector('input[name="payment_method"]:checked');
        if (!methodInput || methodInput.value === "COD") {
            submitCheckoutAjax(form);
            return;
        }
        openPaymentGatewayModal(methodInput.value);
    });

    function initCheckoutUI() {
        syncCheckoutAddressPanel();
        syncCheckoutButtonLabel();
    }

    document.addEventListener("obs:dom-swapped", initCheckoutUI);

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initCheckoutUI);
    } else {
        initCheckoutUI();
    }

    window.OBSCheckout = {
        refreshSummary,
        isPending: () => Boolean(pendingCheckout),
        setSubmitEnabled: setCheckoutSubmitEnabled,
    };
})();
