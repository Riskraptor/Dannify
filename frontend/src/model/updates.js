import { ref, computed, watch } from 'vue'
import API from '/src/model/api'
import { desktop, installPermission, updateNotice } from '/src/desktop/bridge'
import { toast } from '/src/model/toast'
import { confirmDialog } from '/src/model/dialog'
import { hasNotes, readNotes } from '/src/model/releaseNotes'
import { isBigRelease } from '/src/model/occasions'
import { t, currentLocale } from '/src/i18n'
import { restartKindly } from '/src/model/restart'
import { notifyAway } from '/src/model/notify'
import { usePlayer } from '/src/model/player'
import { checkNow, onLive, paused } from '/src/model/control'
import { hasHighlights } from '/src/components/tour/steps'

// In-app updates.
//
// Nobody should have to manage this. The app checks on its own, gets a new
// version ready in the background, and then says once that it is ready.
// Restart and it is there; ignore it and it is there the next time Dannify
// opens. Nothing the running app uses is ever replaced while it runs: the
// new version is built beside it and swapped in by the launcher at start.
//
// The backend does the network work; this is the state the UI binds to.

const SKIP_KEY = 'dannify-skipped-update'
const AUTO_KEY = 'dannify-auto-update'
const NOTICES_KEY = 'dannify-notices-seen'
// The version whose "What's new" has been shown, and the version the last
// run of Dannify was.
const SEEN_NEW_KEY = 'dn.whatsNewSeen'
const LAST_RUN_KEY = 'dn.lastRunVersion'
// An install that went to Android's page to be allowed (a phone).
const RESUME_KEY = 'dn.installAfterAllow'
// The version this is.
const CURRENT = typeof __APP_VERSION__ === 'string' ? __APP_VERSION__ : ''

/**
 * How a version is said. A fix build has a fourth number (4.15.0.1): it is
 * the same release, put right, and reads that way ("4.15.0 · fix 1").
 */
export function versionLabel(version) {
  const parts = String(version || '').replace(/^v/i, '').split('.')
  if (parts.length === 4 && /^\d+$/.test(parts[3]) && Number(parts[3]) > 0) {
    return t('update.fixLabel', { version: parts.slice(0, 3).join('.'), n: Number(parts[3]) })
  }
  return String(version || '')
}

function read(key, fallback) {
  try {
    return localStorage.getItem(key) ?? fallback
  } catch {
    // Blocked storage: the default is fine.
    return fallback
  }
}

function write(key, value) {
  try {
    localStorage.setItem(key, value)
  } catch {
    // The choice just will not survive a restart.
  }
}

function forget(key) {
  try {
    localStorage.removeItem(key)
  } catch {
    // nothing kept
  }
}

// The version the last run of Dannify was, read before this run writes its
// own: api.js keeps 'version' (written once the server answers), and from
// 4.18 this keeps its own.
const lastRun = read(LAST_RUN_KEY, '') || read('version', '')

/** -1, 0 or 1 as version *a* is older, the same as or newer than *b*
 *  (a debug build's "-dev" is not part of it). */
export function compareVersions(a, b) {
  const parts = (v) =>
    String(v || '')
      .replace(/^v/i, '')
      .split('-')[0]
      .split('.')
      .map((n) => parseInt(n, 10) || 0)
  const x = parts(a)
  const y = parts(b)
  for (let i = 0; i < Math.max(x.length, y.length); i++) {
    const d = (x[i] || 0) - (y[i] || 0)
    if (d) return d > 0 ? 1 : -1
  }
  return 0
}

/**
 * Whether this start is the first of a new version, whose "What's new" is
 * still to be shown: Dannify ran before (a first run is the welcome's), as an
 * older version, and it has not been shown for this one.
 */
export function isNewVersionRun(current, previous, seen) {
  return !!current && !!previous && seen !== current && compareVersions(current, previous) > 0
}

/**
 * How fast an update comes in and how long is left, from the bytes it has so
 * far: smoothed, so the numbers read calmly rather than jump.
 */
export function rateMeter() {
  let last = null
  let rate = 0
  return {
    reset() {
      last = null
      rate = 0
    },
    /** `{ rate, left }`: bytes a second, and seconds left (null until known). */
    add(done, total, at = Date.now()) {
      if (!last || done < last.done) {
        last = { done, at }
        rate = 0
        return { rate: 0, left: null }
      }
      const span = (at - last.at) / 1000
      if (span >= 0.4) {
        const now = (done - last.done) / span
        rate = rate ? rate * 0.7 + now * 0.3 : now
        last = { done, at }
      }
      return { rate, left: total > done && rate > 1 ? (total - done) / rate : null }
    },
  }
}

