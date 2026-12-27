/**
 * orders.js — Centralized event delegation for inline & cart-page steppers,
 * book-cover fly-to-cart WAAPI animation, smooth cart row removal,
 * navbar badge sync, checkout address/payment modal, and invoice printing.
 */

(function () {
    "use strict";

    const EDITORIAL_EASING = "cubic-bezier(0.23, 1, 0.32, 1)";

    function isReducedMotion() {
        if (window.OBS && typeof window.OBS.prefersReducedMotion === "function") {
            return window.OBS.prefersReducedMotion();
        }
        return Boolean(
            window.matchMedia &&
                window.matchMedia("(prefers-reduced-motion: reduce)").matches
        );
    }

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

    function popNavCartBadge() {
        if (isReducedMotion()) return;
        const badge = document.getElementById("nav-cart-badge");
        if (!badge || typeof badge.animate !== "function") return;
        badge.animate(
            [
                { transform: "scale(1)" },
                { transform: "scale(1.28)", offset: 0.45 },
                { transform: "scale(1)" },
            ],
            { duration: 280, easing: EDITORIAL_EASING }
        );
    }

    function animateFlyToCart(trigger) {
        if (isReducedMotion()) return;
        if (!trigger) {
            popNavCartBadge();
            return;
        }

        const scope =
            trigger.closest(".book-card, .book-detail-layout, .cart-item-card, .cart-item-row, .shelf-card") ||
            document;
        const cover = scope.querySelector(".book-cover-img") || scope.querySelector(".book-cover-frame");
        const badge = document.getElementById("nav-cart-badge");
        const cartLink = document.querySelector(".nav-cart-icon-link");
        const targetEl = badge && badge.getBoundingClientRect().width > 0 ? badge : cartLink;

        if (!cover || !targetEl || typeof cover.animate !== "function") {
            popNavCartBadge();
            return;
        }

        const rect = cover.getBoundingClientRect();
        const dstRect = targetEl.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0 || dstRect.width <= 0) {
            popNavCartBadge();
            return;
        }

        const clone = document.createElement("div");
        clone.className = "fly-to-cart-clone";
        clone.setAttribute("aria-hidden", "true");

        const imgSource = cover.tagName === "IMG" ? cover : cover.querySelector("img");
        if (imgSource) {
            const imgClone = imgSource.cloneNode(false);
            imgClone.removeAttribute("id");
            imgClone.setAttribute("alt", "");
            imgClone.className = "fly-to-cart-clone-img";
            clone.appendChild(imgClone);
        } else {
            const fallbackSource = cover.querySelector(".book-cover-fallback") || cover;
            const fallbackClone = fallbackSource.cloneNode(true);
            fallbackClone.removeAttribute("id");
            if (fallbackClone.querySelectorAll) {
                fallbackClone.querySelectorAll("[id]").forEach((el) => el.removeAttribute("id"));
            }
            clone.appendChild(fallbackClone);
        }
        document.body.appendChild(clone);

        const thumbWidth = 52;
        const thumbHeight = 78;
        const startX = rect.left + rect.width / 2 - thumbWidth / 2;
        const startY = rect.top + rect.height / 2 - thumbHeight / 2;
        const endX = dstRect.left + dstRect.width / 2 - thumbWidth / 2;
        const endY = dstRect.top + dstRect.height / 2 - thumbHeight / 2;
        const midX = startX + (endX - startX) * 0.45;
        const midY = Math.min(startY, endY) - 32;

        const anim = clone.animate(
            [
                {
                    transform: `translate3d(${startX}px, ${startY}px, 0) scale(1)`,
                    opacity: 0.96,
                },
                {
                    transform: `translate3d(${midX}px, ${midY}px, 0) scale(0.72) rotate(-4deg)`,
                    opacity: 0.9,
                    offset: 0.45,
                },
                {
                    transform: `translate3d(${endX}px, ${endY}px, 0) scale(0.32) rotate(0deg)`,
                    opacity: 0,
                },
            ],
            {
                duration: 420,
                easing: EDITORIAL_EASING,
                fill: "forwards",
            }
        );

        const cleanup = () => {
            if (clone.isConnected) clone.remove();
            popNavCartBadge();
        };
        anim.addEventListener("finish", cleanup, { once: true });
        anim.addEventListener("cancel", cleanup, { once: true });
    }

    function animateQtyPop(el, delta) {
        if (!el || isReducedMotion() || typeof el.animate !== "function") return;
        const offsetY = delta >= 0 ? 6 : -6;
        el.animate(
            [
                { opacity: 0.35, transform: `translateY(${offsetY}px) scale(0.92)` },
                { opacity: 1, transform: "translateY(0) scale(1)" },
            ],
            { duration: 180, easing: EDITORIAL_EASING }
        );
    }

    function setTextWithPulse(el, nextText) {
        if (!el) return;
        const changed = el.textContent !== nextText;
        el.textContent = nextText;
        if (changed && !isReducedMotion() && typeof el.animate === "function") {
            el.animate(
                [
                    { opacity: 0.5, transform: "scale(0.97)" },
                    { opacity: 1, transform: "scale(1.03)", offset: 0.45 },
                    { opacity: 1, transform: "scale(1)" },
                ],
                { duration: 260, easing: EDITORIAL_EASING }
            );
        }
    }

    function animateCartRowRemoval(row) {
        if (!row) return Promise.resolve();
        if (isReducedMotion() || typeof row.animate !== "function") {
            row.remove();
            return Promise.resolve();
        }
        const anim = row.animate(
            [
                { opacity: 1, transform: "translateX(0)" },
                { opacity: 0, transform: "translateX(-16px)" },
            ],
            { duration: 220, easing: EDITORIAL_EASING, fill: "forwards" }
        );
        return anim.finished.catch(() => {}).then(() => {
            if (row.isConnected) row.remove();
        });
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
        qtySpan.className = "cart-inline-qty cart-stepper-qty";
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

    function syncInlineCartSlots(bookId, itemId, qty, delta = 0) {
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
            if (delta !== 0) {
                const qtyEl = slot.querySelector(".cart-inline-qty, .cart-stepper-qty");
                animateQtyPop(qtyEl, delta);
            }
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
            setTextWithPulse(countEl, `${count} item${count === 1 ? "" : "s"}`);
        }
        if (subtotalEl) {
            setTextWithPulse(subtotalEl, `\u20B9${formatCurrency(data.subtotal_amount)}`);
        }
        const discountAmt = Number(data.discount_amount) || 0;
        if (discountRowEl && discountEl) {
            discountRowEl.classList.toggle("is-hidden", discountAmt <= 0);
            setTextWithPulse(discountEl, `\u2212\u20B9${formatCurrency(discountAmt)}`);
        }
        if (deliveryEl) {
            const fee = Number(data.delivery_fee) || 0;
            setTextWithPulse(deliveryEl, fee <= 0 ? "Free" : `\u20B9${formatCurrency(fee)}`);
        }
        if (totalEl) {
            setTextWithPulse(totalEl, `\u20B9${formatCurrency(data.total_amount)}`);
        }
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
            animateFlyToCart(trigger);
            if (bookId && data.item_id) {
                syncInlineCartSlots(bookId, data.item_id, data.item_qty, 1);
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
        const qtyEl = slot.querySelector(".cart-inline-qty, .cart-stepper-qty");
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
                syncInlineCartSlots(bookId, "", 0, 0);
                window.OBS.showToast("Removed from your cart.", "info");
            } else {
                syncInlineCartSlots(bookId, itemId, data.item_qty, delta);
            }
        } catch (err) {
            if (err && err.status === 401 && window.OBS.redirectToLogin) {
                window.OBS.redirectToLogin(err.loginUrl);
            }
        } finally {
            if (slot.isConnected) {
                const stock = Number(slot.dataset.bookStock || 0);
                const latestQtyEl = slot.querySelector(".cart-inline-qty, .cart-stepper-qty");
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
        const row = trigger.closest(".cart-item-card, .cart-item-row");
        if (!row || !window.OBS) return;

        const updateUrl = row.dataset.updateUrl;
        const qtyEl = row.querySelector(".cart-qty-value, .cart-stepper-qty");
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
                updateCartSummaryDOM(data);
                window.OBS.showToast("Item removed from your cart.", "info");
                await animateCartRowRemoval(row);
                if (Number(data.cart_count) === 0) window.location.reload();
                return;
            }

            if (qtyEl) {
                qtyEl.textContent = String(data.item_qty);
                animateQtyPop(qtyEl, delta);
            }
            const subtotalEl = row.querySelector(".cart-item-subtotal");
            if (subtotalEl) {
                setTextWithPulse(subtotalEl, `\u20B9${formatCurrency(data.sub_total)}`);
            }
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
        const row = trigger.closest(".cart-item-card, .cart-item-row");
        if (!row || !window.OBS) return;

        const removeUrl = row.dataset.removeUrl;
        if (!removeUrl) return;

        trigger.disabled = true;
        try {
            const data = await window.OBS.apiFetch(removeUrl, { method: "POST" });
            updateNavCartBadge(data.cart_count);
            updateCartSummaryDOM(data);
            window.OBS.showToast("Removed item from cart.", "info");
            await animateCartRowRemoval(row);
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
            if (!/^\d{3,4}$/.test((cvv ? cvv.value : "").trim())) {
                if (window.OBS) window.OBS.showToast("Enter a valid 3 or 4-digit CVV.", "warning");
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

    function initOrdersUI() {
        syncCheckoutAddressPanel();
        syncCheckoutButtonLabel();
        initCheckoutModalGuards();
    }

    document.addEventListener("obs:dom-swapped", initOrdersUI);

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initOrdersUI);
    } else {
        initOrdersUI();
    }
})();
