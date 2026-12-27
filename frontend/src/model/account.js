import { ref, computed, shallowRef } from 'vue'
import router from '/src/router'
import API from '/src/model/api'
import { desktop } from '/src/desktop/bridge'
import { toast } from '/src/model/toast'
import { stopIfOff, sayOff, isOff } from '/src/model/control'
import { t } from '/src/i18n'
import { failedForNetwork } from '/src/model/connectivity'
import { useMe } from '/src/model/me'

// Signed-in YouTube Music account: profile, liked songs and the like/unlike
// action. Signing in happens in a real Google window opened by the desktop
// shell (see Backend/desktop.py); the browser build can only read the state.
//
// Liking needs no account: a like is kept in Dannify itself
// (Backend/dannify/likes.py). Signed in, it goes to YouTube Music as well and
// is still kept here, so signing out takes none of them away. Liked Songs is
// the two together, once each (mergeLiked).

const profile = ref({})
const signedIn = ref(false)
const busy = ref(false)
// The channel in use when it is not the account's own (a brand account's id).
const channel = ref('')
// Big lists: no deep reactivity needed.
const ytLiked = shallowRef([]) // liked on YouTube Music (signed in)
const localLiked = shallowRef([]) // liked in Dannify, newest first
const ytLoaded = ref(false)
const localLoaded = ref(false)
// '' | 'offline' | 'error': why the last load of liked songs did not work.
const ytError = ref('')
const localError = ref('')

const idOf = (s) => (s && (s.video_id || s.song_id)) || ''

/**
 * Liked Songs: signed out, the songs liked in Dannify; signed in, YouTube's
 * in its order, then any liked only here (liked while signed out, say),
 * each song once.
 */
export function mergeLiked(yt, local, isSignedIn) {
  if (!isSignedIn) return local
  const seen = new Set(yt.map(idOf))
  const extra = local.filter((s) => {
    const id = idOf(s)
    return id && !seen.has(id)
  })
  return extra.length ? [...yt, ...extra] : yt
}

const liked = computed(() => mergeLiked(ytLiked.value, localLiked.value, signedIn.value))
const likedIds = computed(() => new Set(liked.value.map(idOf)))
const likedLoaded = computed(() => localLoaded.value && (!signedIn.value || ytLoaded.value))
// Signed in, the songs liked here are an extra beside YouTube's: only a
// failure to load those is worth saying.
const likedError = computed(() => (signedIn.value ? ytError.value : localError.value))
const playlists = shallowRef([]) // the account's own YouTube Music playlists
const following = shallowRef([]) // artists the account follows
const followingIds = ref(new Set())
const history = shallowRef([]) // what it played lately on YouTube Music
// Songs played here go into the account's history, which is what its
// recommendations (Home, radio) are made from: signed in, listening is one
// on every device. Always (it was a switch; one turned off before is on).
const HISTORY_KEY = 'dn.ytHistory'
const sendHistory = ref(true)
try {
  localStorage.removeItem(HISTORY_KEY)
} catch {
  // nothing kept
}

async function refresh() {
  try {
    const res = await API.getAccount()
    signedIn.value = !!res.data.signed_in
    profile.value = res.data.profile || {}
    channel.value = res.data.channel || ''
  } catch {
    signedIn.value = false
    profile.value = {}
    channel.value = ''
  }
  // The songs liked here are there either way.
  loadLocalLiked()
  if (signedIn.value) {
    loadLiked()
    loadPlaylists()
    loadFollowing()
  } else {
    ytLiked.value = []
    ytLoaded.value = false
    ytError.value = ''
    playlists.value = []
    following.value = []
    followingIds.value = new Set()
    history.value = []
  }
  return signedIn.value
}

async function loadLocalLiked(force = false) {
  if (localLoaded.value && !force) return
  try {
    const res = await API.getLocalLikes()
    localLiked.value = (res.data && res.data.songs) || []
    localLoaded.value = true
    localError.value = ''
  } catch (err) {
    localError.value = (await failedForNetwork(err)) ? 'offline' : 'error'
  }
}

async function loadYtLiked(force = false) {
  if (!signedIn.value || (ytLoaded.value && !force)) return
  try {
    const res = await API.getLikedSongs()
    ytLiked.value = res.data.songs || []
    ytLoaded.value = true
    ytError.value = ''
  } catch (err) {
    // Nothing is said anywhere else: likes are an extra. Liked Songs itself
    // says it, though, or a failed load reads as having liked nothing.
    ytError.value = (await failedForNetwork(err)) ? 'offline' : 'error'
  }
}

