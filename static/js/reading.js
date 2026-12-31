/**
 * reading.js — Live AJAX interactions for Wishlist toggling (with bookmark pop),
 * Reading List status updates, and My Library goal progress bar initialization.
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

    function animateBookmarkPop(btn) {
        if (!btn || isReducedMotion()) return;
        const icon = btn.querySelector(".bookmark-icon");
        if (!icon || typeof icon.animate !== "function") return;
        icon.animate(
            [
                { transform: "scale(0.82)" },
                { transform: "scale(1.2)", offset: 0.55 },
                { transform: "scale(1)" },
            ],
            { duration: 280, easing: EDITORIAL_EASING }
        );
    }

    function applyGoalProgressBar(pct) {
        const progress = document.getElementById("goal-progress-bar");
        if (!progress) return;

        const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
        progress.value = clamped;
    }

    function initGoalProgressBars() {
        const progress = document.getElementById("goal-progress-bar");
        if (!progress) return;
        applyGoalProgressBar(progress.value);
    }

    function syncWishlistButtons(bookId, isAdded, animatePop = false) {
        const buttons = document.querySelectorAll(
            `[data-action="toggle-wishlist"][data-book-id="${bookId}"]`
        );
        buttons.forEach((btn) => {
            const title = btn.dataset.bookTitle || "Book";
            const tooltip = isAdded ? "Remove from Wishlist" : "Save to Wishlist";
            btn.classList.toggle("is-saved", isAdded);
            btn.setAttribute("aria-pressed", String(isAdded));
            btn.setAttribute(
                "aria-label",
                isAdded ? `Remove ${title} from Wishlist` : `Save ${title} to Wishlist`
            );
            btn.setAttribute("title", tooltip);
            if (animatePop) {
                animateBookmarkPop(btn);
            }
        });
    }

    async function refreshLibrary(trigger) {
        if (!document.getElementById("library-content")) return;
        const {action, bookId, status} = trigger.dataset;
        const control = '[data-action="' + CSS.escape(action) + '"][data-book-id="' + CSS.escape(bookId) + '"]';
        const preferred = status ? control + '[data-status="' + CSS.escape(status) + '"]' : control;
        const result = await window.OBS.performAjaxSwap(location.href, {cache: "no-store"},
            "#library-content", preferred, '.library-tab[aria-current="page"]');
        if (!result) {
            location.reload();
            return;
        }
        if (result.dataset.currentPage) {
            const url = new URL(location.href);
            const requested = url.searchParams.get("page");
            if (requested && requested !== result.dataset.currentPage) {
                url.searchParams.set("page", result.dataset.currentPage);
                history.replaceState(null, "", url.pathname + url.search + url.hash);
            }
        }
    }

    async function handleToggleWishlist(trigger) {
        const url = trigger.dataset.wishlistUrl;
        const bookId = trigger.dataset.bookId;
        const bookTitle = trigger.dataset.bookTitle || "Book";
        if (!url || !bookId || !window.OBS) return;

        trigger.disabled = true;
        try {
            const data = await window.OBS.apiFetch(url, { method: "POST" });
            const isAdded = data.status === "added";
            syncWishlistButtons(bookId, isAdded, true);

            await refreshLibrary(trigger);
            const toastMsg = isAdded
                ? `Saved "${bookTitle}" to your wishlist.`
                : `Removed "${bookTitle}" from your wishlist.`;
            window.OBS.showToast(toastMsg, isAdded ? "success" : "info");
        } catch {
            // apiFetch reports the failure and redirects expired sessions.
        } finally {
            trigger.disabled = false;
        }
    }

    async function handleSetReadingStatus(trigger, statusValue) {
        const url = trigger.dataset.readingStatusUrl;
        const bookTitle = trigger.dataset.bookTitle || "Book";
        if (!url || !window.OBS) return;

        trigger.disabled = true;
        try {
            const data = await window.OBS.apiFetch(url, {
                method: "POST",
                body: JSON.stringify({ status: statusValue || "NONE" }),
            });

            if (trigger.matches("select")) {
                for (const option of trigger.options) option.defaultSelected = option.value === data.status;
            }
            await refreshLibrary(trigger);
            const toastMsg =
                data.status === "NONE"
                    ? `Removed "${bookTitle}" from your reading list.`
                    : `Marked "${bookTitle}" as ${data.label}.`;
            window.OBS.showToast(toastMsg, "success");
        } catch {
            if (trigger.matches("select")) {
                trigger.value = [...trigger.options].find(option => option.defaultSelected)?.value || "NONE";
            }
            // apiFetch reports the failure and redirects expired sessions.
        } finally {
            trigger.disabled = false;
        }
    }

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-action]");
        if (!trigger) return;

        const action = trigger.dataset.action;
        if (action === "toggle-wishlist") {
            event.preventDefault();
            handleToggleWishlist(trigger);
        } else if (action === "set-reading-status" && trigger.tagName !== "SELECT") {
            event.preventDefault();
            handleSetReadingStatus(trigger, trigger.dataset.status || "NONE");
        }
    });

    document.addEventListener("change", (event) => {
        const target = event.target.closest('select[data-action="set-reading-status"]');
        if (!target) return;
        handleSetReadingStatus(target, target.value || "NONE");
    });

    document.addEventListener("obs:state-refreshed", (event) => {
        const state = event.detail || {};
        const wishlisted = new Set((state.wishlisted_ids || []).map((id) => String(id)));
        document.querySelectorAll('[data-action="toggle-wishlist"][data-book-id]').forEach((btn) => {
            const bookId = btn.dataset.bookId;
            if (bookId) {
                syncWishlistButtons(bookId, wishlisted.has(String(bookId)), false);
            }
        });
    });

    document.addEventListener("obs:dom-swapped", initGoalProgressBars);

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initGoalProgressBars);
    } else {
        initGoalProgressBars();
    }
})();
