/**
 * theme-init.js — Zero-flash synchronous theme loader (<head>).
 * Reads saved "obs-theme" preference or falls back to prefers-color-scheme.
 */

(function () {
    "use strict";

    var theme = "light";
    try {
        var stored = window.localStorage.getItem("obs-theme");
        if (stored === "dark" || stored === "light") {
            theme = stored;
        } else if (
            window.matchMedia &&
            window.matchMedia("(prefers-color-scheme: dark)").matches
        ) {
            theme = "dark";
        }
    } catch (_err) {
        if (
            window.matchMedia &&
            window.matchMedia("(prefers-color-scheme: dark)").matches
        ) {
            theme = "dark";
        }
    }

    document.documentElement.setAttribute("data-theme", theme);
})();
