<template>
  <div class="lyrics-empty" :class="{ 'is-mini': compact, 'is-large': large }">
    <!-- Switched off by Dannify's owner (control.py): said, with their words,
         rather than "none found" and an editor that could not send. -->
    <template v-if="ownerOff">
      <span class="le-icon"><Icon icon="ph:info" class="le-glyph" /></span>
      <p class="le-title">{{ t('control.offToast', { what: t('control.feature.lyrics') }) }}</p>
      <p v-if="ownerText && !compact" class="le-text">{{ ownerText }}</p>
    </template>

    <!-- Offline, "none found" would be a guess: say what is actually wrong.
         They come in by themselves when the connection is back. -->
    <template v-else-if="tools.isOffline.value">
      <span class="le-icon"><Icon icon="ph:wifi-slash" class="le-glyph" /></span>
      <p class="le-title">{{ t('lyrics.offlineTitle') }}</p>
      <p v-if="!compact" class="le-text">{{ t('lyrics.offlineText') }}</p>
      <div class="le-actions">
        <button
          class="btn btn-pill press le-btn"
          :disabled="tools.refreshing.value || tools.checking.value"
          @click="tools.refresh"
        >
          <Icon icon="ph:arrows-clockwise" class="h-4 w-4" :class="{ 'animate-spin': tools.refreshing.value }" />
          {{ t('lyrics.tryAgain') }}
        </button>
      </div>
    </template>

    <!-- The lookup itself went wrong: not "none found", which would send
         someone off to write lyrics that may well exist. -->
    <template v-else-if="tools.failed.value">
      <span class="le-icon"><Icon icon="ph:cloud-warning" class="le-glyph" /></span>
      <p class="le-title">{{ t('lyrics.failedTitle') }}</p>
      <p v-if="!compact" class="le-text">{{ t('lyrics.failedText') }}</p>
      <div class="le-actions">
        <button class="btn btn-pill press le-btn" :disabled="tools.refreshing.value" @click="tools.refresh">
          <Icon icon="ph:arrows-clockwise" class="h-4 w-4" :class="{ 'animate-spin': tools.refreshing.value }" />
          {{ t('lyrics.tryAgain') }}
        </button>
        <button v-if="!compact" class="btn btn-pill press le-btn" @click="tools.search">
          <Icon icon="ph:magnifying-glass-bold" class="h-4 w-4" />
          {{ t('lyricsSearch.openShort') }}
        </button>
      </div>
    </template>

    <!-- The mini player: a line, and a way to the full window, where there
         is room to write them. -->
    <template v-else-if="compact">
      <span class="le-icon"><Icon icon="ph:microphone-stage" class="le-glyph" /></span>
      <p class="le-title">{{ t('lyrics.none') }}</p>
      <button class="le-link" @click="tools.contribute">
        {{ t('lyrics.addInFullWindow') }}
        <Icon icon="ph:arrow-square-out" class="h-3.5 w-3.5" />
      </button>
    </template>

    <!-- Nothing found. A television shows lyrics but is no place to write
         them, so it says where they can be; anywhere else writing them is
         the headline action. -->
    <template v-else>
      <span class="le-icon is-none"><Icon icon="ph:microphone-stage-fill" class="le-glyph" /></span>
      <p class="le-title">{{ t('lyrics.none') }}</p>
      <p class="le-text">{{ tools.canWrite ? t('lyrics.contributeBlurb') : t('lyrics.writeElsewhere') }}</p>
      <button v-if="tools.canWrite" class="btn-base btn-pill press le-cta le-main" @click="tools.contribute">
        <Icon icon="ph:plus-bold" class="h-4 w-4" />
        {{ t('lyrics.contribute') }}
      </button>
      <div class="le-quiet">
        <button class="le-soft press" @click="tools.search">
          <Icon icon="ph:magnifying-glass-bold" class="h-4 w-4" />
          {{ t('lyricsSearch.openShort') }}
        </button>
        <button class="le-soft press" :disabled="tools.refreshing.value" @click="tools.refresh">
          <Icon icon="ph:arrows-clockwise-bold" class="h-4 w-4" :class="{ 'animate-spin': tools.refreshing.value }" />
          {{ t('lyrics.tryAgain') }}
        </button>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { useLyricsTools } from '/src/model/lyrics/useLyricsTools'
import { isOff, ownerWords, switchedOff } from '/src/model/control'

