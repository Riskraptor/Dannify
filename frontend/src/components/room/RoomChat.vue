<template>
  <!-- What is said in the room: here while in it, and nowhere else. Each
       person's messages together under their face, who came and went in
       between, marks on a message, replies, stickers, and who is typing.
       Always shown as text: nothing anyone writes is drawn as a page. -->
  <section class="rc" @dragover="onDragOver" @dragleave="onDragLeave" @drop="onDrop">
    <div class="rc-scroll">
    <div
      ref="list"
      class="rc-list"
      role="log"
      :aria-label="t('rooms.tabChat')"
      @scroll.passive="onScroll"
      @wheel.passive="followed.theirs()"
      @touchstart.passive="followed.theirs()"
      @pointerdown="onListDown"
      @keydown="onListKey"
    >
      <p v-if="!room.canChat" class="rc-note">{{ t('rooms.chatOld') }}</p>
      <div v-else-if="!said" class="rc-empty">
        <span class="rc-empty-icon" aria-hidden="true"><Icon icon="ph:chats-circle" class="h-8 w-8" /></span>
        <p v-if="alone || writes" class="rc-empty-title">{{ alone ? t('rooms.chatAlone') : t('rooms.chatHello') }}</p>
        <p class="rc-empty-text">{{ t('rooms.chatEmpty') }}</p>
      </div>
      <p v-if="room.chatCut && !skipped" class="rc-line rc-cut" dir="auto">{{ t('rooms.chatOlderGone') }}</p>
      <div ref="items" class="rc-items">
        <!-- Rows in chunks: a chunk far from the screen is skipped whole, and a row
             is drawn again only when something it shows changes. A long chat has
             hundreds, and each new message would otherwise redo them all. -->
        <div v-for="c in chunks" :key="c.key" class="rc-chunk">
        <div
          v-for="(m, j) in c.rows"
          :key="m.id"
          v-memo="rowWatches(m, c.from + j)"
          :data-id="m.id"
          :class="
            m.kind === 'line'
              ? ['rc-line-row', { 'is-new': m.local > openedAt }]
              : [
                  'rc-msg',
                  {
                    'is-mine': m.mine,
                    'is-first': first(c.from + j),
                    'is-last': last(c.from + j),
                    'is-mention': m.mentioned && !m.unsent,
                    'is-open': open === m.id,
                    'is-jumbo': !m.unsent && !m.sticker && onlyEmoji(m.text),
                    'is-sticker': !!m.sticker && !m.unsent,
                    'is-media': !!m.media && !m.unsent,
                    'is-pic': !!m.media && m.media.kind === 'image' && !m.unsent,
                    'is-unsent': m.unsent,
                    'is-new': m.local > openedAt,
                    'is-flash': flash === m.id,
                  },
                ]
          "
        >
          <p v-if="m.kind === 'line'" class="rc-line" dir="auto">
            <Icon :icon="lineIcon(m)" class="h-3.5 w-3.5 shrink-0" aria-hidden="true" /><span class="min-w-0">{{ lineText(m) }}</span>
          </p>
          <template v-else>
            <span v-if="!m.mine && first(c.from + j)" class="rc-face room-ring" :class="`is-${standing(m.from)}`" :style="tint(m.name)" aria-hidden="true">{{ initial(m.name) }}</span>
            <span v-else-if="!m.mine" class="rc-face is-space" aria-hidden="true" />
            <div class="rc-body">
              <span v-if="!m.mine && first(c.from + j)" class="rc-who">
                <span class="rc-name" :style="{ color: nameColor(m.name) }"><bdi>{{ m.name }}</bdi></span>
                <RoomRole v-if="standing(m.from) !== 'gone'" :kind="standing(m.from)" small />
              </span>
              <div class="rc-row">
                <div class="rc-slide" :class="{ 'is-back': swipe.id !== m.id }" :style="swipe.id === m.id ? { transform: `translateX(${swipe.dx}px)` } : null">
                  <span v-if="swipe.id === m.id" class="rc-slide-cue" :class="{ 'is-far': swipe.dx >= SWIPE_FAR }" aria-hidden="true">
                    <Icon icon="ph:arrow-bend-up-left-bold" class="h-4 w-4" />
                  </span>
                  <div
                    class="rc-bubble"
                    tabindex="0"
                    :title="clock(m.local)"
                    :aria-label="spoken(m)"
                    @click="toggle(m.id)"
                    @keydown.enter.prevent="toggle(m.id)"
                    @pointerdown="down(m, $event)"
                    @pointermove="move"
                    @pointerup="up"
                    @pointerleave="leave"
                    @pointercancel="up"
                    @contextmenu="onMenu(m, $event)"
                  >
                    <button v-if="m.re && !m.unsent" class="rc-quote press" type="button" :aria-label="quoteLabel(m)" @click.stop="jumpTo(m.re)">
                      <span class="rc-quote-name" :style="quoteOf(m) ? { color: nameColor(quoteOf(m).name) } : null"><bdi>{{ quoteOf(m) ? (quoteOf(m).mine ? t('rooms.you') : quoteOf(m).name) : t('rooms.earlierMessage') }}</bdi></span>
                      <span v-if="quoteOf(m)" class="rc-quote-text" dir="auto">{{ snippet(quoteOf(m)) }}</span>
                    </button>
                    <span v-if="m.unsent" class="rc-unsent"><Icon icon="ph:prohibit" class="h-4 w-4 shrink-0" aria-hidden="true" />{{ t('rooms.unsentText') }}</span>
                    <button
                      v-else-if="m.media && m.media.kind === 'image'"
                      class="rc-pic"
                      type="button"
                      :style="picStyle(m.media)"
                      :aria-label="altOf(m)"
                      @click.stop="view(m)"
                    >
                      <span v-if="m.media.preview" class="rc-pic-blur" :style="{ backgroundImage: `url(${m.media.preview})` }" aria-hidden="true" />
                      <img
                        v-if="!broken[m.media.id]"
                        :src="m.media.url"
                        :alt="altOf(m)"
                        loading="lazy"
                        decoding="async"
                        :class="{ 'is-in': loaded[m.media.id] }"
                        @load="loaded[m.media.id] = true"
                        @error="broken[m.media.id] = true"
                      />
                      <span v-else class="rc-pic-gone"><Icon icon="ph:image-broken" class="h-5 w-5" />{{ t('rooms.mediaGone') }}</span>
                    </button>
                    <span v-else-if="m.media" class="rc-file">
                      <span class="rc-file-icon" aria-hidden="true"><Icon :icon="fileIcon(m.media.mime, m.media.name)" class="h-6 w-6" /></span>
                      <span class="rc-file-text">
                        <span class="rc-file-name" dir="auto">{{ m.media.name }}</span>
                        <span class="rc-file-size">{{ sizeLabel(m.media.size, currentLocale) }}</span>
                      </span>
                      <button class="rc-file-save press" type="button" :aria-label="t('rooms.save')" :title="t('rooms.save')" @click.stop="saveIt(m.media)">
                        <Icon :icon="saving === m.media.id ? 'ph:spinner-gap' : 'ph:download-simple'" class="h-5 w-5" :class="{ 'animate-spin': saving === m.media.id }" />
                      </button>
                    </span>
                    <RoomSticker v-else-if="m.sticker" :name="m.sticker" class="rc-sticker" />
                    <span v-else class="rc-text" dir="auto"
                      ><template v-for="(p, j) in partsOf(m)" :key="j"
                        ><span v-if="p.at" class="rc-at" :class="{ 'is-me': p.me }" dir="auto">{{ p.text }}</span
                        ><template v-else>{{ p.text }}</template></template
                      ></span
                    >
                    <span v-if="m.media && m.text && !m.unsent" class="rc-text rc-caption" dir="auto">{{ m.text }}</span>
                  </div>
                </div>
                <div v-if="!m.unsent" class="rc-hover">
                  <button v-if="canReply" class="rc-mark-btn press" type="button" :aria-label="t('rooms.reply')" :title="t('rooms.reply')" @click="startReply(m)">
                    <Icon icon="ph:arrow-bend-up-left" class="h-4 w-4" />
                  </button>
                  <button
                    class="rc-mark-btn press"
                    type="button"
                    :aria-label="t('rooms.messageActions')"
                    :title="t('rooms.messageActions')"
                    aria-haspopup="menu"
                    @click="pick(m, $event)"
                  >
                    <Icon :icon="canMark ? 'ph:smiley' : 'ph:dots-three'" class="h-4 w-4" />
                  </button>
                </div>
              </div>
              <div v-if="hasMarks(m) && !m.unsent" class="rc-marks">
                <button
                  v-for="(who, e) in m.marks"
                  :key="e"
                  class="rc-chip press"
                  type="button"
                  :class="{ 'is-on': markedByMe(m, e) }"
                  :aria-pressed="markedByMe(m, e) ? 'true' : 'false'"
                  :title="who.map((p) => p.name).join(', ')"
                  :aria-label="t('rooms.markedBy', { mark: e, names: who.map((p) => p.name).join(', ') })"
                  :disabled="!canMark"
                  @click="markIt(m, e)"
                >
                  <span aria-hidden="true">{{ e }}</span><span class="rc-chip-n">{{ who.length }}</span>
                </button>
              </div>
              <span class="rc-time" :class="{ 'is-shown': open === m.id || m.edited }"
                >{{ open === m.id || !m.edited ? when(m.local) : '' }}<template v-if="m.edited && !m.unsent"
                  >{{ open === m.id ? ' · ' : '' }}{{ t('rooms.edited') }}</template
                ></span
              >
            </div>
          </template>
        </div>
        </div>
        <div v-for="u in room.uploads" :key="u.local" class="rc-msg is-mine is-first is-last is-upload is-media" :class="{ 'is-pic': u.kind === 'image' }">
          <div class="rc-body">
            <div class="rc-row">
              <div class="rc-bubble">
                <span v-if="u.kind === 'image'" class="rc-pic" :style="picStyle(u)">
                  <img :src="u.preview" :alt="u.alt || u.caption || u.name" class="is-in" />
                  <span v-if="!u.failed" class="rc-pic-cover" aria-hidden="true" />
                  <svg v-if="!u.failed" class="rc-ring" viewBox="0 0 36 36" aria-hidden="true">
                    <circle cx="18" cy="18" r="15" class="rc-ring-track" />
                    <circle cx="18" cy="18" r="15" class="rc-ring-fill" :style="{ strokeDashoffset: 94.25 * (1 - u.progress) }" />
                  </svg>
                </span>
                <span v-else class="rc-file">
                  <span class="rc-file-icon" aria-hidden="true"><Icon :icon="fileIcon(u.mime, u.name)" class="h-6 w-6" /></span>
                  <span class="rc-file-text">
                    <span class="rc-file-name" dir="auto">{{ u.name }}</span>
                    <span v-if="!u.failed" class="rc-file-bar"><i :style="{ width: `${Math.round(u.progress * 100)}%` }" /></span>
                  </span>
                </span>
                <span v-if="u.caption" class="rc-text rc-caption" dir="auto">{{ u.caption }}</span>
              </div>
            </div>
            <span v-if="u.failed" class="rc-time is-shown rc-failed" role="status">
              <Icon icon="ph:warning-circle" class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />{{ t(u.failed) }}
              <button class="rc-cancel press" type="button" @click="eng.retryUpload(u.local)">{{ t('rooms.tryAgain') }}</button>
              <button class="rc-cancel press" type="button" @click="eng.dismissUpload(u.local)">{{ t('rooms.dismiss') }}</button>
            </span>
            <span v-else class="rc-time is-shown">
              {{ t('rooms.sending') }}
              <button class="rc-cancel press" type="button" @click="eng.cancelUpload()">{{ t('rooms.cancelSend') }}</button>
            </span>
          </div>
        </div>
      </div>
    </div>

    <transition name="rc-pill">
      <button v-if="fresh" class="rc-pill press" type="button" @click="toEnd(true)">
        <Icon icon="ph:arrow-down-bold" class="h-3.5 w-3.5" />{{ t('rooms.newBelow', { count: fresh }) }}
      </button>
    </transition>
    </div>

    <div class="rc-typing" aria-live="polite" :class="{ 'is-on': !!typingText }">
      <template v-if="typingText">
        <span class="rc-dots" aria-hidden="true"><i /><i /><i /></span>
        <span class="min-w-0 truncate" dir="auto">{{ typingText }}</span>
      </template>
    </div>

    <p v-if="room.holding" class="rc-hold" role="status">
      <Icon icon="ph:hourglass-medium" class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />{{ t('rooms.tooFastHold') }}
    </p>
    <p v-if="room.canChat && !room.chatOn && room.role !== 'host'" class="rc-off">
      <Icon icon="ph:chat-circle-slash" class="h-4 w-4 shrink-0" />{{ t('rooms.chatOff') }}
    </p>
    <p v-else-if="room.canChat && !allowed('chat')" class="rc-off">
      <Icon icon="ph:lock-simple" class="h-4 w-4 shrink-0" />{{ t('rooms.chatNotAllowed') }}
    </p>
    <form v-else-if="room.canChat" class="rc-say" @submit.prevent="send">
      <div v-if="people.length" class="rc-people" role="listbox" :aria-label="t('rooms.mentionPick')">
        <button
          v-for="(p, n) in people"
          :key="p.id"
          class="rc-person"
          type="button"
          role="option"
          :aria-selected="n === peopleAt ? 'true' : 'false'"
          :class="{ 'is-on': n === peopleAt }"
          @mousedown.prevent
          @click="mention(p)"
        >
          <span class="rc-face is-small" :style="tint(p.name)" aria-hidden="true">{{ initial(p.name) }}</span>
          <span class="min-w-0 truncate"><bdi>{{ p.name }}</bdi></span>
          <span v-if="p.host" class="rc-person-sub">{{ t('rooms.host') }}</span>
        </button>
      </div>
      <div v-if="emojiOpen" class="rc-panel">
        <div v-if="canStick" class="rc-tabs" role="tablist">
          <button class="rc-tab press" type="button" role="tab" :aria-selected="panelTab === 'emoji'" :class="{ 'is-on': panelTab === 'emoji' }" @mousedown.prevent @click="panelTab = 'emoji'">
            {{ t('rooms.emoji') }}
          </button>
          <button class="rc-tab press" type="button" role="tab" :aria-selected="panelTab === 'stickers'" :class="{ 'is-on': panelTab === 'stickers' }" @mousedown.prevent @click="panelTab = 'stickers'">
            {{ t('rooms.stickers') }}
          </button>
        </div>
        <div v-if="panelTab === 'stickers' && canStick" class="rc-stickers" role="group" :aria-label="t('rooms.stickers')">
          <button v-for="s in STICKERS" :key="s" class="rc-stick press" type="button" :aria-label="stickerLabel(s, t)" :title="stickerLabel(s, t)" @mousedown.prevent @click="stick(s)">
            <RoomSticker :name="s" still class="rc-stick-art" />
          </button>
        </div>
        <div v-else class="rc-emoji" role="group" :aria-label="t('rooms.emoji')">
          <button v-for="e in QUICK" :key="e" class="rc-emoji-e press" type="button" :aria-label="e" @mousedown.prevent @click="insert(e)">{{ e }}</button>
        </div>
      </div>
      <input ref="pictureInput" class="sr-only" type="file" accept="image/*" tabindex="-1" aria-hidden="true" @change="onPicked" />
      <input ref="fileInput" class="sr-only" type="file" tabindex="-1" aria-hidden="true" @change="onPicked" />
      <!-- What is about to go, with its words: the box below is its caption. -->
      <div v-if="attached" class="rc-tray">
        <img v-if="attached.url" :src="attached.url" class="rc-tray-pic" :alt="attachedAlt || attached.file.name" />
        <span v-else class="rc-file-icon" aria-hidden="true"><Icon :icon="fileIcon(attached.file.type, attached.file.name)" class="h-6 w-6" /></span>
        <span class="rc-tray-body">
          <span class="rc-file-name" dir="auto">{{ attached.file.name }}</span>
          <input
            v-if="attached.url"
            v-model="attachedAlt"
            class="rc-tray-alt"
            type="text"
            maxlength="200"
            dir="auto"
            autocomplete="off"
            :placeholder="t('rooms.describeShort')"
            :aria-label="t('rooms.describePicture')"
          />
        </span>
        <button class="rc-icon-btn is-small press" type="button" :aria-label="t('rooms.removeAttachment')" :title="t('rooms.removeAttachment')" @mousedown.prevent @click="dropAttached">
          <Icon icon="ph:x-bold" class="h-4 w-4" />
        </button>
      </div>
      <div v-if="replyTo || editing" class="rc-context">
        <Icon :icon="editing ? 'ph:pencil-simple' : 'ph:arrow-bend-up-left'" class="rc-context-icon h-4 w-4 shrink-0" aria-hidden="true" />
        <div class="rc-context-body">
          <span class="rc-context-title">
            <template v-if="editing">{{ t('rooms.editing') }}</template>
            <bdi v-else>{{ t('rooms.replyingTo', { name: replyTo.mine ? t('rooms.you') : replyTo.name }) }}</bdi>
          </span>
          <span class="rc-context-text" dir="auto">{{ snippet(editing || replyTo) }}</span>
        </div>
        <button class="rc-icon-btn is-small press" type="button" :aria-label="t('common.cancel')" :title="t('common.cancel')" @mousedown.prevent @click="cancelContext">
          <Icon icon="ph:x-bold" class="h-4 w-4" />
        </button>
      </div>
      <div class="rc-box" :class="{ 'is-near': left <= 40 }">
        <button
          class="rc-icon-btn press"
          type="button"
          :aria-label="canStick ? t('rooms.stickers') : t('rooms.emoji')"
          :title="canStick ? t('rooms.stickers') : t('rooms.emoji')"
          :aria-expanded="emojiOpen ? 'true' : 'false'"
          @mousedown.prevent
          @click="emojiOpen = !emojiOpen"
        >
          <Icon :icon="emojiOpen ? 'ph:smiley-fill' : 'ph:smiley'" class="h-5 w-5" />
        </button>
        <button
          v-if="mediaOk && !editing"
          class="rc-icon-btn press"
          type="button"
          :aria-label="t('rooms.attach')"
          :title="t('rooms.attach')"
          aria-haspopup="menu"
          @mousedown.prevent
          @click="toggleAttach($event)"
        >
          <Icon icon="ph:paperclip" class="h-5 w-5" />
        </button>
        <textarea
          ref="box"
          v-model="draft"
          class="rc-input"
          rows="1"
          :maxlength="eng.MAX_SAY"
          enterkeyhint="send"
          autocomplete="off"
          dir="auto"
          :placeholder="attached ? t('rooms.addCaption') : t('rooms.chatPlaceholder')"
          :aria-label="attached ? t('rooms.addCaption') : t('rooms.chatPlaceholder')"
          :aria-describedby="left <= 40 ? 'rc-left' : undefined"
          @input="onType"
          @keydown="onKey"
          @click="lookForAt"
          @keyup="onKeyUp"
          @blur="onBlur"
          @focus="onFocus"
          @paste="onPaste"
        />
        <span v-if="left <= 40" id="rc-left" class="rc-left" :class="{ 'is-out': left <= 0 }" aria-live="polite">{{ left }}</span>
        <button
          class="rc-send press"
          :class="{ 'is-ready': ready }"
          type="submit"
          :disabled="!ready"
          @mousedown.prevent
          :aria-label="editing ? t('rooms.saveEdit') : t('rooms.send')"
          :title="editing ? t('rooms.saveEdit') : t('rooms.send')"
        >
          <Icon :icon="editing ? 'ph:check-bold' : 'ph:paper-plane-right-fill'" class="h-5 w-5" />
        </button>
      </div>
    </form>
    <div v-if="dragging" class="rc-drop" aria-hidden="true">
      <Icon icon="ph:upload-simple" class="h-7 w-7" />{{ t('rooms.dropHere') }}
    </div>
    <Teleport to="body">
      <transition name="rc-view">
        <div v-if="viewing" class="rc-viewer" role="dialog" aria-modal="true" :aria-label="t('rooms.picture')" @click.self="viewing = null">
          <div class="rc-viewer-bar">
            <span class="rc-viewer-name"><bdi>{{ viewing.name }}</bdi><template v-if="viewing.caption">: <bdi>{{ viewing.caption }}</bdi></template></span>
            <button class="rc-viewer-btn press" type="button" :aria-label="t('rooms.save')" :title="t('rooms.save')" @click="saveIt(viewing.media)">
              <Icon icon="ph:download-simple" class="h-5 w-5" />
            </button>
            <button ref="viewerClose" class="rc-viewer-btn press" type="button" :aria-label="t('rooms.closeViewer')" :title="t('rooms.closeViewer')" @click="viewing = null">
              <Icon icon="ph:x-bold" class="h-5 w-5" />
            </button>
          </div>
          <img class="rc-viewer-img" :src="viewing.media.url" :alt="viewing.alt" @click="viewing = null" />
        </div>
      </transition>
    </Teleport>
  </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n, currentLocale } from '/src/i18n'
