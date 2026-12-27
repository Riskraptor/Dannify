import { computed, reactive, ref, shallowRef } from 'vue'
import { isOff } from '/src/model/control'

// Your devices: one person's copies of Dannify seeing each other, choosing
// where music plays and moving it between them, as the rest of the app sees
// it. Small on purpose: what talks to the backend and drives the player is
// ./engine.js, and how the player looks while another device plays is
// ./view.js (docs/superpowers/plans/2026-10-28-device-control.md).

// Whether the relay offered device control the last time it was asked:
// the button shows from the start, without waiting on the line, which can
// take a minute to come up while the relay wakes (engine.js keeps it).
export const OFFERED_KEY = 'dn.devicesOffered'
function offeredBefore() {
  try {
    return localStorage.getItem(OFFERED_KEY) === '1'
  } catch {
    return false
  }
}

export const devices = reactive({
  // Device control can be used now: the line is up, to a relay that offers it.
  on: false,
  // The relay offers it (this run, or the last): the button stays while the
  // line comes back. Only a relay without it takes the button away.
  offered: offeredBefore(),
  paired: false,
  // 'down' (no line), 'old' (a relay without device control) or 'up'.
  line: 'down',
  joined: false,
  // This device: { d, name, plat, ver }.
  me: null,
  // The others: { d, name, plat, last (s), online, ver, caps, ready, room,
  // state }. state is the last a device said of its player: { s, tr, pl,
  // pos, rate, vol, mu, sh, rp, q, at }, at when it came here (ms).
  list: [],
  // The device this one controls: what is pressed here plays there. '' for
  // this one.
  target: '',
  // The device music is on its way to.
  moving: '',
  // Getting back in touch: in a household, and the line or the route not up.
  linking: false,
  // Another device removed this one: its name, '' when none did. Cleared when
  // this device is added to a household again.
  removedBy: '',
  removed: false,
  // The last thing to say about it: { key (devices.note.*), name, at }.
  note: null,
  // A pairing under way (Backend/dannify/devices.py _pair_view).
  pair: null,
  // What the relay refused, if it did ('route-full').
  error: '',
})

// The picker (beside the button it opened from, or a sheet from the bottom
// without one), and the pairing dialog ({ mode: 'door' | 'join', code }).
export const pickerOpen = ref(false)
export const pickerAnchor = shallowRef(null)
export const pairing = ref(null)

/** The devices button: a relay that offers device control, and the owner
 *  has not switched it off. */
export const shownOn = computed(() => devices.offered && !isOff('devices'))

export function deviceOf(d) {
  return (d && devices.list.find((x) => x.d === d)) || null
}

/** The device this one controls, while it does. */
export const targetDevice = computed(() => deviceOf(devices.target))

let loading = null
export function engine() {
  if (!loading) loading = import('./engine.js')
  return loading
}

/** At start: device control listens for the household (App.vue). */
export function startDevices() {
  return engine().then((m) => m.start())
}

export function openPicker(anchor = null) {
  pickerAnchor.value = anchor && typeof anchor.getBoundingClientRect === 'function' ? anchor : null
  pickerOpen.value = true
}

/** The pairing dialog: 'door' shows a code for a new device, 'join' takes
 *  one (from a pair link, *code*). */
export function openPair(mode = 'door', code = '') {
  pickerOpen.value = false
  pairing.value = { mode: mode === 'join' ? 'join' : 'door', code: typeof code === 'string' ? code : '' }
}
