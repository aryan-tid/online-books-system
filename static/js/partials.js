/**
 * partials.js — Isolated server-rendered HTML fragment parsing and safe DOM swaps.
 * Single Trusted-Types-reviewable parsing boundary (parsePartial) for the entire frontend.
 */

(function () {
    "use strict";

    const EDITORIAL_EASING = "cubic-bezier(0.23, 1, 0.32, 1)";
    const FORBIDDEN_TAGS = "script,iframe,object,embed,base,meta,style,link,template";
    const URL_ATTRS = /^(href|xlink:href|src|action|formaction)$/i;
    const DANGEROUS_ATTRS = /^on|^(style|srcdoc)$/i;
    const DANGEROUS_SCHEME = /^(javascript|vbscript):/i;

    function isReducedMotion() {
        return Boolean(
            window.matchMedia &&
                window.matchMedia("(prefers-reduced-motion: reduce)").matches
        );
    }

    // Only server-rendered, same-origin fragments enter this path. Parse once in an inert document.
    function parsePartial(target, html) {
        const row = target.tagName === "TR";
        const markup = row ? "<table><tbody>" + html + "</tbody></table>" : html;
        const doc = new DOMParser().parseFromString(markup, "text/html");
        const parent = row ? doc.querySelector("tbody") : doc.body;
        const root = parent?.firstElementChild;
        if (
            !root ||
            parent.childElementCount !== 1 ||
            doc.body.childElementCount !== 1 ||
            root.tagName !== target.tagName ||
            root.id !== target.id ||
            (row && !root.cells.length)
        ) {
            throw new Error("Unexpected response. Refresh the page to check your changes.");
        }
        root.querySelectorAll(FORBIDDEN_TAGS).forEach((el) => el.remove());
        for (const el of [root, ...root.querySelectorAll("*")]) {
            for (const attr of [...el.attributes]) {
                const key = attr.name.toLowerCase();
                const value = attr.value.replace(/[\u0000-\u0020]/g, "");
                if (DANGEROUS_ATTRS.test(key) || (URL_ATTRS.test(key) && DANGEROUS_SCHEME.test(value))) {
                    el.removeAttribute(attr.name);
                }
            }
        }
        return document.importNode(root, true);
    }

    function focusWithin(root, preferred, fallback) {
        if (!root) return;
        const field =
            root.querySelector('[aria-invalid="true"]:not(:disabled)') ||
            root.querySelector(".form-errors-box") ||
            (preferred && root.querySelector(preferred)) ||
            (fallback && root.querySelector(fallback)) ||
            root.querySelector("form[data-editing] input:not([type=hidden]):enabled") ||
            (root.matches("tr:not(.manage-table-row--editing)") && root.querySelector("a[data-ajax-link]")) ||
            root.querySelector(
                'input:not([type=hidden]):not(:disabled), textarea, select, button:not(:disabled), a[href], h2'
            ) ||
            root;
        if (field.tabIndex < 0) field.tabIndex = -1;
        field.focus({ preventScroll: true });
        field.scrollIntoView({ block: "nearest", behavior: "instant" });
    }

    function animateSwappedNode(targetSelector) {
        if (!targetSelector || isReducedMotion()) return;
        const swapped = document.querySelector(targetSelector);
        if (!swapped || typeof swapped.animate !== "function") return;

        if (targetSelector === "#notification-bell-wrapper") {
            const dropdown = swapped.querySelector(".notification-dropdown");
            if (dropdown && typeof dropdown.animate === "function") {
                dropdown.animate(
                    [{ opacity: 0.55 }, { opacity: 1 }],
                    { duration: 160, easing: EDITORIAL_EASING }
                );
            }
            return;
        }

        swapped.animate(
            [
                { opacity: 0, transform: "translateY(6px)" },
                { opacity: 1, transform: "translateY(0)" },
            ],
            { duration: 220, easing: EDITORIAL_EASING }
        );
    }

    async function performAjaxSwap(url, options, targetSelector, focusSelector = "", fallbackSelector = "") {
        const target = document.querySelector(targetSelector);
        if (!target || new URL(url, location.href).origin !== location.origin || !window.OBS) return null;
        const activeId = target.contains(document.activeElement) && document.activeElement.id;
        const preferred = focusSelector || (activeId ? "#" + CSS.escape(activeId) : "");
        try {
            const response = await window.OBS.apiFetch(url, { ...options, partial: true });
            if (!target.isConnected) return null;
            if (!(response instanceof Response) || !response.headers.get("Content-Type")?.includes("text/html")) {
                throw new Error("Unexpected response. Refresh the page to check your changes.");
            }
            const html = await response.text();
            let next;
            if (response.headers.get("X-Partial") === "delete" && !html.trim() && target.matches("tr")) {
                next = target.nextElementSibling || target.previousElementSibling || target.closest("table");
                target.remove();
            } else if (response.headers.get("X-Partial") === "replace") {
                next = parsePartial(target, html);
                target.replaceWith(next);
                animateSwappedNode(targetSelector);
                if (typeof window.OBS.initScrollReveal === "function") {
                    window.OBS.initScrollReveal(next);
                }
            } else {
                throw new Error("Unable to update this section. Refresh and try again.");
            }
            document.dispatchEvent(new CustomEvent("obs:dom-swapped", { detail: { targetSelector } }));
            focusWithin(next, preferred, fallbackSelector);
            const toast = response.headers.get("X-Toast-Message");
            if (toast) window.OBS.showToast(toast, response.headers.get("X-Toast-Variant") || "success");
            return next;
        } catch (error) {
            if (!error.status && error.name !== "TypeError") window.OBS.showToast(error.message, "danger");
            return null;
        }
    }

    window.OBSPartials = {
        parsePartial,
        performAjaxSwap,
    };
})();