import { room, can, allowed, roleOf } from '/src/model/room/state'
import * as eng from '/src/model/room/engine'
import { ago, atWord, endsGroup, initial, isolate, matchPeople, nameColor, onlyEmoji, parts, startsGroup, timeOf, tint } from '/src/model/room/chat'
import { follower } from '/src/model/room/scroll'
import { STICKERS, stickerLabel } from '/src/model/room/stickers'
import { fileIcon, sizeLabel } from '/src/model/room/media'
import { desktop } from '/src/desktop/bridge'
import API from '/src/model/api'
import { limits } from '/src/model/control'
import { copyText } from '/src/model/clipboard'
import { toast } from '/src/model/toast'
import { confirmDialog } from '/src/model/dialog'
import { openContextMenu, opensAsSheet } from '/src/model/contextMenu'
import RoomSticker from './RoomSticker.vue'
import RoomRole from './RoomRole.vue'

const { t } = useI18n()
const QUICK = ['😂', '🔥', '❤️', '🙌', '😍', '🎶', '💃', '👏', '😮', '😢', '🎉', '👍']
// Drawn at first; older ones join as the list is scrolled up to them.
const SHOW_FIRST = 80
const SHOW_MORE = 30
const CHUNK = 40
const NEAR_TOP = 800
// A message pulled this far to the right is answered when let go.
const SWIPE_FAR = 56

