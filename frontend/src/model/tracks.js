import API from '/src/model/api'
import router from '/src/router'
import { usePlayer, songToTrack } from '/src/model/player'
import { useAccount } from '/src/model/account'
import { useDownloadManager, useProgressTracker } from '/src/model/download'
import { useLibraryIndex } from '/src/model/libraryIndex'
import { albumOf, albumRoute } from '/src/model/library'
import { toast } from '/src/model/toast'
import { confirmDialog } from '/src/model/dialog'
import { desktop } from '/src/desktop/bridge'
import { repairFiles, repairStateOf } from '/src/model/repair'
import { refreshDetailsFor } from '/src/model/details'
import { t } from '/src/i18n'
import { tp } from '/src/i18n/platform'
import { usePlaylists } from '/src/model/playlists'
import { pageTitle } from '/src/model/pageTitle'
import { room, suggestToRoom } from '/src/model/room/state'

// ---------------------------------------------------------------------------
// Rows: one normalized shape for every track list in the app (library,
// search, albums, playlists, previews, queue). TrackTable renders rows and
// the actions below operate on them.
// ---------------------------------------------------------------------------

const YT_ID = /^[A-Za-z0-9_-]{11}$/

/** A downloaded file from /api/library. */
export function localRow(tr) {
  const names =
    Array.isArray(tr.artists) && tr.artists.length
      ? tr.artists
      : [tr.artist_display || tr.artist || t('common.unknownArtist')]
  return {
    key: `f:${tr.file}`,
    kind: 'local',
    title: tr.title || tr.file,
    artists: names.map((name) => ({ name, local: true })),
    artistText: tr.artist_display || tr.artist || names.join(', '),
    primaryArtist: tr.artist || names[0] || '',
    album: tr.album || '',
    albumId: tr.album_id || '',
    duration: tr.duration || 0,
    // The file's date rides along so the address changes when the file
    // does. A repaired track is a new file at the same path, and without
    // this its row kept the blank artwork it had while it was broken.
    cover: API.coverFileURL(tr.file, Math.floor(tr.added || 0)),
    added: tr.added || 0,
    file: tr.file,
    explicit: false,
    // 'locked' or 'damaged' when the backend found the file will not play.
    problem: tr.problem || '',
    raw: tr,
  }
}

/**
 * Whether a saved track is on `name`'s artist page. The server says which page
 * each track is on (spellings folded together: "BENSOUL" is on Bensoul's), so
 * playing an artist plays exactly what their page lists.
 */
export function onArtistPage(tr, name) {
  if (!tr) return false
  if (tr.group) return tr.group === name
  return tr.artist === name || (tr.artists || []).includes(name)
}

/** A YouTube-Music / Spotify song dict (search, explorer, preview). */
export function songRow(s) {
  const artists =
    Array.isArray(s.artist_ids) && s.artist_ids.length
      ? s.artist_ids.map((a) => ({ name: a.name, id: a.id || '' }))
      : (Array.isArray(s.artists) ? s.artists : [s.artists || s.artist || ''])
          .filter(Boolean)
          .map((name) => ({ name, id: '' }))
  return {
    key: `s:${s.song_id || s.video_id || s.url || s.name}`,
    kind: 'song',
    title: s.name || s.title || '',
    artists,
    artistText: artists.map((a) => a.name).join(', '),
    primaryArtist: artists[0] ? artists[0].name : '',
    album: s.album_name || '',
    albumId: s.album_id || '',
    duration: s.duration || 0,
    cover: s.cover_url || '',
    added: 0,
    file: null,
    explicit: !!s.explicit,
    raw: s,
  }
}

