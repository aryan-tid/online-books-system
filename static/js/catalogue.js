/**
 * catalogue.js — Delegated interactions for catalogue filtering, sorting,
 * and reading-list status placeholders.
 */

(function () {
    "use strict";

    function toggleFilterDrawer(trigger) {
        const targetId = trigger.getAttribute("aria-controls") || "catalogue-filters";
        const sidebar = document.getElementById(targetId);
        if (!sidebar) return;

        const isOpen = sidebar.classList.toggle("is-open");
        trigger.setAttribute("aria-expanded", String(isOpen));
    }

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-action]");
        if (!trigger) return;

        if (trigger.dataset.action === "toggle-filters") {
            toggleFilterDrawer(trigger);
        }
    });

    document.addEventListener("change", (event) => {
        const target = event.target.closest("[data-action]");
        if (!target) return;

        const action = target.dataset.action;

        if (action === "submit-sort") {
            const form = target.closest("form");
            if (form) {
                form.submit();
            }
        } else if (action === "set-reading-status") {
            const title = target.dataset.bookTitle || "Book";
            const statusLabel = target.options[target.selectedIndex]
                ? target.options[target.selectedIndex].text
                : target.value;
            if (target.value && window.OBS && typeof window.OBS.showToast === "function") {
                window.OBS.showToast(
                    `Reading list (${statusLabel}) will be wired in Thread 4 (${title}).`,
                    "info"
                );
            }
        }
    });
})();