defineProps({
  // The mini player: a line and a link, no big buttons.
  compact: { type: Boolean, default: false },
  // The full Now Playing (desktop or phone): room for bigger type.
  large: { type: Boolean, default: false },
})

const { t } = useI18n()
const tools = useLyricsTools()
const ownerOff = computed(() => isOff('lyrics'))
const ownerText = computed(() => (ownerOff.value ? ownerWords((switchedOff.value.lyrics || {}).text) : ''))
</script>

<style scoped>
/* The app's empty state (EmptyState.vue), sized for a pane that can be
   short: centred, and scrolling rather than clipping when it has to.
   (Its own class names: .is-compact on the page is the phone's layout,
   and a selector of that name here used to dress every phone's empty
   lyrics as the mini player's.) */
.lyrics-empty {
  display: flex;
  height: 100%;
  flex-direction: column;
  align-items: center;
  /* "safe": a pane too short for it scrolls from the top instead of
     cutting the icon off above the fold. */
  justify-content: safe center;
  gap: 8px;
  padding: 24px;
  overflow-y: auto;
  text-align: center;
  scrollbar-width: none;
}
.le-icon {
  display: grid;
  place-items: center;
  width: 60px;
  height: 60px;
  margin-bottom: 8px;
  flex-shrink: 0;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.08);
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.06);
  color: rgb(var(--c-fg) / 0.7);
}
.le-glyph {
  width: 26px;
  height: 26px;
}
.le-title {
  max-width: 340px;
  font-family: var(--font-display, theme('fontFamily.display'));
  font-size: 17px;
  font-weight: 700;
  line-height: 1.3;
  letter-spacing: -0.01em;
  color: rgb(var(--c-fg));
}
.le-text {
  max-width: 340px;
  font-size: 13px;
  line-height: 1.55;
  color: rgb(var(--c-fg) / 0.7);
}
.le-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 10px;
}
.le-btn {
  height: 38px;
  padding: 0 16px;
}
/* Writing them: the one filled button. */
.le-cta {
  background: rgb(var(--lx, var(--c-accent)));
  color: rgb(var(--lx-fg, var(--c-accent-fg)));
}
.le-cta:hover {
  filter: brightness(1.06);
}
.is-large .le-icon {
  width: 72px;
  height: 72px;
}
.is-large .le-glyph {
  width: 32px;
  height: 32px;
}
.is-large .le-title {
  font-size: 21px;
}
.is-large .le-text {
  font-size: 14px;
}
/* By finger: buttons a thumb finds. */
html.is-touch .le-btn {
  height: 44px;
  padding: 0 18px;
  font-size: 14px;
}
.le-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border-radius: 6px;
  font-size: 12.5px;
  font-weight: 600;
  color: rgb(var(--lx, var(--c-accent)));
}
.le-link:hover {
  text-decoration: underline;
}
/* Nothing found: the badge in the lyrics' own colour, one filled button
   (the thing to do), and the other two as quiet chips under it. */
.le-icon.is-none {
  background: rgb(var(--lx, var(--c-accent)) / 0.14);
  box-shadow: inset 0 0 0 1px rgb(var(--lx, var(--c-accent)) / 0.18);
  color: rgb(var(--lx, var(--c-accent)));
}
.le-main {
  gap: 8px;
  width: min(300px, 100%);
  height: 48px;
  margin-top: 14px;
  justify-content: center;
  font-size: 15px;
  font-weight: 700;
}
.le-quiet {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 10px;
}
.le-soft {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 38px;
  padding: 0 14px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.78);
  background: rgb(var(--c-tint) / 0.07);
  transition: background-color 0.15s ease;
}
.le-soft:hover {
  background: rgb(var(--c-tint) / 0.12);
}
.le-soft:disabled {
  opacity: 0.6;
}
html.is-touch .le-soft {
  height: 42px;
  padding: 0 16px;
}
/* The mini player. */
.lyrics-empty.is-mini {
  gap: 6px;
  padding: 16px;
}
.is-mini .le-icon {
  width: 44px;
  height: 44px;
  margin-bottom: 2px;
}
.is-mini .le-glyph {
  width: 22px;
  height: 22px;
}
.is-mini .le-title {
  font-size: 13px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.75);
}
.is-mini .le-actions {
  margin-top: 2px;
}
.is-mini .le-btn {
  height: 30px;
  padding: 0 12px;
}
</style>
