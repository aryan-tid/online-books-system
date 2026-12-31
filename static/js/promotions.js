/**
 * promotions.js — Progressive-enhancement user search picker for Offer & Coupon forms.
 */

(function () {
    "use strict";

    const timers = new WeakMap();

    function renderResults(picker, data) {
        const list = picker.querySelector(".promo-user-results");
        const select = document.getElementById(picker.dataset.selectId || "");
        if (!list || !select) return;

        list.replaceChildren();
        const results = Array.isArray(data.results) ? data.results : [];
        if (!results.length) {
            const empty = document.createElement("li");
            empty.className = "form-help promo-user-empty";
            empty.textContent = "No matching active users.";
            list.append(empty);
            list.hidden = false;
            return;
        }

        const existingIds = new Set([...select.options].map((opt) => opt.value));
        for (const user of results) {
            const li = document.createElement("li");
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "btn btn-ghost btn-sm promo-user-option";
            btn.dataset.action = "promo-user-pick";
            btn.dataset.userId = String(user.id);
            btn.dataset.userLabel = `${user.username} (${user.email})`;
            const alreadySelected = existingIds.has(String(user.id)) &&
                [...select.options].some((opt) => opt.value === String(user.id) && opt.selected);
            btn.textContent = alreadySelected
                ? `Selected: ${user.display_name} (@${user.username})`
                : `Add ${user.display_name} (@${user.username}) — ${user.email}`;
            btn.disabled = alreadySelected;
            li.append(btn);
            list.append(li);
        }
        list.hidden = false;
    }

    async function runSearch(picker) {
        const input = picker.querySelector('[data-action="promo-user-search"]');
        const url = picker.dataset.userSearchUrl;
        if (!input || !url || !window.OBS) return;
        const query = input.value.trim();
        const target = `${url}?q=${encodeURIComponent(query)}`;
        try {
            const data = await window.OBS.apiFetch(target, { method: "GET" });
            renderResults(picker, data);
        } catch {
            // apiFetch reports the failure.
        }
    }

    document.addEventListener("input", (event) => {
        const input = event.target.closest('[data-action="promo-user-search"]');
        if (!input) return;
        const picker = input.closest(".promo-user-picker");
        if (!picker) return;
        const prev = timers.get(picker);
        if (prev) window.clearTimeout(prev);
        timers.set(picker, window.setTimeout(() => runSearch(picker), 220));
    });

    document.addEventListener("click", (event) => {
        const findBtn = event.target.closest('[data-action="promo-user-search-run"]');
        if (findBtn) {
            const picker = findBtn.closest(".promo-user-picker");
            if (picker) runSearch(picker);
            return;
        }
        const pickBtn = event.target.closest('[data-action="promo-user-pick"]');
        if (!pickBtn) return;
        const picker = pickBtn.closest(".promo-user-picker");
        const select = picker && document.getElementById(picker.dataset.selectId || "");
        if (!select) return;
        const id = pickBtn.dataset.userId || "";
        let option = [...select.options].find((opt) => opt.value === id);
        if (!option) {
            option = document.createElement("option");
            option.value = id;
            option.textContent = pickBtn.dataset.userLabel || id;
            select.append(option);
        }
        option.selected = true;
        pickBtn.disabled = true;
        pickBtn.textContent = `Selected: ${pickBtn.dataset.userLabel || id}`;
        select.focus();
    });
})();
