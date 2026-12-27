<template>
  <section class="pw">
    <div class="pw-scroll">
      <!-- The song, once. -->
      <div class="pw-song">
        <CoverImage :src="s.cover.value" radius="sm" :size="48" class="pw-art" />
        <div class="min-w-0">
          <p class="pw-track" dir="auto">{{ form.track || '—' }}</p>
          <p class="pw-artist" dir="auto">{{ form.artist || '—' }}</p>
        </div>
      </div>

      <!-- Only a song that came without its title or artist asks for them. -->
      <div v-if="s.showDetails.value" class="pw-details">
        <input v-model="form.track" class="field" type="text" dir="auto" :placeholder="t('publish.title')" :aria-label="t('publish.title')" />
        <input v-model="form.artist" class="field" type="text" dir="auto" :placeholder="t('publish.artist')" :aria-label="t('publish.artist')" />
        <input v-model="form.album" class="field" type="text" dir="auto" :placeholder="t('publish.albumOptional')" :aria-label="t('publish.album')" />
      </div>

      <p v-if="s.restored.value" class="pw-note">
        <Icon icon="ph:clock-counter-clockwise-bold" class="h-4 w-4 shrink-0" />
        <span class="flex-1">{{ t('publish.restored') }}</span>
        <button class="pw-note-act" @click="s.startOver">{{ t('publish.startOver') }}</button>
      </p>
      <p v-if="s.seedTimes.value.length && !s.detectedSynced.value" class="pw-note is-accent">
        <Icon icon="ph:clock-clockwise-bold" class="h-4 w-4 shrink-0" />
        <span>{{ t('publish.keepsTiming') }}</span>
      </p>

      <!-- The words, written like a note: the page is the paper. -->
      <textarea
        ref="pasteEl"
        v-model="form.raw"
        class="pw-text"
        dir="auto"
        :placeholder="t('publish.pastePlaceholder')"
        :aria-label="t('publish.pastePlaceholder')"
        spellcheck="false"
      ></textarea>
    </div>

    <div class="pw-dock">
      <div class="pw-tools">
        <button class="pw-chip press" @mousedown.prevent @click="paste">
          <Icon icon="ph:clipboard-text-bold" class="h-4 w-4" />
          {{ t('publish.paste') }}
        </button>
        <button class="pw-chip press" :disabled="!form.raw.trim()" @mousedown.prevent @click="repeat">
          <Icon icon="ph:copy-simple-bold" class="h-4 w-4" />
          {{ t('publish.repeatLines') }}
        </button>
        <button v-if="part" class="pw-chip press" @mousedown.prevent @click="putPart">
          <Icon icon="ph:arrow-elbow-down-right-bold" class="h-4 w-4" />
          <span class="truncate">{{ t('publish.insertPart', { start: partLabel(part) }) }}</span>
        </button>
        <span class="pw-count" aria-live="polite">
          <template v-if="s.detectedSynced.value">{{ t('publish.detectedSynced', { count: s.syncedCount.value }) }}</template>
          <template v-else-if="s.plainCount.value">{{ t('publish.detectedPlain', { count: s.plainCount.value }) }}</template>
        </span>
      </div>

      <PhoneListen class="pw-listen" />

      <p v-if="blocker" class="pw-blocker">{{ blocker }}</p>
      <div class="pw-next">
        <!-- Words already in time: their timing can be fixed on its own. -->
        <button
          v-if="s.seedTimes.value.length && !s.detectedSynced.value"
          class="btn btn-pill press pw-alt"
          :disabled="!s.canLeaveWords.value"
          @click="s.goPhase(SYNC)"
        >
          {{ t('publish.fixTiming') }}
        </button>
        <button class="btn-accent btn-pill press pw-go" :disabled="!s.canLeaveWords.value" @click="s.nextFromWords">
          {{ nextLabel }}
          <Icon icon="ph:arrow-right-bold" class="h-4 w-4" />
        </button>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, inject, nextTick } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { LYRICS_EDITOR, SYNC } from '/src/model/lyrics/useLyricsSubmit'
import { repeatLines, insertPart, partLabel } from '/src/model/lyrics/repeat'
import { readText } from '/src/model/clipboard'
import { toast } from '/src/model/toast'
import CoverImage from '/src/components/ui/CoverImage.vue'
import PhoneListen from './PhoneListen.vue'

const { t } = useI18n()
const { s } = inject(LYRICS_EDITOR)
const form = s.form

const pasteEl = ref(null)
// The part last repeated, kept to be put in again further down the song.
const part = ref('')