const info = ref({ available: false, version: '', notes: '', url: '', size: 0, site_url: '' })
// The product page. Comes from the backend so a rebrand changes one config
// file rather than a hard-coded URL in here.
const siteUrl = computed(
  () => info.value.site_url || 'https://github.com/Riskraptor/Dannify/releases'
)
const checking = ref(false)
const downloading = ref(false)
const progress = ref(0)
// What the update is doing, as a stage name from the backend plus bytes, so
// it can be said in the user's language.
const stageCode = ref('')
const stageBytes = ref({ done: 0, total: 0 })
// Where the prepared update is, and what kind it is: 'staged' (an installed
// copy, applied by the launcher) or 'installer' (anything else).
const installerPath = ref('')
const updateKind = ref('installer')
const lastError = ref('')
// When a check last came back (ms), for "checked 2 minutes ago".
const checkedAt = ref(0)
// An important fix for this version, from the signed live file (live.py):
// { version, notes }. It is fetched and offered without waiting.
const emergency = ref(null)
// The version this copy must update to before it can be used at all, from the
// same file: { version, notes }. While it is set, Dannify shows only the
// screen that updates it (components/shell/UpdateRequired.vue).
export const required = ref(null)
// Whether a check has actually come back this session. Until one has, "up to
// date" is not something anybody knows: it was shown all the same, offline.
const checkedOk = ref(false)
const skipped = ref(read(SKIP_KEY, ''))
// How fast the update comes in (bytes a second) and how long is left
// (seconds; null while not known).
const speed = ref(0)
const left = ref(null)
const meter = rateMeter()
// What went wrong last, for the update page to say and offer again:
// { kind: 'download' }, or { kind: 'install', reason } with the phone's
// reason ('blocked' by Play Protect, 'permission', 'storage', ...).
const failure = ref(null)
// Handed to the system's installer, until it answers.
const installing = ref(false)
// A phone: whether Dannify may install its updates ('on', 'ask', 'none';
// '' anywhere else), read again whenever Dannify comes back on screen.
const permission = ref('')

// Automatic downloading can be turned off for anyone who would rather decide
// for themselves. On by default: the whole point is that it is not a decision.
const autoUpdate = ref(read(AUTO_KEY, '1') !== '0')

function setAutoUpdate(on) {
  autoUpdate.value = !!on
  write(AUTO_KEY, autoUpdate.value ? '1' : '0')
}

// A copy that cannot install over itself (Linux or macOS run from source, an
// app somewhere it cannot be replaced) is pointed at the download page
// instead. The check says so up front; a download the backend turns down as
// 'manual_update' says it after the fact, and is believed just the same.
const manualOnly = ref(false)
const manual = computed(() => info.value.self_update === false || manualOnly.value)
const downloadPage = computed(() => info.value.url || siteUrl.value)

function openDownloadPage() {
  return desktop.openExternal(downloadPage.value)
}

function isManualRefusal(e) {
  const r = e && e.response
  return !!r && r.status === 409 && !!r.data && r.data.detail === 'manual_update'
}

const available = computed(
  () => !!info.value.available && info.value.version !== skipped.value
)
const ready = computed(() => !!installerPath.value)

export function megabytes(bytes) {
  const mb = (Number(bytes) || 0) / 1048576
  const formatted = new Intl.NumberFormat(currentLocale.value || 'en', {
    maximumFractionDigits: mb < 10 ? 1 : 0,
  }).format(mb)
  return `${formatted} ${t('update.mb')}`
}

const stage = computed(() => {
  const code = stageCode.value
  if (!code) return ''
  const { done, total } = stageBytes.value
  if (code === 'downloading' && total > 0) {
    return t('update.stage.downloadingOf', { done: megabytes(done), total: megabytes(total) })
  }
  return t(`update.stage.${code}`)
})