/** An entry of the player queue (already a player track). */
export function queueRow(track, index) {
  const song = track._song || null
  const artists =
    song && Array.isArray(song.artist_ids) && song.artist_ids.length
      ? song.artist_ids.map((a) => ({ name: a.name, id: a.id || '' }))
      : String(track.artist || '')
          .split(',')
          .map((n) => n.trim())
          .filter(Boolean)
          .map((name) => ({ name, local: track.type === 'local' }))
  return {
    key: `q:${index}:${track.file || track.song_id || track.url}`,
    kind: track.type === 'local' ? 'local' : track.type === 'radio' ? 'radio' : 'song',
    queueIndex: index,
    title: track.title || t('common.unknownTrack'),
    artists,
    artistText: track.artist || '',
    primaryArtist: artists[0] ? artists[0].name : '',
    album: track.album || '',
    albumId: (song && song.album_id) || '',
    duration: track.duration || 0,
    cover: track.cover || '',
    added: 0,
    file: track.file || null,
    explicit: !!(song && song.explicit),
    raw: song || track,
    track,
  }
}

// ---------------------------------------------------------------------------
// Player helpers
// ---------------------------------------------------------------------------

export function rowToTrack(row) {
  if (row.track) return row.track
  if (row.kind === 'local') {
    return {
      type: 'local',
      file: row.file,
      url: API.downloadFileURL(row.file),
      cover: API.coverFileURL(row.file),
      title: row.title,
      artist: row.artistText,
      album: row.album,
      duration: row.duration,
      // Downloads carry the YouTube id they came from, so a track playing
      // off disk can still be liked on YouTube Music.
      video_id: (row.raw && row.raw.video_id) || '',
    }
  }
  // Song dicts go through the player's local-first resolver, so a song that's
  // already downloaded plays from disk instead of re-streaming.
  return songToTrack(row.raw)
}

export function isRowCurrent(row) {
  const cur = usePlayer().currentTrack.value
  if (!cur || !row) return false
  if (row.file && cur.file) return row.file === cur.file
  const id = row.raw && (row.raw.song_id || row.raw.video_id)
  return !!id && (cur.song_id === id || cur.video_id === id)
}

// ---------------------------------------------------------------------------
// Saved tracks that will not play
// ---------------------------------------------------------------------------

/** A saved track the backend found will not play. */
export function needsRepair(row) {
  return !!(row && row.kind === 'local' && row.problem)
}

export function repairRows(rows) {
  repairFiles((rows || []).filter((r) => r.kind === 'local' && r.file).map((r) => r.file))
}

/** What pressing play on a broken track does instead of failing. */
export function offerRepair(row) {
  const title = row.title || ''
  const state = repairStateOf(row.file)
  if (state === 'queued' || state === 'working') {
    toast(t('repair.stillWorking', { title }), { icon: 'ph:wrench' })
    return
  }
  toast(t('repair.needsToast', { title }), {
    tone: 'error',
    timeout: 8000,
    action: { label: t('repair.action'), run: () => repairRows([row]) },
  })
}

// A queue never gets a broken track in it. Each one would stop playback with
// an error and skip on, and a few in a row stopped it altogether.
// Nor a song from a playlist that has nothing left to play it by.
function playable(rows) {
  return rows.filter((r) => !needsRepair(r) && !r.gone)
}

/**
 * Replace the queue with `rows` and start at `index`. Pressing play on the
 * song that is already playing pauses it, unless `toggle` is off: "Play 5
 * tracks" on a selection that happens to start with the current song used to
 * just pause it.
 */
// What a page is, for "Playing from …" in Now Playing.
const FROM = {
  Playlist: 'playlist',
  ExplorePlaylist: 'playlist',
  Album: 'album',
  ExploreAlbum: 'album',
  Artist: 'artist',
  ExploreArtist: 'artist',
  Liked: 'liked',
  Library: 'downloaded',
  Search: 'search',
  Mix: 'mix',
  History: 'history',
  Stats: 'stats',
  Recap: 'stats',
  SpecialDay: 'day',
}

/** The page songs are being played from, named as its header names it. */
export function playedFromHere() {
  const route = router.currentRoute.value
  const kind = FROM[route.name]
  if (!kind) return null
  const name = kind === 'search' ? String(route.params.query || '') : pageTitle.value || ''
  return name ? { kind, name, path: route.fullPath } : null
}

