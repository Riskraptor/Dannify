import { ref, computed, reactive } from 'vue'
import { desktop } from '/src/desktop/bridge'

// Theme preference.
//
// Two axes, deliberately kept apart:
//
//   mode  - 'system' | 'dark' | 'light'. Whether the app is dark or light,
//           with 'system' following Windows live.
//   theme - which palette to use within that mode.
//
// Keeping them separate is what makes "follow Windows" still work once
// there is more than one dark palette: the app switches between the dark
// and light palette the user picked, rather than dropping back to a default.

const MODE_KEY = 'dn.theme'
const DARK_KEY = 'dn.theme.dark'
const LIGHT_KEY = 'dn.theme.light'
// Dark palettes on pure black (OLED screens): the panels go black, what is
// raised on them stays a shade lighter. Glass: the frosted bars and panes,
// which a slower phone may rather go without.
const BLACK_KEY = 'dn.theme.black'
const GLASS_KEY = 'dn.glass'

// `id` is the [data-theme] value minus the prefix; `swatch` is what the
// picker paints, taken straight from the palette so the two cannot drift.
export const THEMES = reactive([
  { id: 'dark', mode: 'dark', name: 'theme.midnight', bg: '#121215', accent: '#1AD05C' },
  { id: 'graphite', mode: 'dark', name: 'theme.graphite', bg: '#16191E', accent: '#58A6FF' },
  { id: 'deepsea', mode: 'dark', name: 'theme.deepsea', bg: '#0E1821', accent: '#2DD4BF' },
  { id: 'orchid', mode: 'dark', name: 'theme.orchid', bg: '#18121F', accent: '#D674FF' },
  { id: 'ember', mode: 'dark', name: 'theme.ember', bg: '#1C1512', accent: '#FF963C' },
  { id: 'aurora', mode: 'dark', name: 'theme.aurora', bg: '#111324', accent: '#818CF8' },
  { id: 'rose', mode: 'dark', name: 'theme.rose', bg: '#1B1216', accent: '#FB7196' },
  { id: 'forest', mode: 'dark', name: 'theme.forest', bg: '#0F1813', accent: '#84CC16' },
  { id: 'light', mode: 'light', name: 'theme.paper', bg: '#FFFFFF', accent: '#0E7935' },
  { id: 'sand', mode: 'light', name: 'theme.sand', bg: '#FDFAF5', accent: '#A04C10' },
  { id: 'sky', mode: 'light', name: 'theme.sky', bg: '#FAFCFF', accent: '#1D64D6' },
])

// The wallpaper's own palettes (Android 12 on, Material You): known only once
// the phone has said its colours, but a choice of them is kept meanwhile.
const WALLPAPER = { dark: 'wallpaper', light: 'wallpaper-light' }
const DARK_IDS = THEMES.filter((t) => t.mode === 'dark').map((t) => t.id).concat(WALLPAPER.dark)
const LIGHT_IDS = THEMES.filter((t) => t.mode === 'light').map((t) => t.id).concat(WALLPAPER.light)
const wallpaper = ref(null)

const media = window.matchMedia('(prefers-color-scheme: dark)')

function read(key, allowed, fallback) {
  try {
    const v = localStorage.getItem(key)
    if (v && allowed.includes(v)) return v
  } catch {
    // Blocked storage: the default is fine.
  }
  return fallback
}

function write(key, value) {
  try {
    localStorage.setItem(key, value)
  } catch {
    // Not worth surfacing: the choice just will not survive a restart.
  }
}

const preference = ref(read(MODE_KEY, ['system', 'dark', 'light'], 'system'))
const darkTheme = ref(read(DARK_KEY, DARK_IDS, 'dark'))
const lightTheme = ref(read(LIGHT_KEY, LIGHT_IDS, 'light'))
const systemMode = ref(media.matches ? 'dark' : 'light')
const pureBlack = ref(read(BLACK_KEY, ['1', '0'], '0') === '1')
const glass = ref(read(GLASS_KEY, ['1', '0'], '1') === '1')

media.addEventListener('change', (e) => {
  systemMode.value = e.matches ? 'dark' : 'light'
  apply()
})

// Dark or light, once 'system' has been resolved.
const currentMode = computed(() =>
  preference.value === 'system' ? systemMode.value : preference.value
)
// The palette actually on screen.
const currentTheme = computed(() =>
  currentMode.value === 'dark' ? darkTheme.value : lightTheme.value
)

function apply() {
  // The wallpaper's palette before (or without) the phone's colours: the
  // first of that side's own, until they come.
  let id = currentTheme.value
  if (!wallpaper.value && (id === WALLPAPER.dark || id === WALLPAPER.light)) id = currentMode.value === 'dark' ? 'dark' : 'light'
  document.documentElement.setAttribute('data-theme', `dannify-${id}`)
  // Light or dark, whichever palette: what light-mode styling keys on, so a
  // second light palette (Sand) is not left wearing dark-mode colours.
  document.documentElement.setAttribute('data-mode', currentMode.value)
  document.documentElement.style.colorScheme = currentMode.value
  document.documentElement.toggleAttribute('data-black', pureBlack.value && currentMode.value === 'dark')
  document.documentElement.setAttribute('data-glass', glass.value ? 'on' : 'off')
  // The native frame follows, so the title bar and the page never disagree.
  desktop.setTheme(currentMode.value)
}