if (typeof window !== 'undefined') {
  window.addEventListener('dannify:update-progress', (e) => {
    const d = e.detail || {}
    if (typeof d.progress === 'number') progress.value = d.progress
    if (typeof d.stage === 'string' && d.stage) {
      stageCode.value = d.stage
      stageBytes.value = { done: Number(d.done) || 0, total: Number(d.total) || 0 }
      if (d.stage === 'downloading' && stageBytes.value.total) {
        const now = meter.add(stageBytes.value.done, stageBytes.value.total)
        speed.value = now.rate
        left.value = now.left
      }
    }
  })
}

async function check(force = false, { quiet = true } = {}) {
  if (checking.value) return info.value
  checking.value = true
  lastError.value = ''
  try {
    const res = await API.checkForUpdate(force)
    const fresh = res.data || {}
    // An update already prepared stays prepared: a check that finds the
    // same version must not hide the "restart to update" button.
    info.value = { ...fresh, available: !!fresh.available || (ready.value && fresh.version === info.value.version) }
    lastError.value = fresh.error || ''
    if (!fresh.error) {
      checkedOk.value = true
      checkedAt.value = Date.now()
    }
    // "Up to date" only after a check that was answered. Up to 4.14.1 a check
    // GitHub refused said it too, while About said it could not check.
    if (!quiet && !info.value.available) {
      if (fresh.error) {
        toast(navigator.onLine === false ? t('update.offline') : t('update.checkFailedLater'), { tone: 'error' })
      } else {
        toast(t('update.upToDate', { version: fresh.current || '' }), { icon: 'ph:check-circle' })
      }
    }
  } catch (e) {
    lastError.value = e.message || 'error'
    if (!quiet) toast(t('update.checkFailed'), { tone: 'error' })
  } finally {
    checking.value = false
  }
  return info.value
}

// A phone: the download goes on with Dannify put away (a notification of
// Android's own, android/.../Downloads), told how far it is while it runs.
let phoneShown = ''
watch([downloading, progress], ([on, p]) => {
  if (!desktop.isAndroid || typeof desktop.setUpdateProgress !== 'function') return
  const key = on ? String(Math.round(Number(p) || 0)) : ''
  if (key === phoneShown) return
  phoneShown = key
  desktop.setUpdateProgress(on ? { percent: Math.round(Number(p) || 0), text: t('update.downloadingNotice') } : null)
})

async function download({ quiet = false } = {}) {
  if (downloading.value) return false
  if (manual.value) {
    if (!quiet) openDownloadPage()
    return false
  }
  if (!info.value.package_url && !info.value.download_url) {
    if (!quiet) toast(t('update.downloadFailed'), { tone: 'error' })
    return false
  }
  downloading.value = true
  progress.value = 0
  stageCode.value = 'starting'
  stageBytes.value = { done: 0, total: 0 }
  failure.value = null
  meter.reset()
  speed.value = 0
  left.value = null
  try {
    const res = await API.downloadUpdate(info.value.download_url)
    const data = res.data || {}
    installerPath.value = data.path || ''
    updateKind.value = data.kind || 'installer'
    progress.value = 100
    stageCode.value = 'ready'
    // An installer (for a copy that cannot update itself in place) is run by
    // the shell when the app closes. A staged update needs nothing: the
    // launcher finds it at the next start.
    if (installerPath.value && updateKind.value === 'installer') {
      desktop.stageUpdate(installerPath.value)
    }
    return true
  } catch (e) {
    if (isManualRefusal(e)) {
      manualOnly.value = true
      stageCode.value = ''
      if (!quiet) openDownloadPage()
      return false
    }
    // A background attempt that fails says nothing: it will be retried, and
    // an error about work the user never asked for is just noise.
    console.warn('[update] download failed', e)
    failure.value = { kind: 'download' }
    stageCode.value = ''
    if (!quiet) {
      toast(t('update.downloadFailed'), { tone: 'error' })
      tellOutside('Failed', info.value.version)
    }
    return false
  } finally {
    downloading.value = false
    speed.value = 0
    left.value = null
  }
}

// Which system the update installs on. The release names its own kind
// ('installer-linux-deb-amd64', 'app-macos-zip-arm64'); the shell is asked
// only when it does not.
function installSystem() {
  const kind = String(info.value.installer_kind || '')
  if (/android/.test(kind)) return 'android'
  if (/linux/.test(kind)) return 'linux'
  if (/macos/.test(kind)) return 'macos'
  return (desktop.platform && desktop.platform.value) || 'windows'
}