export function playRows(rows, index = 0, { toggle = true, from } = {}) {
  if (!rows || !rows.length) return
  const player = usePlayer()
  const target = rows[index]
  if (toggle && target && isRowCurrent(target)) {
    player.toggle()
    return
  }
  const list = playable(rows)
  if (!list.length) {
    if (needsRepair(target)) offerRepair(target)
    return
  }
  // Starting on a broken one (Play on a list whose first row is broken)
  // starts on the next that works instead.
  let start = list.indexOf(target)
  if (start < 0) {
    const after = rows.slice(index + 1).find((r) => !needsRepair(r))
    start = after ? list.indexOf(after) : 0
  }
  player.setPlaylist(list.map(rowToTrack), { startIndex: start, from: from === undefined ? playedFromHere() : from })
}

export function shuffleRows(rows) {
  const list = playable(rows || [])
  if (!list.length) return
  const player = usePlayer()
  player.setShuffle(true)
  player.setPlaylist(list.map(rowToTrack), {
    from: playedFromHere(),
    startIndex: Math.floor(Math.random() * list.length),
  })
}

// Songs sent to the queue one after another are counted in one notice
// ("Added 4 songs to the queue") rather than a new one for each.
const QUEUE_RUN_MS = 4000
let queueRun = { kind: '', count: 0, at: 0, title: '' }

function queueNotice(kind, list) {
  const now = Date.now()
  if (queueRun.kind !== kind || now - queueRun.at > QUEUE_RUN_MS) {
    queueRun = { kind, count: 0, at: now, title: '' }
  }
  queueRun.count += list.length
  queueRun.at = now
  queueRun.title = list[0].title
  const one = queueRun.count === 1
  const text =
    kind === 'next'
      ? one
        ? t('actions.willPlayNext', { title: queueRun.title })
        : t('actions.willPlayNextMany', { count: queueRun.count })
      : one
        ? t('actions.addedToQueue', { title: queueRun.title })
        : t('actions.addedToQueueMany', { count: queueRun.count })
  toast(text, { icon: kind === 'next' ? 'ph:queue' : 'ph:list-plus', key: `queue:${kind}` })
}

export function playNext(rows) {
  const list = playable(rows)
  if (!list.length) {
    if (rows.length) offerRepair(rows[0])
    return
  }
  usePlayer().enqueue(list.map(rowToTrack), { next: true })
  queueNotice('next', list)
}

/** Move a queued song to play straight after the current one. */
function moveUpNext(index) {
  const player = usePlayer()
  const track = player.playlist.value[index]
  if (!track || index === player.currentIndex.value) return
  // Taken out and put back as next, the player's own way, so it is next in
  // shuffle order as well as in the list.
  player.removeFromQueue(index)
  player.enqueue([track], { next: true })
  queueNotice('next', [{ title: track.title || '' }])
}

export function addToQueue(rows) {
  const list = playable(rows)
  if (!list.length) {
    if (rows.length) offerRepair(rows[0])
    return
  }
  usePlayer().enqueue(list.map(rowToTrack))
  queueNotice('add', list)
}

// ---------------------------------------------------------------------------
// Library / download actions
// ---------------------------------------------------------------------------

export function isRowDownloaded(row) {
  if (!row) return false
  if (row.kind === 'local') return true
  return useLibraryIndex().isDownloaded(row.raw)
}

/** Whether a song row is already queued or downloading. */
export function isRowDownloading(row) {
  if (!row || row.kind !== 'song' || !row.raw) return false
  const item = useProgressTracker().getBySong(row.raw)
  return !!item && item.isPending()
}

// From this many songs at once, saving is asked about first: one stray click
// on "Save all 101" used to start a hundred downloads.
const ASK_FROM = 30

