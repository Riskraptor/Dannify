import API from '/src/model/api'
import { keepProfile } from '/src/model/me'

// Changing your Dannify profile (model/me.js): its name and its picture.
// Only the editor (components/profile/ProfileEditor.vue) uses this, so it
// comes with it, not with the app's first script.
//
// A picture is made ready to send here: a square from its middle (it is
// shown round everywhere, so this is what would show anyway), no bigger
// than SIDE, as a JPEG. A phone's photo of several megabytes comes out a few
// tens of KB. The app's server has no image library, so this is done here,
// where the browser already has one.

export async function setName(name) {
  const res = await API.setProfileName(String(name || ''))
  return keepProfile(res.data)
}

/** Keep *file* as the profile picture. Throws 'type', 'big' or the request's error. */
export async function setPicture(file) {
  const data = await pictureData(file)
  try {
    const res = await API.setProfilePicture(data)
    return keepProfile(res.data)
  } catch (err) {
    const status = err && err.response && err.response.status
    if (status === 413) throw new Error('big')
    if (status === 415) throw new Error('type')
    throw err
  }
}

export async function removePicture() {
  const res = await API.removeProfilePicture()
  return keepProfile(res.data)
}

export const SIDE = 512
const QUALITY = 0.86
// What the server takes when this side could not make it smaller (a format
// the browser cannot draw): its own limit, profile.PICTURE_MAX.
export const PICTURE_MAX = 3 * 1024 * 1024

function readAsDataURL(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(new Error('unreadable'))
    reader.readAsDataURL(file)
  })
}

function loadImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const img = new Image()
    img.onload = () => resolve({ img, url })
    img.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error('not a picture'))
    }
    img.src = url
  })
}

/** Where the square is cut from a picture of w × h, and how big it comes out. */
export function squareOf(w, h, side = SIDE) {
  const edge = Math.min(w, h)
  return {
    sx: Math.round((w - edge) / 2),
    sy: Math.round((h - edge) / 2),
    edge,
    out: Math.max(1, Math.min(side, edge)),
  }
}

async function drawSmall(file) {
  let loaded
  try {
    loaded = await loadImage(file)
  } catch {
    return null
  }
  const { img, url } = loaded
  try {
    const w = img.naturalWidth || img.width
    const h = img.naturalHeight || img.height
    if (!w || !h) return null
    const { sx, sy, edge, out } = squareOf(w, h)
    const canvas = document.createElement('canvas')
    canvas.width = out
    canvas.height = out
    const ctx = canvas.getContext('2d')
    if (!ctx) return null
    // See-through parts (a PNG) on black: a JPEG cannot keep them.
    ctx.fillStyle = '#000'
    ctx.fillRect(0, 0, out, out)
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(img, sx, sy, edge, edge, 0, 0, out, out)
    const data = canvas.toDataURL('image/jpeg', QUALITY)
    return data.startsWith('data:image/jpeg') ? data : null
  } catch {
    return null
  } finally {
    URL.revokeObjectURL(url)
  }
}

/**
 * The picture in *file*, ready to send: made small when the browser can draw
 * it, else as it is when it is small enough already. Throws 'type' for a file
 * that is no picture and 'big' for one too big to send as it is.
 */
export async function pictureData(file) {
  if (!file || !String(file.type || 'image/').startsWith('image/')) throw new Error('type')
  const small = await drawSmall(file)
  if (small) return small
  if (file.size > PICTURE_MAX) throw new Error('big')
  return readAsDataURL(file)
}
