<template>
  <!-- A phone's Library tab: big tiles for the places in it, then the
       sidebar's library as a page of its own. One page that scrolls as one,
       the tiles going up with it (Spotify's and OpenTune's way), not a
       small list scrolling in a box under tiles that stay put. -->
  <div class="ylib">
    <LibraryTiles class="ylib-tiles" />
    <Sidebar page :scroller="scroller" class="ylib-list" />
  </div>
</template>

<script setup>
import { inject, ref } from 'vue'
import Sidebar from '/src/components/shell/Sidebar.vue'
import LibraryTiles from '/src/components/phone/LibraryTiles.vue'

// The window's one scroll for pages (App.vue), which the list's rows ride on.
const scroller = inject('viewScroller', ref(null))
</script>

<style scoped>
.ylib {
  display: flex;
  flex-direction: column;
  min-height: 100%;
}
.ylib-tiles {
  flex-shrink: 0;
}
</style>
