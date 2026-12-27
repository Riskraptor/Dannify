<template>
  <!-- A private conversation with one person in the room, apart from the room's
       chat and looking unlike it. Words only, on this device in memory, ended
       with the room. What it says of itself is what is true: nobody else in the
       room sees it. It does not claim more: the relay carries it. -->
  <section v-if="c" class="rv" :aria-label="t('rooms.privateWith', { name: c.name })">
    <header class="rv-head">
      <button class="rv-back press" type="button" :aria-label="t('rooms.privateBack')" :title="t('rooms.privateBack')" @click="room.privateOpen = ''">
        <Icon icon="ph:arrow-left-bold" class="h-4 w-4 rp-flip" />
      </button>
      <span class="rv-face room-ring" :class="`is-${ringOf}`" :style="tint(c.name)" aria-hidden="true">{{ initial(c.name) }}</span>
      <span class="min-w-0 flex-1">
        <span class="rv-title"
          ><Icon icon="ph:lock-simple-fill" class="h-3.5 w-3.5 shrink-0" aria-hidden="true" /><span class="min-w-0 truncate">{{
            t('rooms.privateWith', { name: isolate(c.name) })
          }}</span></span
        >
        <span class="rv-sub">{{ t('rooms.privateOnlyYou', { name: isolate(c.name) }) }}</span>
      </span>
      <RoomRole v-if="member && member.away" kind="away" small />
    </header>

    <div class="rv-scroll">
      <div ref="list" class="rv-list" role="log" :aria-label="t('rooms.privateWith', { name: c.name })" tabindex="0" @scroll.passive="onScroll" @wheel.passive="theirs" @touchstart.passive="theirs" @pointerdown="theirs" @keydown="theirs">
        <p v-if="!c.messages.length" class="rv-empty">
          <Icon icon="ph:lock-simple" class="h-6 w-6" aria-hidden="true" />
          <span>{{ t('rooms.privateEnds') }}</span>
        </p>
        <div ref="items" class="rv-items">
          <div v-for="m in c.messages" :key="m.ref || m.id" class="rv-msg" :class="{ 'is-mine': m.mine, 'is-failed': m.state === 'failed' }">
            <div class="rv-bubble" dir="auto" :title="clock(m.local)">{{ m.text }}</div>
            <span v-if="m.state === 'sending'" class="rv-state">{{ t('rooms.sending') }}</span>
            <span v-else-if="m.state === 'failed'" class="rv-state is-bad" role="status">
              <Icon icon="ph:warning-circle" class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span class="min-w-0">{{ t(m.reason || 'rooms.privateNotSent', { name: isolate(c.name) }) }}</span>
              <button v-if="!c.gone && !why" class="rv-again press" type="button" @click="again(m)">{{ t('rooms.tryAgain') }}</button>
            </span>
            <span v-else-if="m.ref && m.ref === newestMine" class="rv-state">{{ t(m.state === 'delivered' ? 'rooms.privateDelivered' : 'rooms.privateSent') }}</span>
          </div>
        </div>
      </div>
      <button v-if="fresh" class="rv-pill press" type="button" @click="toEnd(true)">
        <Icon icon="ph:arrow-down-bold" class="h-3.5 w-3.5" aria-hidden="true" />{{ t('rooms.newBelow', { count: fresh }) }}
      </button>
    </div>

    <p v-if="c.gone" class="rv-note" role="status">
      <Icon icon="ph:user-minus" class="h-4 w-4 shrink-0" aria-hidden="true" /><span class="min-w-0">{{ t('rooms.privateLeft', { name: isolate(c.name) }) }}</span>
    </p>
    <p v-else-if="why" class="rv-note" role="status">
      <Icon icon="ph:info" class="h-4 w-4 shrink-0" aria-hidden="true" /><span class="min-w-0">{{ t(why, { name: isolate(c.name) }) }}</span>
    </p>
    <form v-if="!c.gone" class="rv-say" @submit.prevent="send">
      <textarea
        ref="box"
        v-model="c.draft"
        class="rv-input"
        rows="1"
        :maxlength="eng.MAX_SAY"
        enterkeyhint="send"
        autocomplete="off"
        dir="auto"
        :disabled="!!why && !PASSING.includes(why)"
        :placeholder="t('rooms.privatePlaceholder', { name: c.name })"
        :aria-label="t('rooms.privatePlaceholder', { name: c.name })"
        @input="grow"
        @keydown="onKey"
      />
      <!-- Pressed without taking the focus: a phone's keyboard stays up for
           the next message, as in the room's chat. -->
      <button class="rv-send press" type="submit" :class="{ 'is-ready': ready }" :disabled="!ready" :aria-label="t('rooms.send')" :title="t('rooms.send')" @mousedown.prevent>
        <Icon icon="ph:paper-plane-right-fill" class="h-5 w-5" />
      </button>
    </form>
  </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n, currentLocale } from '/src/i18n'
