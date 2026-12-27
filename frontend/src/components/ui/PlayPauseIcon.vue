<template>
  <!-- Play and pause as one shape: the triangle's two halves fold into the
       two bars and back, so a press is seen to turn one into the other. -->
  <svg class="ppi" :class="{ 'is-playing': playing }" viewBox="0 0 24 24" aria-hidden="true">
    <path class="ppi-a" />
    <path class="ppi-b" />
  </svg>
</template>

<script setup>
defineProps({
  // Playing: the bars (a press pauses); paused: the triangle.
  playing: { type: Boolean, default: false },
})
</script>

<style scoped>
.ppi {
  display: block;
  overflow: visible;
}
.ppi path {
  fill: currentColor;
  stroke: currentColor;
  stroke-width: 1.6;
  stroke-linejoin: round;
  transition: d 0.32s cubic-bezier(0.3, 1.3, 0.5, 1);
}
/* The triangle, as a left and a right half. */
.ppi-a {
  d: path('M7 4.6 L12.4 8.1 L12.4 15.9 L7 19.4 Z');
}
.ppi-b {
  d: path('M12.4 8.1 L18.6 12 L18.6 12 L12.4 15.9 Z');
}
/* The two bars. */
.is-playing .ppi-a {
  d: path('M6.6 5 L10 5 L10 19 L6.6 19 Z');
}
.is-playing .ppi-b {
  d: path('M14 5 L17.4 5 L17.4 19 L14 19 Z');
}
@media (prefers-reduced-motion: reduce) {
  .ppi path {
    transition: none;
  }
}
</style>
