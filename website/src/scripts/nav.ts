// The header's menus (disclosure navigation): a click opens and closes;
// with a mouse they also open on hover, after a short pause; Esc closes and
// returns focus to the button; focus leaving a menu closes it. On narrow
// screens the burger opens a sheet where the menus are accordions.
// Also: the dark/light toggle, a remembered language, and the room-code box.

const WIDE = window.matchMedia('(min-width: 1024px)');
const HOVER = window.matchMedia('(hover: hover) and (pointer: fine)');
const CODE = /^[A-HJ-NP-Z2-9]{6}$/;
let teardown: (() => void) | null = null;

export function roomPath(raw: string): string | null {
  const code = String(raw || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  return CODE.test(code) ? `/r/${code}` : null;
}

function init() {
  teardown?.();
  const header = document.querySelector<HTMLElement>('[data-header]');
  if (!header) return;
  const ac = new AbortController();
  const on = <K extends keyof HTMLElementEventMap>(el: EventTarget, type: K | string, fn: (e: any) => void) =>
    el.addEventListener(type, fn, { signal: ac.signal });

  const items = Array.from(header.querySelectorAll<HTMLElement>('[data-menu]'));
  const btn = (li: HTMLElement) => li.querySelector<HTMLButtonElement>(':scope > .menu-trigger')!;
  const panel = (li: HTMLElement) => document.getElementById(btn(li).getAttribute('aria-controls')!)!;
  const isOpen = (li: HTMLElement) => btn(li).getAttribute('aria-expanded') === 'true';
  const timers = new WeakMap<HTMLElement, number>();

  function set(li: HTMLElement, open: boolean, refocus = false) {
    btn(li).setAttribute('aria-expanded', String(open));
    panel(li).hidden = !open;
    li.classList.toggle('is-open', open);
    if (!open && refocus) btn(li).focus();
  }
  const closeAll = (except?: HTMLElement) => items.forEach((li) => li !== except && isOpen(li) && set(li, false));

  for (const li of items) {
    on(btn(li), 'click', () => {
      const open = !isOpen(li);
      if (WIDE.matches || li.classList.contains('lang-item')) closeAll(li);
      set(li, open);
    });
    on(li, 'keydown', (e: KeyboardEvent) => {
      if (e.key === 'Escape' && isOpen(li)) {
        e.stopPropagation();
        set(li, false, true);
      }
    });
    on(li, 'focusout', (e: FocusEvent) => {
      const to = e.relatedTarget as Node | null;
      if (WIDE.matches && to && !li.contains(to)) set(li, false);
    });
    on(li, 'mouseenter', () => {
      if (!HOVER.matches || !WIDE.matches) return;
      clearTimeout(timers.get(li));
      timers.set(li, window.setTimeout(() => { closeAll(li); set(li, true); }, 120));
    });
    on(li, 'mouseleave', () => {
      if (!HOVER.matches || !WIDE.matches) return;
      clearTimeout(timers.get(li));
      timers.set(li, window.setTimeout(() => set(li, false), 300));
    });
  }

  // The sheet on narrow screens.
  const burger = header.querySelector<HTMLButtonElement>('[data-burger]')!;
  const nav = header.querySelector<HTMLElement>('[data-nav]')!;
  const sheetOpen = () => burger.getAttribute('aria-expanded') === 'true';
  function sheet(open: boolean, refocus = false) {
    burger.setAttribute('aria-expanded', String(open));
    nav.classList.toggle('is-open', open);
    document.documentElement.classList.toggle('nav-open', open);
    if (open) btn(items[0])?.focus();
    else {
      closeAll();
      if (refocus) burger.focus();
    }
  }
  on(burger, 'click', () => sheet(!sheetOpen()));
  on(WIDE, 'change', () => { sheet(false); closeAll(); });

  on(document, 'pointerdown', (e: PointerEvent) => {
    if (!header.contains(e.target as Node)) closeAll();
  });
  on(document, 'keydown', (e: KeyboardEvent) => {
    if (e.key === 'Escape') {
      const open = items.find(isOpen);
      if (open) set(open, false, true);
      else if (sheetOpen()) sheet(false, true);
    }
    // Keep Tab inside the open sheet.
    if (e.key === 'Tab' && sheetOpen() && !WIDE.matches) {
      const all = [burger, ...Array.from(nav.querySelectorAll<HTMLElement>('a[href], button, input'))].filter((el) => el.offsetParent !== null);
      const first = all[0], last = all[all.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });
  // A link followed from a menu closes it (the page may not change: #anchors).
  on(nav, 'click', (e: MouseEvent) => {
    if ((e.target as HTMLElement).closest('a[href]')) { closeAll(); if (sheetOpen()) sheet(false); }
  });

  // Dark or light, remembered.
  const toggle = header.querySelector<HTMLButtonElement>('[data-theme-toggle]');
  if (toggle) {
    on(toggle, 'click', () => {
      const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem('dn-theme', next); } catch { /* not kept */ }
    });
  }

  // A language picked is remembered, so English pages do not send it back.
  document.querySelectorAll<HTMLAnchorElement>('[data-lang]').forEach((a) =>
    on(a, 'click', () => { try { localStorage.setItem('dn-lang', a.dataset.lang!); } catch { /* not kept */ } }));

  // Room codes typed anywhere on the site: straight to the room's page.
  document.querySelectorAll<HTMLFormElement>('[data-code-form]').forEach((form) => {
    on(form, 'submit', (e: SubmitEvent) => {
      const input = form.querySelector('input')!;
      const to = roomPath(input.value);
      e.preventDefault();
      if (to) { window.location.assign(to); return; }
      input.setAttribute('aria-invalid', 'true');
      input.focus();
    });
    on(form, 'input', () => form.querySelector('input')!.removeAttribute('aria-invalid'));
  });

  teardown = () => {
    ac.abort();
    document.documentElement.classList.remove('nav-open');
  };
}

document.addEventListener('astro:page-load', init);
document.addEventListener('astro:before-swap', () => teardown?.());
