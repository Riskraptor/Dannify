/* Dannify control: the little the pages do in the browser. Every page works
   without it, in a plainer way. No eval, nothing from elsewhere; HTML is only
   ever put in from this site's own answers, through the one Trusted Types
   policy the CSP allows ("dn"). */
(function () {
  'use strict';

  var doc = document;
  var root = doc.documentElement;
  root.classList.remove('no-js');
  root.classList.add('js');

  var policy = null;
  if (window.trustedTypes && window.trustedTypes.createPolicy) {
    try {
      policy = window.trustedTypes.createPolicy('dn', { createHTML: function (s) { return s; } });
    } catch (e) { policy = null; }
  }
  function setHTML(el, html) { el.innerHTML = policy ? policy.createHTML(html) : html; }
  function $(sel, from) { return (from || doc).querySelector(sel); }
  function $$(sel, from) { return Array.prototype.slice.call((from || doc).querySelectorAll(sel)); }
  function reduced() {
    var m = root.getAttribute('data-motion');
    if (m === 'reduce') return true;
    if (m === 'full') return false;
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  // The tab of this page, in view when the tabs scroll sideways (phones).
  var onTab = $('.tabs .tab.on');
  if (onTab && onTab.parentNode.scrollWidth > onTab.parentNode.clientWidth) {
    onTab.parentNode.scrollLeft = onTab.offsetLeft - (onTab.parentNode.clientWidth - onTab.offsetWidth) / 2;
  }

  // ---------------------------------------------------------------- toasts
  // A toast fades by itself after about four seconds, and never sits over
  // what the owner acts with (a step's Back / Next, a form's buttons, the
  // code's Confirm): it moves up above them, or under the top bar when there
  // is no room.
  var toastBox = $('.toasts');
  var TOAST_FOR = 4400;
  var ACTIONS = '.fs-nav, .form-foot, .stepup .btn, .row-btns, .hero-actions';
  function placeToasts() {
    if (!toastBox) return;
    toastBox.style.bottom = '';
    toastBox.style.top = '';
    if (!toastBox.children.length) return;
    var box = toastBox.getBoundingClientRect();
    var high = window.innerHeight;
    var rects = $$(ACTIONS).map(function (el) { return el.getBoundingClientRect(); }).filter(function (r) {
      return r.height && r.bottom > 0 && r.top < high && r.left < box.right && r.right > box.left;
    });
    var bottom = box.bottom;
    for (var i = 0; i < 8; i += 1) {
      var top = bottom - box.height, hit = null;
      rects.forEach(function (r) { if (r.top < bottom && r.bottom > top && (!hit || r.top < hit.top)) hit = r; });
      if (!hit) break;
      bottom = hit.top - 8;
    }
    if (bottom === box.bottom) return;
    var bar = $('.topbar');
    var under = (bar ? bar.getBoundingClientRect().bottom : 0) + 8;
    if (bottom - box.height < under) { toastBox.style.top = under + 'px'; toastBox.style.bottom = 'auto'; }
    else toastBox.style.bottom = (high - bottom) + 'px';
  }
  var placing = false;
  function placeSoon() {
    if (placing || !toastBox || !toastBox.children.length) return;
    placing = true;
    window.requestAnimationFrame(function () { placing = false; placeToasts(); });
  }
  window.addEventListener('scroll', placeSoon, { passive: true });
  window.addEventListener('resize', placeSoon);
  function dismiss(el) { el.remove(); placeSoon(); }
  function toast(text, kind) {
    if (!toastBox) return;
    var el = doc.createElement('div');
    el.className = 'toast ' + (kind || 'ok');
    el.setAttribute('role', 'status');
    var span = doc.createElement('span');
    span.textContent = text;
    var x = doc.createElement('button');
    x.type = 'button';
    x.className = 'toast-x';
    x.setAttribute('aria-label', 'Close');
    x.textContent = '×';
    x.addEventListener('click', function () { dismiss(el); });
    el.appendChild(span);
    el.appendChild(x);
    toastBox.appendChild(el);
    placeToasts();
    setTimeout(function () { dismiss(el); }, TOAST_FOR);
  }
  $$('.toast').forEach(function (el) { setTimeout(function () { dismiss(el); }, TOAST_FOR); });
  placeToasts();
  doc.addEventListener('click', function (e) {
    var x = e.target.closest && e.target.closest('[data-dismiss]');
    if (x) { var t = x.closest('.toast'); if (t) dismiss(t); }
  });

  // ------------------------------------------------------------ the menu sheet
  var navToggle = $('#nav-toggle');
  doc.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && navToggle && navToggle.checked) navToggle.checked = false;
  });
  $$('label[for="nav-toggle"]').forEach(function (label) {
    label.setAttribute('role', 'button');
    label.setAttribute('tabindex', '0');
    label.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); label.click(); }
    });
  });
  $$('.nav-link').forEach(function (a) {
    a.addEventListener('click', function () { if (navToggle) navToggle.checked = false; });
  });

  // ------------------------------------------- guided flows: one step at a time
  // Without this, every step shows one under the other and the last button
  // sends the form; with it, Back and Next, each step checked before the next.
  $$('[data-flow]').forEach(function (flow) {
    var steps = $$('.flow-step', flow);
    var marks = $$('.stepper li[data-goto]', flow);
    if (steps.length < 2) return;
    var form = flow.closest('form');
    var at = 0;
    flow.classList.add('live');
    function show(i, focus) {
      at = Math.max(0, Math.min(steps.length - 1, i));
      steps.forEach(function (s, k) { s.classList.toggle('on', k === at); });
      marks.forEach(function (m, k) {
        m.classList.toggle('on', k === at);
        m.classList.toggle('done', k < at);
        if (k === at) m.setAttribute('aria-current', 'step'); else m.removeAttribute('aria-current');
        var n = $('.st-n', m);
        if (n) n.textContent = k < at ? '✓' : String(k + 1);
      });
      if (focus) {
        var h = $('h2', steps[at]);
        var top = flow.getBoundingClientRect().top + window.pageYOffset - 76;
        if (flow.getBoundingClientRect().top < 0) window.scrollTo({ top: top, behavior: reduced() ? 'auto' : 'smooth' });
        if (h) { h.setAttribute('tabindex', '-1'); h.focus({ preventScroll: true }); }
      }
      placeSoon();
    }
    function reveal(el) {
      // A field in a language tab that is not showing: show that tab first.
      var panel = el.closest('.lt-panel');
      var box = panel && panel.closest('.langs');
      if (box) {
        var index = $$('.lt-panel', box).indexOf(panel);
        var radio = $$('.lt-r', box)[index];
        if (radio) radio.checked = true;
      }
      var details = el.closest('details');
      if (details) details.open = true;
    }
    function valid(step) {
      var bad = $$('input, textarea, select', step).filter(function (el) {
        return !el.disabled && el.willValidate && !el.checkValidity();
      });
      if (!bad.length) return true;
      reveal(bad[0]);
      bad[0].reportValidity();
      return false;
    }
    flow.addEventListener('click', function (e) {
      var next = e.target.closest('[data-next]');
      if (next && flow.contains(next)) {
        e.preventDefault();
        if (valid(steps[at])) show(at + 1, true);
        return;
      }
      var back = e.target.closest('[data-back]');
      if (back && flow.contains(back)) { e.preventDefault(); show(at - 1, true); return; }
      var mark = e.target.closest('.stepper li[data-goto]');
      if (mark && flow.contains(mark)) {
        var to = parseInt(mark.getAttribute('data-goto'), 10);
        if (to < at) show(to, true);
        else if (to > at) {
          for (var k = at; k < to; k += 1) { if (!valid(steps[k])) { show(k, true); return; } }
          show(to, true);
        }
      }
    });
    // Enter in a field moves on rather than skipping the steps left.
    flow.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter' || at === steps.length - 1) return;
      var t = e.target;
      if (t.tagName === 'INPUT' && t.type !== 'submit' && t.type !== 'button') {
        e.preventDefault();
        if (valid(steps[at])) show(at + 1, true);
      }
    });
    // The browser's own check, on sending: open the step with the field.
    if (form) {
      form.addEventListener('invalid', function (e) {
        var step = e.target.closest && e.target.closest('.flow-step');
        var index = steps.indexOf(step);
        if (index >= 0 && index !== at) show(index, false);
        reveal(e.target);
      }, true);
    }
    // Picked from a link (?part=…#off-form): the flow is where to look.
    show(0, false);
  });

  // ----------------------------------------------------- lyrics: tick them all
  doc.addEventListener('click', function (e) {
    var btn = e.target.closest && e.target.closest('[data-tick-all]');
    if (!btn) return;
    var form = btn.closest('form');
    if (!form) return;
    var boxes = $$('input[type="checkbox"][name="id"]', form);
    var all = boxes.every(function (b) { return b.checked; });
    boxes.forEach(function (b) { b.checked = !all; });
    btn.textContent = all ? 'Tick all' : 'Untick all';
  });

  // ------------------------------------------------------------- the clock
  var clock = $('[data-clock]');
  var zone = clock ? clock.getAttribute('data-tz') : 'UTC';
  function hhmm(date, tz) {
    try {
      return new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: tz }).format(date);
    } catch (e) { return ''; }
  }
  function tick() {
    var now = new Date();
    if (clock) {
      var b = $('b', clock);
      if (b) b.textContent = hhmm(now, zone);
      var u = $('span', clock);
      if (u) u.textContent = '· ' + hhmm(now, 'UTC') + ' UTC';
    }
    countdowns(now.getTime() / 1000);
  }

  // ------------------------------------------------------------- countdowns
  function pad(n) { return n < 10 ? '0' + n : '' + n; }
  function span(seconds) {
    var s = Math.floor(Math.abs(seconds));
    var d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    if (d) return d + ' d' + (h ? ' ' + h + ' h' : '');
    if (h) return h + ' h ' + pad(m) + ' min';
    if (m) return m + ' min ' + pad(sec) + ' s';
    return sec + ' s';
  }
  var crossed = false;
  function countdowns(now) {
    $$('time.cd[data-ts]').forEach(function (el) {
      var ts = parseFloat(el.getAttribute('data-ts'));
      if (!isFinite(ts)) return;
      var gap = ts - now;
      var text;
      if (Math.abs(gap) < 1) text = 'now';
      else text = gap > 0 ? 'in ' + span(gap) : span(gap) + ' ago';
      if (el.textContent !== text) el.textContent = text;
      var was = el.getAttribute('data-past') === '1';
      var past = gap <= 0;
      if (past && !was) {
        el.setAttribute('data-past', '1');
        if (el.hasAttribute('data-seen')) crossed = true;
      }
      el.setAttribute('data-seen', '1');
      el.classList.toggle('soon', gap > 0 && gap < 300);
    });
    if (crossed) { crossed = false; setTimeout(refreshStatus, 1500); }
  }
  tick();
  setInterval(tick, 1000);

  // ---------------------------------------------------- live status refresh
  var statusPill = $('[data-live="status"]');
  var shown = statusPill ? (statusPill.classList.contains('bad') ? 'paused' : statusPill.classList.contains('warn') ? 'scheduled' : 'running') : null;
  var told = false;
  function refreshStatus() {
    if (!statusPill || doc.hidden) return;
    fetch('/api/status', { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
      .then(function (r) {
        if (r.status === 401) { window.location.assign('/signin'); return null; }
        return r.ok ? r.json() : null;
      })
      .then(function (data) {
        if (!data) return;
        if (data.status !== shown && !told) {
          told = true;
          var words = { running: 'Every copy is running now.', paused: 'Every copy is paused now.', scheduled: 'A pause is set for later.' };
          toast((words[data.status] || 'The status changed.') + ' Reloading…', data.status === 'paused' ? 'warn' : 'info');
          setTimeout(function () { window.location.reload(); }, 1800);
        }
      })
      .catch(function () {});
  }
  if (statusPill) setInterval(refreshStatus, 20000);
  doc.addEventListener('visibilitychange', function () { if (!doc.hidden) refreshStatus(); });

  // ---------------------------------------------- the slow parts, filled in
  $$('[data-fragment]').forEach(function (sk) {
    var name = sk.getAttribute('data-fragment');
    var tries = 0;
    function load() {
      tries += 1;
      fetch('/api/fragment/' + encodeURIComponent(name), { credentials: 'same-origin' })
        .then(function (r) { return r.ok ? r.text() : Promise.reject(r.status); })
        .then(function (html) {
          var box = doc.createElement('div');
          setHTML(box, html);
          var body = box.firstElementChild;
          if (!body) return;
          body.classList.add('fade-in');
          sk.replaceWith(body);
        })
        .catch(function () { if (tries < 4) setTimeout(load, 2000 * tries); });
    }
    load();
  });

  // ------------------------------------------ words: templates, tabs, preview
  function previewFor(textarea) {
    var key = textarea.getAttribute('data-preview');
    return key ? $$('[data-preview-of="' + key + '"]') : [];
  }
  function langOf(textarea) { return (textarea.name.split('_').pop() || 'en'); }
  function sync(textarea, show) {
    var lang = langOf(textarea);
    var fieldset = textarea.closest('.langs');
    if (fieldset) {
      var tab = $('.lt-tabs label[data-lang="' + lang + '"]', fieldset);
      if (tab) tab.classList.toggle('has', textarea.value.trim().length > 0);
    }
    previewFor(textarea).forEach(function (pv) {
      var line = $('[data-pv-lang="' + lang + '"]', pv);
      var none = pv.getAttribute('data-preview-of') === 'notice' ? 'Your announcement' : '(the app’s own words)';
      if (line) line.textContent = textarea.value.trim() || (lang === 'en' ? none : '');
      if (show) pv.setAttribute('data-lang', lang);
    });
  }
  $$('textarea[data-words]').forEach(function (t) {
    sync(t, false);
    t.addEventListener('input', function () { sync(t, true); });
    t.addEventListener('focus', function () { previewFor(t).forEach(function (pv) { pv.setAttribute('data-lang', langOf(t)); }); });
  });
  $$('.lt-r').forEach(function (radio, i) {
    radio.addEventListener('change', function () {
      var fieldset = radio.closest('.langs');
      var panels = fieldset ? $$('.lt-panel', fieldset) : [];
      var panel = panels[$$('.lt-r', fieldset).indexOf(radio)];
      var t = panel && $('textarea', panel);
      if (t) previewFor(t).forEach(function (pv) { pv.setAttribute('data-lang', langOf(t)); });
    });
  });
  doc.addEventListener('click', function (e) {
    var btn = e.target.closest && e.target.closest('button.tmpl');
    if (!btn) return;
    var form = btn.closest('form');
    if (!form) return;
    e.preventDefault();
    var prefix = btn.getAttribute('data-fill');
    ['en', 'fr', 'es', 'pt', 'de', 'sw'].forEach(function (lang) {
      var t = form.querySelector('textarea[name="' + prefix + '_' + lang + '"]');
      var words = btn.getAttribute('data-t-' + lang);
      if (t && words !== null) {
        t.value = words;
        sync(t, false);
      }
    });
    var first = form.querySelector('textarea[name="' + prefix + '_en"]');
    if (first) sync(first, true);
    $$('.chip.tmpl', btn.parentNode).forEach(function (b) { b.classList.remove('picked'); });
    btn.classList.add('picked');
    toast('Ready words filled in, in all six languages.', 'info');
  });

  // ----------------------------------------- typed times, shown in UTC too
  function zoneOffset(ms, tz) {
    try {
      var parts = new Intl.DateTimeFormat('en-US', {
        timeZone: tz, hour12: false, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit'
      }).formatToParts(new Date(ms));
      var v = {};
      parts.forEach(function (p) { v[p.type] = p.value; });
      var asUTC = Date.UTC(+v.year, +v.month - 1, +v.day, +v.hour % 24, +v.minute, +v.second);
      return asUTC - ms;
    } catch (e) { return 0; }
  }
  function wallToUTC(text, tz) {
    var m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(text || '');
    if (!m) return null;
    var guess = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]);
    var ms = guess - zoneOffset(guess, tz);
    return ms - (zoneOffset(ms, tz) - zoneOffset(guess, tz));
  }
  $$('input[data-utc]').forEach(function (input) {
    var out = doc.createElement('span');
    out.className = 'utc-of';
    input.insertAdjacentElement('afterend', out);
    function show() {
      var ms = wallToUTC(input.value, zone);
      if (ms === null) { out.textContent = ''; return; }
      var gap = (ms - Date.now()) / 1000;
      var utc = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(ms));
      out.textContent = '= ' + utc + ' UTC · ' + (gap > 0 ? 'in ' + span(gap) : 'already passed');
    }
    input.addEventListener('input', show);
    show();
  });

  // ----------------------------------------------------- password strength
  $$('input[data-strength]').forEach(function (input) {
    var meter = input.closest('form') && $('.meter i', input.closest('form'));
    if (!meter) return;
    input.addEventListener('input', function () {
      var v = input.value, score = 0;
      if (v.length >= 12) score += 1;
      if (v.length >= 16) score += 1;
      if (v.length >= 22) score += 1;
      if (/[a-z]/.test(v) && /[A-Z]/.test(v)) score += 1;
      if (/\d/.test(v)) score += 0.5;
      if (/[^A-Za-z0-9]/.test(v) || / /.test(v)) score += 1;
      var pct = Math.min(100, Math.round(score / 5.5 * 100));
      meter.style.width = pct + '%';
      meter.style.background = pct < 40 ? 'var(--danger)' : pct < 70 ? 'var(--warn)' : 'var(--accent)';
    });
  });

  // ------------------------------------------------------- copy and print
  doc.addEventListener('click', function (e) {
    var btn = e.target.closest && e.target.closest('[data-copy-btn]');
    if (btn) {
      var box = btn.closest('.card') || doc;
      var source = $('[data-copy]', box);
      if (!source) return;
      var text = source.value !== undefined && source.tagName === 'TEXTAREA' ? source.value : source.textContent.replace(/\s+/g, '');
      if (navigator.clipboard) {
        navigator.clipboard.writeText(text).then(function () { toast('Copied.', 'ok'); }, function () { toast('Could not copy: select it and copy by hand.', 'bad'); });
      }
      return;
    }
    if (e.target.closest && e.target.closest('[data-print]')) window.print();
  });

  // -------------------------------------------- parts: pick, then the form
  doc.addEventListener('click', function (e) {
    var link = e.target.closest && e.target.closest('[data-pick-part]');
    if (!link) return;
    var form = $('#off-form');
    if (!form) return;
    e.preventDefault();
    var name = link.getAttribute('data-pick-part');
    var box = form.querySelector('input[name="part"][value="' + name + '"]');
    if (box) box.checked = true;
    $$('.part-card.picked').forEach(function (c) { c.classList.remove('picked'); });
    var card = link.closest('.part-card');
    if (card) card.classList.add('picked');
    form.scrollIntoView({ behavior: reduced() ? 'auto' : 'smooth', block: 'start' });
  });

  // ------------------------------------------------ busy, and the publish
  var busy = $('#busy');
  function showBusy(steps) {
    if (!busy) return;
    var list = $('.busy-steps', busy);
    list.replaceChildren();
    steps.forEach(function (s) { var li = doc.createElement('li'); li.textContent = s; list.appendChild(li); });
    busy.hidden = false;
    var items = $$('li', list), i = 0;
    function next() { if (i < items.length) { items[i].classList.add('on'); i += 1; setTimeout(next, 650); } }
    next();
  }
  doc.addEventListener('submit', function (e) {
    var form = e.target;
    if (form.getAttribute('data-sent') === '1') { e.preventDefault(); return; }
    form.setAttribute('data-sent', '1');
    setTimeout(function () { form.removeAttribute('data-sent'); }, 8000);
    var btn = e.submitter || $('button[data-busy]', form);
    if (btn && btn.hasAttribute('data-busy')) btn.classList.add('loading');
    if (form.hasAttribute('data-publish')) {
      showBusy(['Checking nothing changed meanwhile', 'Signing it', 'Sending it to the apps', 'Done: on its way']);
    }
  }, true);
  window.addEventListener('pageshow', function () {
    if (busy) busy.hidden = true;
    $$('.btn.loading').forEach(function (b) { b.classList.remove('loading'); });
    $$('form[data-sent]').forEach(function (f) { f.removeAttribute('data-sent'); });
  });

  // --------------------------------------------- following a publish live
  // The steps, and the apps confirming it, until both are settled (at most
  // about ten minutes).
  $$('ol.steps[data-track]').forEach(function (list) {
    var version = list.getAttribute('data-track');
    var polls = 0;
    var wasLive = !!list.querySelector('[data-step="host"].done');
    var wasAll = !!list.querySelector('[data-step="confirm"].done');
    function poll() {
      polls += 1;
      fetch('/api/delivery/' + encodeURIComponent(version), { credentials: 'same-origin' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data || !data.found) return;
          var box = doc.createElement('div');
          setHTML(box, data.html);
          var fresh = box.firstElementChild;
          if (fresh) { list.replaceWith(fresh); list = fresh; }
          if (typeof data.confirm_html === 'string') {
            $$('[data-confirm="' + version + '"]').forEach(function (el) { setHTML(el, data.confirm_html); });
          }
          if (data.host === 'live' && !wasLive) {
            wasLive = true;
            toast('Live on the host: copies from 4.18 pick it up within about 30 seconds.', 'ok');
          }
          var c = data.confirm;
          if (c && c.online > 0 && c.done >= c.online && !wasAll) {
            wasAll = true;
            toast('Every app on the line has applied it.', 'ok');
          }
          if (!data.done && polls < 150) setTimeout(poll, 4000);
        })
        .catch(function () { if (polls < 150) setTimeout(poll, 6000); });
    }
    if (list.querySelector('.step.active')) setTimeout(poll, 3000);
  });

  // -------------------------------------- cards kept fresh while on screen
  $$('[data-refresh]').forEach(function (box) {
    var name = box.getAttribute('data-refresh');
    var every = Math.max(10, parseInt(box.getAttribute('data-every'), 10) || 30) * 1000;
    var misses = 0;
    function again() {
      if (doc.hidden) { setTimeout(again, every); return; }
      fetch('/api/fragment/' + encodeURIComponent(name), { credentials: 'same-origin' })
        .then(function (r) { return r.ok ? r.text() : Promise.reject(r.status); })
        .then(function (html) {
          misses = 0;
          var holder = doc.createElement('div');
          setHTML(holder, html);
          var body = holder.firstElementChild;
          if (body) {
            box.classList.add('refreshed');
            box.replaceChildren.apply(box, Array.prototype.slice.call(body.childNodes));
          }
          setTimeout(again, every);
        })
        .catch(function () { misses += 1; if (misses < 5) setTimeout(again, every * 2); });
    }
    setTimeout(again, every);
  });

  // ------------------------------------------- a share of copies: the slider
  $$('[data-share]').forEach(function (box) {
    var slider = $('input[type="range"]', box);
    var out = $('[data-share-out]', box);
    var radios = $$('input[name="share"]', box);
    if (!slider) return;
    box.classList.add('live');
    function show() { if (out) out.textContent = slider.value + '%'; }
    slider.addEventListener('input', function () {
      var match = null;
      radios.forEach(function (r) { if (r.value === slider.value) match = r; });
      (match || radios.filter(function (r) { return r.value === 'other'; })[0]).checked = true;
      show();
    });
    radios.forEach(function (r) {
      r.addEventListener('change', function () {
        if (r.checked && r.value !== 'other') { slider.value = r.value; show(); }
      });
    });
    var picked = radios.filter(function (r) { return r.checked; })[0];
    if (picked && picked.value !== 'other') slider.value = picked.value;
    show();
  });

  // -------------------------------------------------- a notice's link, seen
  $$('input[data-link-input]').forEach(function (input) {
    var form = input.closest('form');
    // Only this form's own preview: the announcement showing now keeps its link.
    var scope = form || doc;
    function show() {
      var host = '';
      var m = /^https:\/\/([^\/?#:@\s]+)/i.exec(input.value.trim());
      if (m) host = m[1].toLowerCase();
      $$('[data-pv-link]', scope).forEach(function (el) {
        el.hidden = !host;
        var h = $('[data-pv-host]', el);
        if (h) h.textContent = host;
      });
    }
    input.addEventListener('input', show);
    if (form) {
      var words = form.querySelector('textarea[name="link_text_en"]');
      if (words) {
        words.addEventListener('input', function () {
          $$('[data-pv-link] b', scope).forEach(function (b) { b.textContent = words.value.trim() || 'Open'; });
        });
      }
    }
    show();
  });
})();
