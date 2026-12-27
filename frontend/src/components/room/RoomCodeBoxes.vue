<template>
  <!-- Six boxes for a room's code. One real text box lies over them (so a
       phone's keyboard, its suggestions, a text message's code and pasting
       all work as in any field), and every box is pressed for itself: the
       letter in it is picked, and what is typed takes its place. -->
  <div class="cb" :class="{ 'is-focus': focused, 'is-bad': !!error && !said }">
    <div ref="row" class="cb-row" dir="ltr" @pointerdown="onPointerDown">
      <span
        v-for="i in 6"
        :key="i"
        class="cb-box"
        :class="{
          'is-full': !!shown[i - 1],
          'is-on': focused && active === i - 1,
          'is-picked': focused && picked && active === i - 1,
        }"
        aria-hidden="true"
      >
        <span class="cb-char">{{ shown[i - 1] || '' }}</span>
        <span
          v-if="focused && active === i - 1 && !picked"
          class="cb-caret"
          :class="{ 'is-before': selStart < shown.length, 'is-end': selStart >= 6 }"
        />
      </span>
      <input
        :id="inputId"
        ref="input"
        class="cb-input"
        type="text"
        inputmode="text"
        autocomplete="one-time-code"
        autocapitalize="characters"
        autocorrect="off"
        spellcheck="false"
        enterkeyhint="go"
        :disabled="disabled"
        :aria-label="t('rooms.codeBoxes')"
        :aria-describedby="hintId"
        :aria-invalid="error ? 'true' : 'false'"
        @beforeinput="onBeforeInput"
        @input="onInput"
        @paste="onPaste"
        @keydown="onKeyDown"
        @compositionstart="composing = true"
        @compositionend="onCompositionEnd"
        @focus="onFocus"
        @blur="focused = false"
        @select="readSelection"
        @click="onClick"
        @keyup="readSelection"
      />
    </div>
    <p :id="hintId" class="cb-hint" :class="{ 'is-bad': !!error && !said, 'is-note': !!said }" role="status" aria-live="polite">
      <template v-if="said"><Icon icon="ph:info-fill" class="h-4 w-4 shrink-0" />{{ said }}</template>
      <template v-else-if="error"><Icon icon="ph:warning-circle-fill" class="h-4 w-4 shrink-0" />{{ error }}</template>
    </p>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { codeLetters, findCode, hasStrangers, CODE_LEN } from '/src/model/room/code'
import { readText } from '/src/model/clipboard'
import { isApp } from '/src/desktop/bridge'

const props = defineProps({
  modelValue: { type: String, default: '' },
  disabled: { type: Boolean, default: false },
  // Said under the boxes when something went wrong (a code the relay did
  // not know, an invite that ended): shown until the code changes.
  error: { type: String, default: '' },
})
// 'complete': six there, typed or pasted, ready to join with. 'invite': a
// whole invite was pasted ({ code, ends, link }).
const emit = defineEmits(['update:modelValue', 'complete', 'invite'])
const { t } = useI18n()

const inputId = `cb-${Math.random().toString(36).slice(2, 9)}`
const hintId = `${inputId}-hint`
const input = ref(null)
const row = ref(null)
const code = ref(codeLetters(props.modelValue).slice(0, CODE_LEN))
const focused = ref(false)
const composing = ref(false)
// The raw text while a phone's keyboard is still composing a word, shown in
// the boxes but not yet written back.
const draft = ref('')
const selStart = ref(code.value.length)
const selEnd = ref(code.value.length)
// A word of our own under the boxes (a letter no code has, nothing to paste).
const said = ref('')

const shown = computed(() => (composing.value && draft.value ? draft.value : code.value))
const picked = computed(() => selEnd.value - selStart.value === 1)
const active = computed(() => Math.min(selStart.value, CODE_LEN - 1))

watch(
  () => props.modelValue,
  (v) => {
    const clean = codeLetters(v).slice(0, CODE_LEN)
    if (clean !== code.value) set(clean, clean.length)
  }
)
// The field's text is written here only, never by the template: a value
// bound there is put back on every redraw, and a phone's keyboard composing
// a word in the field had it taken from under it.
onMounted(() => {
  if (input.value) input.value.value = code.value
})

let edits = 0
function set(next, caret = next.length, pick = false) {
  edits += 1
  const changed = next !== code.value
  code.value = next
  const el = input.value
  if (el && el.value !== next) el.value = next
  place(caret, pick)
  if (changed) {
    said.value = ''
    emit('update:modelValue', next)
  }
}