const list = ref(null)
const items = ref(null)
const box = ref(null)
// Held by the room, not this view: changing tab or closing the window, or the
// line dropping, leaves what is being written where it was.
const draft = computed({
  get: () => room.draft,
  set: (text) => (room.draft = text),
})
const open = ref('') // the message whose time is shown (pressed)
const flash = ref('') // the message just jumped to
const emojiOpen = ref(false)
const panelTab = ref('emoji')
const replyTo = ref(null) // the message being answered
const editing = ref(null) // this device's message being changed
const fresh = ref(0) // new messages below, while scrolled up
const atEnd = ref(true)
const people = ref([])
const peopleAt = ref(0)
const showing = ref(SHOW_FIRST)
// Pictures: which came in and which could not be fetched (kept half an hour).
const loaded = reactive({})
const broken = reactive({})
const viewing = ref(null) // { media, name } shown full size
const viewerClose = ref(null)
const attached = ref(null) // a picture or a file about to go: { file, url }
const attachedAlt = ref('')
const dragging = ref(false)
const saving = ref('')
const pictureInput = ref(null)
const fileInput = ref(null)
const openedAt = Date.now()
let atStart = -1
const tick = ref(Date.now())
let ticker = 0

const said = computed(() => room.chat.some((m) => m.kind === 'said'))
const alone = computed(() => room.members.filter((m) => !m.away).length <= 1)
const live = computed(() => room.status === 'in' && (room.chatOn || room.role === 'host'))
// What the relay would refuse is not offered: writing is the admin's to limit.
const writes = computed(() => live.value && allowed('chat'))
const canMark = computed(() => can('marks') && live.value)
const canReply = computed(() => can('reply') && writes.value)
const canStick = computed(() => can('stickers') && writes.value)
const mediaOk = computed(() => live.value && eng.canSendMedia())
const left = computed(() => eng.MAX_SAY - draft.value.length)
const ready = computed(() => (!!draft.value.trim() || !!attached.value) && room.status === 'in')
/** What someone is shown as beside their words: 'gone' once out of the room. */
function standing(id) {
  const m = room.members.find((x) => x.id === id)
  if (!m) return 'gone'
  return m.away ? 'away' : roleOf(id) || 'member'
}
/** A picture's words for those who cannot see it: its description, its
 *  caption, or at the least who sent it. */
function altOf(m) {
  return (m.media && m.media.alt) || m.text || t('rooms.pictureFrom', { name: m.mine ? t('rooms.you') : m.name })
}
const typingText = computed(() => {
  const who = room.typing
  if (!who.length) return ''
  if (who.length === 1) return t('rooms.typingOne', { name: isolate(who[0].name) })
  return t('rooms.typingMany', { count: who.length })
})

// The newest SHOW_FIRST (or more, once scrolled up to them): a long chat
// draws only what is near.
const skipped = computed(() => Math.max(0, room.chat.length - showing.value))
const shown = computed(() => (skipped.value ? room.chat.slice(skipped.value) : room.chat))