export async function downloadRows(rows) {
  const wanted = rows.filter((r) => r.kind === 'song' && !isRowDownloaded(r))
  // Songs already on their way are not asked for again. "Download all"
  // pressed twice used to send every one of them a second time.
  const songs = wanted.filter((r) => !isRowDownloading(r)).map((r) => r.raw)
  if (!songs.length) {
    if (!wanted.length) toast(t('actions.alreadyInLibrary'), { icon: 'ph:check-circle' })
    return
  }
  if (songs.length >= ASK_FROM) {
    const ok = await confirmDialog({
      title: t('actions.saveManyTitle', { count: songs.length }),
      message: t('actions.saveManyMessage'),
      confirmText: t('actions.saveManyConfirm', { count: songs.length }),
      icon: 'ph:download-simple',
    })
    if (!ok) return
  }
  // No optimistic "in library" marking: rows show progress from the
  // download queue and turn green only once the file really exists.
  useDownloadManager().downloadSongs(songs)
  // No toast here. The download button in the title bar lights up and starts
  // filling its ring the moment this is called, and the row itself shows
  // progress: a popup over the player saying the same thing is one more
  // thing to dismiss.
}

/**
 * Fetch these saved songs' details again (title, artists, album, artwork).
 * The one that is playing is left for later: its file is rewritten, and the
 * rest of it would stop mid-song.
 */
export function refreshRowDetails(rows) {
  const player = usePlayer()
  const playing = player.currentTrack.value && player.currentTrack.value.file
  const files = rows.filter((r) => r.kind === 'local' && r.file && !needsRepair(r)).map((r) => r.file)
  const now = files.filter((f) => f !== playing)
  if (files.length && !now.length) {
    toast(t('details.playingSkipped'), { icon: 'ph:info' })
    return
  }
  return refreshDetailsFor(now)
}

export async function deleteRows(rows) {
  const files = rows.filter((r) => r.kind === 'local' && r.file)
  if (!files.length) return false
  const ok = await confirmDialog({
    title:
      files.length === 1
        ? t('actions.deleteTitle')
        : t('actions.deleteTitleMany', { count: files.length }),
    message:
      files.length === 1
        ? tp('actions.deleteMessage', { title: files[0].title })
        : tp('actions.deleteMessageMany', { count: files.length }),
    confirmText: t('common.delete'),
    danger: true,
    icon: 'ph:trash',
  })
  if (!ok) return false
  const removed = []
  const gone = []
  const failed = []
  for (const r of files) {
    try {
      const res = await API.deleteDownload(r.file)
      // The server answers 200 with {deleted: false} when it could not.
      if (res && res.data && res.data.deleted === false) throw new Error(res.data.error || '')
      removed.push(r.file)
      gone.push(r)
    } catch {
      failed.push(r)
    }
  }
  // One message for everything that could not go, not one per file.
  if (failed.length === 1) {
    toast(t('library.failedDelete', { file: failed[0].title }), { tone: 'error' })
  } else if (failed.length > 1) {
    toast(t('library.failedDeleteMany', { count: failed.length }), { tone: 'error' })
  }
  if (removed.length) {
    useLibraryIndex().invalidate()
    window.dispatchEvent(
      new CustomEvent('dannify:library-changed', { detail: { removed } })
    )
    // Named after what was actually deleted: it used to name the first of
    // the selection, which could be the one that failed.
    toast(
      removed.length === 1
        ? t('actions.deleted', { title: gone[0].title })
        : t('actions.deletedMany', { count: removed.length }),
      { icon: 'ph:trash' }
    )
  }
  return removed.length > 0
}

// ---------------------------------------------------------------------------
// Navigation
// ---------------------------------------------------------------------------

export function openArtist(artist) {
  if (!artist) return
  if (artist.id) router.push({ name: 'ExploreArtist', params: { id: artist.id } })
  else if (artist.name) router.push({ name: 'Artist', params: { name: artist.name } })
}

export function goToArtist(row) {
  const a = row.artists && row.artists.find((x) => x.id) // prefer a deep link
  if (a) return openArtist(a)
  if (row.kind === 'local' && row.primaryArtist) {
    return router.push({ name: 'Artist', params: { name: row.primaryArtist } })
  }
  if (row.primaryArtist) {
    router.push({ name: 'Search', params: { query: row.primaryArtist } })
  }
}

