/**
 * reading.js — Live AJAX interactions for Wishlist toggling (with bookmark pop),
 * Reading List status updates, and My Library goal progress bar initialization.
 */

(function () {
    "use strict";

    const EDITORIAL_EASING = "cubic-bezier(0.22, 1, 0.36, 1)";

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

    function animateCardRemoval(card) {
        if (!card) return;
        if (isReducedMotion() || typeof card.animate !== "function") {
            card.remove();
            return;
        }
        const anim = card.animate(
            [
                { opacity: 1, transform: "translateX(0)" },
                { opacity: 0, transform: "translateX(-12px)" },
            ],
            { duration: 220, easing: EDITORIAL_EASING, fill: "forwards" }
        );
        const removeFn = () => {
            if (card.isConnected) card.remove();
        };
        anim.addEventListener("finish", removeFn, { once: true });
        anim.addEventListener("cancel", removeFn, { once: true });
    }

    function applyGoalProgressBar(pct) {
        const fill = document.querySelector(".goal-progress-fill");
        const track = document.querySelector(".goal-progress-track");
        if (!fill) return;

        const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
        fill.dataset.progress = String(clamped);
        if (typeof fill.animate === "function") {
            fill.animate(
                [{ transform: `scaleX(${clamped / 100})` }],
                { duration: isReducedMotion() ? 1 : 550, easing: EDITORIAL_EASING, fill: "forwards" }
            );
        }
        if (track) {
            track.setAttribute("aria-valuenow", String(clamped));
        }
    }

    function initGoalProgressBars() {
        const fill = document.querySelector(".goal-progress-fill");
        if (!fill) return;
        const pct = fill.dataset.progress || "0";
        window.requestAnimationFrame(() => {
            applyGoalProgressBar(pct);
        });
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

    function updateLibraryCountsLive(counts) {
        if (!counts || typeof counts !== "object") return;
        const map = {
            reading: "summary-reading-count",
            want_to_read: "summary-want-to-read-count",
            completed: "summary-completed-count",
            wishlist: "summary-wishlist-count",
        };
        Object.entries(map).forEach(([key, summaryId]) => {
            if (typeof counts[key] !== "number") return;
            const summaryEl = document.getElementById(summaryId);
            if (summaryEl) summaryEl.textContent = String(counts[key]);
            document.querySelectorAll(`[data-tab-count="${key}"]`).forEach((badge) => {
                badge.textContent = String(counts[key]);
            });
        });
    }

    function updateGoalBannerLive(data) {
        const headline = document.getElementById("goal-banner-headline");
        const pctLabel = document.getElementById("goal-progress-pct");
        const remainingLabel = document.getElementById("goal-books-remaining");

        if (headline && typeof data.completed_this_year === "number") {
            const year = headline.dataset.year || new Date().getFullYear();
            headline.textContent = `${data.completed_this_year} of ${data.goal} books completed in ${year}`;
        }
        if (pctLabel && typeof data.progress_pct === "number") {
            pctLabel.textContent = `${data.progress_pct}% of annual goal`;
        }
        if (remainingLabel && typeof data.books_remaining === "number") {
            remainingLabel.textContent =
                data.books_remaining === 0
                    ? "Annual reading goal reached!"
                    : `${data.books_remaining} book${data.books_remaining === 1 ? "" : "s"} remaining`;
        }
        if (data.counts) {
            updateLibraryCountsLive(data.counts);
        }
        if (typeof data.progress_pct === "number") {
            applyGoalProgressBar(data.progress_pct);
        }
    }

    function updateShelfCardState(card, status, label) {
        if (!card) return;
        if (status === "NONE") {
            animateCardRemoval(card);
            return;
        }

        const badge = card.querySelector(".shelf-status-badge .badge");
        if (badge) {
            badge.textContent = label;
            badge.classList.remove("badge--success", "badge--warning", "badge--neutral");
            if (status === "COMPLETED") {
                badge.classList.add("badge--success");
            } else if (status === "READING") {
                badge.classList.add("badge--warning");
            } else {
                badge.classList.add("badge--neutral");
            }
        }

        const pills = card.querySelectorAll('[data-action="set-reading-status"]');
        pills.forEach((pill) => {
            const isMatch = pill.dataset.status === status;
            pill.classList.toggle("is-active", isMatch);
            pill.setAttribute("aria-pressed", String(isMatch));
        });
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

            if (!isAdded && trigger.dataset.wishlistStyle === "remove") {
                const card = trigger.closest(".book-card");
                animateCardRemoval(card);
            }

            if (typeof data.wishlist_count === "number") {
                updateLibraryCountsLive({ wishlist: data.wishlist_count });
            }

            const toastMsg = isAdded
                ? `Saved "${bookTitle}" to your wishlist.`
                : `Removed "${bookTitle}" from your wishlist.`;
            window.OBS.showToast(toastMsg, isAdded ? "success" : "info");
        } catch (err) {
            if (err && err.status === 401 && window.OBS.redirectToLogin) {
                window.OBS.redirectToLogin(err.loginUrl);
            }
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

            const shelfCard = trigger.closest(".shelf-card");
            if (shelfCard) {
                updateShelfCardState(shelfCard, data.status, data.label);
            }
            updateGoalBannerLive(data);

            const toastMsg =
                data.status === "NONE"
                    ? `Removed "${bookTitle}" from your reading list.`
                    : `Marked "${bookTitle}" as ${data.label}.`;
            window.OBS.showToast(toastMsg, "success");
        } catch (err) {
            if (err && err.status === 401 && window.OBS.redirectToLogin) {
                window.OBS.redirectToLogin(err.loginUrl);
            }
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