// Each message's chunk is for good, whatever comes and goes around it.
const chunks = computed(() => {
  const out = []
  shown.value.forEach((m, k) => {
    const key = Math.floor(m.seq / CHUNK)
    const now = out[out.length - 1]
    if (now && now.key === key) now.rows.push(m)
    else out.push({ key, from: k, rows: [m] })
  })
  return out
})
const first = (k) => startsGroup(room.chat, k + skipped.value)
const last = (k) => endsGroup(room.chat, k + skipped.value)
const when = (local) => ago(local, tick.value, currentLocale.value)
const clock = (local) => timeOf(local, currentLocale.value)
function partsOf(m) {
  return parts(m.text, room.members, room.you && room.you.name)
}
// Who is here, as names, for what a row marks as a mention.
const namesHere = computed(() => `${room.you ? room.you.name : ''}|${room.members.map((p) => p.name).join('|')}`)
// All a row shows that can change, for its v-memo.
function rowWatches(m, k) {
  const q = m.re ? quoteOf(m) : null
  const shownMedia = m.media ? `${!!loaded[m.media.id]}${!!broken[m.media.id]}${saving.value === m.media.id}` : ''
  return [
    m.text, m.edited, m.unsent, m.marks, m.sticker, shownMedia, m.names, m.local, first(k), last(k),
    open.value === m.id, flash.value === m.id,
    swipe.id === m.id ? swipe.dx : -1,
    open.value === m.id || m.edited ? tick.value : 0,
    m.from ? standing(m.from) : '',
    q ? `${q.name}${q.text}${q.unsent}` : '',
    canReply.value, canMark.value, namesHere.value, currentLocale.value,
  ]
}
function snippet(m) {
  if (!m) return ''
  if (m.unsent) return t('rooms.unsentText')
  if (m.sticker) return stickerLabel(m.sticker, t)
  if (m.media && !m.text) return m.media.kind === 'image' ? t('rooms.picture') : `${t('rooms.file')}: ${m.media.name}`
  const text = String(m.text || '').replace(/\s+/g, ' ')
  return text.length > 90 ? `${text.slice(0, 90)}…` : text
}
function spoken(m) {
  const text = snippet(m)
  return m.mine ? t('rooms.youSaid', { text }) : t('rooms.theySaid', { name: m.name, text })
}
function quoteOf(m) {
  return m.re ? room.chat.find((x) => x.kind === 'said' && x.id === m.re) || null : null
}
function quoteLabel(m) {
  const q = quoteOf(m)
  return q ? `${t('rooms.inReplyTo', { name: q.mine ? t('rooms.you') : q.name })}: ${snippet(q)}` : t('rooms.earlierMessage')
}
function hasMarks(m) {
  return m.marks && Object.keys(m.marks).length > 0
}
function markedByMe(m, e) {
  return !!(room.you && (m.marks[e] || []).some((p) => p.id === room.you.id))
}
/** Whether this device may still change or take back *m* (the owner's window). */
function canChange(m) {
  if (!m.mine || m.unsent || !can('edit') || room.status !== 'in') return false
  return tick.value - m.local < (limits.value.edit_window || 60) * 1000
}
function markIt(m, e) {
  eng.mark(m.id, e)
}
async function copyIt(m) {
  if (await copyText(m.text)) toast(t('rooms.copiedShort'), { icon: 'ph:check-circle', tone: 'success', key: 'room-copy' })
}
function pick(m, e) {
  open.value = m.id
  messageMenu(m, e)
}
// What a message's menu offers: a sheet from the bottom for a finger, by its
// button for a mouse.
function messageMenu(m, e) {
  tick.value = Date.now()
  const change = canChange(m)
  openContextMenu(e, [
    { sheetHead: { title: m.mine ? t('rooms.you') : m.name, sub: snippet(m) } },
    canMark.value && { label: t('rooms.markThis'), choices: eng.MARKS.map((em) => ({ label: em, on: markedByMe(m, em), action: () => eng.mark(m.id, em) })) },
    canReply.value && { label: t('rooms.reply'), icon: 'ph:arrow-bend-up-left', action: () => startReply(m) },
    m.media && { label: t('rooms.save'), icon: 'ph:download-simple', action: () => saveIt(m.media) },
    m.text && { label: t('rooms.copy'), icon: 'ph:copy', action: () => copyIt(m) },
    m.text && change && { label: t('rooms.edit'), icon: 'ph:pencil-simple', action: () => startEdit(m) },
    change && { label: t('rooms.unsend'), icon: 'ph:arrow-counter-clockwise', danger: true, action: () => unsendAsked(m) },
  ], { anchor: !opensAsSheet(e) })
}
async function unsendAsked(m) {
  const yes = await confirmDialog({ title: t('rooms.unsendSure'), confirmText: t('rooms.unsend'), danger: true, icon: 'ph:arrow-counter-clockwise' })
  if (!yes) return
  if (editing.value && editing.value.id === m.id) cancelContext()
  eng.unsendMessage(m.id)
}
function toggle(id) {
  if (heldOpen) {
    heldOpen = false
    return
  }
  open.value = open.value === id ? '' : id
}

// --- Answering, changing, taking back ---------------------------------------------

function startReply(m) {
  if (!canReply.value || m.unsent) return
  if (editing.value) {
    editing.value = null
    draft.value = ''
  }
  replyTo.value = m
  focus()
}
function startEdit(m) {
  if (!canChange(m)) return
  replyTo.value = null
  editing.value = m
  draft.value = m.text
  nextTick(() => {
    const el = box.value
    if (!el) return
    el.focus()
    el.setSelectionRange(draft.value.length, draft.value.length)
    grow()
  })
}
function cancelContext() {
  if (editing.value) draft.value = ''
  replyTo.value = null
  editing.value = null
  nextTick(grow)
}
// A message answered or being changed that is taken back meanwhile: let go.
watch(
  () => [replyTo.value && replyTo.value.unsent, editing.value && editing.value.unsent],
  ([a, b]) => (a || b) && cancelContext()
)
// --- Pictures and files ----------------------------------------------------------------

/** A picture's box, at its own shape, before it has come. */
function picStyle(media) {
  const w = Number(media.w) || 4
  const h = Number(media.h) || 3
  return { aspectRatio: `${w} / ${h}`, width: `${Math.round(Math.min(260, Math.max(140, (220 * w) / h)))}px` }
}
function view(m) {
  viewing.value = { media: m.media, name: m.mine ? t('rooms.you') : m.name, caption: m.text, alt: altOf(m) }
  nextTick(() => viewerClose.value && viewerClose.value.focus())
}
async function saveIt(media) {
  if (!media || saving.value) return
  saving.value = media.id
  try {
    if (desktop.isAndroid) {
      if (!(await desktop.saveRoomFile(media.url, media.name, media.mime))) toast(t('rooms.saveFailed'), { icon: 'ph:warning-circle', key: 'room-save' })
      return
    }
    const res = await API.saveRoomMedia(media.url, media.name)
    const data = (res && res.data) || {}
    if (data.saved) {
      toast(t('rooms.savedTo', { where: t('rooms.downloads') }), {
        icon: 'ph:check-circle',
        tone: 'success',
        key: 'room-save',
        ...(desktop.isDesktop ? { action: { label: t('rooms.showSaved'), run: () => desktop.revealInFolder(data.path) } } : {}),
      })
    } else toast(t(data.reason === 'gone' ? 'rooms.mediaGone' : 'rooms.saveFailed'), { icon: 'ph:warning-circle', key: 'room-save' })
  } catch {
    toast(t('rooms.saveFailed'), { icon: 'ph:warning-circle', key: 'room-save' })
  } finally {
    saving.value = ''
  }
}
function toggleAttach(e) {
  emojiOpen.value = false
  openContextMenu(e, [
    { label: t('rooms.attachPicture'), icon: 'ph:image', action: () => pickAttachment('image') },
    { label: t('rooms.attachFile'), icon: 'ph:file', action: () => pickAttachment('file') },
  ])
}
function pickAttachment(kind) {
  const input = kind === 'image' ? pictureInput.value : fileInput.value
  if (input) input.click()
}
function sendFile(file) {
  if (!file || !mediaOk.value) return
  // A relay that passes captions on: first a place to write one. One from
  // before them: on its way at once, as it always was.
  if (can('captions')) {
    dropAttached()
    const image = String(file.type || '').startsWith('image/')
    attached.value = { file, url: image ? URL.createObjectURL(file) : '' }
    nextTick(focus)
    return
  }
  const re = replyTo.value ? replyTo.value.id : ''
  replyTo.value = null
  eng.sendMedia(file, re)
}
function dropAttached() {
  if (attached.value && attached.value.url) URL.revokeObjectURL(attached.value.url)
  attached.value = null
  attachedAlt.value = ''
}
function sendAttached() {
  const { file } = attached.value
  const re = replyTo.value ? replyTo.value.id : ''
  const words = { caption: draft.value, alt: attachedAlt.value }
  replyTo.value = null
  draft.value = ''
  dropAttached()
  eng.stopTyping()
  nextTick(grow)
  eng.sendMedia(file, re, words)
}
function onPicked(e) {
  const file = e.target.files && e.target.files[0]
  e.target.value = ''
  sendFile(file)
}
function onPaste(e) {
  const files = e.clipboardData && e.clipboardData.files
  if (!files || !files.length || !mediaOk.value) return
  e.preventDefault()
  sendFile(files[0])
}
function hasFiles(e) {
  return !!(e.dataTransfer && [...(e.dataTransfer.types || [])].includes('Files'))
}
function onDragOver(e) {
  if (!hasFiles(e) || !mediaOk.value) return
  e.preventDefault()
  dragging.value = true
}
function onDragLeave(e) {
  if (!e.currentTarget.contains(e.relatedTarget)) dragging.value = false
}
function onDrop(e) {
  if (!hasFiles(e)) return
  e.preventDefault()
  dragging.value = false
  const file = e.dataTransfer.files && e.dataTransfer.files[0]
  sendFile(file)
}

function stick(name) {
  if (eng.sendSticker(name, replyTo.value ? replyTo.value.id : '')) {
    emojiOpen.value = false
    replyTo.value = null
  }
}
function jumpTo(id) {
  const i = room.chat.findIndex((x) => x.id === id)
  if (i < 0) return
  if (i < skipped.value) showing.value = room.chat.length - i + 10
  nextTick(() => {
    const el = list.value && list.value.querySelector(`[data-id="${CSS.escape(id)}"]`)
    if (!el) return
    el.scrollIntoView({ block: 'center', behavior: reduced() ? 'auto' : 'smooth' })
    flash.value = id
    setTimeout(() => flash.value === id && (flash.value = ''), 1400)
  })
}

// --- Held, swiped -----------------------------------------------------------------
// Held down on a phone: the menu. Pulled to the right: answered, the way
// people answer a message on their phone.