const INSTALL_MESSAGE = {
  windows: 'update.installMessage',
  linux: 'update.installMessageLinux',
  macos: 'update.installMessageMac',
  android: 'update.installMessageAndroid',
}

/** Apply the prepared update: restart into it. */
async function install({ ask = true } = {}) {
  if (!installerPath.value) return false
  if (updateKind.value === 'staged') return restartKindly(() => desktop.restart())
  // On Linux the package manager asks for the system password, and a
  // password prompt nobody was told about looks like something else asking.
  // So it is said first there, on macOS too, where the app reopens, and on
  // Android, which asks to confirm and closes the app to install it.
  const system = installSystem()
  if (!ask && system === 'windows') return restartKindly(() => desktop.installUpdate(installerPath.value))
  if (system === 'android') return installOnPhone({ ask })
  const ok = await confirmDialog({
    title: t('update.installTitle', { version: info.value.version }),
    message: t(INSTALL_MESSAGE[system] || INSTALL_MESSAGE.windows),
    confirmText: t(system === 'android' ? 'required.install' : 'update.installNow'),
    icon: system === 'android' ? 'ph:arrow-circle-up-fill' : 'ph:download-simple',
  })
  if (!ok) return false
  const started = await restartKindly(() => desktop.installUpdate(installerPath.value))
  if (!started) toast(t('update.installFailed'), { tone: 'error' })
  return started
}

/**
 * A phone: Android's own installer. Dannify is allowed to install apps first,
 * which Android asks once on a page of its own (and may close Dannify as it is
 * allowed: the install carries on as Dannify opens again, see
 * takeInstallAfterAllow). Dannify then closes while it installs, and a
 * notification brings it back.
 */
async function installOnPhone({ ask }) {
  failure.value = null
  if ((await refreshPermission()) === 'ask') {
    write(RESUME_KEY, JSON.stringify({ version: info.value.version, at: Date.now() }))
    const allowed = await installPermission.allow()
    forget(RESUME_KEY)
    permission.value = allowed ? 'on' : 'ask'
    if (!allowed) {
      failure.value = { kind: 'install', reason: 'permission' }
      return false
    }
  }
  if (ask) {
    const ok = await confirmDialog({
      title: t('update.installTitle', { version: info.value.version }),
      message: t('update.installMessageAndroid'),
      confirmText: t('required.install'),
      icon: 'ph:arrow-circle-up-fill',
    })
    if (!ok) return false
  }
  installing.value = true
  let started = false
  try {
    started = !!(await restartKindly(() => desktop.installUpdate(installerPath.value)))
  } finally {
    installing.value = false
  }
  if (!started) {
    // Turned down on Android's own screen is a choice, not a failure.
    const reason = (await installPermission.lastError()) || 'failed'
    if (reason !== 'cancelled') failure.value = { kind: 'install', reason }
  }
  return started
}

/** A phone: read again whether Dannify may install its updates. */
async function refreshPermission() {
  if (!desktop.isAndroid) return ''
  permission.value = (await installPermission.state()) || ''
  return permission.value
}

/** A phone: Android's page to allow Dannify to install its updates. */
async function allowInstall() {
  if (!desktop.isAndroid) return false
  const yes = await installPermission.allow()
  if (yes) permission.value = 'on'
  else await refreshPermission()
  return yes
}

/**
 * After Android closed Dannify as it was allowed to install apps (it does,
 * from Android 11): whether an install was waiting on that, a moment ago.
 * Read once.
 */
export function takeInstallAfterAllow() {
  let note = null
  try {
    note = JSON.parse(read(RESUME_KEY, 'null'))
  } catch {
    note = null
  }
  forget(RESUME_KEY)
  return !!note && Date.now() - (Number(note.at) || 0) < 10 * 60 * 1000
}

/** Try again what went wrong: the download, or the install. */
function retry() {
  const was = failure.value
  failure.value = null
  if (was && was.kind === 'install' && ready.value) return install({ ask: false })
  return downloadAndInstall()
}

/** Download (if needed) and apply in one step: what "update now" does. */
async function downloadAndInstall() {
  if (manual.value) {
    openDownloadPage()
    return false
  }
  if (!ready.value && !(await download())) return false
  return install({ ask: false })
}

function skipVersion() {
  skipped.value = info.value.version || ''
  write(SKIP_KEY, skipped.value)
  if (updateKind.value === 'staged' && installerPath.value) {
    installerPath.value = ''
    API.discardUpdate().catch(() => {})
  } else {
    desktop.clearStagedUpdate?.()
    installerPath.value = ''
  }
}

