/**
 * catalogue.js — Delegated interactions for catalogue filtering, sorting,
 * and live debounced search autocomplete.
 */

(function () {
    "use strict";

    function toggleFilterDrawer(trigger) {
        const targetId = trigger.getAttribute("aria-controls") || "catalogue-filters";
        const sidebar = document.getElementById(targetId);
        if (!sidebar) return;

        const isOpen = sidebar.classList.toggle("is-open");
        trigger.setAttribute("aria-expanded", String(isOpen));
        if (isOpen) sidebar.querySelector("input[type=search]")?.focus();
    }

    function createSuggestListbox(input) {
        const wrap = input.closest(".search-suggest-wrap");
        if (!wrap) return null;
        let box = wrap.querySelector(".search-suggest-dropdown");
        if (!box) {
            box = document.createElement("div");
            box.className = "search-suggest-dropdown";
            box.id = input.getAttribute("aria-controls") || `${input.id || "search"}-listbox`;
            box.setAttribute("role", "listbox");
            box.setAttribute("aria-label", "Search suggestions");
            const live = document.createElement("span");
            live.className = "sr-only suggest-status";
            live.setAttribute("role", "status");
            wrap.append(box, live);
        }
        return box;
    }

    function closeSuggestDropdown(input) {
        const wrap = input ? input.closest(".search-suggest-wrap") : null;
        const box = wrap ? wrap.querySelector(".search-suggest-dropdown") : null;
        if (box) {
            box.classList.remove("is-open");
            box.replaceChildren();
            wrap.querySelector(".suggest-status").textContent = "";
        }
        if (input) {
            clearTimeout(suggestTimers.get(input));
            suggestControllers.get(input)?.abort();
            input.setAttribute("aria-expanded", "false");
            input.setAttribute("aria-activedescendant", "");
            delete input.dataset.activeOptionIndex;
        }
    }

    function closeAllSuggestDropdowns() {
        document.querySelectorAll("[data-search-suggest]").forEach((input) => {
            closeSuggestDropdown(input);
        });
    }

    function buildSuggestionPillSection(titleText, items, kind) {
        const section = document.createElement("div");
        section.className = "suggest-section";

        const heading = document.createElement("div");
        heading.className = "suggest-section-title";
        heading.textContent = titleText;
        section.appendChild(heading);

        const row = document.createElement("div");
        row.className = "suggest-pill-row";
        items.forEach((item) => {
            const link = document.createElement("a");
            link.href = item.url;
            link.className = "suggest-pill";
            link.setAttribute("role", "option");
            link.dataset.suggestOption = "true";
            const suffix = kind === "genre" ? "Shelf" : "Author";
            link.textContent = `${item.name} (${item.book_count}) \u00B7 ${suffix}`;
            row.appendChild(link);
        });
        section.appendChild(row);
        return section;
    }

    function buildSuggestionBookRow(book) {
        const link = document.createElement("a");
        link.href = book.url;
        link.className = "suggest-book-row";
        link.setAttribute("role", "option");
        link.dataset.suggestOption = "true";

        const thumb = document.createElement("span");
        thumb.className = "suggest-book-thumb";
        if (book.display_cover) {
            const img = document.createElement("img");
            img.src = book.display_cover;
            img.alt = "";
            img.className = "suggest-book-img";
            thumb.appendChild(img);
        } else {
            thumb.textContent = book.title.slice(0, 2).toUpperCase();
        }

        const meta = document.createElement("span");
        meta.className = "suggest-book-meta";
        const titleEl = document.createElement("strong");
        titleEl.className = "suggest-book-title";
        titleEl.textContent = book.title;
        const subEl = document.createElement("span");
        subEl.className = "suggest-book-sub";
        subEl.textContent = `${book.author_name} \u00B7 ${book.genre_name}`;
        meta.appendChild(titleEl);
        meta.appendChild(subEl);

        const priceEl = document.createElement("span");
        priceEl.className = "suggest-book-price";
        priceEl.textContent = `\u20B9${book.price}`;

        link.appendChild(thumb);
        link.appendChild(meta);
        link.appendChild(priceEl);
        return link;
    }

    function renderSuggestions(input, data) {
        const box = createSuggestListbox(input);
        if (!box) return;
        const books = Array.isArray(data.books) ? data.books : [];
        const genres = Array.isArray(data.genres) ? data.genres : [];
        const authors = Array.isArray(data.authors) ? data.authors : [];

        box.replaceChildren();
        const count = books.length + genres.length + authors.length;
        box.parentElement.querySelector(".suggest-status").textContent = count ?
            count + (count === 1 ? " suggestion." : " suggestions.") + " Use the arrow keys to browse." :
            "No suggestions. Press Enter to search the catalogue.";
        if (!count) {
            const empty = document.createElement("div");
            empty.className = "suggest-empty";
            empty.textContent = `No quick matches for "${data.query || ""}". Press Enter to search all.`;
            box.appendChild(empty);
            box.classList.add("is-open");
            input.setAttribute("aria-expanded", "true");
            return;
        }

        if (genres.length) {
            box.appendChild(buildSuggestionPillSection("Genres", genres, "genre"));
        }
        if (authors.length) {
            box.appendChild(buildSuggestionPillSection("Authors", authors, "author"));
        }
        if (books.length) {
            const booksWrap = document.createElement("div");
            booksWrap.className = "suggest-section";
            const heading = document.createElement("div");
            heading.className = "suggest-section-title";
            heading.textContent = "Matching Editions";
            booksWrap.appendChild(heading);
            books.forEach((book) => booksWrap.appendChild(buildSuggestionBookRow(book)));
            box.appendChild(booksWrap);
        }

        box.querySelectorAll('[data-suggest-option="true"]').forEach((opt, idx) => {
            opt.tabIndex = -1;
            opt.id = `${box.id}-opt-${idx}`;
            opt.setAttribute("aria-selected", "false");
        });

        box.classList.add("is-open");
        input.setAttribute("aria-expanded", "true");
        input.setAttribute("aria-activedescendant", "");
        delete input.dataset.activeOptionIndex;
    }

    const suggestTimers = new WeakMap();
    const suggestControllers = new WeakMap();

    async function fetchSuggestions(input) {
        const endpoint = input.dataset.searchSuggest;
        const query = (input.value || "").trim();
        if (!endpoint || query.length < 2) {
            closeSuggestDropdown(input);
            return;
        }

        const prevController = suggestControllers.get(input);
        if (prevController) prevController.abort();
        const controller = typeof AbortController === "function" ? new AbortController() : null;
        if (controller) suggestControllers.set(input, controller);

        try {
            const url = `${endpoint}?q=${encodeURIComponent(query)}`;
            const data = await window.OBS.apiFetch(url, {signal: controller?.signal});
            if (!controller?.signal.aborted && document.activeElement === input && input.value.trim() === query) {
                renderSuggestions(input, data);
            }
        } catch (err) {
            if (!err || err.name !== "AbortError") {
                closeSuggestDropdown(input);
            }
        }
    }

    function moveSuggestHighlight(input, delta) {
        const wrap = input.closest(".search-suggest-wrap");
        const box = wrap ? wrap.querySelector(".search-suggest-dropdown") : null;
        if (!box || !box.classList.contains("is-open")) return false;
        const options = Array.from(box.querySelectorAll('[data-suggest-option="true"]'));
        if (!options.length) return false;

        const current = Number(input.dataset.activeOptionIndex ?? -1);
        const next = current === -1 && delta < 0 ? options.length - 1 : (current + delta + options.length) % options.length;
        options.forEach((opt, idx) => {
            const active = idx === next;
            opt.classList.toggle("is-active", active);
            opt.setAttribute("aria-selected", String(active));
            if (active && opt.id) {
                input.setAttribute("aria-activedescendant", opt.id);
                if (typeof opt.scrollIntoView === "function") {
                    opt.scrollIntoView({ block: "nearest" });
                }
            }
        });
        input.dataset.activeOptionIndex = String(next);
        return true;
    }

    document.querySelectorAll("[data-search-suggest]").forEach(input => {
        createSuggestListbox(input);
        input.setAttribute("role", "combobox");
    });

    document.addEventListener("input", (event) => {
        const input = event.target.closest("[data-search-suggest]");
        if (!input) return;

        closeSuggestDropdown(input);
        const prevTimer = suggestTimers.get(input);
        if (prevTimer) window.clearTimeout(prevTimer);

        if ((input.value || "").trim().length < 2) {
            closeSuggestDropdown(input);
            return;
        }

        const timerId = window.setTimeout(() => {
            fetchSuggestions(input);
        }, 220);
        suggestTimers.set(input, timerId);
    });

    document.addEventListener("keydown", (event) => {
        const input = event.target.closest("[data-search-suggest]");
        if (!input) {
            if (event.key === "Escape") {
                closeAllSuggestDropdowns();
                document.querySelector('.filter-sidebar.is-open [data-action="close-filters"]')?.click();
            }
            return;
        }

        if (event.key === "Escape" || event.key === "Tab") {
            if (event.key === "Escape") {
                event.preventDefault();
                if (input.getAttribute("aria-expanded") !== "true") {
                    input.closest(".filter-sidebar.is-open")?.querySelector('[data-action="close-filters"]')?.click();
                }
            }
            closeSuggestDropdown(input);
        } else if (event.key === "ArrowDown") {
            if (moveSuggestHighlight(input, 1)) event.preventDefault();
        } else if (event.key === "ArrowUp") {
            if (moveSuggestHighlight(input, -1)) event.preventDefault();
        } else if (event.key === "Enter") {
            const wrap = input.closest(".search-suggest-wrap");
            const active = wrap ? wrap.querySelector('[data-suggest-option="true"].is-active') : null;
            if (active && input.getAttribute("aria-expanded") === "true") {
                event.preventDefault();
                window.location.href = active.href;
            }
        }
    });

    document.addEventListener("click", (event) => {
        if (!event.target.closest(".search-suggest-wrap")) {
            closeAllSuggestDropdowns();
        }

        const trigger = event.target.closest("[data-action]");
        if (!trigger) return;

        if (trigger.dataset.action === "toggle-filters") {
            toggleFilterDrawer(trigger);
        } else if (trigger.dataset.action === "close-filters") {
            const sidebar = document.getElementById("catalogue-filters");
            const toggleBtn = document.querySelector('[data-action="toggle-filters"]');
            if (sidebar) sidebar.classList.remove("is-open");
            if (toggleBtn) {
                toggleBtn.setAttribute("aria-expanded", "false");
                toggleBtn.focus();
            }
        }
    });

    document.addEventListener("change", (event) => {
        const target = event.target.closest("[data-action]");
        if (!target) return;

        if (target.dataset.action === "submit-sort" || target.dataset.action === "auto-filter") {
            const form = target.closest("form");
            if (form) {
                form.submit();
            }
        }
    });
})();