let holdTimer = 0
let heldOpen = false
const swipe = reactive({ id: '', dx: 0 })
let from = null // { m, x, y, pointer, el }
let sliding = false
let buzzed = false
function down(m, e) {
  // A swipe or a hold before ends with no click to clear it: cleared here.
  heldOpen = false
  if (e.pointerType === 'mouse') return
  clearTimeout(holdTimer)
  holdTimer = setTimeout(() => {
    heldOpen = true
    from = null
    messageMenu(m, { pointerType: 'touch', clientX: e.clientX, clientY: e.clientY })
  }, 450)
  from = canReply.value && !m.unsent ? { m, x: e.clientX, y: e.clientY, pointer: e.pointerId, el: e.currentTarget } : null
  sliding = false
  buzzed = false
}
function move(e) {
  if (!from || e.pointerId !== from.pointer) return
  const dx = e.clientX - from.x
  const dy = e.clientY - from.y
  if (!sliding) {
    if (Math.abs(dy) > 10 || dx < -10) {
      letGo()
      from = null
      return
    }
    if (dx < 12) return
    sliding = true
    letGo()
    swipe.id = from.m.id
    try {
      from.el.setPointerCapture(e.pointerId)
    } catch {
      // the pointer is gone already
    }
  }
  swipe.dx = Math.max(0, Math.min(dx * 0.8, 84))
  if (swipe.dx >= SWIPE_FAR && !buzzed) {
    buzzed = true
    try {
      navigator.vibrate && navigator.vibrate(8)
    } catch {
      // no buzz here
    }
  }
}
function up() {
  letGo()
  if (sliding && from && swipe.dx >= SWIPE_FAR) {
    heldOpen = true // not a tap on the bubble as well
    startReply(from.m)
  }
  from = null
  sliding = false
  swipe.id = ''
  swipe.dx = 0
}
function leave(e) {
  if (!sliding) {
    letGo()
    if (from && e.pointerId === from.pointer) from = null
  }
}
function letGo() {
  clearTimeout(holdTimer)
}
function onMenu(m, e) {
  // A phone's long press: the menu, not the system's.
  if (!e.pointerType || e.pointerType === 'mouse') return
  e.preventDefault()
}

function lineIcon(m) {
  return {
    join: 'ph:sign-in',
    leave: 'ph:sign-out',
    rename: 'ph:pencil-simple',
    host: 'ph:crown-simple',
    code: 'ph:key',
    chatOff: 'ph:chat-circle-slash',
    chatOn: 'ph:chat-circle',
    did: 'ph:play-pause',
    idleRemind: 'ph:hourglass-medium',
    idleEnded: 'ph:stop-circle',
  }[m.what] || 'ph:info'
}
function lineText(m) {
  const who = (m.names || [m.name]).map(isolate)
  switch (m.what) {
    case 'join':
      if (who.length === 1) return t('rooms.lineJoin', { name: who[0] })
      if (who.length === 2) return t('rooms.lineJoinTwo', { name: who[0], other: who[1] })
      return t('rooms.lineJoinMany', { name: who[0], count: who.length - 1 })
    case 'leave':
      if (who.length === 1) return t('rooms.lineLeave', { name: who[0] })
      if (who.length === 2) return t('rooms.lineLeaveTwo', { name: who[0], other: who[1] })
      return t('rooms.lineLeaveMany', { name: who[0], count: who.length - 1 })
    case 'rename':
      return t('rooms.lineRename', { name: isolate(m.name), to: isolate(m.to) })
    case 'host':
      // Why it changed, when the relay said (5.0): lost connection or left.
      if (m.was && (m.why === 'away' || m.why === 'left')) {
        const key = m.why === 'away' ? 'rooms.lineHostAway' : 'rooms.lineHostLeft'
        return m.me ? t(`${key}You`, { was: isolate(m.was) }) : t(key, { was: isolate(m.was), name: isolate(m.name) })
      }
      return m.me ? t('rooms.lineHostYou') : t('rooms.lineHost', { name: isolate(m.name) })
    case 'did':
      return {
        play: t('rooms.lineDidPlay', { name: isolate(m.name) }),
        pause: t('rooms.lineDidPause', { name: isolate(m.name) }),
        next: t('rooms.lineDidNext', { name: isolate(m.name) }),
        prev: t('rooms.lineDidPrev', { name: isolate(m.name) }),
        seek: t('rooms.lineDidSeek', { name: isolate(m.name) }),
        queue: t('rooms.lineDidQueue', { name: isolate(m.name) }),
      }[m.did] || ''
    case 'idleRemind':
      return t('rooms.lineIdleRemind')
    case 'idleEnded':
      return t('rooms.lineIdleEnded')
    case 'code':
      return t('rooms.lineCode')
    case 'chatOff':
      return t('rooms.lineChatOff')
    case 'chatOn':
      return t('rooms.lineChatOn')
  }
  return ''
}

// --- Scrolling ----------------------------------------------------------------------
// At the end, the list stays at the end: as messages come, as the typing
// line comes and goes, and as a phone's keyboard opens and the list gets
// shorter (it used to keep its place and hide the newest under the box).

