/**
 * orders.js — Centralized event delegation for inline & cart-page steppers,
 * navbar badge sync, checkout address/payment modal, and invoice printing.
 */

(function () {
    "use strict";

    function updateNavCartBadge(cartCount) {
        const badge = document.getElementById("nav-cart-badge");
        if (!badge) return;
        const count = Number(cartCount) || 0;
        badge.textContent = String(count);
        badge.classList.toggle("is-hidden", count <= 0);
        const link = badge.closest("a");
        if (link) {
            link.setAttribute("aria-label", `Shopping cart (${count} items)`);
        }
    }

    function formatCurrency(amount) {
        const parsed = Number(amount);
        if (Number.isNaN(parsed)) return String(amount || "0.00");
        return parsed.toFixed(2);
    }

    function buildItemUrl(template, itemId) {
        return template ? template.replace("/0/", `/${itemId}/`) : "";
    }

    function buildTrashSvg() {
        const ns = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(ns, "svg");
        svg.setAttribute("class", "cart-inline-trash");
        svg.setAttribute("viewBox", "0 0 20 20");
        svg.setAttribute("fill", "none");
        svg.setAttribute("stroke", "currentColor");
        svg.setAttribute("stroke-width", "1.8");
        svg.setAttribute("aria-hidden", "true");
        const path = document.createElementNS(ns, "path");
        path.setAttribute("stroke-linecap", "round");
        path.setAttribute("stroke-linejoin", "round");
        path.setAttribute(
            "d",
            "M3.5 5.5h13m-9.5 0V4a1 1 0 011-1h4a1 1 0 011 1v1.5m-7 0l.75 10a1 1 0 001 .93h5.5a1 1 0 001-.93l.75-10"
        );
        svg.appendChild(path);
        return svg;
    }

    function buildAddButton(slot) {
        const isCompact = slot.dataset.compact === "true";
        const inStock = slot.dataset.inStock !== "false";
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `btn btn-primary${isCompact ? " btn-sm" : ""} cart-add-btn`;
        btn.dataset.action = "add-to-cart";
        btn.dataset.bookId = slot.dataset.bookId || "";
        btn.dataset.cartAddUrl = slot.dataset.cartAddUrl || "";
        btn.dataset.bookSlug = slot.dataset.bookSlug || "";
        btn.dataset.bookTitle = slot.dataset.bookTitle || "Book";
        btn.disabled = !inStock;
        btn.textContent = inStock ? "Add to Cart" : isCompact ? "Unavailable" : "Out of Stock";
        return btn;
    }

    function buildInlineStepper(slot, qty) {
        const isCompact = slot.dataset.compact === "true";
        const stock = Number(slot.dataset.bookStock || 0);
        const title = slot.dataset.bookTitle || "Book";

        const group = document.createElement("div");
        group.className = `cart-inline-stepper${isCompact ? " cart-inline-stepper--compact" : ""}`;
        group.setAttribute("role", "group");
        group.setAttribute("aria-label", `Cart quantity for ${title}`);

        const decBtn = document.createElement("button");
        decBtn.type = "button";
        decBtn.className = "cart-inline-btn";
        decBtn.dataset.action = "inline-qty-dec";
        decBtn.setAttribute("aria-label", `Decrease or remove ${title} from cart`);
        if (qty <= 1) {
            decBtn.appendChild(buildTrashSvg());
        } else {
            const minus = document.createElement("span");
            minus.className = "cart-inline-minus";
            minus.setAttribute("aria-hidden", "true");
            minus.textContent = "\u2212";
            decBtn.appendChild(minus);
        }

        const qtySpan = document.createElement("span");
        qtySpan.className = "cart-inline-qty";
        qtySpan.setAttribute("aria-live", "polite");
        qtySpan.textContent = String(qty);

        const incBtn = document.createElement("button");
        incBtn.type = "button";
        incBtn.className = "cart-inline-btn";
        incBtn.dataset.action = "inline-qty-inc";
        incBtn.setAttribute("aria-label", `Increase quantity of ${title}`);
        incBtn.textContent = "+";
        incBtn.disabled = stock > 0 && qty >= stock;

        group.appendChild(decBtn);
        group.appendChild(qtySpan);
        group.appendChild(incBtn);
        return group;
    }

    function syncInlineCartSlots(bookId, itemId, qty) {
        const slots = document.querySelectorAll(`.cart-action-slot[data-book-id="${bookId}"]`);
        slots.forEach((slot) => {
            const numericQty = Number(qty) || 0;
            if (numericQty <= 0 || !itemId) {
                slot.dataset.itemId = "";
                slot.dataset.updateUrl = "";
                slot.dataset.removeUrl = "";
                slot.replaceChildren(buildAddButton(slot));
                return;
            }

            slot.dataset.itemId = String(itemId);
            slot.dataset.updateUrl = buildItemUrl(slot.dataset.updateUrlTemplate, itemId);
            slot.dataset.removeUrl = buildItemUrl(slot.dataset.removeUrlTemplate, itemId);
            slot.replaceChildren(buildInlineStepper(slot, numericQty));
        });
    }

    function updateCartSummaryDOM(data) {
        const countEl = document.getElementById("cart-summary-count");
        const subtotalEl = document.getElementById("cart-summary-subtotal");
        const discountRowEl = document.getElementById("cart-summary-discount-row");
        const discountEl = document.getElementById("cart-summary-discount");
        const deliveryEl = document.getElementById("cart-summary-delivery");
        const totalEl = document.getElementById("cart-summary-total");
        const progressEl = document.getElementById("delivery-progress-bar");
        const progressCopyEl = document.getElementById("delivery-progress-copy");

        if (countEl) {
            const count = Number(data.cart_count) || 0;
            countEl.textContent = `${count} item${count === 1 ? "" : "s"}`;
        }
        if (subtotalEl) subtotalEl.textContent = `\u20B9${formatCurrency(data.subtotal_amount)}`;
        const discountAmt = Number(data.discount_amount) || 0;
        if (discountRowEl && discountEl) {
            discountRowEl.classList.toggle("is-hidden", discountAmt <= 0);
            discountEl.textContent = `\u2212\u20B9${formatCurrency(discountAmt)}`;
        }
        if (deliveryEl) {
            const fee = Number(data.delivery_fee) || 0;
            deliveryEl.textContent = fee <= 0 ? "Free" : `\u20B9${formatCurrency(fee)}`;
        }
        if (totalEl) totalEl.textContent = `\u20B9${formatCurrency(data.total_amount)}`;
        if (progressEl && typeof data.free_delivery_pct === "number") {
            progressEl.value = data.free_delivery_pct;
            const wrap = progressEl.closest(".delivery-nudge");
            if (wrap) wrap.classList.toggle("is-unlocked", Boolean(data.free_delivery_unlocked));
        }
        if (progressCopyEl) {
            progressCopyEl.textContent = data.free_delivery_unlocked
                ? "Free Archival Delivery unlocked! (Orders \u20B9499+)"
                : `Add \u20B9${formatCurrency(data.free_delivery_remaining)} more for Free Delivery (orders below \u20B9499 incur \u20B949)`;
        }
        if (data.coupon_error && window.OBS) {
            window.OBS.showToast(data.coupon_error, "warning");
        }
    }

    async function handleAddToCart(trigger) {
        const url = trigger.dataset.cartAddUrl;
        const bookId = trigger.dataset.bookId;
        const bookTitle = trigger.dataset.bookTitle || "Book";
        if (!url || !window.OBS) return;

        trigger.disabled = true;
        try {
            const data = await window.OBS.apiFetch(url, {
                method: "POST",
                body: JSON.stringify({ quantity: 1 }),
            });
            updateNavCartBadge(data.cart_count);
            if (bookId && data.item_id) {
                syncInlineCartSlots(bookId, data.item_id, data.item_qty);
            }
            window.OBS.showToast(
                `Added "${bookTitle}" to your cart (${data.item_qty} in cart).`,
                "success"
            );
        } catch (err) {
            if (err && err.status === 401 && window.OBS.redirectToLogin) {
                window.OBS.redirectToLogin(err.loginUrl);
            }
        } finally {
            trigger.disabled = false;
        }
    }

    async function handleInlineStepper(trigger, delta) {
        const slot = trigger.closest(".cart-action-slot");
        if (!slot || !window.OBS) return;

        const bookId = slot.dataset.bookId;
        const itemId = slot.dataset.itemId;
        const qtyEl = slot.querySelector(".cart-inline-qty");
        const currentQty = Number(qtyEl ? qtyEl.textContent : 1) || 1;
        const nextQty = currentQty + delta;
        const isRemoving = nextQty <= 0;
        const targetUrl = isRemoving ? slot.dataset.removeUrl : slot.dataset.updateUrl;
        if (!targetUrl) return;

        trigger.disabled = true;
        try {
            const options = isRemoving
                ? { method: "POST" }
                : { method: "POST", body: JSON.stringify({ quantity: nextQty }) };
            const data = await window.OBS.apiFetch(targetUrl, options);
            updateNavCartBadge(data.cart_count);
            if (data.removed) {
                syncInlineCartSlots(bookId, "", 0);
                window.OBS.showToast("Removed from your cart.", "info");
            } else {
                syncInlineCartSlots(bookId, itemId, data.item_qty);
            }
        } catch (err) {
            if (err && err.status === 401 && window.OBS.redirectToLogin) {
                window.OBS.redirectToLogin(err.loginUrl);
            }
        } finally {
            if (slot.isConnected) {
                const stock = Number(slot.dataset.bookStock || 0);
                const latestQtyEl = slot.querySelector(".cart-inline-qty");
                const incBtn = slot.querySelector('[data-action="inline-qty-inc"]');
                const latestQty = Number(latestQtyEl ? latestQtyEl.textContent : 0) || 0;
                if (incBtn) {
                    incBtn.disabled = stock > 0 && latestQty >= stock;
                } else if (trigger.isConnected) {
                    trigger.disabled = false;
                }
            }
        }
    }

    async function handleUpdateCartQty(trigger, delta) {
        const row = trigger.closest(".cart-item-card");
        if (!row || !window.OBS) return;

        const updateUrl = row.dataset.updateUrl;
        const qtyEl = row.querySelector(".cart-qty-value");
        const currentQty = Number(qtyEl ? qtyEl.textContent : 1) || 1;
        const nextQty = currentQty + delta;
        if (!updateUrl) return;

        trigger.disabled = true;
        try {
            const data = await window.OBS.apiFetch(updateUrl, {
                method: "POST",
                body: JSON.stringify({ quantity: nextQty }),
            });
            updateNavCartBadge(data.cart_count);

            if (data.removed) {
                row.remove();
                updateCartSummaryDOM(data);
                window.OBS.showToast("Item removed from your cart.", "info");
                if (Number(data.cart_count) === 0) window.location.reload();
                return;
            }

            if (qtyEl) qtyEl.textContent = String(data.item_qty);
            const subtotalEl = row.querySelector(".cart-item-subtotal");
            if (subtotalEl) subtotalEl.textContent = `\u20B9${formatCurrency(data.sub_total)}`;
            updateCartSummaryDOM(data);
        } catch (err) {
            if (err && err.status === 401 && window.OBS.redirectToLogin) {
                window.OBS.redirectToLogin(err.loginUrl);
            }
        } finally {
            trigger.disabled = false;
        }
    }

    async function handleRemoveCartItem(trigger) {
        const row = trigger.closest(".cart-item-card");
        if (!row || !window.OBS) return;

        const removeUrl = row.dataset.removeUrl;
        if (!removeUrl) return;

        trigger.disabled = true;
        try {
            const data = await window.OBS.apiFetch(removeUrl, { method: "POST" });
            updateNavCartBadge(data.cart_count);
            row.remove();
            updateCartSummaryDOM(data);
            window.OBS.showToast("Removed item from cart.", "info");
            if (Number(data.cart_count) === 0) window.location.reload();
        } catch (err) {
            if (err && err.status === 401 && window.OBS.redirectToLogin) {
                window.OBS.redirectToLogin(err.loginUrl);
            }
        } finally {
            trigger.disabled = false;
        }
    }

    function syncCheckoutAddressPanel() {
        const panel = document.getElementById("checkout-new-address-panel");
        const selected = document.querySelector('input[name="address_choice"]:checked');
        if (!panel || !selected) return;

        const isNew = selected.value === "new";
        panel.classList.toggle("is-hidden", !isNew);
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
                : `Proceed to Pay \u2014 \u20B9${amount}`;
    }

    function resetGatewayModalState(mode) {
        const normalized = mode === "CARD" ? "CARD" : "UPI";
        const upiPanel = document.getElementById("gateway-panel-upi");
        const cardPanel = document.getElementById("gateway-panel-card");
        const processing = document.getElementById("gateway-processing-state");
        if (processing) processing.classList.add("is-hidden");
        if (upiPanel) upiPanel.classList.toggle("is-active", normalized === "UPI");
        if (cardPanel) cardPanel.classList.toggle("is-active", normalized === "CARD");

        document.querySelectorAll('[data-action="authorize-gateway-payment"]').forEach((btn) => {
            btn.disabled = false;
        });

        document.querySelectorAll('[data-action="switch-gateway-tab"]').forEach((tab) => {
            const active = tab.dataset.mode === normalized;
            tab.classList.toggle("is-active", active);
            tab.setAttribute("aria-selected", String(active));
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

    async function submitCheckoutAjax(form) {
        if (!form || !window.OBS || form.dataset.submitting === "true") return;
        form.dataset.submitting = "true";
        const submitBtn = document.getElementById("checkout-submit-btn");
        if (submitBtn) submitBtn.disabled = true;
        let navigating = false;

        try {
            const data = await window.OBS.apiFetch(form.action, {
                method: "POST",
                body: new FormData(form),
            });
            if (data && data.redirect_url) {
                navigating = true;
                window.location.replace(data.redirect_url);
            }
        } catch (err) {
            const modal = document.getElementById("payment-gateway-modal");
            if (modal && modal.open && typeof modal.close === "function") {
                modal.close();
            }
            if (err && err.payload && err.payload.refresh) {
                navigating = true;
                window.setTimeout(() => {
                    window.location.replace(window.location.href);
                }, 1200);
            }
        } finally {
            if (!navigating) {
                setCheckoutSubmitEnabled(true);
            }
        }
    }

    function isValidExpiry(mmYy) {
        const match = /^(0[1-9]|1[0-2])\/(\d{2})$/.exec((mmYy || "").trim());
        if (!match) return false;
        const expMonth = Number(match[1]);
        const expYear = 2000 + Number(match[2]);
        const now = new Date();
        const currentYear = now.getFullYear();
        const currentMonth = now.getMonth() + 1;
        return expYear > currentYear || (expYear === currentYear && expMonth >= currentMonth);
    }

    function authorizeGatewayPayment(mode) {
        const form = document.getElementById("checkout-form");
        const modal = document.getElementById("payment-gateway-modal");
        const upiPanel = document.getElementById("gateway-panel-upi");
        const cardPanel = document.getElementById("gateway-panel-card");
        const processing = document.getElementById("gateway-processing-state");
        if (!form) return;

        if (mode === "UPI") {
            const upiInput = document.getElementById("gateway-upi-id");
            const upiVal = (upiInput ? upiInput.value : "").trim();
            if (!/^[a-zA-Z0-9.\-_]{2,}@[a-zA-Z]{2,}$/.test(upiVal)) {
                if (window.OBS) window.OBS.showToast("Enter a valid UPI ID (e.g. reader@okicici).", "warning");
                return;
            }
        } else {
            const cardNo = document.getElementById("gateway-card-number");
            const expiry = document.getElementById("gateway-card-expiry");
            const cvv = document.getElementById("gateway-card-cvv");
            const cardName = document.getElementById("gateway-card-name");
            const digitsOnly = (cardNo ? cardNo.value : "").replace(/[\s-]+/g, "");
            if (!/^\d{16}$/.test(digitsOnly)) {
                if (window.OBS) window.OBS.showToast("Enter a valid 16-digit card number.", "warning");
                return;
            }
            if (!isValidExpiry(expiry ? expiry.value : "")) {
                if (window.OBS) window.OBS.showToast("Enter a valid non-expired MM/YY date.", "warning");
                return;
            }
            if (!/^\d{3}$/.test((cvv ? cvv.value : "").trim())) {
                if (window.OBS) window.OBS.showToast("Enter a valid 3-digit CVV.", "warning");
                return;
            }
            if (!cardName || cardName.value.trim().length < 2) {
                if (window.OBS) window.OBS.showToast("Enter the cardholder name.", "warning");
                return;
            }
        }

        if (upiPanel) upiPanel.classList.remove("is-active");
        if (cardPanel) cardPanel.classList.remove("is-active");
        if (processing) processing.classList.remove("is-hidden");
        document.querySelectorAll('[data-action="authorize-gateway-payment"]').forEach((btn) => {
            btn.disabled = true;
        });

        window.setTimeout(() => {
            if (modal && modal.open && typeof modal.close === "function") {
                modal.close();
            }
            submitCheckoutAjax(form);
        }, 1000);
    }

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-action]");
        if (!trigger) return;

        const action = trigger.dataset.action;
        if (action === "add-to-cart") {
            event.preventDefault();
            handleAddToCart(trigger);
        } else if (action === "inline-qty-dec") {
            event.preventDefault();
            handleInlineStepper(trigger, -1);
        } else if (action === "inline-qty-inc") {
            event.preventDefault();
            handleInlineStepper(trigger, 1);
        } else if (action === "cart-qty-dec") {
            event.preventDefault();
            handleUpdateCartQty(trigger, -1);
        } else if (action === "cart-qty-inc") {
            event.preventDefault();
            handleUpdateCartQty(trigger, 1);
        } else if (action === "cart-remove-item") {
            event.preventDefault();
            handleRemoveCartItem(trigger);
        } else if (action === "print-invoice") {
            event.preventDefault();
            window.print();
        } else if (action === "switch-gateway-tab") {
            resetGatewayModalState(trigger.dataset.mode || "UPI");
        } else if (action === "close-payment-modal") {
            const modal = document.getElementById("payment-gateway-modal");
            if (modal && modal.open) modal.close();
            setCheckoutSubmitEnabled(true);
        } else if (action === "checkout-blocked-link") {
            event.preventDefault();
            if (window.OBS) {
                window.OBS.showToast("Please adjust item quantities to match available stock.", "warning");
            }
        } else if (action === "select-upi-app") {
            const upiInput = document.getElementById("gateway-upi-id");
            const suffix = trigger.dataset.upiSuffix || "@okicici";
            if (upiInput) {
                const handle = (upiInput.value.split("@")[0] || "reader").trim() || "reader";
                upiInput.value = `${handle}${suffix}`;
            }
            document.querySelectorAll('[data-action="select-upi-app"]').forEach((btn) => {
                btn.classList.toggle("is-selected", btn === trigger);
            });
        } else if (action === "authorize-gateway-payment") {
            authorizeGatewayPayment(trigger.dataset.mode || "UPI");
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
        if (!form || form.id !== "checkout-form") return;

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

    function initCheckoutModalGuards() {
        const modal = document.getElementById("payment-gateway-modal");
        if (!modal || modal.dataset.bound === "true") return;
        modal.dataset.bound = "true";
        modal.addEventListener("close", () => {
            const form = document.getElementById("checkout-form");
            if (form && form.dataset.submitting !== "true") {
                setCheckoutSubmitEnabled(true);
            }
        });
    }

    document.addEventListener("obs:state-refreshed", (event) => {
        const state = event.detail || {};
        if (typeof state.cart_item_count === "number") {
            updateNavCartBadge(state.cart_item_count);
        }
        const byBook = state.cart_items_by_book || {};
        document.querySelectorAll(".cart-action-slot[data-book-id]").forEach((slot) => {
            const bookId = slot.dataset.bookId;
            const entry = byBook[bookId];
            if (entry) {
                syncInlineCartSlots(bookId, entry.item_id, entry.quantity);
            } else {
                syncInlineCartSlots(bookId, "", 0);
            }
        });
    });

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => {
            syncCheckoutAddressPanel();
            syncCheckoutButtonLabel();
            initCheckoutModalGuards();
        });
    } else {
        syncCheckoutAddressPanel();
        syncCheckoutButtonLabel();
        initCheckoutModalGuards();
    }
})();
