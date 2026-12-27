import API from '/src/model/api'
import { toast } from '/src/model/toast'
import { t } from '/src/i18n'
import { usePlaylists } from '/src/model/playlists'
import { squareCover } from '/src/model/coverImage'

// Making a playlist of the listener's own theirs: a picture of their choosing
// and the way its songs are shown. Kept out of the first script: the
// playlist's page brings it, and the side bar's menu fetches it when one of
// these is chosen (model/playlists.js coverItems).

function saved(res) {
  usePlaylists().remember(res.data)
  return res.data
}

function failed() {
  toast(t('playlists.couldNotSave'), { tone: 'error', icon: 'ph:warning' })
  return null
}

/** Show a playlist's songs another way (model/playlistSort.js SORTS). */
export async function setSort(pid, sort) {
  try {
    return saved(await API.updatePlaylist(pid, { sort }))
  } catch {
    return failed()
  }
}

// The picker: Android's own on a phone (android/.../FilePick.kt answers the
// page's file input), the system's on a PC. One input, kept in the page:
// a WebView may not open one that is not in the document.
let picker = null
function pickImage() {
  return new Promise((resolve) => {
    if (typeof document === 'undefined') return resolve(null)
    if (!picker) {
      picker = document.createElement('input')
      picker.type = 'file'
      picker.accept = 'image/*'
      picker.tabIndex = -1
      picker.setAttribute('aria-hidden', 'true')
      picker.style.cssText = 'position:fixed;left:-9999px;width:1px;height:1px;opacity:0'
      document.body.appendChild(picker)
    }
    picker.value = ''
    picker.onchange = () => resolve((picker.files && picker.files[0]) || null)
    picker.oncancel = () => resolve(null)
    picker.click()
  })
}

/**
 * Pick a picture and make it the playlist's cover. Resolves to the playlist
 * as saved, or null when nothing was picked or it could not be used.
 */
export async function changeCover(pid) {
  const file = await pickImage()
  if (!file) return null
  const data = await squareCover(file)
  if (!data) {
    toast(t('playlists.coverUnusable'), { tone: 'error', icon: 'ph:warning' })
    return null
  }
  try {
    return saved(await API.setPlaylistCover(pid, data))
  } catch {
    return failed()
  }
}

/** Back to the covers of its first songs. */
export async function removeCover(pid) {
  try {
    return saved(await API.removePlaylistCover(pid))
  } catch {
    return failed()
  }
}
