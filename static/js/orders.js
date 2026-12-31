/**
 * orders.js — Centralized event delegation for inline & cart-page steppers,
 * book-cover fly-to-cart WAAPI animation, smooth cart row removal,
 * navbar badge sync, coupons, and invoice printing.
 * Checkout and simulated payment live in checkout.js.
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

    function buildInlineStepper(slot, qty, canIncrement) {
        const isCompact = slot.dataset.compact === "true";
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
        incBtn.disabled = !canIncrement;

        group.appendChild(decBtn);
        group.appendChild(qtySpan);
        group.appendChild(incBtn);
        return group;
    }

    function syncInlineCartSlots(bookId, itemId, qty, canIncrement, delta = 0) {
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
            slot.replaceChildren(buildInlineStepper(slot, numericQty, canIncrement));
            if (delta !== 0) {
                const qtyEl = slot.querySelector(".cart-inline-qty, .cart-stepper-qty");
                animateQtyPop(qtyEl, delta);
            }
        });
    }

    const busyBooks = new Set();
    async function changeSlot(trigger, change, delta) {
        const slot = trigger.closest(".cart-action-slot");
        const key = slot?.dataset.bookId || trigger.dataset.bookId;
        if (busyBooks.has(key)) return;
        busyBooks.add(key);
        const focused = document.activeElement === trigger;
        try {
            await change(trigger, delta);
        } finally {
            busyBooks.delete(key);
            if (trigger.isConnected) trigger.disabled = false;
            if (focused && slot && document.activeElement === document.body) {
                (slot.querySelector('[data-action="' + trigger.dataset.action + '"]:enabled') ||
                    slot.querySelector("button:enabled"))?.focus({preventScroll: true});
            }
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
                syncInlineCartSlots(bookId, data.item_id, data.item_qty, data.can_increment, 1);
            }
            window.OBS.showToast(
                `Added "${bookTitle}" to your cart (${data.item_qty} in cart).`,
                "success"
            );
        } catch {
            // apiFetch reports the failure and redirects expired sessions.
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
                syncInlineCartSlots(bookId, itemId, data.item_qty, data.can_increment, delta);
            }
        } catch {
            // apiFetch reports the failure and redirects expired sessions.
        }
    }

    let cartBusy = false;
    async function changeCart(trigger, delta) {
        const row = trigger.closest("[data-item-id]");
        const contents = document.getElementById("cart-contents");
        if (!row || !contents || cartBusy) return;
        const quantity = Number(row.querySelector(".cart-qty-value").textContent) + delta;
        const inRow = '[data-item-id="' + row.dataset.itemId + '"] ';
        const focus = inRow + '[data-action="' + trigger.dataset.action + '"]:enabled';
        const controls = contents.querySelectorAll("button:enabled");
        cartBusy = true;
        contents.setAttribute("aria-busy", "true");
        controls.forEach(button => { button.disabled = true; });
        try {
            const result = await window.OBS.apiFetch(delta ? row.dataset.updateUrl : row.dataset.removeUrl, {
                method: "POST", body: delta ? JSON.stringify({quantity}) : undefined,
            });
            updateNavCartBadge(result.cart_count);
            const replacement = await window.OBS.performAjaxSwap(
                location.href, {cache: "no-store"}, "#cart-contents", focus, inRow + "button:enabled"
            );
            if (!replacement) location.reload();
            else window.OBS.showToast(result.coupon_error || (delta ? "Cart updated." : "Book removed."), result.coupon_error ? "warning" : "success");
        } catch {
            // A lost response can still mean the write committed. Read back instead of repeating it.
            await window.OBS.performAjaxSwap(location.href, {cache: "no-store"}, "#cart-contents", focus);
        } finally {
            contents.removeAttribute("aria-busy");
            controls.forEach(button => { button.disabled = false; });
            cartBusy = false;
        }
    }

    async function changeCoupon(form) {
        if (cartBusy || (window.OBSCheckout && window.OBSCheckout.isPending())) return;
        cartBusy = true;
        const box = form.closest(".coupon-box");
        const checkout = window.OBSCheckout && document.getElementById("checkout-form");
        const data = new FormData(form);
        const controls = box.querySelectorAll("button:enabled");
        controls.forEach(button => { button.disabled = true; });
        if (checkout) window.OBSCheckout.setSubmitEnabled(false);
        try {
            const result = await window.OBS.apiFetch(form.action, {method: "POST", body: data});
            const updated = checkout ? await window.OBSCheckout.refreshSummary() :
                await window.OBS.performAjaxSwap(location.href, {cache: "no-store"}, "#cart-contents", ".coupon-box button");
            if (!updated) throw new Error("Check the updated summary before confirming.");
            window.OBS.showToast(result.message, "success");
        } catch (error) {
            const note = box.querySelector(".coupon-error-msg") || document.createElement("p");
            note.className = "field-error coupon-error-msg";
            note.setAttribute("role", "alert");
            note.textContent = error.message;
            box.append(note);
            form.querySelector("input:not([type=hidden])")?.focus();
        } finally {
            controls.forEach(button => { button.disabled = false; });
            if (checkout) window.OBSCheckout.setSubmitEnabled(true);
            cartBusy = false;
        }
    }

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-action]");
        if (!trigger) return;

        const action = trigger.dataset.action;
        if (action === "add-to-cart") {
            event.preventDefault();
            changeSlot(trigger, handleAddToCart);
        } else if (action === "inline-qty-dec") {
            event.preventDefault();
            changeSlot(trigger, handleInlineStepper, -1);
        } else if (action === "inline-qty-inc") {
            event.preventDefault();
            changeSlot(trigger, handleInlineStepper, 1);
        } else if (action === "cart-qty-dec") {
            event.preventDefault();
            changeCart(trigger, -1);
        } else if (action === "cart-qty-inc") {
            event.preventDefault();
            changeCart(trigger, 1);
        } else if (action === "cart-remove-item") {
            event.preventDefault();
            changeCart(trigger, 0);
        } else if (action === "print-invoice") {
            event.preventDefault();
            window.print();
        } else if (action === "checkout-blocked-link") {
            event.preventDefault();
            if (window.OBS) {
                window.OBS.showToast("Please adjust item quantities to match available stock.", "warning");
            }
        }
    });

    document.addEventListener("submit", (event) => {
        const form = event.target;
        if (form.matches('[data-action="coupon"]')) {
            event.preventDefault();
            changeCoupon(form);
        }
    });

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
                syncInlineCartSlots(bookId, entry.item_id, entry.quantity, entry.can_increment);
            } else {
                syncInlineCartSlots(bookId, "", 0);
            }
        });
    });

    window.OBSOrders = {
        updateNavCartBadge,
        isCartBusy: () => cartBusy,
    };
})();
