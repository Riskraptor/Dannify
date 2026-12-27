import { inject, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref } from 'vue'
import { useUi } from '/src/model/ui'

// A phone's top bar names the page only once the page's own large title has
// gone under it, as Spotify's does: until then the name is said once, large.
// *heading* is a ref to that title's element.
export function useTitleUnderBar(heading) {
  const ui = useUi()
  const scroller = inject('viewScroller', ref(null))
  let io = null

  function stop() {
    if (io) io.disconnect()
    io = null
  }

  function watchTitle() {
    stop()
    if (!ui.isCompact.value || !scroller.value || !heading.value || typeof IntersectionObserver !== 'function') return
    // The bar is taller by the status bar it sits under.
    const top = 56 + (parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--inset-top')) || 0)
    ui.titleUnder.value = false
    io = new IntersectionObserver(
      ([entry]) => {
        const edge = entry.rootBounds ? entry.rootBounds.top : top
        ui.titleUnder.value = !entry.isIntersecting && entry.boundingClientRect.top < edge + 4
      },
      { root: scroller.value, rootMargin: `-${top}px 0px 0px 0px`, threshold: 0 }
    )
    io.observe(heading.value)
  }

  onMounted(watchTitle)
  onActivated(watchTitle)
  onDeactivated(stop)
  onBeforeUnmount(stop)
}
