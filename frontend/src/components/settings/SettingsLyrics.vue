<template>
  <section>
    <h2 class="group-title">{{ t('settings.lyricsGroup') }}</h2>
    <label class="row">
      <Icon icon="ph:microphone-stage" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('settings.wordByWord') }}</p>
        <p class="row-hint">{{ t('settings.wordByWordHint') }}</p>
      </div>
      <input
        type="checkbox"
        class="switch"
        :checked="player.wordByWord.value"
        @change="player.setWordByWord($event.target.checked)"
      />
    </label>
    <!-- Lyrics in another script: the same line in Latin letters under each
         (model/lyrics/roman.js). -->
    <label class="row">
      <Icon icon="ph:translate" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('settings.lyricsRoman') }}</p>
        <p class="row-hint">{{ t('settings.lyricsRomanHint') }}</p>
      </div>
      <input type="checkbox" class="switch" :checked="romanOn" @change="setRomanOn($event.target.checked)" />
    </label>
    <!-- How the line being sung stands out, in every lyrics view. -->
    <div class="row row-stack">
      <Icon icon="ph:sparkle" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('settings.lyricsStyle') }}</p>
        <p class="row-hint">{{ t('settings.lyricsStyleHint') }}</p>
        <div class="lyric-looks" role="radiogroup" :aria-label="t('settings.lyricsStyle')">
          <button
            v-for="look in LYRICS_STYLES"
            :key="look"
            class="lyric-look press"
            :class="[`look-${look}`, { 'is-on': lyricsStyle === look }]"
            role="radio"
            :aria-checked="lyricsStyle === look"
            @click="setLyricsStyle(look)"
          >
            <span class="lyric-look-sample" aria-hidden="true"><b>La</b> la <i>la</i></span>
            <span class="lyric-look-name">{{ t(`settings.lyrics${look[0].toUpperCase()}${look.slice(1)}`) }}</span>
          </button>
        </div>
      </div>
    </div>
    <label class="row">
      <Icon icon="ph:text-align-left" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('settings.downloadLyrics') }}</p>
        <p class="row-hint">{{ t('settings.downloadLyricsHint') }}</p>
      </div>
      <input
        type="checkbox"
        class="switch"
        :checked="!!s.download_lyrics"
        @change="sm.update({ download_lyrics: $event.target.checked })"
      />
    </label>
    <!-- The sources asked beside LRCLIB and YouTube Music, each a switch of
         its own (Backend lyrics_more.py). -->
    <div class="row row-stack">
      <Icon icon="ph:stack" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('settings.lyricsSources') }}</p>
        <p class="row-hint">{{ t('settings.lyricsSourcesHint') }}</p>
        <div class="lyric-sources">
          <!-- One the owner has switched off for everyone (control.py) says
               so, and its switch rests until it is back. -->
          <label v-for="src in LYRICS_SOURCES" :key="src.id" class="lyric-source" :class="{ 'is-off': ownerOff(src.id) }">
            <span class="min-w-0">
              {{ src.name }}
              <span v-if="ownerOff(src.id)" class="lyric-source-off">{{ t('settings.lyricsSourceOff') }}</span>
            </span>
            <input
              type="checkbox"
              class="switch"
              :checked="extraSources.includes(src.id) && !ownerOff(src.id)"
              :disabled="ownerOff(src.id)"
              @change="setExtraSource(src.id, $event.target.checked)"
            />
          </label>
        </div>
      </div>
    </div>
    <!-- Where the words are kept on disk: a computer's to choose, where the
         music folder is the person's own. -->
    <div v-if="!desktop.isAndroid" class="row">
      <Icon icon="ph:folders" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('settings.lyricsStorage') }}</p>
        <p class="row-hint">
          {{ s.lyrics_storage === 'central' ? t('settings.lyricsCentralHint') : t('settings.lyricsSidecarHint') }}
        </p>
      </div>
      <div class="seg">
        <button
          class="seg-item"
          :class="{ 'is-active': s.lyrics_storage !== 'central' }"
          @click="sm.setLyricsStorage('sidecar')"
        >
          {{ t('settings.lyricsSidecar') }}
        </button>
        <button
          class="seg-item"
          :class="{ 'is-active': s.lyrics_storage === 'central' }"
          @click="sm.setLyricsStorage('central')"
        >
          {{ t('settings.lyricsCentral') }}
        </button>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { Icon } from '@iconify/vue'
import { useSettingsManager } from '/src/model/settings'
import { usePlayer } from '/src/model/player'
import { useI18n } from '/src/i18n'
import { desktop } from '/src/desktop/bridge'
import { LYRICS_STYLES, lyricsStyle, setLyricsStyle } from '/src/model/lyrics/style'
import { romanOn, setRomanOn } from '/src/model/lyrics/roman'
import { isOff } from '/src/model/control'

const { t } = useI18n()
const sm = useSettingsManager()
const player = usePlayer()
const s = computed(() => sm.settings.value)

// Names of services, the same in every language. All on until turned off.
const LYRICS_SOURCES = [
  { id: 'lrcred', name: 'Apple Music · lrc.red' },
  { id: 'kugou', name: 'KuGou' },
  { id: 'qq', name: 'QQ Music' },
]
const extraSources = computed(() =>
  Array.isArray(s.value.lyrics_extra_sources) ? s.value.lyrics_extra_sources : LYRICS_SOURCES.map((x) => x.id)
)
// Switched off by the owner for every copy, all three or this one.
function ownerOff(id) {
  return isOff('lyrics_more') || isOff(`lyrics_${id}`)
}
function setExtraSource(id, on) {
  const next = LYRICS_SOURCES.map((x) => x.id).filter((x) => (x === id ? on : extraSources.value.includes(x)))
  sm.update({ lyrics_extra_sources: next })
}
</script>

<style scoped>
.row-stack {
  align-items: flex-start;
}
.lyric-looks {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin-top: 12px;
}
.lyric-look {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  min-height: 64px;
  padding: 10px 12px;
  border-radius: 16px;
  background: rgb(var(--c-tint) / 0.06);
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.08);
  text-align: start;
  transition:
    background-color 0.2s ease,
    box-shadow 0.2s ease;
}
.lyric-look.is-on {
  background: rgb(var(--c-accent) / 0.14);
  box-shadow: inset 0 0 0 2px rgb(var(--c-accent));
}
.lyric-look-sample {
  font-size: 17px;
  font-weight: 800;
  letter-spacing: -0.01em;
  color: rgb(var(--c-fg) / 0.45);
}
.lyric-look-sample b {
  color: rgb(var(--c-fg));
}
.lyric-look-name {
  font-size: 12.5px;
  font-weight: 650;
  color: rgb(var(--c-fg) / 0.8);
}
/* Each sample, a hint of its look. */
.look-fluid .lyric-look-sample i {
  filter: blur(1.2px);
}
.look-karaoke .lyric-look-sample b {
  text-shadow: 0 0 10px rgb(var(--c-fg) / 0.6);
}
.look-focus .lyric-look-sample i {
  display: inline-block;
  transform: scale(0.8);
  filter: blur(1.6px);
}
.look-bounce .lyric-look-sample b {
  display: inline-block;
  transform: translateY(-3px);
}
.look-reveal .lyric-look-sample i {
  color: rgb(var(--c-fg) / 0.12);
}
.lyric-sources {
  display: grid;
  gap: 8px;
  margin-top: 12px;
}
.lyric-source.is-off {
  color: rgb(var(--c-fg) / 0.6);
}
.lyric-source-off {
  margin-left: 6px;
  font-size: 12px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.65);
}
.lyric-source {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 14px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.85);
}
</style>
