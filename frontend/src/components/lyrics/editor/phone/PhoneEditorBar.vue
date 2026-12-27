<template>
  <!-- A phone's way through the editor, as its other pages have it: the way
       back at the left (out of the editor from the first step), what the
       step is for, which of three it is, and a line that fills as they go. -->
  <header class="pbar">
    <button class="pbar-back press" :aria-label="first ? t('common.close') : t('publish.back')" :disabled="locked" @click="backOrClose">
      <Icon :icon="first ? 'ph:x-bold' : 'ph:arrow-left-bold'" class="h-[22px] w-[22px]" />
    </button>
    <div class="pbar-words">
      <p class="pbar-title">{{ title }}</p>
      <!-- The song is named under the bar on the first step: not twice. -->
      <p class="pbar-sub" dir="auto">{{ t('publish.stepOf', { n: phase + 1, total: 3 }) }}<template v-if="!first && song"> · {{ song }}</template></p>
    </div>
  </header>
  <div class="pbar-steps" aria-hidden="true">
    <i v-for="n in 3" :key="n" :class="{ 'is-done': n - 1 < phase, 'is-on': n - 1 === phase }" />
  </div>
</template>

<script setup>
import { computed, inject } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { LYRICS_EDITOR, WORDS } from '/src/model/lyrics/useLyricsSubmit'

const { t } = useI18n()
const { s, close } = inject(LYRICS_EDITOR)

const phase = computed(() => s.phase.value)
const first = computed(() => phase.value === WORDS)
// Publishing cannot be called back, and once out there is nothing to go
// back to.
const locked = computed(() => s.status.value === 'sending')
const title = computed(() => [t('publish.step.paste'), t('publish.step.sync'), t('publish.step.review')][phase.value] || '')
const song = computed(() => s.song.value.title || s.form.value.track || '')

function backOrClose() {
  if (first.value || s.status.value === 'done') close()
  else s.back()
}
</script>

<style scoped>
.pbar {
  display: flex;
  flex-shrink: 0;
  align-items: center;
  gap: 4px;
  height: 56px;
  padding: 0 12px 0 6px;
}
.pbar-back {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  flex-shrink: 0;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.9);
}
.pbar-back:active {
  background: rgb(var(--c-tint) / 0.1);
}
.pbar-words {
  min-width: 0;
  flex: 1;
}
.pbar-title {
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.01em;
}
.pbar-sub {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.55);
}
.pbar-steps {
  display: grid;
  flex-shrink: 0;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 4px;
  padding: 0 16px 10px;
}
.pbar-steps i {
  height: 3px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.12);
  transition: background-color 0.3s ease;
}
.pbar-steps i.is-done {
  background: rgb(var(--c-accent) / 0.55);
}
.pbar-steps i.is-on {
  background: rgb(var(--c-accent));
}
</style>
