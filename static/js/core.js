/**
 * core.js — Shared CSRF (<meta name="csrf-token">), Fetch Wrapper, Trusted-Types-ready
 * Safe Partial Swaps, Toast Notifications, Scroll Controls, Mobile Nav Drawer,
 * Dropdown Menus, Confirmation Dialog, Color-Scheme Toggle & bfcache State Sync.
 */

(function () {
    "use strict";

    const EDITORIAL_EASING = "cubic-bezier(0.23, 1, 0.32, 1)";
    const THEME_STORAGE_KEY = "obs-theme";

    function prefersReducedMotion() {
        return Boolean(
            window.matchMedia &&
                window.matchMedia("(prefers-reduced-motion: reduce)").matches
        );
    }

    function getSystemTheme() {
        return window.matchMedia &&
            window.matchMedia("(prefers-color-scheme: dark)").matches
            ? "dark"
            : "light";
    }

    function getStoredTheme() {
        try {
            const val = window.localStorage.getItem(THEME_STORAGE_KEY);
            return val === "dark" || val === "light" ? val : null;
        } catch (_err) {
            return null;
        }
    }

    function getCurrentTheme() {
        const meta = document.querySelector('meta[name="color-scheme"]');
        const metaVal = meta ? meta.getAttribute("content") : null;
        if (metaVal === "dark" || metaVal === "light") return metaVal;
        return getSystemTheme();
    }

    function syncThemeUI(theme) {
        const activeTheme = theme === "dark" ? "dark" : "light";
        const label = activeTheme === "dark" ? "Light Theme" : "Dark Theme";
        const ariaLabel = activeTheme === "dark" ? "Switch to Light Theme" : "Switch to Dark Theme";

        document.querySelectorAll(".theme-toggle-label").forEach((el) => {
            el.textContent = label;
        });
        document.querySelectorAll('[data-action="toggle-theme"]').forEach((btn) => {
            btn.setAttribute("aria-label", ariaLabel);
            btn.setAttribute("title", ariaLabel);
            btn.setAttribute("aria-pressed", String(activeTheme === "dark"));
        });
    }

    function applyTheme(theme, persist = false) {
        const systemTheme = getSystemTheme();
        let metaContent = "light dark";
        let resolvedTheme = systemTheme;

        if (theme === "dark" || theme === "light") {
            resolvedTheme = theme;
            if (persist) {
                try {
                    if (theme === systemTheme) {
                        window.localStorage.removeItem(THEME_STORAGE_KEY);
                        metaContent = "light dark";
                    } else {
                        window.localStorage.setItem(THEME_STORAGE_KEY, theme);
                        metaContent = theme;
                    }
                } catch (_err) {
                    metaContent = theme;
                }
            } else {
                const stored = getStoredTheme();
                metaContent = stored || "light dark";
                resolvedTheme = stored || systemTheme;
            }
        } else {
            metaContent = "light dark";
            resolvedTheme = systemTheme;
            if (persist) {
                try {
                    window.localStorage.removeItem(THEME_STORAGE_KEY);
                } catch (_err) {
                    // Ignore storage restrictions
                }
            }
        }

        const meta = document.querySelector('meta[name="color-scheme"]');
        if (meta) {
            meta.setAttribute("content", metaContent);
        }
        document.documentElement.setAttribute("data-theme", resolvedTheme);
        syncThemeUI(resolvedTheme);
    }

    function initThemeSystem() {
        const stored = getStoredTheme();
        applyTheme(stored, false);

        if (window.matchMedia) {
            const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
            const handleOsThemeChange = () => {
                // Never clear a stored override retroactively when OS switches to match.
                if (!getStoredTheme()) {
                    applyTheme(null, false);
                }
            };
            if (typeof mediaQuery.addEventListener === "function") {
                mediaQuery.addEventListener("change", handleOsThemeChange);
            }
        }

        window.addEventListener("storage", (event) => {
            if (event.key === THEME_STORAGE_KEY) {
                applyTheme(getStoredTheme(), false);
            }
        });
    }

    function getCookie(name) {
        const cookieValue = document.cookie
            .split(";")
            .map((c) => c.trim())
            .find((c) => c.startsWith(name + "="));

        return cookieValue ? decodeURIComponent(cookieValue.split("=").slice(1).join("=")) : "";
    }

    function getCsrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        if (meta && meta.content && meta.content !== "NOTPROVIDED") {
            return meta.content;
        }
        const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
        if (input && input.value) {
            return input.value;
        }
        return getCookie("__Host-csrftoken") || getCookie("csrftoken");
    }

    function dismissToast(toast) {
        if (!toast || !toast.isConnected) return;
        if (prefersReducedMotion()) {
            toast.remove();
            return;
        }
        toast.classList.add("is-leaving");
        window.setTimeout(() => {
            if (toast.isConnected) toast.remove();
        }, 160);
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
                dismissToast(toast);
            }, durationMs);
        }
    }

    function redirectToLogin(loginUrl) {
        const base = loginUrl || "/accounts/login/";
        const nextPath = encodeURIComponent(window.location.pathname + window.location.search);
        window.location.href = `${base}?next=${nextPath}`;
    }

    function navigateSmoothly(url) {
        window.location.assign(url);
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

    function sanitizeDocumentFragment(rawHtml) {
        const parser = new DOMParser();
        const doc = parser.parseFromString(String(rawHtml || ""), "text/html");
        doc.querySelectorAll("script, iframe, object, embed, base, meta").forEach((el) => el.remove());
        doc.querySelectorAll("*").forEach((el) => {
            Array.from(el.attributes).forEach((attr) => {
                const name = attr.name.toLowerCase();
                const value = attr.value.trim().toLowerCase();
                if (name.startsWith("on")) {
                    el.removeAttribute(attr.name);
                } else if (
                    (name === "href" || name === "src" || name === "action" || name === "formaction") &&
                    (value.startsWith("javascript:") || value.startsWith("vbscript:"))
                ) {
                    el.removeAttribute(attr.name);
                }
            });
        });
        const fragment = document.createDocumentFragment();
        Array.from(doc.body.childNodes).forEach((node) => {
            fragment.appendChild(document.importNode(node, true));
        });
        return fragment;
    }

    const htmlSanitizerPolicy =
        window.trustedTypes && typeof window.trustedTypes.createPolicy === "function"
            ? (() => {
                  try {
                      return window.trustedTypes.createPolicy("obs-html", {
                          createHTML(input) {
                              const holder = document.createElement("div");
                              holder.appendChild(sanitizeDocumentFragment(input));
                              return holder.innerHTML;
                          },
                      });
                  } catch (_err) {
                      return null;
                  }
              })()
            : null;

    function animateSwappedNode(targetSelector) {
        if (!targetSelector || prefersReducedMotion()) return;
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
            // Avoid raw innerHTML/outerHTML string assignment; adopt sanitized DOM nodes.
            if (htmlSanitizerPolicy) {
                const sanitizedString = htmlSanitizerPolicy.createHTML(html);
                target.replaceWith(sanitizeDocumentFragment(sanitizedString));
            } else {
                target.replaceWith(sanitizeDocumentFragment(html));
            }

            animateSwappedNode(targetSelector);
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
        const backdrop = document.getElementById("nav-backdrop");
        const toggleBtn = document.querySelector('[data-action="toggle-mobile-nav"]');
        if (!nav || !toggleBtn) return;

        if (isOpen) {
            closeDropdownWithGuard(document.getElementById("user-menu"), '[data-action="toggle-user-menu"]');
            closeDropdownWithGuard(document.getElementById("notification-bell-wrapper"), '[data-action="toggle-notification-menu"]');
        }
        nav.classList.toggle("is-open", isOpen);
        if (backdrop) backdrop.classList.toggle("is-open", isOpen);
        toggleBtn.setAttribute("aria-expanded", String(isOpen));
    }

    const closingTimers = new WeakMap();

    function closeDropdownWithGuard(wrapper, triggerSelector) {
        if (!wrapper) return;
        wrapper.classList.remove("is-open");
        delete wrapper.dataset.pinnedOpen;
        const trigger = triggerSelector ? wrapper.querySelector(triggerSelector) : null;
        if (trigger) {
            trigger.setAttribute("aria-expanded", "false");
        }
        if (
            document.activeElement &&
            wrapper.contains(document.activeElement) &&
            typeof document.activeElement.blur === "function"
        ) {
            document.activeElement.blur();
        }

        wrapper.classList.add("is-closing");
        const prevTimer = closingTimers.get(wrapper);
        if (prevTimer) window.clearTimeout(prevTimer);

        const timerId = window.setTimeout(() => {
            closingTimers.delete(wrapper);
            if (wrapper.matches(":hover")) {
                wrapper.dataset.clearClosingOnLeave = "true";
            } else {
                wrapper.classList.remove("is-closing");
            }
        }, 180);
        closingTimers.set(wrapper, timerId);

        if (wrapper.dataset.closingLeaveBound !== "true") {
            wrapper.dataset.closingLeaveBound = "true";
            wrapper.addEventListener("mouseleave", () => {
                if (
                    wrapper.dataset.clearClosingOnLeave === "true" ||
                    wrapper.classList.contains("is-closing")
                ) {
                    delete wrapper.dataset.clearClosingOnLeave;
                    wrapper.classList.remove("is-closing");
                }
            });
        }
    }

    function dismissHeaderMenus() {
        setMobileNavOpen(false);
        closeDropdownWithGuard(
            document.getElementById("user-menu"),
            '[data-action="toggle-user-menu"]'
        );
        closeDropdownWithGuard(
            document.getElementById("notification-bell-wrapper"),
            '[data-action="toggle-notification-menu"]'
        );
    }

    function setUserMenuOpen(isOpen) {
        const menu = document.getElementById("user-menu");
        const trigger = document.querySelector('[data-action="toggle-user-menu"]');
        if (!menu || !trigger) return;

        if (isOpen) {
            setMobileNavOpen(false);
            closeDropdownWithGuard(document.getElementById("notification-bell-wrapper"), '[data-action="toggle-notification-menu"]');
            menu.classList.remove("is-closing");
            delete menu.dataset.clearClosingOnLeave;
        }
        menu.classList.toggle("is-open", isOpen);
        trigger.setAttribute("aria-expanded", String(isOpen));
    }

    function setNotificationMenuOpen(isOpen) {
        const wrapper = document.getElementById("notification-bell-wrapper");
        const trigger = document.querySelector('[data-action="toggle-notification-menu"]');
        if (!wrapper || !trigger) return;

        if (isOpen) {
            setMobileNavOpen(false);
            closeDropdownWithGuard(document.getElementById("user-menu"), '[data-action="toggle-user-menu"]');
            wrapper.classList.remove("is-closing");
            delete wrapper.dataset.clearClosingOnLeave;
        }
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

    function revealInOrAboveViewport() {
        const thresholdY = window.innerHeight + 160;
        document.querySelectorAll("[data-reveal]:not(.is-revealed)").forEach((node) => {
            if (node.getBoundingClientRect().top <= thresholdY) {
                node.classList.add("is-revealed");
            }
        });
    }

    let revealScrollBound = false;

    function initScrollReveal() {
        const revealNodes = document.querySelectorAll("[data-reveal]:not(.is-revealed)");
        if (!revealNodes.length) return;

        if (prefersReducedMotion() || !("IntersectionObserver" in window)) {
            revealNodes.forEach((node) => node.classList.add("is-revealed"));
            return;
        }

        revealInOrAboveViewport();

        const pendingNodes = document.querySelectorAll("[data-reveal]:not(.is-revealed)");
        if (!pendingNodes.length) return;

        const observer = new IntersectionObserver(
            (entries, obs) => {
                entries.forEach((entry) => {
                    if (entry.isIntersecting || entry.boundingClientRect.top <= window.innerHeight + 160) {
                        entry.target.classList.add("is-revealed");
                        obs.unobserve(entry.target);
                    }
                });
            },
            {
                threshold: 0.01,
                rootMargin: "0px 0px 160px 0px",
            }
        );

        pendingNodes.forEach((node) => observer.observe(node));

        // Safeguard against fast scrollbar / End jumps skipping IntersectionObserver callbacks.
        if (!revealScrollBound) {
            revealScrollBound = true;
            let rafPending = false;
            window.addEventListener(
                "scroll",
                () => {
                    if (rafPending) return;
                    rafPending = true;
                    window.requestAnimationFrame(() => {
                        rafPending = false;
                        revealInOrAboveViewport();
                    });
                },
                { passive: true }
            );
        }
    }

    // Editorial Scroll Progress Bar (CSS Scroll-Driven Animation when supported) + Back-to-Top Pill
    const supportsScrollTimeline =
        window.CSS &&
        typeof window.CSS.supports === "function" &&
        window.CSS.supports("animation-timeline", "scroll()");
    let scrollProgressAnim = null;
    let scrollRafPending = false;

    function updateScrollProgress() {
        const docEl = document.documentElement;
        const maxScroll = Math.max(0, docEl.scrollHeight - window.innerHeight);
        const scrollTop = window.scrollY || docEl.scrollTop || 0;
        const ratio = maxScroll > 0 ? Math.max(0, Math.min(1, scrollTop / maxScroll)) : 0;

        if (!supportsScrollTimeline) {
            const bar = document.getElementById("scroll-progress-bar");
            if (bar) {
                if (!scrollProgressAnim && typeof bar.animate === "function") {
                    scrollProgressAnim = bar.animate(
                        [{ transform: "scaleX(0)" }, { transform: "scaleX(1)" }],
                        { duration: 1000, fill: "both", easing: "linear" }
                    );
                    scrollProgressAnim.pause();
                }
                if (scrollProgressAnim) {
                    scrollProgressAnim.currentTime = ratio * 1000;
                }
                bar.classList.toggle("is-visible", maxScroll > 160 && scrollTop > 8);
            }
        }

        const topBtn = document.getElementById("back-to-top-btn");
        if (topBtn) {
            const showTop = scrollTop > 500;
            topBtn.classList.toggle("is-visible", showTop);
            topBtn.setAttribute("aria-hidden", String(!showTop));
            if (showTop) {
                topBtn.removeAttribute("tabindex");
            } else {
                topBtn.setAttribute("tabindex", "-1");
            }
        }
    }

    function scheduleScrollProgressUpdate() {
        if (scrollRafPending) return;
        scrollRafPending = true;
        window.requestAnimationFrame(() => {
            scrollRafPending = false;
            updateScrollProgress();
        });
    }

    function initEditorialScrollControls() {
        updateScrollProgress();
        window.addEventListener("scroll", scheduleScrollProgressUpdate, { passive: true });
        window.addEventListener("resize", scheduleScrollProgressUpdate, { passive: true });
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

    const copyTimers = new WeakMap();

    function markCopyConfirmed(trigger) {
        const label = trigger.querySelector(".promo-copy-label");
        trigger.classList.add("is-copied");
        if (label) label.textContent = "Copied";
        const prev = copyTimers.get(trigger);
        if (prev) window.clearTimeout(prev);
        const timerId = window.setTimeout(() => {
            trigger.classList.remove("is-copied");
            if (label) label.textContent = "Copy";
            copyTimers.delete(trigger);
        }, 1800);
        copyTimers.set(trigger, timerId);
    }

    // Centralized event delegation via data-action & data-ajax-link
    document.addEventListener("click", async (event) => {
        if (event.target.closest(".user-dropdown a, .user-dropdown button, .notification-dropdown a, .notification-dropdown button")) {
            dismissHeaderMenus();
        }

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
                if (
                    event.target.closest("#primary-nav a.nav-link, #primary-nav a.mobile-user-banner, #nav-backdrop") ||
                    !event.target.closest(".site-header")
                ) {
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
        } else if (action === "toggle-theme") {
            event.preventDefault();
            const nextTheme = getCurrentTheme() === "dark" ? "light" : "dark";
            applyTheme(nextTheme, true);
        } else if (action === "scroll-to-top") {
            event.preventDefault();
            window.scrollTo({
                top: 0,
                behavior: prefersReducedMotion() ? "auto" : "smooth",
            });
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
                        navigateSmoothly(targetHref);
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
            if (toastEl) dismissToast(toastEl);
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
                    () => {
                        markCopyConfirmed(trigger);
                        showToast(`Copied promo code "${code}" to clipboard.`, "success");
                    },
                    () => showToast(`Promo code: ${code}`, "info")
                );
            } else {
                markCopyConfirmed(trigger);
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
        if (form && form.closest(".user-dropdown, .notification-dropdown")) {
            dismissHeaderMenus();
        }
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

    function initCore() {
        initThemeSystem();
        initScrollReveal();
        initUserMenuHoverIntent();
        initConfirmDialog();
        initEditorialScrollControls();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initCore);
    } else {
        initCore();
    }

    window.OBS = {
        getCsrfToken,
        apiFetch,
        showToast,
        redirectToLogin,
        prefersReducedMotion,
        navigateSmoothly,
        applyTheme,
        getCurrentTheme,
    };
})();
