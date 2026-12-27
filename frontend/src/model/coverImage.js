// A picture chosen as a playlist's cover, made ready to keep: cut to a
// square from its middle (the cover is shown square everywhere, so this is
// what would show anyway) and made no bigger than SIDE pixels, as a JPEG.
// A phone photo of several megabytes becomes about a hundred kilobytes. The
// backend has no image library, so this is done here, where the browser
// already has one; it keeps what arrives as it is.
//
// Part of model/playlistEdit.js, which the first script does not carry.

export const SIDE = 800
const QUALITY = 0.86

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
export function squareCrop(w, h, side = SIDE) {
  const edge = Math.min(w, h)
  return {
    sx: Math.round((w - edge) / 2),
    sy: Math.round((h - edge) / 2),
    edge,
    out: Math.max(1, Math.min(side, edge)),
  }
}

/**
 * The picture in `file` as a square JPEG data URL, or null when it is no
 * picture this browser can draw (a HEIC photo on some phones, a broken file).
 */
export async function squareCover(file) {
  if (!file || !String(file.type || 'image/').startsWith('image/')) return null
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
    const { sx, sy, edge, out } = squareCrop(w, h)
    const canvas = document.createElement('canvas')
    canvas.width = out
    canvas.height = out
    const ctx = canvas.getContext('2d')
    if (!ctx) return null
    // A picture with see-through parts (a PNG logo) on black, as a JPEG
    // cannot keep them and would otherwise turn them black anyway, unevenly.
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