const nextLabel = computed(() => {
  const untimed = s.untimedAfterWords.value
  if (s.detectedSynced.value || untimed === 0) return t('publish.next.review')
  if (untimed > 0) return t('publish.next.timeNew', { count: untimed })
  return t('publish.next.sync')
})
const blocker = computed(() => {
  const m = s.missing.value
  if (m.details) return t('publish.needDetails')
  if (m.duration) return t('publish.needDuration')
  return ''
})

async function apply(result) {
  if (!result) return
  form.value.raw = result.text
  await nextTick()
  const el = pasteEl.value
  if (!el) return
  el.focus({ preventScroll: true })
  el.setSelectionRange(result.selStart, result.selEnd)
}

function repeat() {
  const el = pasteEl.value
  if (!el) return
  const result = repeatLines(form.value.raw, el.selectionStart, el.selectionEnd)
  if (result) part.value = result.part
  apply(result)
}

function putPart() {
  const el = pasteEl.value
  if (!el || !part.value) return
  apply(insertPart(form.value.raw, el.selectionEnd, part.value))
}

// The words copied from a lyrics site, in at a tap: where the cursor is, or
// as the whole text when the box is empty.
async function paste() {
  const text = String((await readText()) || '').replace(/\r\n?/g, '\n')
  if (!text.trim()) {
    toast(t('publish.nothingToPaste'), { icon: 'ph:clipboard-text' })
    return
  }
  const el = pasteEl.value
  const raw = form.value.raw
  if (!raw.trim() || !el) {
    form.value.raw = text.trim()
    return
  }
  const at = el.selectionStart ?? raw.length
  const end = el.selectionEnd ?? at
  form.value.raw = raw.slice(0, at) + text + raw.slice(end)
  await nextTick()
  el.setSelectionRange(at + text.length, at + text.length)
}
</script>

<style scoped>
.pw {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
}
.pw-scroll {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  gap: 12px;
  padding: 4px 16px 8px;
  overflow-y: auto;
}
.pw-song {
  display: flex;
  align-items: center;
  gap: 12px;
}
.pw-art {
  width: 48px;
  height: 48px;
  flex-shrink: 0;
}
.pw-track {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 16px;
  font-weight: 700;
}
.pw-artist {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: rgb(var(--c-fg) / 0.6);
}
.pw-details {
  display: grid;
  gap: 8px;
}
.pw-details .field {
  height: 44px;
  font-size: 15px;
}
.pw-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgb(var(--c-tint) / 0.06);
  font-size: 13px;
  line-height: 1.5;
  color: rgb(var(--c-fg) / 0.8);
}
.pw-note.is-accent {
  background: rgb(var(--c-accent) / 0.1);
}
.pw-note.is-accent svg {
  color: rgb(var(--c-accent));
}
.pw-note-act {
  flex-shrink: 0;
  font-weight: 700;
  color: rgb(var(--c-accent));
}
/* The page is the paper: no box, the words in the app's own type. */
.pw-text {
  min-height: 220px;
  flex: 1;
  width: 100%;
  resize: none;
  padding: 4px 0;
  border: 0;
  background: transparent;
  color: rgb(var(--c-fg));
  font-size: 17px;
  line-height: 1.7;
  outline: none;
}
.pw-text::placeholder {
  color: rgb(var(--c-fg) / 0.4);
}
.pw-dock {
  display: flex;
  flex-shrink: 0;
  flex-direction: column;
  gap: 8px;
  padding: 10px 16px 12px;
  border-top: 1px solid rgb(var(--c-tint) / 0.08);
}
.pw-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  overflow-x: auto;
  scrollbar-width: none;
}
.pw-tools::-webkit-scrollbar {
  display: none;
}
.pw-chip {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  gap: 7px;
  max-width: 70vw;
  height: 36px;
  padding: 0 14px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.08);
  font-size: 13.5px;
  font-weight: 600;
}
/* A finger's height around it, and the chip no bigger. */
.pw-chip {
  position: relative;
}
.pw-chip::before {
  content: '';
  position: absolute;
  inset: -4px 0;
}
.pw-chip:disabled {
  opacity: 0.4;
}
.pw-count {
  flex-shrink: 0;
  margin-left: auto;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.55);
}
.pw-blocker {
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.6);
}
.pw-next {
  display: flex;
  gap: 8px;
}
.pw-go,
.pw-alt {
  height: 48px;
  justify-content: center;
  font-size: 15px;
}
.pw-go {
  flex: 1;
}
/* The keyboard up: the words get the room, the song's row waits. */
html.is-typing .pw-listen {
  display: none;
}
</style>