// The caret at *at*, or the letter there picked (typing replaces it).
function place(at, pick = false) {
  const n = code.value.length
  const start = Math.max(0, Math.min(at, n))
  const end = pick && start < n ? start + 1 : start
  selStart.value = start
  selEnd.value = end
  const el = input.value
  if (el && document.activeElement === el) {
    try {
      el.setSelectionRange(start, end)
    } catch {
      // not a text field this moment
    }
  }
}

function readSelection() {
  const el = input.value
  if (!el || composing.value) return
  selStart.value = el.selectionStart ?? code.value.length
  selEnd.value = el.selectionEnd ?? selStart.value
}

// Which box is under the pointer: pressing it picks it.
let pressedBox = -1
function boxAt(x) {
  const boxes = row.value ? [...row.value.querySelectorAll('.cb-box')] : []
  for (let i = 0; i < boxes.length; i += 1) {
    const r = boxes[i].getBoundingClientRect()
    const next = boxes[i + 1] && boxes[i + 1].getBoundingClientRect()
    if (x < (next ? (r.right + next.left) / 2 : Infinity)) return i
  }
  return boxes.length - 1
}
function onPointerDown(e) {
  if (props.disabled) return
  pressedBox = boxAt(e.clientX)
}
function onClick() {
  if (pressedBox < 0) return readSelection()
  const i = pressedBox
  pressedBox = -1
  const pickBox = () => (i < code.value.length ? place(i, true) : place(code.value.length))
  pickBox()
  // Some keyboards move the caret once more after the press: put it back,
  // unless something was typed meanwhile.
  const seq = edits
  setTimeout(() => {
    const el = input.value
    if (seq !== edits || !el || document.activeElement !== el) return
    if (el.selectionStart !== selStart.value || el.selectionEnd !== selEnd.value) pickBox()
  }, 60)
}
function onFocus() {
  focused.value = true
  // Come to with the keyboard: at the first empty box (or the end).
  if (pressedBox < 0) nextTick(() => place(code.value.length))
  keepInSight()
}

// A phone's keyboard takes the bottom half of the screen, and the boxes were
// left half under it: once it is up (the page is made shorter for it), they
// come to the middle of what is left, with Join just below.
function keepInSight() {
  if (typeof window === 'undefined' || !window.matchMedia || !window.matchMedia('(pointer: coarse)').matches) return
  const bring = () => {
    if (document.activeElement !== input.value || !row.value) return
    row.value.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }
  window.addEventListener('resize', bring, { once: true })
  setTimeout(() => {
    window.removeEventListener('resize', bring)
    bring()
  }, 450)
}

function caretAfterInsert(at, n) {
  // Typing over a code goes box by box: the next letter is picked.
  if (at < n) place(at, true)
  else place(at)
}

// One letter typed, or a whole text arriving at once (a paste, the phone's
// clipboard, a text message's code): taken here, before the field changes.
function onBeforeInput(e) {
  const type = e.inputType || ''
  if (composing.value || !e.cancelable) return
  if (type === 'insertText' || type === 'insertReplacementText' || type === 'insertFromPaste' || type === 'insertFromDrop') {
    const data = e.data ?? (e.dataTransfer && e.dataTransfer.getData('text/plain')) ?? ''
    e.preventDefault()
    if (String(data).length > 1) take(String(data))
    else typeOne(String(data))
  }
}

function typeOne(ch) {
  const letter = codeLetters(ch)
  if (!letter) {
    if (ch && hasStrangers(ch)) said.value = t('rooms.codeNoSuch')
    return
  }
  const el = input.value
  let start = el ? el.selectionStart ?? selStart.value : selStart.value
  let end = el ? el.selectionEnd ?? selEnd.value : selEnd.value
  const now = code.value
  // Six there and the caret after the last: the last box is the one shown
  // as ready, so it is the one that changes.
  if (now.length >= CODE_LEN && start >= CODE_LEN) {
    start = CODE_LEN - 1
    end = CODE_LEN
  }
  let next
  if (end > start) next = now.slice(0, start) + letter + now.slice(end)
  else if (start < now.length && now.length >= CODE_LEN) next = now.slice(0, start) + letter + now.slice(start + 1)
  else next = now.slice(0, start) + letter + now.slice(start)
  next = next.slice(0, CODE_LEN)
  set(next, start + 1)
  caretAfterInsert(start + 1, next.length)
  if (next.length === CODE_LEN) emit('complete', next)
}

/** Text from anywhere (pasted, dropped, read from the clipboard): its code
 *  fills the boxes; a few letters go where the caret is; anything else
 *  leaves the boxes as they were and says so. */