export function goToAlbum(row) {
  // A saved song's album is in the library: its page there has what is saved
  // of it, and the rest of it one click on.
  const saved = row.kind === 'local' ? albumOf(row.raw) : null
  if (saved) {
    router.push(albumRoute(saved))
  } else if (row.albumId) {
    router.push({ name: 'ExploreAlbum', params: { id: row.albumId } })
  } else if (row.album) {
    const who = row.primaryArtist ? `${row.primaryArtist} ` : ''
    router.push({ name: 'Search', params: { query: `${who}${row.album}` } })
  }
}

/** The YouTube videoId behind a row, if it has one (likes / radio need it). */
export function songVideoId(row) {
  const raw = (row && row.raw) || {}
  const track = (row && row.track) || {}
  const id = [raw.video_id, raw.song_id, track.video_id, track.song_id].find(
    (v) => typeof v === 'string' && YT_ID.test(v)
  )
  return id || ''
}

// ---------------------------------------------------------------------------
// The song in the player (keyboard shortcuts and the command palette)
// ---------------------------------------------------------------------------

/** The song in the player as a row, or null when nothing is loaded. */
export function currentRow() {
  const player = usePlayer()
  const track = player.currentTrack.value
  return track ? queueRow(track, player.currentIndex.value) : null
}

/** Like the song in the player, or take the like back. */
export function likeCurrent() {
  const row = currentRow()
  if (!row || !songVideoId(row)) return false
  useAccount().toggleLike(row.raw)
  return true
}

/** Save the song in the player to the library. */
export function saveCurrent() {
  const row = currentRow()
  if (!row) return false
  downloadRows([row])
  return true
}

// ---------------------------------------------------------------------------
// Context menu
// ---------------------------------------------------------------------------

// A live station's menu is radio's own (model/radio/playback.js sets it the
// first time a station is played or put back): it is not a song's.
let stationMenu = () => []
export function setStationMenu(fn) {
  stationMenu = fn
}

/**
 * Build the right-click menu for one or more rows.
 * ctx: { source: rows the selection came from (for "Play" semantics),
 *        queue: true when invoked from the queue panel,
 *        playlist: { remove(rows) } on a playlist's own page,
 *        history: { remove(rows) } on the History page,
 *        playing: the song playing, from the player's own menu }
 */
