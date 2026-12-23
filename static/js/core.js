/**
 * core.js — Shared CSRF, Fetch Wrapper, Toast Notifications, Live Partial Swaps,
 * Smooth Page Navigation, Editorial Scroll Progress, Mobile Nav Drawer, Avatar Menu,
 * Confirmation Dialog & bfcache State Sync.
 */

(function () {
    "use strict";

    const EDITORIAL_EASING = "cubic-bezier(0.23, 1, 0.32, 1)";

    function prefersReducedMotion() {
        return Boolean(
            window.matchMedia &&
                window.matchMedia("(prefers-reduced-motion: reduce)").matches
        );
    }

    function getCurrentTheme() {
        return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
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
        const nextTheme = theme === "dark" ? "dark" : "light";
        document.documentElement.setAttribute("data-theme", nextTheme);
        if (persist) {
            try {
                window.localStorage.setItem("obs-theme", nextTheme);
            } catch (_err) {
                // Ignore storage quota / privacy mode restrictions
            }
        }
        syncThemeUI(nextTheme);
    }

    function initThemeSystem() {
        applyTheme(getCurrentTheme(), false);

        if (window.matchMedia) {
            const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
            const handleOsThemeChange = (event) => {
                let stored = null;
                try {
                    stored = window.localStorage.getItem("obs-theme");
                } catch (_err) {
                    stored = null;
                }
                if (stored !== "dark" && stored !== "light") {
                    applyTheme(event.matches ? "dark" : "light", false);
                }
            };
            if (typeof mediaQuery.addEventListener === "function") {
                mediaQuery.addEventListener("change", handleOsThemeChange);
            }
        }
    }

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
            target.outerHTML = html;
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
        const toggleBtn = document.querySelector('[data-action="toggle-mobile-nav"]');
        if (!nav || !toggleBtn) return;

        nav.classList.toggle("is-open", isOpen);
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

    function initScrollReveal() {
        const revealNodes = document.querySelectorAll("[data-reveal]:not(.is-revealed)");
        if (!revealNodes.length) return;

        if (prefersReducedMotion() || !("IntersectionObserver" in window)) {
            revealNodes.forEach((node) => node.classList.add("is-revealed"));
            return;
        }

        const thresholdY = window.innerHeight + 60;
        revealNodes.forEach((node) => {
            if (node.getBoundingClientRect().top < thresholdY) {
                node.classList.add("is-revealed");
            }
        });

        const pendingNodes = document.querySelectorAll("[data-reveal]:not(.is-revealed)");
        if (!pendingNodes.length) return;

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
                threshold: 0.01,
                rootMargin: "0px 0px 100px 0px",
            }
        );

        pendingNodes.forEach((node) => observer.observe(node));
    }

    // Editorial Scroll Progress Bar + Floating Back-to-Top Pill
    let scrollProgressAnim = null;
    let scrollRafPending = false;

    function updateScrollProgress() {
        const docEl = document.documentElement;
        const maxScroll = Math.max(0, docEl.scrollHeight - window.innerHeight);
        const scrollTop = window.scrollY || docEl.scrollTop || 0;
        const ratio = maxScroll > 0 ? Math.max(0, Math.min(1, scrollTop / maxScroll)) : 0;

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

    // Persistent Navbar + YouTube-Style Smooth Page Router
    let activeNavController = null;
    let routeBarAnim = null;
    let mainFadeAnim = null;
    let navSeq = 0;
    let lastLocationNoHash = window.location.pathname + window.location.search;

    function saveCurrentScrollState() {
        if (!window.history || typeof window.history.replaceState !== "function") return;
        const prevState =
            window.history.state && typeof window.history.state === "object"
                ? window.history.state
                : {};
        window.history.replaceState(
            {
                ...prevState,
                smoothNav: true,
                url: window.location.href,
                scrollY: window.scrollY || 0,
            },
            "",
            window.location.href
        );
    }

    function startRouteLoadingBar() {
        const bar = document.getElementById("route-loading-bar");
        if (!bar || typeof bar.animate !== "function") return;
        if (routeBarAnim) routeBarAnim.cancel();

        if (prefersReducedMotion()) {
            routeBarAnim = bar.animate(
                [
                    { transform: "scaleX(0.82)", opacity: 1 },
                    { transform: "scaleX(0.82)", opacity: 1 },
                ],
                { duration: 1, fill: "forwards" }
            );
            return;
        }

        routeBarAnim = bar.animate(
            [
                { transform: "scaleX(0)", opacity: 1 },
                { transform: "scaleX(0.82)", opacity: 1 },
            ],
            { duration: 1400, easing: EDITORIAL_EASING, fill: "forwards" }
        );
    }

    function finishRouteLoadingBar() {
        const bar = document.getElementById("route-loading-bar");
        if (!bar || typeof bar.animate !== "function") return;
        if (routeBarAnim) routeBarAnim.cancel();

        if (prefersReducedMotion()) {
            routeBarAnim = bar.animate(
                [{ transform: "scaleX(1)", opacity: 0 }],
                { duration: 1 }
            );
            return;
        }

        routeBarAnim = bar.animate(
            [
                { transform: "scaleX(0.82)", opacity: 1 },
                { transform: "scaleX(1)", opacity: 1, offset: 0.45 },
                { transform: "scaleX(1)", opacity: 0 },
            ],
            { duration: 280, easing: EDITORIAL_EASING }
        );
    }

    function cancelRouteLoadingBar() {
        if (routeBarAnim) {
            routeBarAnim.cancel();
            routeBarAnim = null;
        }
    }

    async function syncPageAssets(doc) {
        const existingLinks = new Set(
            Array.from(document.head.querySelectorAll('link[rel="stylesheet"][href]')).map(
                (el) => new URL(el.href, window.location.href).pathname
            )
        );
        const linkPromises = [];
        doc.head.querySelectorAll('link[rel="stylesheet"][href]').forEach((linkEl) => {
            const href = linkEl.getAttribute("href");
            if (!href) return;
            const pathname = new URL(href, window.location.href).pathname;
            if (existingLinks.has(pathname)) return;
            existingLinks.add(pathname);

            const clone = document.createElement("link");
            clone.rel = "stylesheet";
            clone.href = href;
            linkPromises.push(
                new Promise((resolve) => {
                    const timer = window.setTimeout(resolve, 2000);
                    clone.addEventListener("load", () => {
                        window.clearTimeout(timer);
                        resolve();
                    }, { once: true });
                    clone.addEventListener("error", () => {
                        window.clearTimeout(timer);
                        resolve();
                    }, { once: true });
                    document.head.appendChild(clone);
                })
            );
        });

        const existingScripts = new Set(
            Array.from(document.querySelectorAll("script[src]")).map(
                (el) => new URL(el.src, window.location.href).pathname
            )
        );
        const scriptPromises = [];
        doc.querySelectorAll("script[src]").forEach((scriptEl) => {
            const src = scriptEl.getAttribute("src");
            if (!src) return;
            const pathname = new URL(src, window.location.href).pathname;
            if (existingScripts.has(pathname)) return;
            existingScripts.add(pathname);

            const clone = document.createElement("script");
            clone.src = src;
            clone.defer = true;
            scriptPromises.push(
                new Promise((resolve) => {
                    const timer = window.setTimeout(resolve, 2000);
                    clone.addEventListener("load", () => {
                        window.clearTimeout(timer);
                        resolve();
                    }, { once: true });
                    clone.addEventListener("error", () => {
                        window.clearTimeout(timer);
                        resolve();
                    }, { once: true });
                    document.body.appendChild(clone);
                })
            );
        });

        if (linkPromises.length || scriptPromises.length) {
            await Promise.all([...linkPromises, ...scriptPromises]);
        }
    }

    function syncHeaderFromDoc(doc, finalUrl) {
        const finalPath = new URL(finalUrl, window.location.href).pathname;
        const docActivePaths = new Set();
        doc.querySelectorAll('#primary-nav .nav-link[aria-current="page"]').forEach((el) => {
            const href = el.getAttribute("href");
            if (href) {
                docActivePaths.add(new URL(href, finalUrl).pathname);
            }
        });

        document.querySelectorAll("#primary-nav .nav-link").forEach((link) => {
            const href = link.getAttribute("href");
            if (!href) return;
            const path = new URL(href, window.location.href).pathname;
            const isCurrent = docActivePaths.has(path) || path === finalPath;
            if (isCurrent) {
                link.setAttribute("aria-current", "page");
            } else {
                link.removeAttribute("aria-current");
            }
        });

        const nextCartBadge = doc.getElementById("nav-cart-badge");
        const curCartBadge = document.getElementById("nav-cart-badge");
        if (nextCartBadge && curCartBadge) {
            curCartBadge.textContent = nextCartBadge.textContent;
            curCartBadge.classList.toggle(
                "is-hidden",
                nextCartBadge.classList.contains("is-hidden")
            );
            const nextLink = nextCartBadge.closest(".nav-cart-icon-link");
            const curLink = curCartBadge.closest(".nav-cart-icon-link");
            if (nextLink && curLink && nextLink.hasAttribute("aria-label")) {
                curLink.setAttribute("aria-label", nextLink.getAttribute("aria-label"));
            }
        }

        const nextNotifBadge =
            doc.getElementById("nav-notification-badge") || doc.getElementById("nav-notif-badge");
        const curNotifBadge =
            document.getElementById("nav-notification-badge") || document.getElementById("nav-notif-badge");
        if (nextNotifBadge && curNotifBadge) {
            curNotifBadge.textContent = nextNotifBadge.textContent;
            curNotifBadge.classList.toggle(
                "is-hidden",
                nextNotifBadge.classList.contains("is-hidden")
            );
        }

        const nextBellWrapper = doc.getElementById("notification-bell-wrapper");
        const curBellWrapper = document.getElementById("notification-bell-wrapper");
        if (nextBellWrapper && curBellWrapper) {
            const nextTrigger = nextBellWrapper.querySelector(".nav-bell-trigger");
            const curTrigger = curBellWrapper.querySelector(".nav-bell-trigger");
            if (nextTrigger && curTrigger && nextTrigger.hasAttribute("aria-label")) {
                curTrigger.setAttribute("aria-label", nextTrigger.getAttribute("aria-label"));
            }
            const nextDropdown = nextBellWrapper.querySelector("#notification-dropdown");
            const curDropdown = curBellWrapper.querySelector("#notification-dropdown");
            if (nextDropdown && curDropdown) {
                curDropdown.innerHTML = nextDropdown.innerHTML;
            }
            const nextToken = nextBellWrapper.querySelector(".notification-single-token");
            const curToken = curBellWrapper.querySelector(".notification-single-token");
            if (nextToken && curToken) {
                curToken.innerHTML = nextToken.innerHTML;
            }
        }
    }

    function shouldHandleSmoothNav(link, event) {
        if (!link || event.defaultPrevented) return false;
        if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
            return false;
        }
        if (link.hasAttribute("download")) return false;
        if (link.target && link.target.toLowerCase() !== "_self") return false;
        if (
            link.hasAttribute("data-ajax-link") ||
            link.hasAttribute("data-no-boost") ||
            link.hasAttribute("data-confirm") ||
            link.getAttribute("aria-disabled") === "true"
        ) {
            return false;
        }
        if (
            link.dataset.action === "checkout-blocked-link" ||
            (link.dataset.action === "read-notification" && link.dataset.isRead === "false")
        ) {
            return false;
        }

        const rawHref = (link.getAttribute("href") || "").trim();
        if (!rawHref || rawHref.startsWith("#")) return false;

        let url;
        try {
            url = new URL(link.href, window.location.href);
        } catch (_err) {
            return false;
        }

        if (url.origin !== window.location.origin) return false;
        if (url.protocol !== "http:" && url.protocol !== "https:") return false;
        if (url.pathname.includes("/invoice/") || url.pathname.startsWith("/admin/")) {
            return false;
        }
        if (
            url.pathname === window.location.pathname &&
            url.search === window.location.search &&
            url.hash
        ) {
            return false;
        }
        return true;
    }

    async function navigateSmoothly(targetUrl, options = {}) {
        const isPopState = Boolean(options.isPopState);
        const restoreScrollY =
            typeof options.restoreScrollY === "number" ? options.restoreScrollY : 0;
        const mainEl = document.getElementById("main-content");
        if (!mainEl) {
            window.location.href = targetUrl;
            return;
        }

        if (!isPopState) {
            saveCurrentScrollState();
        }

        if (activeNavController) {
            activeNavController.abort();
        }
        const controller = typeof AbortController === "function" ? new AbortController() : null;
        activeNavController = controller;
        const seq = ++navSeq;

        dismissHeaderMenus();
        startRouteLoadingBar();

        try {
            const response = await fetch(targetUrl, {
                method: "GET",
                credentials: "same-origin",
                cache: "no-store",
                headers: { "X-Smooth-Nav": "1" },
                signal: controller ? controller.signal : undefined,
            });

            if (seq !== navSeq) return;

            const finalUrl = response.url || targetUrl;
            if (response.redirected && finalUrl.includes("/accounts/login/")) {
                cancelRouteLoadingBar();
                window.location.href = finalUrl;
                return;
            }

            const contentType = response.headers.get("Content-Type") || "";
            if (!contentType.includes("text/html") || response.status >= 500) {
                cancelRouteLoadingBar();
                window.location.href = finalUrl;
                return;
            }

            const html = await response.text();
            if (seq !== navSeq) return;

            const doc = new DOMParser().parseFromString(html, "text/html");
            const nextMain = doc.getElementById("main-content");
            if (!nextMain) {
                cancelRouteLoadingBar();
                window.location.href = finalUrl;
                return;
            }

            const hadUserMenu = Boolean(document.getElementById("user-menu"));
            const nextHasUserMenu = Boolean(doc.getElementById("user-menu"));
            if (hadUserMenu !== nextHasUserMenu) {
                cancelRouteLoadingBar();
                window.location.href = finalUrl;
                return;
            }

            await syncPageAssets(doc);
            if (seq !== navSeq) return;

            if (!prefersReducedMotion() && typeof mainEl.animate === "function") {
                if (mainFadeAnim) mainFadeAnim.cancel();
                mainFadeAnim = mainEl.animate(
                    [{ opacity: 1 }, { opacity: 0 }],
                    { duration: 110, easing: "ease-out", fill: "forwards" }
                );
                try {
                    await mainFadeAnim.finished;
                } catch (_err) {
                    // Interrupted by another navigation
                }
                if (seq !== navSeq) return;
            }

            mainEl.innerHTML = nextMain.innerHTML;
            if (doc.title) {
                document.title = doc.title;
            }
            if (doc.body && doc.body.dataset.revalidateOnRestore === "true") {
                document.body.dataset.revalidateOnRestore = "true";
            } else {
                delete document.body.dataset.revalidateOnRestore;
            }

            syncHeaderFromDoc(doc, finalUrl);
            syncThemeUI(getCurrentTheme());

            const finalUrlObj = new URL(finalUrl, window.location.href);
            lastLocationNoHash = finalUrlObj.pathname + finalUrlObj.search;
            if (!isPopState) {
                const hashId = finalUrlObj.hash ? decodeURIComponent(finalUrlObj.hash.slice(1)) : "";
                const hashTarget = hashId ? document.getElementById(hashId) : null;
                if (hashTarget) {
                    hashTarget.scrollIntoView({ behavior: "auto" });
                } else {
                    window.scrollTo({ top: 0, behavior: "instant" });
                }
                window.history.pushState(
                    { smoothNav: true, url: finalUrl, scrollY: window.scrollY || 0 },
                    "",
                    finalUrl
                );
            }

            if (mainFadeAnim) {
                mainFadeAnim.cancel();
                mainFadeAnim = null;
            }
            if (!prefersReducedMotion() && typeof mainEl.animate === "function") {
                mainFadeAnim = mainEl.animate(
                    [
                        { opacity: 0, transform: "translateY(6px)" },
                        { opacity: 1, transform: "translateY(0)" },
                    ],
                    { duration: 180, easing: EDITORIAL_EASING }
                );
            }

            finishRouteLoadingBar();
            resetSubmittingForms();
            initScrollReveal();
            updateScrollProgress();

            document.dispatchEvent(
                new CustomEvent("obs:dom-swapped", {
                    detail: { smoothNav: true, url: finalUrl },
                })
            );

            if (isPopState) {
                window.scrollTo({ top: restoreScrollY, behavior: "instant" });
                initScrollReveal();
                updateScrollProgress();
            }
        } catch (err) {
            if (err && err.name === "AbortError") return;
            cancelRouteLoadingBar();
            window.location.href = targetUrl;
        } finally {
            if (activeNavController === controller) {
                activeNavController = null;
            }
        }
    }

    function initSmoothNavigation() {
        if (!window.history || typeof window.history.pushState !== "function" || typeof DOMParser !== "function") {
            return;
        }
        if ("scrollRestoration" in window.history) {
            window.history.scrollRestoration = "manual";
        }
        saveCurrentScrollState();

        let scrollSaveTimer = null;
        window.addEventListener(
            "scroll",
            () => {
                if (scrollSaveTimer) window.clearTimeout(scrollSaveTimer);
                scrollSaveTimer = window.setTimeout(() => {
                    scrollSaveTimer = null;
                    saveCurrentScrollState();
                }, 120);
            },
            { passive: true }
        );

        document.addEventListener("click", (event) => {
            const link = event.target.closest("a[href]");
            if (!shouldHandleSmoothNav(link, event)) return;
            event.preventDefault();
            navigateSmoothly(link.href);
        });

        window.addEventListener("popstate", (event) => {
            const currentNoHash = window.location.pathname + window.location.search;
            if (currentNoHash === lastLocationNoHash) {
                return;
            }
            lastLocationNoHash = currentNoHash;
            const restoreScrollY =
                event.state && typeof event.state.scrollY === "number"
                    ? event.state.scrollY
                    : 0;
            navigateSmoothly(window.location.href, {
                isPopState: true,
                restoreScrollY,
            });
        });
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
        initSmoothNavigation();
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