import { room, roleOf, privateRefusal } from '/src/model/room/state'
import * as eng from '/src/model/room/engine'
import { initial, isolate, timeOf, tint } from '/src/model/room/chat'
import { follower } from '/src/model/room/scroll'
import { desktop } from '/src/desktop/bridge'
import RoomRole from './RoomRole.vue'

const { t } = useI18n()
// Why it cannot go, for a moment only (reconnecting, the other person's line
// back soon): the box stays open to write in, and a phone's keyboard with it
// (disabled, it dropped the keyboard at every blip of the network).
const PASSING = ['rooms.privateWait', 'rooms.privateAway']
const list = ref(null)
const items = ref(null)
const box = ref(null)
const fresh = ref(0)
const followed = follower()

const c = computed(() => room.privates[room.privateOpen] || null)
const member = computed(() => (c.value ? room.members.find((m) => m.id === c.value.id) : null))
const ringOf = computed(() => (!member.value || member.value.away ? 'away' : roleOf(c.value.id) || 'member'))
const why = computed(() => (c.value && !c.value.gone ? privateRefusal(c.value.id) : ''))
// Sent or delivered is said under the newest of this person's own, not all.
const newestMine = computed(() => {
  const list = c.value ? c.value.messages : []
  for (let i = list.length - 1; i >= 0; i -= 1) if (list[i].mine) return list[i].ref
  return ''
})
const ready = computed(() => !!(c.value && c.value.draft.trim()) && !why.value)

