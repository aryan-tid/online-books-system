/**
 * accounts.js — Delegated interactions for demo login autofill helper.
 */

(function () {
    "use strict";

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest('[data-action="fill-demo-credentials"]');
        if (!trigger) return;

        const form = document.getElementById("login-form");
        if (!form) return;

        const usernameInput = form.querySelector('input[name="username"]');
        const passwordInput = form.querySelector('input[name="password"]');

        if (usernameInput && trigger.dataset.demoEmail) {
            usernameInput.value = trigger.dataset.demoEmail;
        }
        if (passwordInput && trigger.dataset.demoPassword) {
            passwordInput.value = trigger.dataset.demoPassword;
        }

        if (window.OBS && typeof window.OBS.showToast === "function") {
            window.OBS.showToast("Demo credentials filled. Click Sign In to continue.", "info");
        }
    });
})();
