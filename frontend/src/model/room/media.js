// Pictures and files sent to a room (a relay from 5.0, 'media'): a picture
// made smaller on this device before it goes (most phone photos are several
// megabytes; a room needs a few hundred kilobytes), with a tiny blurred copy
// shown while the real one comes; a file sent as it is, within the owner's
// size. What arrives is fetched from the relay by its link and drawn by the
// window, never run.

// The longest side a picture keeps, and how hard it is squeezed: tried in
// turn until it fits under the owner's size.
const SIDES = [1600, 1280, 1024, 800]
const QUALITIES = [0.82, 0.72, 0.6]
const PREVIEW_SIDE = 24
export const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'image/gif']

/** "1.4 MB", "820 KB": a size as people read it. */
export function sizeLabel(bytes, locale = 'en') {
  const n = Number(bytes) || 0
  const fmt = (v, digits) => {
    try {
      return new Intl.NumberFormat(locale, { maximumFractionDigits: digits }).format(v)
    } catch {
      return v.toFixed(digits)
    }
  }
  if (n >= 1_000_000) return `${fmt(n / 1_000_000, 1)} MB`
  if (n >= 1000) return `${fmt(Math.round(n / 1000), 0)} KB`
  return `${fmt(n, 0)} B`
}

/** The https (or http, for a relay on this machine) base of a relay's
 *  room line: wss://host/ws -> https://host. */
export function relayBase(wsUrl) {
  const s = String(wsUrl || '')
  if (!/^wss?:\/\//i.test(s)) return ''
  return s.replace(/^ws/i, 'http').replace(/\/ws(\?.*)?$/, '')
}

function loadImage(blob) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob)
    const img = new Image()
    img.onload = () => resolve({ img, url })
    img.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error('not a picture'))
    }
    img.src = url
  })
}

function canvasBlob(canvas, type, quality) {
  return new Promise((resolve) => {
    try {
      canvas.toBlob((b) => resolve(b), type, quality)
    } catch {
      resolve(null)
    }
  })
}

/**
 * A picture ready to send: { blob, mime, w, h, preview } at most *most*
 * bytes, or null when it cannot be made that small (or is no picture). A
 * small one in a kind every device draws goes as it is (an animated GIF
 * keeps moving).
 */
export async function shrinkImage(file, most) {
  if (!file || !String(file.type || '').startsWith('image/')) return null
  let loaded
  try {
    loaded = await loadImage(file)
  } catch {
    return null
  }
  const { img, url } = loaded
  try {
    const w0 = img.naturalWidth || img.width
    const h0 = img.naturalHeight || img.height
    if (!w0 || !h0) return null
    const preview = makePreview(img, w0, h0)
    // A small GIF or WebP goes as it is (a GIF keeps moving). A JPEG or a PNG
    // is always drawn again: what a camera writes in it (where it was taken,
    // the phone) stays here.
    if ((file.type === 'image/gif' || file.type === 'image/webp') && file.size <= most && Math.max(w0, h0) <= SIDES[0]) {
      return { blob: file, mime: file.type, w: w0, h: h0, preview }
    }
    const canvas = document.createElement('canvas')
    const ctx = canvas.getContext('2d')
    if (!ctx) return null
    const webp = await supportsWebp()
    for (const side of SIDES) {
      const scale = Math.min(1, side / Math.max(w0, h0))
      canvas.width = Math.max(1, Math.round(w0 * scale))
      canvas.height = Math.max(1, Math.round(h0 * scale))
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height)
      for (const q of QUALITIES) {
        const type = webp ? 'image/webp' : 'image/jpeg'
        const blob = await canvasBlob(canvas, type, q)
        if (blob && blob.size <= most) return { blob, mime: type, w: canvas.width, h: canvas.height, preview }
      }
    }
    return null
  } finally {
    URL.revokeObjectURL(url)
  }
}

let webpKnown = null
async function supportsWebp() {
  if (webpKnown !== null) return webpKnown
  try {
    const c = document.createElement('canvas')
    c.width = c.height = 1
    const b = await canvasBlob(c, 'image/webp', 0.8)
    webpKnown = !!(b && b.type === 'image/webp')
  } catch {
    webpKnown = false
  }
  return webpKnown
}

// A tiny copy (a couple of kilobytes) shown blurred the moment the message
// arrives, while the picture itself comes.
function makePreview(img, w0, h0) {
  try {
    const scale = PREVIEW_SIDE / Math.max(w0, h0)
    const c = document.createElement('canvas')
    c.width = Math.max(1, Math.round(w0 * scale))
    c.height = Math.max(1, Math.round(h0 * scale))
    const ctx = c.getContext('2d')
    if (!ctx) return ''
    ctx.drawImage(img, 0, 0, c.width, c.height)
    const data = c.toDataURL('image/jpeg', 0.5)
    return data.length <= 6000 ? data : ''
  } catch {
    return ''
  }
}

/** The bytes of *blob*, base64, in parts of *part* bytes each. */
export async function partsOf(blob, part) {
  const buffer = new Uint8Array(await blob.arrayBuffer())
  const out = []
  for (let at = 0; at < buffer.length; at += part) out.push(base64(buffer.subarray(at, at + part)))
  return out
}

function base64(bytes) {
  let s = ''
  const step = 0x8000
  for (let i = 0; i < bytes.length; i += step) s += String.fromCharCode.apply(null, bytes.subarray(i, i + step))
  return btoa(s)
}

/** An icon for a file by its kind. */
export function fileIcon(mime, name = '') {
  const m = String(mime || '')
  const n = String(name || '').toLowerCase()
  if (m === 'application/pdf' || n.endsWith('.pdf')) return 'ph:file-pdf'
  if (m.startsWith('audio/')) return 'ph:file-audio'
  if (m.startsWith('video/')) return 'ph:file-video'
  if (m.startsWith('image/')) return 'ph:file-image'
  if (/zip|compressed|tar|rar|7z/.test(m) || /\.(zip|rar|7z|tar|gz)$/.test(n)) return 'ph:file-zip'
  if (/word|document|text|rtf/.test(m) || /\.(docx?|odt|txt|rtf|md)$/.test(n)) return 'ph:file-text'
  if (/sheet|excel|csv/.test(m) || /\.(xlsx?|ods|csv)$/.test(n)) return 'ph:file-xls'
  if (/presentation|powerpoint/.test(m) || /\.(pptx?|odp)$/.test(n)) return 'ph:file-ppt'
  return 'ph:file'
}
