import { computed, ref, watch } from 'vue'
import { usePlayer } from '/src/model/player'
import { lyricsElsewhere } from '/src/model/player/state'
import { songOf, targetOf } from '/src/model/room/follow'
import { devices, deviceOf, engine } from './state'

// How the player looks while another device plays (the player bar, Now
// Playing and the mini player show that device's song, its place in it and
// its volume), and what a pair link says. The picker's words and choices are
// ./rows.js, fetched with the picker.

/** Where in its song a device is now, from the last it said (`at` is when
 *  that came here, so no shared clock is needed). Never past the end. */
export function whereNow(st, now = Date.now()) {
  if (!st) return 0
  const pos = targetOf({ pos: st.pos, playing: !!st.pl && !st.bf, rate: st.rate, at: st.at }, now)
  const length = st.tr && st.tr.duration
  return Math.max(0, length > 0 ? Math.min(length, pos) : pos)
}

/** Another device's song, as the player bar draws a track. */
export function shownTrack(tr) {
  if (!tr) return null
  return {
    type: 'stream',
    remote: true,
    url: '',
    file: null,
    video_id: tr.id || '',
    song_id: tr.id || '',
    title: tr.title || '',
    artist: tr.artist || '',
    album: tr.album || '',
    cover: tr.cover || '',
    duration: tr.duration || 0,
    _song: songOf(tr),
  }
}

// The lyrics follow the song there, at where it is there.
let awayKey = null
let awayTrack = null
function followLyrics() {
  const x = devices.target ? deviceOf(devices.target) : null
  if (!x) {
    awayKey = awayTrack = null
    if (lyricsElsewhere.value) lyricsElsewhere.value = null
    return
  }
  const st = x.state
  const tr = st && st.tr
  const key = tr ? `${x.d}
${tr.id || ''}
${tr.title || ''}
${tr.artist || ''}` : `${x.d}
`
  if (key !== awayKey) {
    awayKey = key
    awayTrack = shownTrack(tr)
  }
  lyricsElsewhere.value = { track: awayTrack, at: whereNow(st), playing: !!(st && st.pl && !st.bf) }
}

// The time shown moves on four times a second while another device plays.
const tick = ref(Date.now())
let ticker = 0
watch(
  () => !!devices.target,
  (on) => {
    clearInterval(ticker)
    ticker = on
      ? setInterval(() => {
          tick.value = Date.now()
          followLyrics()
        }, 250)
      : 0
    followLyrics()
  },
  { immediate: true }
)

function press(c, args) {
  return engine().then((m) => m.press(c, args))
}

/**
 * usePlayer(), as shown: while this device controls another, that device's
 * song, whether it plays, where it is, its length, volume, mute, shuffle and
 * repeat. Play, pause, seek, next, previous and the volume are the player's
 * own (the transport sends them there); shuffle, repeat and mute are sent
 * from here.
 */
export function useShownPlayer() {
  const player = usePlayer()
  const target = computed(() => deviceOf(devices.target))
  const remote = computed(() => !!target.value)
  const st = computed(() => (target.value && target.value.state) || null)
  const there = (local, fromState) => computed(() => (remote.value ? fromState(st.value) : local.value))
  const duration = there(player.duration, (s) => (s && s.tr && s.tr.duration) || 0)
  const currentTime = there(player.currentTime, (s) => whereNow(s, tick.value))
  const shuffle = there(player.shuffle, (s) => !!(s && s.sh))
  const repeatMode = there(player.repeatMode, (s) => (s && s.rp) || 'off')
  const isMuted = there(player.isMuted, (s) => !!(s && s.mu))
  return {
    ...player,
    remote,
    remoteName: computed(() => (target.value ? target.value.name : '')),
    currentTrack: there(player.currentTrack, (s) => shownTrack(s && s.tr)),
    isPlaying: there(player.isPlaying, (s) => !!(s && s.pl)),
    isBuffering: there(player.isBuffering, (s) => !!(s && s.bf)),
    currentTime,
    duration,
    progressPct: computed(() =>
      remote.value ? (duration.value > 0 ? Math.min(100, (currentTime.value / duration.value) * 100) : 0) : player.progressPct.value
    ),
    volume: there(player.volume, (s) => (s ? s.vol : 0)),
    isMuted,
    shuffle,
    repeatMode,
    seekRatio(ratio) {
      if (!remote.value) return player.seekRatio(ratio)
      if (!duration.value) return
      player.seek(duration.value * Math.max(0, Math.min(1, ratio)))
    },
    toggleShuffle() {
      if (!remote.value) return player.toggleShuffle()
      press('shuffle', { on: !shuffle.value })
    },
    cycleRepeat() {
      if (!remote.value) return player.cycleRepeat()
      const order = ['off', 'all', 'one']
      press('repeat', { mode: order[(order.indexOf(repeatMode.value) + 1) % order.length] })
    },
    toggleMute() {
      if (!remote.value) return player.toggleMute()
      press('vol', { mu: !isMuted.value })
    },
  }
}

// --- Pairing ------------------------------------------------------------------------------

const ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'

/** The pairing code in *text*: typed (any case, spaced or dashed), or in a
 *  pair link (dannify://pair/…, https://…/pair/#…). '' without one. */
export function codeFrom(text) {
  const s = String(text || '').trim().slice(0, 300)
  const link = s.match(/^dannify:\/\/pair\/?([A-Za-z0-9-]{16,19})(?![A-Za-z0-9-])/i) || s.match(/^https:\/\/[A-Za-z0-9.-]+\/pair\/?#([A-Za-z0-9-]{16,19})(?![A-Za-z0-9-])/i)
  const raw = (link ? link[1] : s).replace(/[\s-]/g, '').toUpperCase()
  if (raw.length !== 16) return ''
  for (const ch of raw) if (!ALPHABET.includes(ch)) return ''
  return raw
}

/** Whether *text* is a pair link (not a code typed alone). */
export function isPairLink(text) {
  const s = String(text || '').trim()
  return /^(dannify:\/\/pair\/|https:\/\/[A-Za-z0-9.-]+\/pair\/?#)/i.test(s) && !!codeFrom(s)
}