/** The songs liked here and, signed in, on YouTube Music. */
async function loadLiked(force = false) {
  await Promise.all([loadLocalLiked(force), loadYtLiked(force)])
}

async function loadPlaylists() {
  if (!signedIn.value) return
  try {
    const res = await API.getLibraryPlaylists()
    playlists.value = (res.data && res.data.playlists) || []
  } catch {
    playlists.value = []
  }
}

async function loadFollowing() {
  if (!signedIn.value) return
  try {
    const res = await API.getFollowing()
    following.value = (res.data && res.data.artists) || []
    followingIds.value = new Set(following.value.map((a) => a.browse_id))
  } catch {
    // following is an extra
  }
}

// An artist can have two ids: their page's (browse_id, which is what the
// list of followed artists holds) and their channel's (channel_id, which is
// what following is done with). They are often different, and checking
// only the channel had an artist the side bar listed as followed showing
// "Follow" on their own page. Either one in the list means followed.
function isFollowing(...ids) {
  return ids.some((id) => !!id && followingIds.value.has(id))
}

/** Follow or stop following an artist on YouTube Music (optimistic). */
async function toggleFollow(artist) {
  const id = artist && (artist.channel_id || artist.browse_id)
  if (!id) return false
  const ids = [artist.channel_id, artist.browse_id].filter(Boolean)
  const page = artist.browse_id || id
  if (!signedIn.value) {
    toast(t('account.signInToFollow'), {
      icon: 'ph:user-plus',
      action: { label: t('account.signIn'), run: () => signIn() },
    })
    return false
  }
  const next = !isFollowing(...ids)
  const before = followingIds.value
  const now = new Set(before)
  for (const each of ids) {
    if (next) now.add(each)
    else now.delete(each)
  }
  followingIds.value = now
  try {
    await API.setFollowing(id, next)
    const others = following.value.filter((a) => !ids.includes(a.browse_id))
    following.value = next
      ? [{ type: 'artist', browse_id: page, name: artist.name || '', cover_url: artist.cover_url || '' }, ...others]
      : others
    return true
  } catch {
    followingIds.value = before
    toast(t('account.followFailed'), { tone: 'error' })
    return false
  }
}

async function loadHistory() {
  if (!signedIn.value) return
  try {
    const res = await API.getHistory()
    history.value = (res.data && res.data.songs) || []
  } catch {
    // shown when there is one
  }
}

// Each song once in a while, not on every replay of it.
const reported = new Map()
/** A song was listened to (see player.js): into the account's history. */
function notePlayedOnAccount(track) {
  if (!signedIn.value || !sendHistory.value || !track) return
  const id = [track.video_id, track.song_id].find((v) => typeof v === 'string' && /^[A-Za-z0-9_-]{11}$/.test(v))
  if (!id) return
  const now = Date.now()
  if (now - (reported.get(id) || 0) < 10 * 60 * 1000) return
  reported.set(id, now)
  API.addHistory(id).catch(() => {})
}

if (typeof window !== 'undefined') {
  window.addEventListener('dannify:played', (e) => notePlayedOnAccount(e.detail))
}

/** Add songs to one of the account's YouTube Music playlists. */
async function addToYouTubePlaylist(playlist, videoIds) {
  const res = await API.addToYouTubePlaylist(playlist.browse_id, videoIds)
  return res.data
}

/** Open Google's sign-in window (in either app, not a browser). */
async function signIn() {
  if (stopIfOff('account')) return false
  if (!desktop.isApp) {
    toast(t('account.desktopOnly'), { tone: 'error' })
    return false
  }
  busy.value = true
  try {
    const result = await desktop.accountSignIn()
    await refresh()
    if (signedIn.value) {
      toast(t('account.signedInAs', { name: profile.value.name || '' }), {
        tone: 'success',
        icon: 'ph:user-circle',
      })
      window.dispatchEvent(new CustomEvent('dannify:account-changed'))
      return true
    }
    // Switched off by the owner while this window did not know yet.
    if (result && result.error === 'switched_off') {
      sayOff('account')
      return false
    }
    // Whatever WebView2 said about it is for the log, not for a toast.
    if (result && result.error) toast(t('account.signInFailed'), { tone: 'error' })
    return false
  } finally {
    busy.value = false
  }
}