const clock = (local) => timeOf(local, currentLocale.value)
function reduced() {
  try {
    return matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}

function theirs(e) {
  // The scrollbar, or a key that scrolls: the person's own move.
  if (!e || e.type !== 'keydown' || ['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '].includes(e.key)) followed.theirs()
}
function onScroll() {
  const el = list.value
  if (el && followed.moved(el)) fresh.value = 0
}
function toEnd(smooth = false) {
  nextTick(() => {
    const el = list.value
    if (!el) return
    const glide = smooth && !reduced()
    followed.ours(glide ? 700 : 80)
    el.scrollTo({ top: el.scrollHeight, behavior: glide ? 'smooth' : 'auto' })
    fresh.value = 0
  })
}
let resizes = null
function keepAtEnd() {
  const el = list.value
  if (el && followed.atEnd) {
    followed.ours(80)
    el.scrollTop = el.scrollHeight
  }
}
// New here: to the end if it stands there or it is this person's own; else the
// place holds and a pill says what is below.
watch(
  () => (c.value && c.value.messages.length ? c.value.messages[c.value.messages.length - 1].ref || c.value.messages[c.value.messages.length - 1].id : ''),
  (now, was) => {
    if (!now || now === was || !c.value) return
    const newest = c.value.messages[c.value.messages.length - 1]
    if (followed.atEnd || newest.mine) toEnd()
    else fresh.value += 1
  }
)

function grow() {
  const el = box.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 132)}px`
}
function send() {
  if (!ready.value) return
  if (eng.sayPrivately(c.value.id, c.value.draft)) {
    c.value.draft = ''
    nextTick(grow)
  }
}
function again(m) {
  eng.sendPrivateAgain(c.value.id, m.ref)
}
function onKey(e) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
    e.preventDefault()
    send()
  }
}
// Escape: back to the room's chat.
function closePopover() {
  room.privateOpen = ''
  return true
}
defineExpose({ closePopover })
onMounted(() => {
  toEnd()
  nextTick(() => {
    grow()
    // Not on a phone, where the keyboard would cover what they came to read
    // (a notification opens this): the box is a tap away.
    if (!desktop.isAndroid) box.value?.focus({ preventScroll: true })
  })
  if (typeof ResizeObserver !== 'undefined') {
    resizes = new ResizeObserver(keepAtEnd)
    if (list.value) resizes.observe(list.value)
    if (items.value) resizes.observe(items.value)
  }
})
onBeforeUnmount(() => resizes && resizes.disconnect())
</script>

<style scoped>
.rv {
  position: relative;
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  border-radius: 14px;
  background: rgb(var(--c-accent) / 0.06);
  box-shadow: inset 0 0 0 1.5px rgb(var(--c-accent) / 0.35);
}
.rv-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-bottom: 1px solid rgb(var(--c-accent) / 0.25);
}
.rv-back {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 50%;
}
.rv-back:hover {
  background: rgb(var(--c-tint) / 0.1);
}
.rv-face {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 30px;
  height: 30px;
  margin: 3px;
  border-radius: 50%;
  color: #fff;
  font-size: 13px;
  font-weight: 800;
}
.rv-title {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 14px;
  font-weight: 750;
}
.rv-sub {
  display: block;
  color: rgb(var(--c-fg) / 0.65);
  font-size: 12px;
  line-height: 1.3;
}
/* Gives way first when the window is short (a phone with its keyboard up): at
   160 it put the box being typed in below the keyboard. */
.rv-scroll {
  position: relative;
  display: flex;
  min-height: min(160px, 12vh);
  flex: 1;
  flex-direction: column;
}
.rv-list {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  overflow-x: hidden;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 8px 10px;
  outline: none;
}
.rv-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  margin: auto;
  max-width: 280px;
  color: rgb(var(--c-fg) / 0.65);
  font-size: 13px;
  line-height: 1.45;
  text-align: center;
}
.rv-items {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.rv-msg {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  max-width: 88%;
  /* Far from the screen: neither laid out nor painted, as in the room's chat. */
  content-visibility: auto;
  contain-intrinsic-size: auto 42px;
}
.rv-msg.is-mine {
  align-self: flex-end;
  align-items: flex-end;
}
.rv-bubble {
  padding: 8px 13px;
  border-radius: 18px;
  background: rgb(var(--c-tint) / 0.1);
  font-size: 14.5px;
  line-height: 1.38;
  overflow-wrap: anywhere;
  unicode-bidi: plaintext;
  white-space: pre-wrap;
  user-select: text;
  -webkit-user-select: text;
}
.is-mine .rv-bubble {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}
.is-failed .rv-bubble {
  opacity: 0.6;
}
.rv-state {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 2px;
  padding: 0 4px;
  color: rgb(var(--c-fg) / 0.6);
  font-size: 11.5px;
  font-weight: 600;
}
.rv-state.is-bad {
  flex-wrap: wrap;
  color: rgb(var(--c-fg) / 0.85);
}
.rv-again {
  padding: 1px 8px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.12);
  font-weight: 700;
}
.rv-pill {
  position: absolute;
  left: 50%;
  bottom: 10px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  transform: translateX(-50%);
  border-radius: 999px;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
  font-size: 12.5px;
  font-weight: 700;
  white-space: nowrap;
  box-shadow: 0 6px 18px rgb(0 0 0 / 0.3);
}
.rv-note {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin: 0 10px 8px;
  padding: 7px 10px;
  border-radius: 10px;
  background: rgb(var(--c-tint) / 0.08);
  font-size: 13px;
  line-height: 1.4;
}
.rv-say {
  display: flex;
  align-items: flex-end;
  gap: 6px;
  padding: 6px 8px 8px;
}
.rv-input {
  min-width: 0;
  flex: 1;
  max-height: 132px;
  padding: 9px 13px;
  border: 1px solid rgb(var(--c-accent) / 0.4);
  border-radius: 18px;
  background: rgb(var(--c-elev));
  color: rgb(var(--c-fg));
  font-size: 15px;
  line-height: 1.35;
  resize: none;
  outline: none;
}
.rv-input:focus-visible {
  border-color: rgb(var(--c-accent));
}
.rv-input:disabled {
  opacity: 0.55;
}
.rv-send {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 50%;
  color: rgb(var(--c-fg) / 0.35);
}
.rv-send.is-ready {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}
</style>
