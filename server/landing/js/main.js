(function () {
  "use strict";
  const root = document.documentElement;
  root.classList.remove("no-js");
  const prefersReducedMotion = window.matchMedia(
    "(prefers-reduced-motion: reduce)"
  ).matches;
  const $ = (sel, ctx = document) => ctx.querySelector(sel);
  const $$ = (sel, ctx = document) => Array.from(ctx.querySelectorAll(sel));
  function rafThrottle(fn) {
    let queued = false;
    return function throttled(...args) {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => {
        queued = false;
        fn.apply(this, args);
      });
    };
  }
  function renderIcons() {
    if (window.lucide && typeof window.lucide.createIcons === "function") {
      window.lucide.createIcons();
    }
  }
  const header = $("#header");
  const updateHeader = rafThrottle(() => {
    if (!header) return;
    header.classList.toggle("is-stuck", window.scrollY > 8);
  });
  window.addEventListener("scroll", updateHeader, { passive: true });
  updateHeader();
  function headerHeight() {
    return header ? header.getBoundingClientRect().height : 0;
  }
  const navToggle = $("#nav-toggle");
  const drawer = $("#drawer");
  function openDrawer() {
    if (!drawer || !navToggle) return;
    drawer.hidden = false;
    requestAnimationFrame(() => drawer.classList.add("is-open"));
    navToggle.setAttribute("aria-expanded", "true");
    navToggle.setAttribute("aria-label", "Đóng menu");
    document.body.classList.add("is-locked");
  }
  function closeDrawer() {
    if (!drawer || !navToggle) return;
    drawer.classList.remove("is-open");
    navToggle.setAttribute("aria-expanded", "false");
    navToggle.setAttribute("aria-label", "Mở menu");
    document.body.classList.remove("is-locked");
    const hide = () => {
      if (!drawer.classList.contains("is-open")) drawer.hidden = true;
    };
    if (prefersReducedMotion) hide();
    else window.setTimeout(hide, 260);
  }
  function isDrawerOpen() {
    return !!drawer && drawer.classList.contains("is-open");
  }
  if (navToggle && drawer) {
    navToggle.addEventListener("click", () => {
      isDrawerOpen() ? closeDrawer() : openDrawer();
    });
    drawer.addEventListener("click", (event) => {
      if (event.target.closest("a")) closeDrawer();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && isDrawerOpen()) {
        closeDrawer();
        navToggle.focus();
      }
    });
    const desktop = window.matchMedia("(min-width: 60rem)");
    const onBreakpoint = (event) => {
      if (event.matches && isDrawerOpen()) closeDrawer();
    };
    if (typeof desktop.addEventListener === "function") {
      desktop.addEventListener("change", onBreakpoint);
    } else if (typeof desktop.addListener === "function") {
      desktop.addListener(onBreakpoint);
    }
  }
  document.addEventListener("click", (event) => {
    const link = event.target.closest('a[href^="#"]');
    if (!link) return;
    const hash = link.getAttribute("href");
    if (!hash || hash === "#") return;
    const target = document.getElementById(hash.slice(1));
    if (!target) return;
    event.preventDefault();
    const top =
      target.getBoundingClientRect().top + window.scrollY - headerHeight();
    window.scrollTo({
      top: Math.max(top, 0),
      behavior: prefersReducedMotion ? "auto" : "smooth",
    });
    if (history.replaceState) history.replaceState(null, "", hash);
  });
  const navLinks = $$(".nav__link");
  const spyTargets = navLinks
    .map((link) => {
      const id = link.getAttribute("href");
      return id && id.startsWith("#") ? document.getElementById(id.slice(1)) : null;
    })
    .filter(Boolean);
  if (spyTargets.length && "IntersectionObserver" in window) {
    const spy = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          const id = `#${entry.target.id}`;
          navLinks.forEach((link) =>
            link.classList.toggle("is-active", link.getAttribute("href") === id)
          );
        });
      },
      { rootMargin: "-45% 0px -50% 0px", threshold: 0 }
    );
    spyTargets.forEach((section) => spy.observe(section));
  }
  const revealables = $$("[data-reveal]");
  function revealAll() {
    revealables.forEach((el) => el.classList.add("is-visible"));
  }
  if (prefersReducedMotion || !("IntersectionObserver" in window)) {
    revealAll();
  } else {
    const revealObserver = new IntersectionObserver(
      (entries, observer) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          entry.target.classList.add("is-visible");
          observer.unobserve(entry.target);
        });
      },
      { rootMargin: "0px 0px -8% 0px", threshold: 0.12 }
    );
    revealables.forEach((el) => revealObserver.observe(el));
    requestAnimationFrame(() => {
      revealables.forEach((el) => {
        const box = el.getBoundingClientRect();
        if (box.top < window.innerHeight * 0.9) el.classList.add("is-visible");
      });
    });
  }
  const counters = $$("[data-count]");
  const NUMBER_LOCALE = "vi-VN";
  function animateCount(el) {
    const target = Number(el.dataset.count);
    if (!Number.isFinite(target)) return;
    const suffix = el.dataset.suffix || "";
    const duration = 1400;
    const start = performance.now();
    const format = (n) => n.toLocaleString(NUMBER_LOCALE);
    function step(now) {
      const progress = Math.min((now - start) / duration, 1);
      const eased = progress === 1 ? 1 : 1 - Math.pow(2, -10 * progress);
      el.textContent = format(Math.round(target * eased)) + suffix;
      if (progress < 1) requestAnimationFrame(step);
    }
    el.textContent = `0${suffix}`;
    requestAnimationFrame(step);
  }
  if (counters.length) {
    if (prefersReducedMotion || !("IntersectionObserver" in window)) {
      counters.forEach((el) => {
        const suffix = el.dataset.suffix || "";
        el.textContent =
          Number(el.dataset.count).toLocaleString(NUMBER_LOCALE) + suffix;
      });
    } else {
      const countObserver = new IntersectionObserver(
        (entries, observer) => {
          entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            animateCount(entry.target);
            observer.unobserve(entry.target);
          });
        },
        { threshold: 0.5 }
      );
      counters.forEach((el) => countObserver.observe(el));
    }
  }
  const bars = $$("[data-bar]");
  function fillBar(bar) {
    const fill = bar.querySelector("i");
    if (!fill) return;
    const pct = Math.max(0, Math.min(100, Number(bar.dataset.bar) || 0));
    fill.style.width = `${pct}%`;
  }
  if (bars.length) {
    if (prefersReducedMotion || !("IntersectionObserver" in window)) {
      bars.forEach(fillBar);
    } else {
      const barObserver = new IntersectionObserver(
        (entries, observer) => {
          entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            const delay = Number(entry.target.dataset.barDelay) || 0;
            window.setTimeout(() => fillBar(entry.target), 120 + delay);
            observer.unobserve(entry.target);
          });
        },
        { threshold: 0.4 }
      );
      bars.forEach((bar, i) => {
        bar.dataset.barDelay = String(i * 70);
        barObserver.observe(bar);
      });
    }
  }
  const faqList = $("#faq-list");
  if (faqList) {
    const triggers = $$(".faq__trigger", faqList);
    const setItemState = (trigger, open) => {
      const item = trigger.closest(".faq__item");
      trigger.setAttribute("aria-expanded", open ? "true" : "false");
      if (item) item.classList.toggle("is-open", open);
    };
    triggers.forEach((trigger, index) => {
      trigger.addEventListener("click", () => {
        const willOpen = trigger.getAttribute("aria-expanded") !== "true";
        triggers.forEach((other) => setItemState(other, false));
        setItemState(trigger, willOpen);
      });
      trigger.addEventListener("keydown", (event) => {
        const keys = {
          ArrowDown: index + 1,
          ArrowUp: index - 1,
          Home: 0,
          End: triggers.length - 1,
        };
        if (!(event.key in keys)) return;
        event.preventDefault();
        const next = triggers[(keys[event.key] + triggers.length) % triggers.length];
        if (next) next.focus();
      });
    });
    if (triggers[0]) setItemState(triggers[0], true);
  }
  const floats = $$("[data-float]");
  const stage = $(".hero__stage");
  if (floats.length && stage && !prefersReducedMotion) {
    const fine = window.matchMedia("(pointer: fine)").matches;
    let pointerX = 0;
    let pointerY = 0;
    let scrollShift = 0;
    const apply = rafThrottle(() => {
      floats.forEach((el) => {
        const depth = Number(el.dataset.float) || 0;
        const x = pointerX * depth * 26;
        const y = pointerY * depth * 20 + scrollShift * depth * 1.4;
        el.style.setProperty("translate", `${x.toFixed(2)}px ${y.toFixed(2)}px`);
      });
    });
    if (fine) {
      stage.addEventListener(
        "pointermove",
        (event) => {
          const box = stage.getBoundingClientRect();
          pointerX = (event.clientX - box.left) / box.width - 0.5;
          pointerY = (event.clientY - box.top) / box.height - 0.5;
          apply();
        },
        { passive: true }
      );
      stage.addEventListener("pointerleave", () => {
        pointerX = 0;
        pointerY = 0;
        apply();
      });
    }
    window.addEventListener(
      "scroll",
      rafThrottle(() => {
        const box = stage.getBoundingClientRect();
        if (box.bottom < 0 || box.top > window.innerHeight) return;
        scrollShift = (window.innerHeight / 2 - (box.top + box.height / 2)) * 0.06;
        apply();
      }),
      { passive: true }
    );
  }
  const SHEET_ENDPOINT = "https://script.google.com/macros/s/AKfycbxd_-2UgCedeGot7C_Huy-2jMvt2o-opMuNpes7S-KwJ3F7j3OyQ2EId1Mmq9mXHeb2iw/exec";
  const contactForm = document.getElementById("contact-form");
  if (contactForm) {
    const okNote = document.getElementById("contact-ok");
    const errNote = document.getElementById("contact-err");
    const submitBtn = contactForm.querySelector('button[type="submit"]');
    const submitLabel = contactForm.querySelector("[data-submit-label]");
    const submitText = submitLabel ? submitLabel.textContent : "";
    const fieldOf = (input) => input.closest(".field");
    function showError(input, show) {
      const wrap = fieldOf(input);
      if (wrap) wrap.classList.toggle("is-invalid", show);
      const note = contactForm.querySelector('[data-error-for="' + input.id + '"]');
      if (note) note.hidden = !show;
      input.setAttribute("aria-invalid", show ? "true" : "false");
    }
    function checkField(input) {
      const value = input.value.trim();
      if (input.required && !value) return false;
      if (input.type === "tel" && value) {
        const digits = value.replace(/[^0-9]/g, "");
        return digits.length >= 9 && digits.length <= 12;
      }
      return true;
    }
    const validated = $$("input, textarea", contactForm).filter(
      (el) => el.required || el.type === "tel"
    );
    validated.forEach((input) => {
      input.addEventListener("blur", () => showError(input, !checkField(input)));
      input.addEventListener("input", () => {
        const wrap = fieldOf(input);
        if (wrap && wrap.classList.contains("is-invalid") && checkField(input)) {
          showError(input, false);
        }
      });
    });
    function setSending(on) {
      contactForm.classList.toggle("is-sending", on);
      if (submitBtn) submitBtn.disabled = on;
      if (submitLabel) submitLabel.textContent = on ? "Đang gửi..." : submitText;
    }
    async function sendToSheet(data) {
      if (!SHEET_ENDPOINT) return true;
      const body = new URLSearchParams(data);
      await fetch(SHEET_ENDPOINT, {
        method: "POST",
        mode: "no-cors",
        headers: { "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8" },
        body: body.toString(),
      });
      return true;
    }
    contactForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      let firstBad = null;
      validated.forEach((input) => {
        const bad = !checkField(input);
        showError(input, bad);
        if (bad && !firstBad) firstBad = input;
      });
      if (okNote) okNote.hidden = true;
      if (errNote) errNote.hidden = true;
      if (firstBad) {
        firstBad.focus();
        return;
      }
      const data = {
        name: contactForm.elements.name.value.trim(),
        phone: contactForm.elements.phone.value.trim(),
        message: contactForm.elements.message.value.trim(),
        page: location.href,
        sentAt: new Date().toISOString(),
      };
      setSending(true);
      try {
        await sendToSheet(data);
        if (okNote) okNote.hidden = false;
        contactForm.reset();
      } catch (err) {
        if (errNote) errNote.hidden = false;
      } finally {
        setSending(false);
        renderIcons();
      }
    });
  }
  const zaloButtons = $$("[data-zalo-buy]");
  if (zaloButtons.length) {
    let toastEl = null;
    let toastTimer = 0;
    function showToast(message) {
      if (!toastEl) {
        toastEl = document.createElement("div");
        toastEl.className = "toast";
        toastEl.setAttribute("role", "status");
        toastEl.innerHTML =
          '<i data-lucide="clipboard-check" aria-hidden="true"></i><span></span>';
        document.body.appendChild(toastEl);
        renderIcons();
      }
      toastEl.querySelector("span").textContent = message;
      toastEl.classList.add("is-visible");
      window.clearTimeout(toastTimer);
      toastTimer = window.setTimeout(function () {
        toastEl.classList.remove("is-visible");
      }, 4200);
    }
    function copyText(text) {
      if (navigator.clipboard && window.isSecureContext) {
        return navigator.clipboard.writeText(text);
      }
      return new Promise(function (resolve, reject) {
        const area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        const ok = document.execCommand && document.execCommand("copy");
        area.remove();
        if (ok) resolve();
        else reject(new Error("copy failed"));
      });
    }
    zaloButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        const plan = btn.dataset.plan || "";
        const price = btn.dataset.price || "";
        const message = price
          ? "Chào shop, mình muốn mua " + plan + " (" + price + ") của ADA Facebook Automator."
          : "Chào shop, mình muốn được tư vấn gói ADA Facebook Automator phù hợp.";
        copyText(message)
          .then(function () {
            showToast("Đã chép sẵn tin nhắn — dán vào khung chat Zalo rồi gửi.");
          })
          .catch(function () {});
      });
    });
  }
  const RELEASES = {
    repo: "adaagencygroup-boop/fb-automator-core",
    scrollAfter: 7,
    cacheMinutes: 30,
    cacheKey: "fbap.releases.v1",
  };
  const releaseVersionEl = $("[data-release-version]");
  const releaseSpecsEl = $("[data-release-specs]");
  const releaseListEl = $("[data-release-list]");
  const releaseEmptyEl = $("[data-release-empty]");
  const downloadLinks = $$("[data-download]");
  if (releaseListEl || releaseVersionEl) {
    const GITHUB_API =
      "https://api.github.com/repos/" + RELEASES.repo + "/releases?per_page=30";
    function esc(text) {
      return String(text == null ? "" : text)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }
    function viDate(iso) {
      const d = new Date(iso);
      if (isNaN(d.getTime())) return "";
      const pad = function (n) {
        return String(n).padStart(2, "0");
      };
      return pad(d.getDate()) + "/" + pad(d.getMonth() + 1) + "/" + d.getFullYear();
    }
    function sizeMB(bytes) {
      if (!bytes) return "";
      return Math.round(bytes / 1048576) + " MB";
    }
    function windowsInstaller(release) {
      const assets = release.assets || [];
      const exes = assets.filter(function (a) {
        const name = a.name || "";
        return /\.exe$/i.test(name) && !/\.sig$/i.test(name);
      });
      if (!exes.length) return null;
      const preferred = exes.filter(function (a) {
        return /x64[-_]setup\.exe$/i.test(a.name || "");
      });
      return preferred.length ? preferred[0] : exes[0];
    }
    function describe(release, installer) {
      const raw = String(release.body || "").trim();
      const boilerplate =
        !raw ||
        /^desktop build from tag/i.test(raw) ||
        /^desktop release/i.test(raw);
      let text = "";
      if (!boilerplate) {
        text = raw
          .replace(/\r/g, "")
          .replace(/^#{1,6}\s+/gm, "")
          .replace(/[*_`>]/g, "")
          .replace(/^\s*[-+]\s+/gm, "· ")
          .split("\n")
          .map(function (line) {
            return line.trim();
          })
          .filter(Boolean)
          .join(" ")
          .trim();
        if (text.length > 160) text = text.slice(0, 157).trimEnd() + "…";
      }
      if (!text) text = "Bản cập nhật định kỳ";
      const mb = installer ? sizeMB(installer.size) : "";
      return mb ? text + " · " + mb : text;
    }
    function rowHTML(release, installer, isLatest) {
      const ver = esc(release.tag_name || "");
      const top = [
        '<span class="release-row__ver">' + ver + "</span>",
        isLatest ? '<span class="badge badge--accent">Mới nhất</span>' : "",
        '<span class="release-row__date">' +
          esc(viDate(release.published_at || release.created_at)) +
          "</span>",
      ].join("");
      return (
        '<li class="release-row">' +
        '<span class="release-row__main">' +
        '<span class="release-row__top">' +
        top +
        "</span>" +
        '<span class="release-row__text">' +
        esc(describe(release, installer)) +
        "</span>" +
        "</span>" +
        '<a class="ui-btn release-row__btn" href="' +
        esc(installer.browser_download_url) +
        '" data-download aria-label="Tải bản ' +
        ver +
        '">' +
        '<i data-lucide="download" aria-hidden="true"></i> Tải về' +
        "</a>" +
        "</li>"
      );
    }
    function render(releases) {
      const usable = releases
        .filter(function (r) {
          return r && !r.draft && !r.prerelease;
        })
        .map(function (r) {
          return { release: r, installer: windowsInstaller(r) };
        })
        .filter(function (item) {
          return item.installer;
        })
        .sort(function (a, b) {
          return (
            new Date(b.release.published_at || b.release.created_at) -
            new Date(a.release.published_at || a.release.created_at)
          );
        });
      if (!usable.length) return;
      const newest = usable[0];
      const newestDay = viDate(
        newest.release.published_at || newest.release.created_at
      );
      if (releaseVersionEl) {
        releaseVersionEl.textContent = newest.release.tag_name || "";
      }
      if (releaseSpecsEl) {
        const bits = [
          "Dung lượng " + sizeMB(newest.installer.size),
          "Windows 10 / 11 (64-bit)",
        ];
        if (newestDay) bits.push("Phát hành " + newestDay);
        releaseSpecsEl.textContent = bits.join(" · ");
      }
      downloadLinks.forEach(function (link) {
        if (link.closest(".release-row")) return;
        link.href = newest.installer.browser_download_url;
        link.removeAttribute("download");
      });
      if (releaseListEl) {
        releaseListEl.innerHTML = usable
          .map(function (item, i) {
            return rowHTML(item.release, item.installer, i === 0);
          })
          .join("");
        releaseListEl.classList.toggle(
          "history__list--scroll",
          usable.length > RELEASES.scrollAfter
        );
        if (releaseEmptyEl) releaseEmptyEl.remove();
      }
      renderIcons();
    }
    function readCache() {
      try {
        const hit = JSON.parse(
          window.sessionStorage.getItem(RELEASES.cacheKey)
        );
        if (!hit || !Array.isArray(hit.data)) return null;
        if (Date.now() - (hit.at || 0) > RELEASES.cacheMinutes * 60000) {
          return null;
        }
        return hit.data;
      } catch (e) {
        return null;
      }
    }
    function writeCache(data) {
      try {
        window.sessionStorage.setItem(
          RELEASES.cacheKey,
          JSON.stringify({ at: Date.now(), data: data })
        );
      } catch (e) {
      }
    }
    function slimDown(data) {
      return data.map(function (r) {
        return {
          tag_name: r.tag_name,
          body: r.body,
          draft: r.draft,
          prerelease: r.prerelease,
          published_at: r.published_at,
          created_at: r.created_at,
          assets: (r.assets || []).map(function (a) {
            return {
              name: a.name,
              size: a.size,
              browser_download_url: a.browser_download_url,
            };
          }),
        };
      });
    }
    const cachedReleases = readCache();
    if (cachedReleases) {
      render(cachedReleases);
    } else if (typeof window.fetch === "function") {
      window
        .fetch(GITHUB_API, {
          headers: { Accept: "application/vnd.github+json" },
        })
        .then(function (res) {
          if (!res.ok) throw new Error("GitHub API " + res.status);
          return res.json();
        })
        .then(function (data) {
          if (!Array.isArray(data) || !data.length) return;
          const slim = slimDown(data);
          writeCache(slim);
          render(slim);
        })
        .catch(function () {
        });
    }
  }
  function init() {
    renderIcons();
    if (window.AOS && typeof window.AOS.init === "function") {
      window.AOS.init({
        duration: 700,
        easing: "ease-out-cubic",
        once: true,
        offset: 60,
        disable: prefersReducedMotion,
      });
    }
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
  window.addEventListener("load", renderIcons);
})();