export function trackMenu(rows, ctx = {}) {
  if (!rows || !rows.length) return []
  const player = usePlayer()
  const single = rows.length === 1 ? rows[0] : null
  // A live station is not a song: nothing to save, like or add to a playlist.
  if (single && single.kind === 'radio') return stationMenu(single, ctx)
  rows = rows.filter((r) => r.kind !== 'radio')
  if (!rows.length) return []
  const locals = rows.filter((r) => r.kind === 'local')
  const pendingDownloads = rows.filter(
    (r) => r.kind === 'song' && !isRowDownloaded(r)
  )
  const videoId = single ? songVideoId(single) : ''
  const broken = ctx.queue ? [] : locals.filter(needsRepair)

  // As a sheet on a phone, the menu says what it is about at its top.
  const items = [
    single
      ? { sheetHead: { title: single.title, sub: single.artistText || '', cover: single.cover || '' } }
      : { sheetHead: { title: t('explore.songCount', { count: rows.length }), sub: '', cover: rows[0].cover || '' } },
  ]
  // First, when it applies: a broken track cannot be played, so the thing
  // somebody opened this menu for is almost certainly this.
  if (broken.length) {
    items.push(
      {
        label:
          broken.length === 1
            ? t('repair.track')
            : t('repair.tracks', { count: broken.length }),
        icon: 'ph:wrench',
        action: () => repairRows(broken),
      },
      { divider: true }
    )
  }
  if (ctx.playing) {
    // The song playing, from the player: playing it is what it is doing.
  } else if (ctx.queue && single) {
    items.push({
      label: t('actions.play'),
      icon: 'ph:play',
      action: () => player.playAt(single.queueIndex),
    })
  } else {
    items.push({
      label: single
        ? t('actions.play')
        : t('actions.playSelection', { count: rows.length }),
      icon: 'ph:play',
      action: () => playRows(rows, 0, { toggle: !!single }),
    })
  }
  const queued = ctx.queue && single
  const isCurrentInQueue = queued && single.queueIndex === player.currentIndex.value
  items.push(
    // In the queue, "Play next" moves the song up; it used to add a second
    // copy, so the song played twice (and the one playing, right after
    // itself). The song that is playing has nothing to move to.
    !isCurrentInQueue && {
      label: t('actions.playNext'),
      icon: 'ph:queue',
      // On a phone's sheet, the first few (by this order) are big buttons
      // at its top (ContextMenuHost).
      tile: 5,
      action: () => (queued ? moveUpNext(single.queueIndex) : playNext(rows)),
    },
    !ctx.queue && {
      label: t('actions.addToQueue'),
      icon: 'ph:list-plus',
      action: () => addToQueue(rows),
    },
    // In a listening room as a guest: sent to the host to play.
    single && room.role === 'guest' && room.status === 'in' && {
      label: t('rooms.suggest'),
      icon: 'ph:hand-waving',
      tile: 4,
      action: () => suggestToRoom({
        id: videoId,
        title: single.title,
        artist: single.artistText || '',
        cover: single.cover || '',
        duration: single.duration || 0,
      }),
    },
    rows.some((r) => !r.gone) && {
      label: t('playlists.addTo'),
      icon: 'ph:playlist',
      tile: 2,
      action: () => usePlaylists().pickPlaylist(rows.filter((r) => !r.gone)),
    },
    ctx.playlist && {
      label: t('playlists.removeFrom'),
      icon: 'ph:minus-circle',
      action: () => ctx.playlist.remove(rows),
    },
    ctx.history && {
      label: t('home.removeFromHistory'),
      icon: 'ph:clock-counter-clockwise',
      action: () => ctx.history.remove(rows),
    },
    ctx.queue &&
      !ctx.playing &&
      single && {
        label: t('actions.removeFromQueue'),
        icon: 'ph:x',
        action: () => player.removeFromQueue(single.queueIndex),
      },
    // A saved song with no YouTube id has a radio too: found by its name.
    single &&
      (videoId || (single.kind === 'local' && !!single.title)) && {
        label: t('actions.startRadio'),
        icon: 'ph:broadcast',
        tile: 1,
        action: () =>
          player.startRadio(single).then((ok) => ok === null && toast(t('actions.noStation'), { icon: 'ph:broadcast' })),
      },
    { divider: true },
    videoId && {
      label: useAccount().isLiked(videoId)
        ? t('account.removeFromLiked')
        : t('account.addToLiked'),
      icon: useAccount().isLiked(videoId) ? 'ph:heart-break' : 'ph:heart',
      tile: 4,
      action: () => useAccount().toggleLike(single.raw),
    },
    pendingDownloads.length > 0 && {
      label:
        pendingDownloads.length === 1
          ? t('actions.download')
          : t('actions.downloadCount', { count: pendingDownloads.length }),
      icon: 'ph:download-simple',
      tile: 3,
      action: () => downloadRows(pendingDownloads),
    },
    single &&
      single.artists.length > 0 && {
        label: t('actions.goToArtist'),
        icon: 'ph:user',
        action: () => goToArtist(single),
      },
    single &&
      (single.albumId || single.album) && {
        label: t('actions.goToAlbum'),
        icon: 'ph:vinyl-record',
        action: () => goToAlbum(single),
      },
    desktop.isDesktop &&
      single &&
      single.file && {
        label: tp('actions.showInFolder'),
        icon: 'ph:folder-open',
        action: () => desktop.revealInFolder(single.file),
      },
    locals.length > 0 &&
      !ctx.queue && {
        label:
          locals.length === 1
            ? t('details.refreshOne')
            : t('details.refreshMany', { count: locals.length }),
        icon: 'ph:arrows-clockwise',
        action: () => refreshRowDetails(locals),
      },
    locals.length > 0 &&
      !ctx.queue && { divider: true },
    locals.length > 0 &&
      !ctx.queue && {
        label:
          locals.length === 1
            ? t('actions.deleteFromLibrary')
            : t('actions.deleteCount', { count: locals.length }),
        icon: 'ph:trash',
        danger: true,
        shortcut: 'Del',
        action: () => deleteRows(locals),
      }
  )
  return items
}
