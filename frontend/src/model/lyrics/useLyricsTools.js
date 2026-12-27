// What can be done to the lyrics on screen: fetch them again, show another
// version, keep a timing correction, or open the editor.
//
// The busy flags live at module level. The toolbar and the empty state's
// "Try again" are separate components, and two of them refreshing at once
// used to send two lookups for the same song.

import { ref, computed, watch, effectScope } from 'vue'
import { usePlayer } from '/src/model/player'
import { useConnectivity } from '/src/model/connectivity'
import { toast } from '/src/model/toast'
import { t } from '/src/i18n'
import { isTv } from '/src/desktop/bridge'
import { openLyricsEditor, openLyricsSearch } from './publish'

const refreshing = ref(false)
const switching = ref(false)
const saving = ref(false)
const saved = ref(false)
// The list of versions, open above the toolbar.
const versionsOpen = ref(false)
const versionsLoading = ref(false)
let savedTimer = null
let saveSoon = null
let watchingNetwork = false
// A timing correction keeps itself this long after the last change: there
// is no Save to forget, and a run of nudges is one save.
const AUTOSAVE_MS = 700

/** The line under lyrics: who wrote the words down, when a publisher did
 * (their credit is theirs to have), the listener's own, or the ones they
 * chose. Words that came through someone else's service say that too
 * (Apple Music's, via lrc.red). '' for the rest. */
export function lyricsCredit(source, t) {
  if (!source || !source.name) return ''
  if (source.name === 'yours') return t('lyricsSearch.creditYours')
  if (source.credit && source.via) return t('lyricsSearch.creditVia', { credit: source.credit, via: source.via })
  if (source.credit) return t('lyricsSearch.creditYtm', { credit: source.credit })
  return source.picked ? t('lyricsSearch.creditPicked') : ''
}

export function useLyricsTools() {
  const player = usePlayer()
  const { online, isOffline, checking } = useConnectivity()

  const hasTrack = computed(() => !!player.currentTrack.value)
  // Writing lyrics takes a keyboard and a finger on the beat: a phone or a
  // computer. A television shows them, as Spotify's does, and says where.
  const canWrite = !isTv
  const hasLines = computed(() => player.lyricsLines.value.length > 0)
  const plain = computed(() => player.lyricsPlain.value || '')
  const offset = computed(() => player.lyricsOffset.value || 0)
  // A negative count means "there are more, not yet counted".
  const hasVersions = computed(
    () => hasLines.value && (player.lyricVersionCount.value > 1 || player.lyricVersionCount.value < 0)
  )
  // Unknown until asked for: the lookup that found these lyrics skipped
  // counting the others, to be quick. "Version 1/1" said there were none.
  const versionsCounted = computed(() => player.lyricVersionCount.value > 0)
  const versionIndex = computed(() => (player.lyricVersionIndex.value || 0) + 1)
  const versionTotal = computed(() => Math.max(versionIndex.value, player.lyricVersionCount.value || 1))
  const loading = computed(
    () => (player.lyricsLoading.value || refreshing.value) && !hasLines.value && !plain.value
  )

  // Asked for again by hand. With words on screen a reload changes nothing
  // that can be seen, so it says how it went; with none, the panel does.
  async function refresh() {
    if (refreshing.value) return
    const shown = hasLines.value || !!plain.value
    refreshing.value = true
    try {
      const got = await player.refreshLyrics()
      if (shown) {
        // undefined: another song took over meanwhile, nothing to say.
        if (got === true) toast(t('lyrics.reloaded'), { icon: 'ph:check-circle-fill', key: 'lyrics-reload' })
        else if (got === false) toast(t('lyrics.reloadFailed'), { icon: 'ph:warning-circle', key: 'lyrics-reload' })
      }
    } finally {
      refreshing.value = false
    }
  }

  async function switchVersion() {
    if (switching.value) return
    switching.value = true
    try {
      await player.switchLyricVersion(1)
    } finally {
      switching.value = false
    }
  }

  function keepSoon() {
    saved.value = false
    clearTimeout(saveSoon)
    saveSoon = setTimeout(saveOffset, AUTOSAVE_MS)
  }

  /** Move the words earlier (negative) or later, and keep it. */
  function nudge(delta) {
    player.adjustLyricsOffset(delta)
    keepSoon()
  }

  /** Line the words up by the line being heard now, and keep it. */
  function alignTo(index) {
    player.alignLyricToNow(index)
    keepSoon()
  }

  function resetOffset() {
    player.resetLyricsOffset()
    keepSoon()
  }

  async function openVersions() {
    if (versionsOpen.value) {
      versionsOpen.value = false
      return
    }
    versionsLoading.value = true
    versionsOpen.value = true
    try {
      if (!(await player.loadLyricVersions())) versionsOpen.value = false
    } finally {
      versionsLoading.value = false
    }
  }

  async function chooseVersion(index) {
    if (switching.value) return
    switching.value = true
    try {
      await player.chooseLyricVersion(index)
    } finally {
      switching.value = false
    }
  }

  async function saveOffset() {
    if (saving.value) return
    saving.value = true
    try {
      await player.saveLyricsOffset()
      saved.value = true
      clearTimeout(savedTimer)
      savedTimer = setTimeout(() => (saved.value = false), 2000)
    } catch {
      saved.value = false
      toast(t('lyrics.syncSaveFailed'), { tone: 'error', icon: 'ph:warning-circle' })
    } finally {
      saving.value = false
    }
  }

  // Lyrics that could not be fetched offline are fetched again the moment
  // the connection is back, instead of the view saying "none" for good.
  // Once for the app, in a scope of its own: made inside the first component
  // to ask, it would stop when that component went away.
  if (!watchingNetwork) {
    watchingNetwork = true
    effectScope(true).run(() =>
      watch(online, (on) => {
        if (!on || !player.currentTrack.value) return
        if (player.lyricsLines.value.length || player.lyricsPlain.value || player.lyricsLoading.value) return
        refresh()
      })
    )
  }

  return {
    hasTrack,
    canWrite,
    hasLines,
    plain,
    offset,
    hasVersions,
    versionsCounted,
    versionIndex,
    versionTotal,
    loading,
    // The lookup went wrong (not the same as none found).
    failed: computed(() => !!(player.lyricsFailed && player.lyricsFailed.value)),
    // Words of some kind on screen, or on their way: the toolbar's time.
    // Without them the empty card carries its own actions.
    hasWords: computed(() => hasLines.value || !!plain.value),
    refreshing,
    switching,
    saving,
    saved,
    isOffline,
    checking,
    refresh,
    switchVersion,
    saveOffset,
    nudge,
    alignTo,
    resetOffset,
    versionsOpen,
    versionsLoading,
    versions: player.lyricVersionList,
    openVersions,
    chooseVersion,
    contribute: openLyricsEditor,
    search: openLyricsSearch,
  }
}