// --- After a restart ---------------------------------------------------------
//
// Two things the launcher leaves behind for the interface: an update that is
// still waiting (the app was restarted before it could be swapped in), and
// the note that one just was, which is shown once.

/** The version Dannify just updated to, while its "What's new" is open. */
export const whatsNew = ref(null)

function showWhatsNew(version, notes, { celebrate = false } = {}) {
  whatsNew.value = { version, notes: String(notes || ''), celebrate }
}

/** This version's "What's new" has been shown (components/ui/WhatsNewDialog.vue
 *  says so once it is on screen): never again for it. */
export function markWhatsNewSeen(version) {
  if (version) write(SEEN_NEW_KEY, version)
}

/**
 * A new version, welcomed once: a release with something new in it (its
 * notes, or the highlights Dannify carries for it) opens "What's new", which
 * waits for the first-run welcome and any pause of the owner's to be over; a
 * fix is said in a line.
 */
function welcome(version, notes) {
  if (read(SEEN_NEW_KEY, '') === version) return
  tellOutside('Done', version)
  if (isBigRelease(version) && (hasNotes(readNotes(notes)) || hasHighlights(version))) {
    showWhatsNew(version, notes, { celebrate: true })
    return
  }
  markWhatsNewSeen(version)
  toast(t('update.updatedToast', { version }), {
    icon: 'ph:sparkle-fill',
    tone: 'success',
    timeout: 10000,
    action: hasNotes(readNotes(notes))
      ? { label: t('update.whatsNew'), run: () => showWhatsNew(version, notes) }
      : undefined,
  })
}

/**
 * The first start of a new version that was not installed from inside
 * Dannify (a phone's APK opened by hand, say): no note was left for it, so
 * it is told by the version the last run was. Its notes are the newest
 * release's, when this is it.
 */
async function welcomeNewVersion() {
  if (!isNewVersionRun(CURRENT, lastRun, read(SEEN_NEW_KEY, ''))) return
  let notes = ''
  try {
    const found = await check(false)
    if (found && found.version && compareVersions(found.version, CURRENT) === 0) notes = found.notes || ''
  } catch {
    // no notes: the highlights Dannify carries
  }
  welcome(CURRENT, notes)
}

let rollbackShown = false

async function loadStatus() {
  try {
    const { data } = await API.updateStatus()
    if (data && data.pending && data.pending.version) {
      updateKind.value = 'staged'
      installerPath.value = 'staged'
      info.value = { ...info.value, available: true, version: data.pending.version }
    }
    // The launcher took a new version back out because it would not start.
    // That used to happen without a word; say it once a session.
    if (data && data.rolled_back && data.rolled_back.version && !rollbackShown) {
      rollbackShown = true
      toast(
        t('update.rolledBack', {
          version: data.rolled_back.version,
          running: data.rolled_back.running || '',
        }),
        {
          icon: 'ph:arrow-counter-clockwise',
          tone: 'error',
          timeout: 15000,
        }
      )
    }
    if (data && data.just_updated && data.just_updated.version) {
      const { version, notes } = data.just_updated
      API.acknowledgeUpdate().catch(() => {})
      // A release with something new in it is welcomed: What's new opens on
      // its own. A fix is told in a line.
      welcome(version, notes)
    } else {
      await welcomeNewVersion()
    }
  } catch {
    // An older backend, or none yet: nothing to say.
  } finally {
    if (CURRENT) write(LAST_RUN_KEY, CURRENT)
  }
}

// --- The automatic part ---------------------------------------------------
//
// Check shortly after launch, then every six hours: the backend caches, so a
// repeat call inside that window costs nothing.
//
// When something is found, fetch it in the background. Two rules about when:
// not while a track is playing, because a download competing with the stream
// is a stutter the user will blame on the player; and not instantly on
// launch, because the first seconds belong to whatever they opened the app to
// do. Failures retry with a widening gap rather than hammering.

let autoTimer = null
// Back on screen after this long, it looks for a new version again.
const RECHECK_AWAY = 20 * 60_000
const startedAt = Date.now()
// When waiting on streaming music began, and the longest it waits.
let deferredSince = 0
const MAX_DEFER = 30 * 60_000
let autoAttempts = 0
const RETRY_STEPS = [60_000, 5 * 60_000, 20 * 60_000, 60 * 60_000]