function take(text) {
  const found = findCode(text)
  if (found) {
    set(found.code)
    if (found.link || found.ends) emit('invite', found)
    emit('complete', found.code)
    return true
  }
  const letters = codeLetters(text)
  const plain = String(text).replace(/[\s-]/g, '')
  if (letters && letters.length === plain.length) {
    const start = selStart.value
    const end = selEnd.value
    const next = (code.value.slice(0, start) + letters + code.value.slice(end)).slice(0, CODE_LEN)
    set(next, Math.min(start + letters.length, next.length))
    if (next.length === CODE_LEN) emit('complete', next)
    return true
  }
  said.value = String(text || '').trim() ? t('rooms.noCodeCopied') : t('rooms.pasteNothing')
  return false
}

function onPaste(e) {
  const text = e.clipboardData ? e.clipboardData.getData('text/plain') || e.clipboardData.getData('text') : ''
  e.preventDefault()
  if (text) take(text)
  else paste()
}

// What could not be stopped before it happened (a phone's keyboard, a code
// filled in by the system): put right after.
function onInput(e) {
  const el = e.target
  const raw = el.value
  if (composing.value) {
    draft.value = codeLetters(raw).slice(0, CODE_LEN)
    return
  }
  // More than a letter at once, with nothing said before (the app's own
  // "Paste" in its menu, a code filled in by the system): taken as a paste,
  // from what was added alone.
  const data = typeof e.data === 'string' ? e.data : ''
  const added = data.length > 1 ? data : addedTo(code.value, raw)
  if (added.length > 1) {
    el.value = code.value
    try {
      el.setSelectionRange(selStart.value, selEnd.value)
    } catch {
      // not a text field this moment
    }
    take(added)
    return
  }
  settle(raw, el.selectionStart ?? raw.length, e.inputType || '')
}

// What *after* has that *before* did not, between what they share at
// either end.
function addedTo(before, after) {
  let a = 0
  while (a < before.length && a < after.length && before[a] === after[a]) a += 1
  let b = 0
  while (b < before.length - a && b < after.length - a && before[before.length - 1 - b] === after[after.length - 1 - b]) b += 1
  return after.slice(a, after.length - b)
}

function onCompositionEnd(e) {
  composing.value = false
  draft.value = ''
  const el = e.target
  settle(el.value, el.selectionStart ?? el.value.length, 'insertText')
}

function settle(raw, caret, type) {
  if (raw === code.value) return readSelection()
  let text = raw
  // Typed into six with nothing picked: the letter after the caret gives way.
  if (raw.length > CODE_LEN) text = raw.slice(0, caret) + raw.slice(caret + 1)
  const before = codeLetters(text.slice(0, caret)).length
  const next = codeLetters(text).slice(0, CODE_LEN)
  if (hasStrangers(raw) && next.length < raw.replace(/[\s-]/g, '').length) said.value = t('rooms.codeNoSuch')
  set(next, before)
  if (type.startsWith('insert')) {
    caretAfterInsert(Math.min(before, next.length), next.length)
    if (next.length === CODE_LEN) emit('complete', next)
  }
}

function onKeyDown(e) {
  if (e.isComposing || composing.value) return
  const n = code.value.length
  const plainKey = !(e.shiftKey || e.altKey || e.ctrlKey || e.metaKey)
  if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && plainKey) {
    e.preventDefault()
    const p = Math.min(selStart.value, n)
    const to = e.key === 'ArrowLeft' ? Math.max(0, p - 1) : Math.min(n, p + 1)
    if (to < n) place(to, true)
    else place(n)
  } else if ((e.key === 'Home' || e.key === 'End') && plainKey) {
    e.preventDefault()
    if (e.key === 'Home' && n) place(0, true)
    else place(n)
  } else if (e.key === 'Backspace' && plainKey && !picked.value && selStart.value === selEnd.value && selStart.value > 0) {
    // The letter before the caret goes, and its box is where the next one
    // is typed.
    e.preventDefault()
    const at = Math.min(selStart.value, n)
    set(code.value.slice(0, at - 1) + code.value.slice(at), at - 1)
  } else if (e.key === 'Backspace' && plainKey && picked.value) {
    // A picked letter goes; the caret stays in its box.
    e.preventDefault()
    const at = selStart.value
    set(code.value.slice(0, at) + code.value.slice(at + 1), at)
  } else if (e.key === 'Delete' && plainKey && picked.value) {
    e.preventDefault()
    const at = selStart.value
    const next = code.value.slice(0, at) + code.value.slice(at + 1)
    set(next, at, at < next.length)
  } else if (e.key === 'Enter') {
    e.preventDefault()
    if (n === CODE_LEN) emit('complete', code.value)
  }
}

const within = (p, ms) => Promise.race([p, new Promise((r) => setTimeout(() => r(''), ms))])

