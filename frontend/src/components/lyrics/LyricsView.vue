<template>
  <div class="lyrics-view" :class="{ 'is-large': large, 'is-compact': compact }">
    <LyricsSkeleton v-if="tools.loading.value" :large="large" />
    <LyricsLines v-else-if="tools.hasLines.value" :large="large" />
    <LyricsPlain v-else-if="tools.plain.value" :text="tools.plain.value" :large="large" />
    <LyricsEmpty v-else :compact="compact" :large="large" />

    <!-- Fetched the first time each is opened, and kept for its closing. -->
    <LyricsOffsetBar v-if="tools.hasLines.value && wanted.offset" />
    <LyricsVersions v-if="tools.hasLines.value && wanted.versions" />
  </div>
</template>

<script setup>
import { defineAsyncComponent, reactive, watchEffect } from 'vue'
import { useUi } from '/src/model/ui'
import { useLyricsTools } from '/src/model/lyrics/useLyricsTools'
import LyricsSkeleton from './LyricsSkeleton.vue'
import LyricsLines from './LyricsLines.vue'
import LyricsEmpty from './LyricsEmpty.vue'
// Words without timing are the exception, and come over the network anyway:
// fetched with them, not with every start.
const LyricsPlain = defineAsyncComponent(() => import('./LyricsPlain.vue'))
// Opened by hand now and then, so not part of every start.
const LyricsOffsetBar = defineAsyncComponent(() => import('./LyricsOffsetBar.vue'))
const LyricsVersions = defineAsyncComponent(() => import('./LyricsVersions.vue'))

// The lyrics of the song playing, in whichever state they are: on their way,
// in time, words only, missing, or out of reach while offline.
defineProps({
  // Big, left-aligned typography for the full Now Playing view.
  large: { type: Boolean, default: false },
  // The mini player: no big buttons; editing happens in the full window.
  compact: { type: Boolean, default: false },
})

const tools = useLyricsTools()
const ui = useUi()
const wanted = reactive({ offset: false, versions: false })
watchEffect(() => {
  if (ui.lyricsSyncOpen.value) wanted.offset = true
  if (tools.versionsOpen.value) wanted.versions = true
})
</script>

<style scoped>
.lyrics-view {
  position: relative;
  height: 100%;
  min-height: 0;
  overflow: hidden;
}
</style>

<style>
/* The lyrics' own accent (--lx), with the colour of words on it (--lx-fg):
   the palette's, except over a song's cover (the full Now Playing, the
   phone's tinted player), where white stands out as the play button does.
   The palette's accent is fitted to the page, and on a light palette it is
   dark: dark on the dark cover it all but vanished. */
.np,
.pnp.is-tinted {
  --lx: 255 255 255;
  --lx-fg: 20 22 26;
}
</style>