function reduced() {
  try {
    return matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}
// While the list is being moved to its end, its own scrolling is not the
// person scrolling up (model/room/scroll.js).
const followed = follower()
function onListDown(e) {
  // On the list itself rather than on what is in it: its scrollbar.
  if (e.target === list.value) followed.theirs()
}
function onListKey(e) {
  if (['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '].includes(e.key)) followed.theirs()
}
function onScroll() {
  const el = list.value
  if (!el) return
  atEnd.value = followed.moved(el)
  if (atEnd.value) fresh.value = 0
  // Coming near the top: the older ones join, a few at a time so it never
  // stops to draw, and what is on screen stays put.
  if (el.scrollTop < NEAR_TOP && skipped.value > 0) {
    const row = rowOnScreen(el)
    const top = row ? row.getBoundingClientRect().top : 0
    showing.value += SHOW_MORE
    // By what it still has to move: a browser that holds its place itself has
    // done it by now, and doing it again threw the reader a screenful away.
    nextTick(() => {
      if (row && list.value) list.value.scrollTop += row.getBoundingClientRect().top - top
    })
  }
}
// A message on screen, to hold the place by.
function rowOnScreen(el) {
  const box = el.getBoundingClientRect()
  for (let y = box.top + 30; y < box.bottom; y += 30) {
    const found = document.elementFromPoint(box.left + box.width / 2, y) || null
    const row = found && found.closest('[data-id]')
    if (row) return row
    // Beside a short message there is nothing under that point: the row itself.
    const near = found && found.closest('.rc-chunk')
    if (near) return near.querySelector('[data-id]')
  }
  return null
}
function toEnd(smooth = false) {
  nextTick(() => {
    const el = list.value
    if (!el) return
    const glide = smooth && !reduced()
    followed.ours(glide ? 700 : 80)
    el.scrollTo({ top: el.scrollHeight, behavior: glide ? 'smooth' : 'auto' })
    fresh.value = 0
    atEnd.value = true
    showing.value = SHOW_FIRST
  })
}
// Followed by the newest message's id, not by how many there are: a chat
// that has reached what it keeps takes one out for each one in, the count stays
// the same, and the list used to stop following.
let newestId = room.chat.length ? room.chat[room.chat.length - 1].id : ''
watch(
  () => (room.chat.length ? room.chat[room.chat.length - 1].id : ''),
  (id) => {
    if (!id || id === newestId) return
    let was = room.chat.length - 1
    while (was >= 0 && room.chat[was].id !== newestId) was -= 1
    newestId = id
    const added = room.chat.slice(was + 1)
    const newest = room.chat[room.chat.length - 1]
    if (atEnd.value || newest.mine) toEnd()
    else {
      // Scrolled up: what is on screen stays where it is.
      showing.value += added.length
      fresh.value += added.filter((m) => m.kind === 'said' && !m.mine).length
    }
  }
)
// The typing line coming and going keeps the newest in sight.
watch(typingText, () => atEnd.value && toEnd())
let resizes = null
function keepAtEnd() {
  const el = list.value
  if (el && atEnd.value) {
    followed.ours(80)
    el.scrollTop = el.scrollHeight
  }
}
// Scrolled up, what comes is not read yet: counted, until the end is reached.
watch(atEnd, (at) => (room.chatAtEnd = at), { immediate: true })

// --- Writing ---------------------------------------------------------------------------

function grow() {
  const el = box.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 132)}px`
}
function onType() {
  grow()
  lookForAt()
  if (!editing.value) eng.typing(draft.value)
}
function onBlur() {
  people.value = []
}
function onFocus() {
  // A phone's keyboard is opening: the newest stay in sight (keepAtEnd
  // follows the list's new size).
  if (atEnd.value) setTimeout(keepAtEnd, 250)
}
function lookForAt() {
  const el = box.value
  if (!el) return
  const word = atWord(draft.value, el.selectionStart ?? draft.value.length)
  if (!word) {
    people.value = []
    return
  }
  atStart = word.start
  people.value = matchPeople(room.members, word.query, room.you && room.you.id)
  if (peopleAt.value >= people.value.length) peopleAt.value = 0
}
function onKeyUp(e) {
  if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) lookForAt()
}
function mention(p) {
  const el = box.value
  const caret = el ? el.selectionStart ?? draft.value.length : draft.value.length
  const start = atStart >= 0 ? atStart : caret
  const text = `@${p.name} `
  draft.value = (draft.value.slice(0, start) + text + draft.value.slice(caret)).slice(0, eng.MAX_SAY)
  people.value = []
  nextTick(() => {
    if (!el) return
    el.focus()
    const at = Math.min(start + text.length, draft.value.length)
    el.setSelectionRange(at, at)
    grow()
  })
}
function insert(e) {
  const el = box.value
  const start = el ? el.selectionStart ?? draft.value.length : draft.value.length
  const end = el ? el.selectionEnd ?? start : start
  if (draft.value.length - (end - start) + e.length > eng.MAX_SAY) return
  draft.value = draft.value.slice(0, start) + e + draft.value.slice(end)
  nextTick(() => {
    if (!el) return
    el.focus()
    el.setSelectionRange(start + e.length, start + e.length)
    grow()
    if (!editing.value) eng.typing(draft.value)
  })
}
function onKey(e) {
  if (people.value.length) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const n = people.value.length
      peopleAt.value = (peopleAt.value + (e.key === 'ArrowDown' ? 1 : n - 1)) % n
      return
    }
    if ((e.key === 'Enter' || e.key === 'Tab') && !e.shiftKey && !e.isComposing) {
      e.preventDefault()
      mention(people.value[peopleAt.value])
      return
    }
    if (e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      people.value = []
      return
    }
  }
  if (e.key === 'Escape' && (emojiOpen.value || replyTo.value || editing.value)) {
    e.preventDefault()
    e.stopPropagation()
    if (emojiOpen.value) emojiOpen.value = false
    else cancelContext()
    return
  }
  // Up in an empty box: change the last thing said here, while it may be.
  if (e.key === 'ArrowUp' && !draft.value && !editing.value) {
    const mine = [...room.chat].reverse().find((m) => m.kind === 'said' && m.mine && !m.unsent && m.text)
    if (mine && canChange(mine)) {
      e.preventDefault()
      startEdit(mine)
      return
    }
  }
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
    e.preventDefault()
    send()
  }
}
function send() {
  if (attached.value && room.status === 'in') {
    sendAttached()
    return
  }
  if (!draft.value.trim()) return
  if (editing.value) {
    const m = editing.value
    if (draft.value.trim() === m.text || eng.editMessage(m.id, draft.value)) {
      draft.value = ''
      editing.value = null
      nextTick(grow)
    }
    return
  }
  if (eng.say(draft.value, replyTo.value ? replyTo.value.id : '')) {
    draft.value = ''
    emojiOpen.value = false
    people.value = []
    replyTo.value = null
    nextTick(grow)
  }
}

/** Whether something of the chat's own is open (Escape closes it first). */
function hasPopover() {
  return people.value.length > 0 || emojiOpen.value || !!viewing.value || !!replyTo.value || !!editing.value || !!attached.value
}
/** Escape: what is open in the chat closes. True when something did. */
function closePopover() {
  if (!hasPopover()) return false
  if (viewing.value) viewing.value = null
  else if (people.value.length || emojiOpen.value) {
    people.value = []
    emojiOpen.value = false
  } else if (attached.value) dropAttached()
  else cancelContext()
  return true
}
/** Put "@name " in the message box (from the people list). */
function mentionFromOutside(p) {
  atStart = -1
  const el = box.value
  if (el) {
    el.focus()
    el.setSelectionRange(draft.value.length, draft.value.length)
  }
  if (draft.value && !/\s$/.test(draft.value)) draft.value += ' '
  mention(p)
}
function focus() {
  box.value?.focus({ preventScroll: true })
}
defineExpose({ closePopover, hasPopover, mention: mentionFromOutside, focus })

// A message's notification pressed (model/room/state.js): the box, ready to
// type in, once the room's window has put its own focus down. Not on a phone,
// where it would throw the keyboard up over what they came to read.
const COMPOSE_FRESH_MS = 5000
function composeIfAsked() {
  const asked = room.composeAsked
  if (!asked) return
  room.composeAsked = 0
  if (desktop.isAndroid || Date.now() - asked > COMPOSE_FRESH_MS) return
  setTimeout(focus, 120)
}
watch(() => room.composeAsked, composeIfAsked)
onMounted(composeIfAsked)

function onViewerKey(e) {
  if (e.key === 'Escape' && viewing.value) {
    e.preventDefault()
    e.stopPropagation()
    viewing.value = null
  }
}
onMounted(() => {
  window.addEventListener('keydown', onViewerKey, true)
  toEnd()
  nextTick(grow)
  ticker = setInterval(() => (tick.value = Date.now()), 15_000)
  if (typeof ResizeObserver !== 'undefined') {
    resizes = new ResizeObserver(keepAtEnd)
    if (list.value) resizes.observe(list.value)
    if (items.value) resizes.observe(items.value)
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onViewerKey, true)
  clearInterval(ticker)
  clearTimeout(holdTimer)
  if (resizes) resizes.disconnect()
  dropAttached()
  room.chatAtEnd = true
  eng.stopTyping()
})
</script>

<style scoped>
.rc {
  position: relative;
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  --rp-name-l: 66%;
}
[data-mode='light'] .rc {
  --rp-name-l: 36%;
}
/* The messages give way first when the window is short: a small phone with its
   keyboard up has some 330 pixels, and a list that would not go under 200 put
   the box being typed in below the keyboard, out of reach. */
.rc-scroll {
  position: relative;
  display: flex;
  min-height: min(200px, 12vh);
  flex: 1;
  flex-direction: column;
}
.rc-list {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 6px 2px 4px;
}
.rc-line-row {
  display: flex;
  justify-content: center;
}
/* A chunk far from the screen is neither laid out nor painted, which is what
   keeps hundreds of messages smooth to scroll. Being contained it would clip what
   lies over its edges (a time, a ring round a face): the margin lets those show.
   The newest is always drawn: the list stands at its end. */
.rc-chunk {
  display: flex;
  flex-direction: column;
  content-visibility: auto;
  contain-intrinsic-size: auto 1800px;
  overflow-clip-margin: 24px;
}
.rc-chunk:last-child {
  content-visibility: visible;
}
.rc-cut {
  width: fit-content;
}
.rc-items {
  display: flex;
  flex-direction: column;
  padding-bottom: 16px; /* where the last message's time shows on hover */
}
.rc-note,
.rc-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  margin: auto;
  max-width: 300px;
  padding: 24px 8px;
  color: rgb(var(--c-fg) / 0.6);
  font-size: 14px;
  text-align: center;
}
.rc-empty-icon {
  display: grid;
  place-items: center;
  width: 60px;
  height: 60px;
  margin-bottom: 4px;
  border-radius: 50%;
  background: rgb(var(--c-accent) / 0.12);
  color: rgb(var(--c-accent));
}
.rc-empty-title {
  color: rgb(var(--c-fg));
  font-size: 15.5px;
  font-weight: 750;
}
.rc-empty-text {
  font-size: 13px;
  line-height: 1.45;
}
.rc-line {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  margin: 10px auto 6px;
  max-width: 90%;
  padding: 3px 10px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.06);
  color: rgb(var(--c-fg) / 0.6);
  font-size: 12px;
  font-weight: 600;
  text-align: center;
  overflow-wrap: anywhere;
}
.rc-msg {
  display: flex;
  align-items: flex-end;
  gap: 8px;
  max-width: 88%;
  margin-top: 2px;
}
.rc-msg.is-first {
  margin-top: 10px;
}
.rc-msg.is-mine {
  align-self: flex-end;
  flex-direction: row-reverse;
}
.rc-face {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  align-self: flex-start;
  width: 30px;
  height: 30px;
  margin-top: 18px;
  border-radius: 50%;
  color: #fff;
  font-size: 13px;
  font-weight: 800;
}
.rc-face.is-space {
  height: 0;
  margin: 0;
}
.rc-face.is-small {
  width: 24px;
  height: 24px;
  margin: 0;
  font-size: 11px;
}
.rc-body {
  position: relative;
  display: flex;
  min-width: 0;
  flex-direction: column;
  align-items: flex-start;
}
.is-mine .rc-body {
  align-items: flex-end;
}
.rc-who {
  display: flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  margin: 0 0 3px 4px;
}
.rc-name {
  min-width: 0;
  overflow: hidden;
  font-size: 12px;
  font-weight: 750;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rc-row {
  display: flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
}
.is-mine .rc-row {
  flex-direction: row-reverse;
}
.rc-bubble {
  min-width: 0;
  padding: 8px 13px;
  border-radius: 6px 18px 18px 6px;
  background: rgb(var(--c-tint) / 0.09);
  font-size: 14.5px;
  line-height: 1.38;
  outline: none;
  cursor: default;
  -webkit-tap-highlight-color: transparent;
  -webkit-touch-callout: none;
}
.is-first .rc-bubble {
  border-top-left-radius: 18px;
}
.is-last .rc-bubble {
  border-bottom-left-radius: 18px;
}
.is-mine .rc-bubble {
  border-radius: 18px 6px 6px 18px;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}
.is-mine.is-first .rc-bubble {
  border-top-right-radius: 18px;
}
.is-mine.is-last .rc-bubble {
  border-bottom-right-radius: 18px;
}
.rc-bubble:focus-visible {
  box-shadow: 0 0 0 2px rgb(var(--c-accent));
}
.is-mention .rc-bubble {
  background: rgb(var(--c-accent) / 0.16);
  box-shadow: inset 0 0 0 1.5px rgb(var(--c-accent) / 0.65);
}
.rc-text {
  display: block;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
  unicode-bidi: plaintext;
  user-select: text;
  -webkit-user-select: text;
}
.rc-at {
  padding: 0 3px;
  border-radius: 6px;
  background: rgb(var(--c-tint) / 0.12);
  font-weight: 700;
  unicode-bidi: isolate;
}
.rc-msg.is-jumbo .rc-bubble {
  padding: 0 2px;
  background: transparent;
  box-shadow: none;
  font-size: 34px;
  line-height: 1.2;
}
.rc-at.is-me {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}
.is-mine .rc-at {
  background: rgb(0 0 0 / 0.16);
  color: inherit;
}
.rc-hover {
  display: flex;
  flex-shrink: 0;
  gap: 0;
  opacity: 0;
  transition: opacity 0.12s;
}
.is-mine .rc-hover {
  flex-direction: row-reverse;
}
.rc-msg:hover .rc-hover,
.rc-msg.is-open .rc-hover,
.rc-hover:focus-within {
  opacity: 1;
}
.rc-mark-btn {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  color: rgb(var(--c-fg) / 0.55);
}
.rc-mark-btn:hover {
  background: rgb(var(--c-tint) / 0.1);
  color: rgb(var(--c-fg));
}
@media (hover: none) {
  .rc-hover {
    display: none;
  }
  .rc-msg.is-open .rc-hover {
    display: flex;
  }
}
.rc-emoji-e {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 50%;
  font-size: 19px;
  transition: transform 0.12s var(--ease-out);
}
.rc-emoji-e:hover {
  background: rgb(var(--c-tint) / 0.1);
  transform: scale(1.12);
}
/* A finger held on a message: its marks, not the system's selection. */
@media (pointer: coarse) {
  .rc-text {
    user-select: none;
    -webkit-user-select: none;
  }
}
.rc-marks {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 4px;
}
.rc-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 26px;
  padding: 0 8px;
  border-radius: 999px;
  border: 1px solid rgb(var(--c-tint) / 0.14);
  background: rgb(var(--c-panel));
  font-size: 13px;
}
.rc-chip.is-on {
  border-color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.14);
}
.rc-chip:disabled {
  cursor: default;
}
.rc-chip-n {
  font-size: 12px;
  font-weight: 750;
  font-variant-numeric: tabular-nums;
}
/* On hover the time lies over what is below: it takes no room, so a pointer
   passing over the messages moves nothing (it used to open a line under each
   one, which pushed the list about). Pressed, it takes its own line. */
.rc-time {
  position: absolute;
  top: 100%;
  inset-inline-start: 0;
  z-index: 1;
  padding: 0 6px;
  border-radius: 6px;
  background: rgb(var(--c-elev));
  color: rgb(var(--c-fg) / 0.6);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.15s;
}
.is-mine .rc-time {
  inset-inline: auto 0;
}
.rc-msg:hover .rc-time,
.rc-msg:focus-within .rc-time {
  opacity: 1;
}
.rc-time.is-shown {
  position: static;
  margin-top: 2px;
  background: none;
  opacity: 1;
  pointer-events: auto;
}
.rc-failed {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  max-width: 280px;
  color: rgb(var(--c-fg) / 0.85);
  white-space: normal;
}
.rc-caption {
  padding: 5px 9px 4px;
}
.rc-msg.is-pic .rc-caption {
  margin-top: 4px;
  border-radius: 12px;
  background: rgb(var(--c-tint) / 0.09);
}
.rc-msg.is-mine.is-pic .rc-caption {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}
.rc-hold {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 2px 4px;
  color: rgb(var(--c-fg) / 0.7);
  font-size: 12px;
  font-weight: 600;
}
.rc-tray {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0 4px 6px;
  padding: 7px 6px 7px 8px;
  border-radius: 14px;
  background: rgb(var(--c-tint) / 0.07);
}
.rc-tray-pic {
  width: 48px;
  height: 48px;
  flex-shrink: 0;
  border-radius: 10px;
  object-fit: cover;
}
.rc-tray-body {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 3px;
}
.rc-tray-alt {
  width: 100%;
  padding: 4px 8px;
  border: 1px solid rgb(var(--c-tint) / 0.2);
  border-radius: 8px;
  background: transparent;
  color: rgb(var(--c-fg));
  font-size: 12.5px;
  outline: none;
}
.rc-tray-alt:focus-visible {
  border-color: rgb(var(--c-accent));
}
.rc-pill {
  position: absolute;
  left: 50%;
  bottom: 10px;
  z-index: 2;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  border-radius: 999px;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
  font-size: 13px;
  font-weight: 750;
  box-shadow: var(--shadow-pop);
  transform: translateX(-50%);
}
.rc-typing {
  display: flex;
  align-items: center;
  gap: 8px;
  /* Its place is always there: someone starting or stopping moves nothing. */
  height: 26px;
  flex-shrink: 0;
  overflow: hidden;
  padding: 0 4px;
  color: rgb(var(--c-fg) / 0.62);
  font-size: 12.5px;
  font-weight: 600;
}
/* A phone with its keyboard up (or turned on its side): the box being typed in
   and what it answers come before the room's spare lines. */
@media (max-height: 420px) {
  .rc-typing {
    height: 18px;
  }
  .rc-context,
  .rc-tray {
    margin-bottom: 4px;
    padding-top: 4px;
    padding-bottom: 4px;
  }
  .rc-say {
    padding-top: 2px;
  }
}
.rc-dots {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  gap: 3px;
  padding: 6px 8px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.1);
}
.rc-dots i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
  animation: rc-dot 1.2s ease-in-out infinite;
}
.rc-dots i:nth-child(2) {
  animation-delay: 0.15s;
}
.rc-dots i:nth-child(3) {
  animation-delay: 0.3s;
}
@keyframes rc-dot {
  0%,
  60%,
  100% {
    opacity: 0.35;
    transform: translateY(0);
  }
  30% {
    opacity: 1;
    transform: translateY(-3px);
  }
}
.rc-off {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 4px 2px;
  color: rgb(var(--c-fg) / 0.6);
  font-size: 13px;
}
.rc-say {
  position: relative;
  padding-top: 6px;
}
.rc-box {
  display: flex;
  align-items: flex-end;
  gap: 6px;
  padding: 4px 4px 4px 4px;
  border-radius: 24px;
  border: 1.5px solid rgb(var(--c-tint) / 0.14);
  background: rgb(var(--c-panel));
}
.rc-box:focus-within {
  border-color: rgb(var(--c-accent));
}
.rc-icon-btn {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 50%;
  color: rgb(var(--c-fg) / 0.6);
}
.rc-icon-btn:hover {
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg));
}
.rc-input {
  min-width: 0;
  flex: 1;
  max-height: 132px;
  padding: 9px 2px;
  border: 0;
  outline: none;
  resize: none;
  background: transparent;
  color: rgb(var(--c-fg));
  font: inherit;
  font-size: 15px;
  line-height: 20px;
}
.rc-left {
  align-self: center;
  color: rgb(var(--c-fg) / 0.55);
  font-size: 12px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.rc-left.is-out {
  color: rgb(var(--c-danger));
}
/* Nothing to send: a quiet, crisp button (it used to be the accent at a
   third, which read as blurred on a dark panel); something to send: the
   accent, at once. */
.rc-send {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 50%;
  background: rgb(var(--c-tint) / 0.1);
  color: rgb(var(--c-fg) / 0.42);
  transition:
    background-color 0.15s var(--ease-out),
    color 0.15s var(--ease-out),
    transform 0.15s var(--ease-out);
}
.rc-send.is-ready {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}
.rc-send:disabled {
  cursor: default;
}
.rc-people,
.rc-panel {
  position: absolute;
  left: 0;
  right: 0;
  bottom: calc(100% - 2px);
  z-index: 3;
  padding: 6px;
  border-radius: 16px;
  border: 1px solid rgb(var(--c-tint) / 0.1);
  background: rgb(var(--c-elev));
  box-shadow: var(--shadow-pop);
}
.rc-people {
  display: flex;
  flex-direction: column;
  max-height: 220px;
  overflow-y: auto;
}
.rc-person {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 40px;
  padding: 6px 10px;
  border-radius: 10px;
  font-size: 14px;
  font-weight: 650;
  text-align: start;
}
.rc-person.is-on,
.rc-person:hover {
  background: rgb(var(--c-tint) / 0.1);
}
.rc-person-sub {
  margin-inline-start: auto;
  color: rgb(var(--c-fg) / 0.5);
  font-size: 12px;
  font-weight: 600;
}
.rc-emoji {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  justify-items: center;
}
.rc-pill-enter-active,
.rc-pill-leave-active {
  transition:
    opacity 0.15s,
    transform 0.15s;
}
.rc-pill-enter-from,
.rc-pill-leave-to {
  opacity: 0;
  transform: translate(-50%, 6px);
}
@media (prefers-reduced-motion: reduce) {
  .rc-msg.is-new,
  .rc-line-row.is-new,
  .rc-slide,
  .rc-pill-enter-active,
  .rc-pill-leave-active,
  .rc-time,
  .rc-typing {
    transition: none;
  }
  .rc-dots i {
    animation: none;
    opacity: 0.7;
  }
}
/* A message coming in: rises into place once, as it arrives (not every
   message on every change, which measured them all each time). */
.rc-msg.is-new,
.rc-line-row.is-new {
  animation: rc-in 0.24s var(--ease-out) both;
}
@keyframes rc-in {
  from {
    opacity: 0;
    transform: translateY(8px) scale(0.98);
  }
}
.rc-msg.is-mine.is-new {
  transform-origin: 100% 100%;
}
.rc-bubble {
  touch-action: pan-y;
}
/* Pulled to answer: the bubble follows the finger, and the arrow fills in
   once far enough. */
.rc-slide {
  position: relative;
  min-width: 0;
  max-width: 100%;
}
.rc-slide.is-back {
  transition: transform 0.2s var(--ease-out);
}
.rc-slide-cue {
  position: absolute;
  top: 50%;
  left: -30px;
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  margin-top: -13px;
  border-radius: 50%;
  background: rgb(var(--c-tint) / 0.12);
  color: rgb(var(--c-fg) / 0.6);
  transition:
    background-color 0.12s,
    color 0.12s,
    transform 0.12s var(--ease-out);
}
.rc-slide-cue.is-far {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
  transform: scale(1.1);
}
.rc-quote {
  display: flex;
  flex-direction: column;
  gap: 1px;
  width: 100%;
  min-width: 120px;
  margin: 0 0 6px;
  padding: 5px 9px;
  border-radius: 10px;
  border-inline-start: 3px solid rgb(var(--c-accent));
  background: rgb(var(--c-tint) / 0.1);
  text-align: start;
  font-size: 12.5px;
  line-height: 1.3;
}
.is-mine .rc-quote {
  border-inline-start-color: rgb(var(--c-accent-fg) / 0.7);
  background: rgb(0 0 0 / 0.14);
}
.rc-quote-name {
  overflow: hidden;
  font-weight: 750;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.is-mine .rc-quote-name {
  color: inherit !important;
}
.rc-quote-text {
  display: -webkit-box;
  overflow: hidden;
  opacity: 0.8;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow-wrap: anywhere;
}
.rc-unsent {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13.5px;
  font-style: italic;
  opacity: 0.75;
}
.rc-msg.is-unsent .rc-bubble {
  background: transparent;
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.18);
  color: rgb(var(--c-fg) / 0.7);
}
.rc-msg.is-sticker .rc-bubble {
  padding: 0;
  background: transparent;
  box-shadow: none;
}
.rc-msg.is-sticker .rc-quote {
  background: rgb(var(--c-tint) / 0.1);
  color: rgb(var(--c-fg));
}
.rc-sticker {
  width: 112px;
  height: 112px;
}
.rc-msg.is-flash .rc-bubble {
  animation: rc-flash 1.3s ease-out;
}
@keyframes rc-flash {
  0%,
  35% {
    box-shadow: 0 0 0 3px rgb(var(--c-accent) / 0.7);
  }
  100% {
    box-shadow: 0 0 0 3px rgb(var(--c-accent) / 0);
  }
}
@keyframes rc-menu-in {
  from {
    opacity: 0;
    transform: translateY(-4px) scale(0.98);
  }
}
.rc-panel {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.rc-tabs {
  display: flex;
  gap: 4px;
  padding: 2px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.08);
  align-self: flex-start;
}
.rc-tab {
  padding: 5px 12px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.6);
  font-size: 12.5px;
  font-weight: 700;
}
.rc-tab.is-on {
  background: rgb(var(--c-elev));
  color: rgb(var(--c-fg));
  box-shadow: 0 1px 3px rgb(0 0 0 / 0.18);
}
.rc-stickers {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(64px, 1fr));
  gap: 4px;
  max-height: 220px;
  overflow-y: auto;
  overscroll-behavior: contain;
}
.rc-stick {
  display: grid;
  place-items: center;
  aspect-ratio: 1;
  border-radius: 12px;
  transition: transform 0.12s var(--ease-out);
}
.rc-stick:hover,
.rc-stick:focus-visible {
  background: rgb(var(--c-tint) / 0.1);
  transform: scale(1.06);
}
.rc-stick-art {
  width: 56px;
  height: 56px;
}
.rc-context {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0 4px 6px;
  padding: 7px 6px 7px 12px;
  border-radius: 14px;
  border-inline-start: 3px solid rgb(var(--c-accent));
  background: rgb(var(--c-tint) / 0.07);
  animation: rc-menu-in 0.16s var(--ease-out) both;
}
.rc-context-icon {
  color: rgb(var(--c-accent));
}
.rc-context-body {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  font-size: 12.5px;
  line-height: 1.3;
}
.rc-context-title {
  font-weight: 750;
}
.rc-context-text {
  overflow: hidden;
  color: rgb(var(--c-fg) / 0.65);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rc-icon-btn.is-small {
  width: 30px;
  height: 30px;
}
@media (prefers-reduced-motion: reduce) {
  .rc-context,
  .rc-msg.is-flash .rc-bubble {
    animation: none;
  }
}
/* Pictures and files. */
.rc-msg.is-media .rc-bubble {
  padding: 4px;
}
.rc-msg.is-pic .rc-bubble {
  background: transparent;
  box-shadow: none;
}
.rc-msg.is-pic .rc-quote {
  margin: 0 0 4px;
}
.rc-pic {
  position: relative;
  display: block;
  max-width: 100%;
  overflow: hidden;
  border-radius: 14px;
  background: rgb(var(--c-tint) / 0.1);
  cursor: zoom-in;
}
.rc-pic-blur {
  position: absolute;
  inset: -8px;
  background-size: cover;
  background-position: center;
  filter: blur(14px);
}
.rc-pic img {
  position: relative;
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
  opacity: 0;
  transition: opacity 0.25s ease;
}
.rc-pic img.is-in {
  opacity: 1;
}
.rc-pic-gone {
  position: relative;
  display: flex;
  height: 100%;
  min-height: 90px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 10px;
  color: rgb(var(--c-fg) / 0.7);
  font-size: 12px;
  text-align: center;
}
.rc-pic-cover {
  position: absolute;
  inset: 0;
  background: rgb(0 0 0 / 0.35);
}
.rc-ring {
  position: absolute;
  top: 50%;
  left: 50%;
  width: 44px;
  height: 44px;
  margin: -22px 0 0 -22px;
  transform: rotate(-90deg);
}
.rc-ring-track,
.rc-ring-fill {
  fill: none;
  stroke-width: 3;
}
.rc-ring-track {
  stroke: rgb(255 255 255 / 0.3);
}
.rc-ring-fill {
  stroke: #fff;
  stroke-dasharray: 94.25;
  stroke-linecap: round;
  transition: stroke-dashoffset 0.2s linear;
}
.rc-file {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 200px;
  max-width: 280px;
  padding: 6px 4px 6px 8px;
}
.rc-file-icon {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 10px;
  background: rgb(var(--c-tint) / 0.12);
}
.is-mine .rc-file-icon {
  background: rgb(0 0 0 / 0.15);
}
.rc-file-text {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 2px;
}
.rc-file-name {
  overflow: hidden;
  font-size: 13.5px;
  font-weight: 650;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rc-file-size {
  font-size: 12px;
  opacity: 0.7;
}
.rc-file-bar {
  display: block;
  height: 4px;
  overflow: hidden;
  border-radius: 2px;
  background: rgb(0 0 0 / 0.18);
}
.rc-file-bar i {
  display: block;
  height: 100%;
  background: currentColor;
  transition: width 0.2s linear;
}
.rc-file-save {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 50%;
}
.rc-file-save:hover {
  background: rgb(var(--c-tint) / 0.12);
}
.rc-cancel {
  margin-inline-start: 6px;
  font-weight: 700;
  text-decoration: underline;
}
.rc-drop {
  position: absolute;
  inset: 0;
  z-index: 4;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  border: 2px dashed rgb(var(--c-accent));
  border-radius: 16px;
  background: rgb(var(--c-elev) / 0.92);
  color: rgb(var(--c-fg));
  font-size: 14px;
  font-weight: 700;
  pointer-events: none;
}
.rc-viewer {
  position: fixed;
  inset: 0;
  z-index: 1200;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: calc(64px + var(--inset-top, 0px)) 16px calc(24px + var(--inset-bottom, 0px));
  background: rgb(0 0 0 / 0.9);
}
.rc-viewer-bar {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: calc(10px + var(--inset-top, 0px)) 12px 10px 18px;
  color: #fff;
}
.rc-viewer-name {
  flex: 1;
  overflow: hidden;
  font-size: 14px;
  font-weight: 700;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rc-viewer-btn {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border-radius: 50%;
  color: #fff;
}
.rc-viewer-btn:hover,
.rc-viewer-btn:focus-visible {
  background: rgb(255 255 255 / 0.14);
}
.rc-viewer-img {
  max-width: 100%;
  max-height: 100%;
  border-radius: 6px;
  object-fit: contain;
  cursor: zoom-out;
}
.rc-view-enter-active,
.rc-view-leave-active {
  transition: opacity 0.18s ease;
}
.rc-view-enter-active .rc-viewer-img {
  transition: transform 0.22s var(--ease-out);
}
.rc-view-enter-from,
.rc-view-leave-to {
  opacity: 0;
}
.rc-view-enter-from .rc-viewer-img {
  transform: scale(0.94);
}
@media (prefers-reduced-motion: reduce) {
  .rc-pic img,
  .rc-view-enter-active,
  .rc-view-leave-active,
  .rc-view-enter-active .rc-viewer-img {
    transition: none;
  }
}
</style>