async function signOut() {
  busy.value = true
  try {
    await API.signOutAccount()
    await desktop.accountClearSession()
    await refresh()
    window.dispatchEvent(new CustomEvent('dannify:account-changed'))
    toast(t('account.signedOut'), { icon: 'ph:user-circle' })
  } catch {
    toast(t('account.signOutFailed'), { tone: 'error' })
  } finally {
    busy.value = false
  }
}

function isLiked(videoId) {
  return !!videoId && likedIds.value.has(videoId)
}

const without = (list, id) => list.filter((s) => idOf(s) !== id)

// The song as the server kept it (Backend/dannify/likes.py clean_song reads
// every shape the window holds: a search result, an album's song, a player
// track), shown in place of what was sent.
function kept(res) {
  const song = res && res.data && res.data.song
  if (song) localLiked.value = localLiked.value.map((s) => (idOf(s) === song.video_id ? song : s))
}

// The list as it was for *id* alone: other songs liked or unliked meanwhile
// (two hearts pressed quickly) are left as they are now.
function putBack(now, before, id) {
  const rest = without(now, id)
  const at = before.findIndex((s) => idOf(s) === id)
  if (at < 0) return rest
  return [...rest.slice(0, at), before[at], ...rest.slice(at)]
}

/**
 * Like / unlike (optimistic, put back on failure). Kept in Dannify always;
 * signed in, on YouTube Music too.
 */
async function toggleLike(song) {
  const id = song && (song.video_id || song.song_id)
  if (!id) return false
  const next = !isLiked(id)
  const onYouTube = ytLiked.value.some((s) => idOf(s) === id)
  // Signed in with the account switched off by the owner, a like stays here
  // only. One on YouTube cannot be taken back there: said, and left.
  if (signedIn.value && !next && onYouTube && stopIfOff('account')) return false
  const toYouTube = signedIn.value && !isOff('account')
  const entry = { ...song, song_id: id, video_id: id }
  const beforeLocal = localLiked.value
  const beforeYt = ytLiked.value
  localLiked.value = next ? [entry, ...without(beforeLocal, id)] : without(beforeLocal, id)
  if (toYouTube) ytLiked.value = next ? [entry, ...without(beforeYt, id)] : without(beforeYt, id)
  try {
    if (toYouTube) {
      await API.rateSong(id, next)
      // YouTube has it: the copy here is for after signing out, and a
      // failure to keep it is not worth taking the like back for.
      API.setLocalLike(entry, next).then(kept, () => {})
    } else {
      kept(await API.setLocalLike(entry, next))
    }
    // The heart that was pressed already says so. Only on Liked Songs itself,
    // where the song leaves the list, is there something to take back.
    if (!next && router.currentRoute.value.name === 'Liked') {
      toast(t('account.removedFromLiked'), {
        icon: 'ph:heart-break',
        key: 'liked',
        action: { label: t('actions.undo'), run: () => toggleLike(song) },
      })
    }
    return true
  } catch {
    localLiked.value = putBack(localLiked.value, beforeLocal, id)
    ytLiked.value = putBack(ytLiked.value, beforeYt, id)
    toast(t('account.likeFailed'), { tone: 'error' })
    return false
  }
}

/**
 * Everything read from the account again, from nothing: another of its
 * channels is in use (model/channels.js), and what was the other one's
 * (its likes, playlists, artists, history) is not this one's.
 */
async function reload() {
  ytLoaded.value = false
  ytLiked.value = []
  history.value = []
  return refresh()
}

refresh()

// Who is using the app, as it shows them: the Dannify profile first, then
// the Google account's name and picture (signed in), then nothing.
const me = useMe()
const displayName = computed(() => me.name.value || (signedIn.value && profile.value.name) || '')
const displayPhoto = computed(() => me.pictureUrl.value || (signedIn.value && profile.value.photo) || '')

export function useAccount() {
  return {
    signedIn,
    profile,
    channel,
    busy,
    liked,
    likedIds,
    likedLoaded,
    likedError,
    playlists,
    following,
    followingIds,
    history,
    sendHistory,
    displayName,
    displayPhoto,
    reload,
    refresh,
    loadLiked,
    loadPlaylists,
    loadFollowing,
    isFollowing,
    toggleFollow,
    loadHistory,

    notePlayedOnAccount,
    addToYouTubePlaylist,
    signIn,
    signOut,
    isLiked,
    toggleLike,
  }
}