// Said outside Dannify while it is out of sight (in the tray, minimised,
// behind other windows); clicked, it opens the update's screen. Once for each
// version, whatever else happens. On a phone its own notification says so.
function tellOutside(kind, version) {
  const words = { title: t(`notices.update${kind}Title`, { version: versionLabel(version) }), text: t(`notices.update${kind}Text`) }
  notifyAway({ ...words, tag: `update-${kind.toLowerCase()}`, once: `update-${kind}-${version}` }).catch(() => {})
}

// Tries of its own that failed before anyone hears of it: it may well come
// right by itself, and a word about each one would be noise.
const FAILS_BEFORE_SAYING = 3

function announceReady() {
  // On a phone, an install rather than a restart; and with the app out of
  // sight, its notification says so.
  const phone = installSystem() === 'android'
  if (phone) updateNotice.found(info.value.version)
  tellOutside('Ready', info.value.version)
  toast(t(phone ? 'update.readyToastAndroid' : 'update.readyToast', { version: info.value.version }), {
    icon: 'ph:arrow-circle-up-fill',
    tone: 'success',
    timeout: 9000,
    action: { label: t(phone ? 'required.install' : 'update.restartNow'), run: () => install({ ask: false }) },
  })
}

async function tryAutoDownload() {
  clearTimeout(autoTimer)
  if (!autoUpdate.value || !available.value || ready.value || downloading.value || manual.value) return
  // Wait for a quiet moment rather than fighting the stream for bandwidth.
  // Waiting while music streams keeps the connection for the music. A saved
  // song needs none, so it does not hold the update back; and someone who
  // streams all day still gets it within half an hour.
  let playing = false
  try {
    const player = usePlayer()
    const track = player.currentTrack.value
    playing = !!player.isPlaying.value && !!track && track.type !== 'local'
  } catch {
    // Player not up yet; treat that as quiet.
  }
  // An important fix does not wait for the song to end.
  const urgent = !!emergency.value && emergency.value.version === info.value.version
  if (!urgent && playing && Date.now() - (deferredSince || (deferredSince = Date.now())) < MAX_DEFER) {
    autoTimer = setTimeout(tryAutoDownload, 90_000)
    return
  }
  deferredSince = 0
  const ok = await download({ quiet: true })
  if (ok) {
    autoAttempts = 0
    announceReady()
    return
  }
  const wait = RETRY_STEPS[Math.min(autoAttempts, RETRY_STEPS.length - 1)]
  autoAttempts += 1
  if (autoAttempts === FAILS_BEFORE_SAYING) tellOutside('Failed', info.value.version)
  autoTimer = setTimeout(tryAutoDownload, wait)
}

// --- Fixes that cannot wait, and notices -----------------------------------
//
// The signed live file (Backend/dannify/live.py) can say a fix build is out
// for this version. Then it is checked for at once rather than at the next
// six-hourly look, fetched even while music plays, and offered plainly: what
// it puts right, and Update now. "Later" asks again in two hours.

let emergencyAskedAt = 0
const ASK_AGAIN = 2 * 60 * 60 * 1000

function seenNotices() {
  try {
    return JSON.parse(read(NOTICES_KEY, '[]')) || []
  } catch {
    return []
  }
}

function inMyLanguage(texts) {
  const lang = String(currentLocale.value || 'en').split('-')[0]
  return (texts && (texts[lang] || texts.en || Object.values(texts)[0])) || ''
}

async function offerEmergency() {
  const em = emergency.value
  if (!em || ready.value || Date.now() - emergencyAskedAt < ASK_AGAIN) return
  if (!info.value.available || info.value.version !== em.version) return
  emergencyAskedAt = Date.now()
  const go = await confirmDialog({
    title: t('update.emergencyTitle'),
    message: inMyLanguage(em.notes) || t('update.emergencyFallback'),
    detail: t('update.emergencyDetail', { version: versionLabel(em.version) }),
    confirmText: t('update.emergencyGo'),
    cancelText: t('update.emergencyLater'),
    icon: 'ph:first-aid-kit',
  })
  if (go) downloadAndInstall()
}

