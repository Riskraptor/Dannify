import { computed, ref, watch } from 'vue'
import { usePlayer } from '/src/model/player'
import { t } from '/src/i18n'

// The sleep timer's words and choices, wherever it is offered: the player
// bar on a computer, Now Playing on a phone.

// A clock for the minutes left, ticking only while a timer is set.
const now = ref(Date.now())
let started = false
function startClock(player) {
  if (started) return
  started = true
  let tick = 0
  watch(
    () => player.sleepMode.value,
    (mode) => {
      clearInterval(tick)
      now.value = Date.now()
      if (mode === 'time') tick = setInterval(() => (now.value = Date.now()), 15000)
    },
    { immediate: true }
  )
}

export function useSleepTimer() {
  const player = usePlayer()
  startClock(player)

  const minutes = computed(() =>
    player.sleepMode.value === 'time' ? Math.max(1, Math.ceil((player.sleepEndsAt.value - now.value) / 60000)) : 0
  )
  const left = computed(() => (minutes.value ? String(minutes.value) : ''))
  const on = computed(() => player.sleepMode.value !== 'off')
  const title = computed(() => {
    if (player.sleepMode.value === 'time') return t('player.sleepStopsIn', { count: minutes.value })
    if (player.sleepMode.value === 'track') return t('player.sleepAfterSong')
    return t('player.sleep')
  })

  function items() {
    const mode = player.sleepMode.value
    return [
      { header: mode === 'off' ? t('player.sleep') : title.value },
      ...[15, 30, 45, 60, 90].map((m) => ({
        label: t('player.sleepMinutes', { count: m }),
        icon: 'ph:timer',
        action: () => player.setSleepTimer(m),
      })),
      // A live station never ends: only minutes for it.
      (player.currentTrack.value || {}).type !== 'radio' && {
        label: t('player.sleepEndOfSong'),
        icon: 'ph:music-note',
        checked: mode === 'track',
        disabled: !player.currentTrack.value,
        action: () => player.setSleepAfterTrack(),
      },
      { divider: true },
      { label: t('player.sleepOff'), icon: 'ph:x', disabled: mode === 'off', action: () => player.cancelSleep() },
    ]
  }

  return { minutes, left, on, title, items }
}
