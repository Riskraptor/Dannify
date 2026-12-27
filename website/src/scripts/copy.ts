// Copy buttons ([data-copy]): the value to the clipboard, a tick for a moment.
function init() {
  document.querySelectorAll<HTMLButtonElement>('[data-copy]').forEach((b) => {
    if (b.dataset.ready) return;
    b.dataset.ready = '1';
    b.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(b.dataset.copy || ''); } catch { return; }
      b.classList.add('done');
      setTimeout(() => b.classList.remove('done'), 1600);
    });
  });
}
document.addEventListener('astro:page-load', init);