// Every answer the window has from its server about the signed file
// (model/control.js asks every few seconds, and the pause and switches are
// its own). What is about updates is read here: a version that has to be
// updated to, an important fix, and a notice for everyone.
//
// A version required, a fix, or a pause (whose way back may be a fix sent
// with it, which the pause's screen offers once it is found) has the update
// looked for at once, and then at most every two minutes while it lasts.
const FORCED_GAP = 2 * 60 * 1000
let forcedAt = 0
async function lookNow() {
  if (Date.now() - forcedAt < FORCED_GAP) return info.value
  forcedAt = Date.now()
  return check(true)
}

async function onLiveAnswer(data) {
  data = data || {}
  const was = required.value && required.value.version
  required.value = data.required || null
  if (required.value) {
    if (required.value.version !== was) forcedAt = 0
    await lookNow()
    return
  }
  const fix = emergency.value && emergency.value.version
  emergency.value = data.emergency || null
  if (paused.value) {
    await lookNow()
    return
  }
  if (emergency.value) {
    if (emergency.value.version !== fix) forcedAt = 0
    await lookNow()
    offerEmergency()
  }
  const notice = data.notice
  if (notice && notice.id) {
    const seen = seenNotices()
    if (!seen.includes(notice.id)) {
      write(NOTICES_KEY, JSON.stringify([...seen.slice(-20), notice.id]))
      const text = inMyLanguage(notice.text)
      // From 5.0 a notice can carry a link (the app passes on https only).
      const link = typeof notice.link === 'string' && notice.link.startsWith('https://') ? notice.link : ''
      const action = link ? { label: inMyLanguage(notice.link_text) || t('explore.readMore'), run: () => desktop.openExternal(link) } : undefined
      if (text) toast(text, { icon: 'ph:megaphone-simple', timeout: link ? 20000 : 15000, key: 'notice', ...(action ? { action } : {}) })
    }
  }
}

if (typeof window !== 'undefined') {
  setTimeout(loadStatus, 2500)
  setTimeout(() => check(false), 8000)
  setInterval(() => check(false), 6 * 60 * 60 * 1000)
  // What the signed file says, as model/control.js hears it.
  onLive((data) => onLiveAnswer(data))
  // Back on the screen after a while away (a phone taken out of a pocket),
  // it looks for a new version again when the last look is a while ago, and
  // (a phone) reads again whether Dannify may install it.
  if (typeof document !== 'undefined') document.addEventListener('visibilitychange', () => {
    if (document.visibilityState !== 'visible') return
    if (Date.now() - (checkedAt.value || startedAt) > RECHECK_AWAY) check(true)
    refreshPermission()
  })
  refreshPermission()
  // A found update starts getting ready by itself half a minute later.
  watch(available, (yes) => {
    // A phone with the app put away hears of it in a notification.
    if (yes && desktop.isAndroid) updateNotice.found(info.value.version)
    if (yes) {
      autoAttempts = 0
      clearTimeout(autoTimer)
      autoTimer = setTimeout(tryAutoDownload, 30_000)
    } else {
      clearTimeout(autoTimer)
    }
  })
}

/** A fresh look at the signed file (model/control.js checkNow). */
export function lookAgain() {
  return checkNow()
}

/**
 * Where updates stand, as one word for the update page: 'checking',
 * 'current', 'available', 'downloading', 'ready', 'installing', 'failed',
 * 'offline' or 'unknown' (never answered).
 */
const phase = computed(() => {
  if (installing.value) return 'installing'
  if (downloading.value) return 'downloading'
  // Not allowed to install yet is no failure: the update is ready, and the
  // page asks for that first.
  if (available.value && failure.value && failure.value.reason !== 'permission') return 'failed'
  if (available.value && ready.value) return 'ready'
  if (available.value) return 'available'
  if (checking.value) return 'checking'
  if (lastError.value || !checkedOk.value) {
    return typeof navigator !== 'undefined' && navigator.onLine === false ? 'offline' : 'unknown'
  }
  return 'current'
})

export function useUpdates() {
  return {
    phase,
    failure,
    installing,
    speed,
    left,
    bytes: stageBytes,
    stageCode,
    permission,
    refreshPermission,
    allowInstall,
    retry,
    info,
    siteUrl,
    available,
    ready,
    checking,
    checkedOk,
    checkedAt,
    emergency,
    required,
    downloading,
    progress,
    stage,
    lastError,
    check,
    download,
    install,
    autoUpdate,
    setAutoUpdate,
    downloadAndInstall,
    skipVersion,
    manual,
    openDownloadPage,
  }
}
