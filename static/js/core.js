/**
 * core.js — Shared CSRF, Fetch Wrapper, Toast Notifications, Live Partial Swaps,
 * Mobile Navigation Drawer, Avatar Menu, Confirmation Dialog & bfcache State Sync.
 */

(function () {
    "use strict";

    function getCookie(name) {
        const cookieValue = document.cookie
            .split(";")
            .map((c) => c.trim())
            .find((c) => c.startsWith(name + "="));

        return cookieValue ? decodeURIComponent(cookieValue.split("=").slice(1).join("=")) : "";
    }

    function getCsrfToken() {
        return getCookie("csrftoken");
    }

    function showToast(message, variant = "info", durationMs = 3500) {
        const container = document.getElementById("toast-container");
        if (!container) return;

        const toast = document.createElement("div");
        toast.className = `toast toast--${variant}`;
        toast.setAttribute("role", "status");

        const textSpan = document.createElement("span");
        textSpan.textContent = message;

        const closeBtn = document.createElement("button");
        closeBtn.type = "button";
        closeBtn.className = "alert-close";
        closeBtn.setAttribute("aria-label", "Dismiss notification");
        closeBtn.dataset.action = "dismiss-toast";
        closeBtn.textContent = "\u00D7";

        toast.appendChild(textSpan);
        toast.appendChild(closeBtn);
        container.appendChild(toast);

        if (durationMs > 0) {
            window.setTimeout(() => {
                toast.remove();
            }, durationMs);
        }
    }

    function redirectToLogin(loginUrl) {
        const base = loginUrl || "/accounts/login/";
        const nextPath = encodeURIComponent(window.location.pathname + window.location.search);
        window.location.href = `${base}?next=${nextPath}`;
    }

    async function apiFetch(url, options = {}) {
        const headers = new Headers(options.headers || {});
        if (!headers.has("Content-Type") && !(options.body instanceof FormData)) {
            headers.set("Content-Type", "application/json");
        }
        const method = (options.method || "GET").toUpperCase();
        if (!["GET", "HEAD", "OPTIONS", "TRACE"].includes(method)) {
            headers.set("X-CSRFToken", getCsrfToken());
        }
        headers.set("X-Requested-With", "XMLHttpRequest");

        const response = await fetch(url, {
            credentials: "same-origin",
            ...options,
            headers,
        });

        const contentType = response.headers.get("Content-Type") || "";
        const payload = contentType.includes("application/json")
            ? await response.json()
            : await response.text();

        if (!response.ok) {
            const errorMessage =
                response.status === 403
                    ? "Your session changed or expired \u2014 please refresh the page."
                    : (payload && typeof payload === "object" && payload.error) ||
                      "Unable to complete request.";
            const error = new Error(errorMessage);
            error.status = response.status;
            error.payload = payload;
            if (payload && typeof payload === "object" && payload.login_url) {
                error.loginUrl = payload.login_url;
            }
            if (!(response.status === 401 && error.loginUrl)) {
                showToast(errorMessage, "danger");
            }
            throw error;
        }

        return payload;
    }

    async function performAjaxSwap(url, options, targetSelector) {
        const target = targetSelector ? document.querySelector(targetSelector) : null;
        if (!target) return;

        const headers = new Headers(options.headers || {});
        const method = (options.method || "GET").toUpperCase();
        if (!["GET", "HEAD", "OPTIONS", "TRACE"].includes(method)) {
            headers.set("X-CSRFToken", getCsrfToken());
        }
        headers.set("X-Requested-With", "XMLHttpRequest");

        try {
            const response = await fetch(url, {
                credentials: "same-origin",
                ...options,
                headers,
            });

            if (response.status === 403) {
                showToast("Your session changed or expired \u2014 please refresh the page.", "danger");
                return;
            }
            if (response.status === 401) {
                redirectToLogin();
                return;
            }

            const contentType = response.headers.get("Content-Type") || "";
            if (contentType.includes("application/json")) {
                const data = await response.json();
                if (!response.ok) {
                    showToast((data && data.error) || "Unable to complete request.", "danger");
                    return;
                }
                if (data.redirect_url) {
                    window.location.replace(data.redirect_url);
                }
                return;
            }

            if (!response.ok && response.status !== 422) {
                showToast("Unable to complete request. Please refresh and try again.", "danger");
                return;
            }

            const html = await response.text();
            target.outerHTML = html;
            initScrollReveal();
            document.dispatchEvent(
                new CustomEvent("obs:dom-swapped", { detail: { targetSelector } })
            );

            const toastMessage = response.headers.get("X-Toast-Message");
            if (toastMessage) {
                const toastVariant = response.headers.get("X-Toast-Variant") || "success";
                showToast(toastMessage, toastVariant);
            }
        } catch (_err) {
            showToast("Network error \u2014 please check your connection and try again.", "danger");
        }
    }

    function setMobileNavOpen(isOpen) {
        const nav = document.getElementById("primary-nav");
        const toggleBtn = document.querySelector('[data-action="toggle-mobile-nav"]');
        if (!nav || !toggleBtn) return;

        nav.classList.toggle("is-open", isOpen);
        toggleBtn.setAttribute("aria-expanded", String(isOpen));
    }

    function setUserMenuOpen(isOpen) {
        const menu = document.getElementById("user-menu");
        const trigger = document.querySelector('[data-action="toggle-user-menu"]');
        if (!menu || !trigger) return;

        menu.classList.toggle("is-open", isOpen);
        trigger.setAttribute("aria-expanded", String(isOpen));
    }

    function setNotificationMenuOpen(isOpen) {
        const wrapper = document.getElementById("notification-bell-wrapper");
        const trigger = document.querySelector('[data-action="toggle-notification-menu"]');
        if (!wrapper || !trigger) return;

        wrapper.classList.toggle("is-open", isOpen);
        trigger.setAttribute("aria-expanded", String(isOpen));
    }

    function initUserMenuHoverIntent() {
        const menu = document.getElementById("user-menu");
        if (!menu) return;
        const finePointer =
            window.matchMedia &&
            window.matchMedia("(hover: hover) and (pointer: fine)").matches;
        if (!finePointer) return;

        let closeTimer = null;
        menu.addEventListener("mouseenter", () => {
            if (closeTimer) {
                window.clearTimeout(closeTimer);
                closeTimer = null;
            }
            setUserMenuOpen(true);
        });
        menu.addEventListener("mouseleave", () => {
            closeTimer = window.setTimeout(() => {
                if (menu.dataset.pinnedOpen !== "true") {
                    setUserMenuOpen(false);
                }
            }, 140);
        });
    }

    function resetSubmittingForms() {
        document.querySelectorAll('form[data-submitting="true"]').forEach((form) => {
            delete form.dataset.submitting;
            form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach((btn) => {
                btn.disabled = false;
            });
        });
    }

    async function revalidateOnPageShow(event) {
        resetSubmittingForms();

        if (!event || !event.persisted) return;

        const body = document.body;
        if (!body) return;

        if (body.dataset.revalidateOnRestore === "true" && body.dataset.stateUrl) {
            try {
                const state = await apiFetch(body.dataset.stateUrl, {
                    method: "GET",
                    cache: "no-store",
                });
                document.dispatchEvent(new CustomEvent("obs:state-refreshed", { detail: state }));
            } catch (_err) {
                // Keep page functional on transient errors
            }
        }
    }

    function initScrollReveal() {
        const revealNodes = document.querySelectorAll("[data-reveal]:not(.is-revealed)");
        if (!revealNodes.length) return;

        const prefersReducedMotion =
            window.matchMedia &&
            window.matchMedia("(prefers-reduced-motion: reduce)").matches;

        if (prefersReducedMotion || !("IntersectionObserver" in window)) {
            revealNodes.forEach((node) => node.classList.add("is-revealed"));
            return;
        }

        const observer = new IntersectionObserver(
            (entries, obs) => {
                entries.forEach((entry) => {
                    if (entry.isIntersecting) {
                        entry.target.classList.add("is-revealed");
                        obs.unobserve(entry.target);
                    }
                });
            },
            {
                threshold: 0.08,
                rootMargin: "0px 0px -24px 0px",
            }
        );

        revealNodes.forEach((node) => observer.observe(node));
    }

    // Universal Confirmation Dialog SSOT (<dialog id="confirm-dialog">)
    let pendingConfirmCallback = null;

    function openConfirmDialog(config, onConfirm) {
        const opts = typeof config === "string" ? { message: config } : config || {};
        const title = opts.title || "Please Confirm";
        const message = opts.message || "Are you sure you want to continue?";
        const okLabel = opts.okLabel || "Confirm";

        const dialog = document.getElementById("confirm-dialog");
        const titleEl = document.getElementById("confirm-dialog-title");
        const msgEl = document.getElementById("confirm-dialog-message");
        const acceptBtn = document.getElementById("confirm-dialog-accept");

        if (!dialog || typeof dialog.showModal !== "function") {
            if (window.confirm(message)) onConfirm();
            return;
        }
        if (titleEl) titleEl.textContent = title;
        if (msgEl) msgEl.textContent = message;
        if (acceptBtn) acceptBtn.textContent = okLabel;
        pendingConfirmCallback = onConfirm;
        if (!dialog.open) dialog.showModal();
    }

    function closeConfirmDialog(confirmed) {
        const dialog = document.getElementById("confirm-dialog");
        const cb = pendingConfirmCallback;
        pendingConfirmCallback = null;
        if (dialog && dialog.open) dialog.close();
        if (confirmed && typeof cb === "function") cb();
    }

    function initConfirmDialog() {
        const dialog = document.getElementById("confirm-dialog");
        if (!dialog || dialog.dataset.bound === "true") return;
        dialog.dataset.bound = "true";
        dialog.addEventListener("close", () => {
            pendingConfirmCallback = null;
        });
    }

    document.addEventListener(
        "click",
        (event) => {
            if (event.target.closest("#confirm-dialog")) return;
            const trigger = event.target.closest("[data-confirm]:not(form)");
            if (!trigger) return;

            if (trigger.dataset.confirmedOnce === "true") {
                delete trigger.dataset.confirmedOnce;
                return;
            }

            event.preventDefault();
            event.stopImmediatePropagation();
            openConfirmDialog(
                {
                    title: trigger.dataset.confirmTitle,
                    message: trigger.dataset.confirm,
                    okLabel: trigger.dataset.confirmOk,
                },
                () => {
                    trigger.dataset.confirmedOnce = "true";
                    trigger.click();
                    delete trigger.dataset.confirmedOnce;
                }
            );
        },
        true
    );

    document.addEventListener(
        "submit",
        (event) => {
            const form = event.target;
            if (!form || form.closest("#confirm-dialog") || !form.matches("form[data-confirm]")) {
                return;
            }

            if (form.dataset.confirmedOnce === "true") {
                delete form.dataset.confirmedOnce;
                return;
            }

            event.preventDefault();
            event.stopImmediatePropagation();
            openConfirmDialog(
                {
                    title: form.dataset.confirmTitle,
                    message: form.dataset.confirm,
                    okLabel: form.dataset.confirmOk,
                },
                () => {
                    form.dataset.confirmedOnce = "true";
                    if (typeof form.requestSubmit === "function") {
                        form.requestSubmit();
                    } else {
                        form.submit();
                    }
                    delete form.dataset.confirmedOnce;
                }
            );
        },
        true
    );

    // Centralized event delegation via data-action & data-ajax-link
    document.addEventListener("click", async (event) => {
        const ajaxLink = event.target.closest("a[data-ajax-link][data-swap-target]");
        if (ajaxLink) {
            event.preventDefault();
            performAjaxSwap(ajaxLink.href, { method: "GET" }, ajaxLink.dataset.swapTarget);
            return;
        }

        const trigger = event.target.closest("[data-action]");

        if (!trigger) {
            const nav = document.getElementById("primary-nav");
            if (nav && nav.classList.contains("is-open")) {
                if (event.target.closest("#primary-nav a.nav-link") || !event.target.closest(".site-header")) {
                    setMobileNavOpen(false);
                }
            }
            const userMenu = document.getElementById("user-menu");
            if (userMenu && userMenu.classList.contains("is-open") && !event.target.closest("#user-menu")) {
                delete userMenu.dataset.pinnedOpen;
                setUserMenuOpen(false);
            }
            const notifWrapper = document.getElementById("notification-bell-wrapper");
            if (notifWrapper && notifWrapper.classList.contains("is-open") && !event.target.closest("#notification-bell-wrapper")) {
                setNotificationMenuOpen(false);
            }
            return;
        }

        const action = trigger.dataset.action;

        if (action === "toggle-mobile-nav") {
            const nav = document.getElementById("primary-nav");
            const nextState = !(nav && nav.classList.contains("is-open"));
            setMobileNavOpen(nextState);
        } else if (action === "toggle-user-menu") {
            const menu = document.getElementById("user-menu");
            const nextState = !(menu && menu.classList.contains("is-open"));
            if (menu) {
                if (nextState) {
                    menu.dataset.pinnedOpen = "true";
                } else {
                    delete menu.dataset.pinnedOpen;
                }
            }
            setUserMenuOpen(nextState);
        } else if (action === "toggle-notification-menu") {
            const wrapper = document.getElementById("notification-bell-wrapper");
            const nextState = !(wrapper && wrapper.classList.contains("is-open"));
            setNotificationMenuOpen(nextState);
        } else if (action === "read-notification") {
            const isRead = trigger.dataset.isRead === "true";
            const notifId = trigger.dataset.notificationId;
            const markUrl = trigger.dataset.markReadUrl;
            const targetHref = trigger.tagName === "A" ? trigger.getAttribute("href") : "";
            if (!isRead && notifId && markUrl) {
                event.preventDefault();
                const wrapper = document.getElementById("notification-bell-wrapper");
                const tokenInput = wrapper
                    ? wrapper.querySelector('.notification-single-token input[name="submission_token"]')
                    : null;
                const formData = new FormData();
                formData.append("notification_id", notifId);
                if (tokenInput && tokenInput.value) {
                    formData.append("submission_token", tokenInput.value);
                }
                if (targetHref) {
                    try {
                        await fetch(markUrl, {
                            method: "POST",
                            credentials: "same-origin",
                            headers: {
                                "X-CSRFToken": getCsrfToken(),
                                "X-Requested-With": "XMLHttpRequest",
                            },
                            body: formData,
                        });
                    } finally {
                        window.location.href = targetHref;
                    }
                } else {
                    await performAjaxSwap(
                        markUrl,
                        { method: "POST", body: formData },
                        "#notification-bell-wrapper"
                    );
                }
            }
        } else if (action === "dismiss-alert") {
            const alertEl = trigger.closest(".alert");
            if (alertEl) alertEl.remove();
        } else if (action === "dismiss-toast") {
            const toastEl = trigger.closest(".toast");
            if (toastEl) toastEl.remove();
        } else if (action === "preview-toast") {
            const variant = trigger.dataset.variant || "success";
            const message =
                trigger.dataset.message || "Sample archival notification triggered.";
            showToast(message, variant);
        } else if (action === "copy-code") {
            const code = (trigger.dataset.copyCode || "").trim();
            if (!code) return;
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(code).then(
                    () => showToast(`Copied promo code "${code}" to clipboard.`, "success"),
                    () => showToast(`Promo code: ${code}`, "info")
                );
            } else {
                showToast(`Promo code: ${code}`, "info");
            }
        } else if (action === "confirm-cancel") {
            event.preventDefault();
            closeConfirmDialog(false);
        } else if (action === "confirm-accept") {
            event.preventDefault();
            closeConfirmDialog(true);
        }
    });

    // Generic [data-ajax-form] HTML partial swap + Double-submit guard
    document.addEventListener("submit", async (event) => {
        const form = event.target;
        if (!form || event.defaultPrevented || (form.method || "GET").toUpperCase() !== "POST") {
            return;
        }
        if (form.hasAttribute("data-custom-submit") || form.id === "checkout-form") {
            return;
        }

        if (form.dataset.submitting === "true") {
            event.preventDefault();
            return;
        }

        if (form.hasAttribute("data-ajax-form") && form.dataset.swapTarget) {
            event.preventDefault();
            form.dataset.submitting = "true";
            const buttons = form.querySelectorAll('button[type="submit"], input[type="submit"]');
            buttons.forEach((btn) => {
                btn.disabled = true;
            });
            try {
                await performAjaxSwap(
                    form.action,
                    { method: "POST", body: new FormData(form) },
                    form.dataset.swapTarget
                );
            } finally {
                delete form.dataset.submitting;
                buttons.forEach((btn) => {
                    btn.disabled = false;
                });
            }
            return;
        }

        form.dataset.submitting = "true";
        form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach((btn) => {
            btn.disabled = true;
        });
    });

    window.addEventListener("pageshow", revalidateOnPageShow);

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            setMobileNavOpen(false);
            const userMenu = document.getElementById("user-menu");
            if (userMenu) delete userMenu.dataset.pinnedOpen;
            setUserMenuOpen(false);
            setNotificationMenuOpen(false);
        }
    });

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => {
            initScrollReveal();
            initUserMenuHoverIntent();
            initConfirmDialog();
        });
    } else {
        initScrollReveal();
        initUserMenuHoverIntent();
        initConfirmDialog();
    }

    window.OBS = {
        getCsrfToken,
        apiFetch,
        showToast,
        redirectToLogin,
    };
})();