// The clipboard, read by the app where the browser's own reading is not
// allowed (the desktop app: Windows' clipboard, through Python; the Android
// app: Android's), tried again once if it was busy a moment; in a browser,
// by the browser, which may refuse. { text, refused }.
async function readClipboard() {
  if (isApp) {
    for (const wait of [0, 180]) {
      if (wait) await new Promise((r) => setTimeout(r, wait))
      try {
        const text = String((await within(readText(), 2500)) || '')
        if (text) return { text, refused: false }
      } catch {
        // busy, or not there: once more
      }
    }
    return { text: '', refused: false }
  }
  const clip = typeof navigator !== 'undefined' && navigator.clipboard
  if (!clip || !clip.readText || !window.isSecureContext) return { text: '', refused: true }
  try {
    return { text: String((await within(clip.readText(), 4000)) || ''), refused: false }
  } catch {
    return { text: '', refused: true }
  }
}

/** The "Paste" button: what was copied, into the boxes. */
async function paste() {
  if (props.disabled) return false
  const { text, refused } = await readClipboard()
  focus()
  if (!text.trim()) {
    said.value = refused ? t('rooms.pasteRefused') : t('rooms.pasteNothing')
    return false
  }
  return take(text)
}

function focus() {
  const el = input.value
  if (!el) return
  el.focus({ preventScroll: true })
  focused.value = true
  place(code.value.length)
}

/** Say something under the boxes (cleared once the code changes). */
function tell(words) {
  said.value = words || ''
}

defineExpose({ paste, focus, tell, take })
</script>

<style scoped>
.cb {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.cb-row {
  position: relative;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr)) 10px repeat(3, minmax(0, 1fr));
  gap: 8px;
  cursor: text;
}
.cb-box {
  position: relative;
  display: grid;
  place-items: center;
  height: 56px;
  min-width: 0;
  border-radius: 14px;
  border: 1.5px solid rgb(var(--c-tint) / 0.16);
  background: rgb(var(--c-panel));
  color: rgb(var(--c-fg));
  font-family: ui-monospace, 'SF Mono', 'Cascadia Mono', Consolas, monospace;
  font-size: 24px;
  font-weight: 800;
  transition:
    border-color 0.15s,
    box-shadow 0.15s,
    background-color 0.15s;
}
/* The gap between the two halves of the code. */
.cb-box:nth-child(4) {
  grid-column: 5;
}
.cb-box.is-full {
  border-color: rgb(var(--c-tint) / 0.32);
}
.cb-box.is-on {
  border-color: rgb(var(--c-accent));
  box-shadow: 0 0 0 3px rgb(var(--c-accent) / 0.2);
}
.cb-box.is-picked {
  background: rgb(var(--c-accent) / 0.14);
}
.is-bad .cb-box.is-full {
  border-color: rgb(var(--c-danger) / 0.6);
}
.cb-caret {
  position: absolute;
  left: 50%;
  top: 50%;
  width: 2px;
  height: 26px;
  margin: -13px 0 0 -1px;
  border-radius: 1px;
  background: rgb(var(--c-accent));
  animation: cb-blink 1.05s steps(1) infinite;
}
.cb-caret.is-before {
  left: 7px;
}
.cb-caret.is-end {
  left: auto;
  right: 7px;
}
@keyframes cb-blink {
  50% {
    opacity: 0;
  }
}
/* The real text box: over all six, taking the pointer, the keyboard and
   pastes, its own letters and caret unseen (the boxes draw them). */
.cb-input {
  position: absolute;
  inset: 0;
  z-index: 1;
  width: 100%;
  height: 100%;
  margin: 0;
  padding: 0;
  border: 0;
  outline: none;
  background: transparent;
  color: transparent;
  -webkit-text-fill-color: transparent;
  caret-color: transparent;
  font-size: 16px;
  letter-spacing: 0;
  cursor: text;
  user-select: text;
  -webkit-user-select: text;
  -webkit-tap-highlight-color: transparent;
}
.cb-input::selection {
  background: transparent;
  color: transparent;
}
.cb-input:-webkit-autofill {
  -webkit-box-shadow: 0 0 0 60px transparent inset;
  transition: background-color 9999s;
}
.cb-input:disabled {
  cursor: default;
}
.cb-hint {
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 18px;
  font-size: 13px;
  line-height: 1.35;
  color: rgb(var(--c-fg) / 0.6);
}
.cb-hint.is-bad {
  color: rgb(var(--c-danger));
  font-weight: 600;
}
.cb-hint.is-note {
  color: rgb(var(--c-fg) / 0.75);
  font-weight: 600;
}
@media (max-width: 380px) {
  .cb-row {
    gap: 6px;
    grid-template-columns: repeat(3, minmax(0, 1fr)) 4px repeat(3, minmax(0, 1fr));
  }
  .cb-box {
    height: 50px;
    font-size: 21px;
    border-radius: 12px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .cb-caret {
    animation: none;
  }
}
</style>
