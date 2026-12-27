/**
 * theme-init.js — Zero-flash synchronous color-scheme loader (<head>).
 * Synchronizes <meta name="color-scheme"> ("light dark" | "light" | "dark")
 * and data-theme fallback without clearing stored overrides on OS changes.
 */

(function () {
    "use strict";

    var stored = null;
    try {
        var value = window.localStorage.getItem("obs-theme");
        if (value === "dark" || value === "light") {
            stored = value;
        }
    } catch (_err) {
        stored = null;
    }

    var meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) {
        meta.setAttribute("content", stored || "light dark");
    }

    var resolved = stored;
    if (!resolved) {
        resolved =
            window.matchMedia &&
            window.matchMedia("(prefers-color-scheme: dark)").matches
                ? "dark"
                : "light";
    }
    document.documentElement.setAttribute("data-theme", resolved);
})();