function setPreference(value) {
  if (!['system', 'dark', 'light'].includes(value)) return
  preference.value = value
  write(MODE_KEY, value)
  apply()
}

/** Pick a palette. Also switches mode to match, so choosing a light theme
 *  from a dark one does what the user obviously meant. */
function setTheme(id) {
  const theme = THEMES.find((t) => t.id === id)
  if (!theme) return
  if (theme.mode === 'dark') {
    darkTheme.value = id
    write(DARK_KEY, id)
  } else {
    lightTheme.value = id
    write(LIGHT_KEY, id)
  }
  if (preference.value !== 'system' || systemMode.value !== theme.mode) {
    setPreference(theme.mode)
  } else {
    apply()
  }
}

const hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)).join(' ')

/** Android's wallpaper colours ({accent1, accent2, neutral1, neutral2}, each
 *  tone 0..1000 as #rrggbb) as a dark and a light palette of their own. */
export function useWallpaper(colours) {
  if (!colours || !colours.accent1 || !colours.neutral1 || !colours.neutral2) return
  const a = colours.accent1
  const n = colours.neutral1
  const v = colours.neutral2
  const css = `
[data-theme='dannify-${WALLPAPER.dark}'] {
  color-scheme: dark;
  --c-app: ${hex(n['1000'])}; --c-panel: ${hex(n['900'])}; --c-raised: ${hex(v['800'])}; --c-elev: ${hex(v['700'])};
  --c-fg: ${hex(n['50'])}; --c-tint: 255 255 255;
  --c-accent: ${hex(a['200'])}; --c-accent-hover: ${hex(a['100'])}; --c-accent-fg: ${hex(a['800'])};
  --c-danger: 242 109 109; --c-warn: 245 184 61;
  --shadow-pop: 0 14px 44px rgb(0 0 0 / 0.55), 0 2px 10px rgb(0 0 0 / 0.35);
  --shadow-card: 0 8px 26px rgb(0 0 0 / 0.4);
  --scroll-thumb: rgb(255 255 255 / 0.17); --scroll-thumb-hover: rgb(255 255 255 / 0.32);
}
[data-theme='dannify-${WALLPAPER.light}'] {
  color-scheme: light;
  --c-app: ${hex(v['100'])}; --c-panel: ${hex(n['10'])}; --c-raised: ${hex(v['50'])}; --c-elev: ${hex(n['0'])};
  --c-fg: ${hex(n['900'])}; --c-tint: 0 0 0;
  --c-accent: ${hex(a['600'])}; --c-accent-hover: ${hex(a['700'])}; --c-accent-fg: ${hex(a['0'])};
  --c-danger: 220 76 76; --c-warn: 200 138 18;
  --shadow-pop: 0 14px 44px rgb(15 20 30 / 0.16), 0 2px 8px rgb(15 20 30 / 0.08);
  --shadow-card: 0 8px 26px rgb(15 20 30 / 0.12);
  --scroll-thumb: rgb(0 0 0 / 0.2); --scroll-thumb-hover: rgb(0 0 0 / 0.36);
}`
  let tag = document.getElementById('dn-wallpaper')
  if (!tag) {
    tag = document.createElement('style')
    tag.id = 'dn-wallpaper'
    document.head.appendChild(tag)
  }
  tag.textContent = css
  if (!wallpaper.value) {
    // First in each side's row, where the phone's own colours belong.
    THEMES.unshift({ id: WALLPAPER.dark, mode: 'dark', name: 'theme.wallpaper', bg: n['900'], accent: a['200'] })
    const firstLight = THEMES.findIndex((t) => t.mode === 'light')
    THEMES.splice(firstLight, 0, { id: WALLPAPER.light, mode: 'light', name: 'theme.wallpaper', bg: n['10'], accent: a['600'] })
  }
  wallpaper.value = colours
  apply()
}

function setPureBlack(on) {
  pureBlack.value = !!on
  write(BLACK_KEY, on ? '1' : '0')
  apply()
}

function setGlass(on) {
  glass.value = !!on
  write(GLASS_KEY, on ? '1' : '0')
  apply()
}

function toggleTheme() {
  setPreference(currentMode.value === 'dark' ? 'light' : 'dark')
}

apply()

// On a phone, its wallpaper's colours are asked for once.
if (desktop.isAndroid && desktop.wallpaperColours) desktop.wallpaperColours().then(useWallpaper)

export function useTheme() {
  return {
    preference,
    currentMode,
    currentTheme,
    darkTheme,
    lightTheme,
    themes: THEMES,
    setPreference,
    setTheme,
    toggleTheme,
    pureBlack,
    setPureBlack,
    glass,
    setGlass,
  }
}
