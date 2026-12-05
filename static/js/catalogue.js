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

        if (target.dataset.action === "submit-sort") {
            const form = target.closest("form");
            if (form) {
                form.submit();
            }
        }
    });
})();
