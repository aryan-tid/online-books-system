/**
 * core.js — Shared CSRF, Fetch Wrapper, Toast Notifications,
 * Mobile Navigation Drawer, Scroll Reveal & Centralized Event Delegation.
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
                (payload && typeof payload === "object" && payload.error) ||
                "Unable to complete request.";
            const error = new Error(errorMessage);
            error.status = response.status;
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

    function setMobileNavOpen(isOpen) {
        const nav = document.getElementById("primary-nav");
        const toggleBtn = document.querySelector('[data-action="toggle-mobile-nav"]');
        if (!nav || !toggleBtn) return;

        nav.classList.toggle("is-open", isOpen);
        toggleBtn.setAttribute("aria-expanded", String(isOpen));
    }

    function initScrollReveal() {
        const revealNodes = document.querySelectorAll("[data-reveal]");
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

    // Centralized event delegation via data-action attributes
    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-action]");

        if (!trigger) {
            const nav = document.getElementById("primary-nav");
            if (nav && nav.classList.contains("is-open")) {
                if (event.target.closest("#primary-nav a.nav-link") || !event.target.closest(".site-header")) {
                    setMobileNavOpen(false);
                }
            }
            return;
        }

        const action = trigger.dataset.action;

        if (action === "toggle-mobile-nav") {
            const nav = document.getElementById("primary-nav");
            const nextState = !(nav && nav.classList.contains("is-open"));
            setMobileNavOpen(nextState);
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
        } else if (action === "add-to-cart") {
            const title = trigger.dataset.bookTitle || "Book";
            showToast(`Cart endpoints will be wired in Thread 4 (${title}).`, "info");
        }
    });

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            setMobileNavOpen(false);
        }
    });

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initScrollReveal);
    } else {
        initScrollReveal();
    }

    window.OBS = {
        getCsrfToken,
        apiFetch,
        showToast,
    };
})();
