<template>
  <!-- One of Dannify's stickers, drawn from its name (model/room/stickers.js:
       our own drawings, never anything received). One this copy does not
       know is said in words. -->
  <span v-if="art" class="rs" :class="{ 'is-still': still }" role="img" :aria-label="stickerLabel(name, t)" v-html="art" />
  <span v-else class="rs-unknown">{{ t('rooms.sticker') }}</span>
</template>

<script setup>
import { computed } from 'vue'
import { useI18n } from '/src/i18n'
import { stickerArt, stickerLabel } from '/src/model/room/stickers'

const props = defineProps({
  name: { type: String, required: true },
  // Held still (in the picker: a grid of them all moving is too much).
  still: { type: Boolean, default: false },
})
const { t } = useI18n()
const art = computed(() => stickerArt(props.name))
</script>

<style>
.rs {
  display: inline-block;
  line-height: 0;
}
.rs svg {
  display: block;
  width: 100%;
  height: 100%;
  overflow: visible;
}
.rs-unknown {
  font-style: italic;
  opacity: 0.7;
}
.rs [class^='st-'],
.rs [class*=' st-'] {
  transform-box: fill-box;
  transform-origin: center;
}
.rs .st-wave {
  transform-origin: 0% 100%;
  animation: st-wave 1.1s ease-in-out infinite;
}
.rs .st-sway {
  transform-origin: 50% 100%;
  animation: st-sway 0.9s ease-in-out infinite alternate;
}
.rs .st-float {
  animation: st-float 1.6s ease-in-out infinite;
}
.rs .st-beat {
  animation: st-beat 1s ease-in-out infinite;
}
.rs .st-drip {
  animation: st-drip 1.2s ease-in infinite;
}
.rs .st-pop {
  animation: st-pop 1.2s ease-out infinite;
}
.rs .st-glint {
  animation: st-glint 2.4s ease-in-out infinite;
}
.rs .st-zz {
  animation: st-float 2s ease-in-out infinite;
}
.rs .st-confetti {
  animation: st-sway 0.7s ease-in-out infinite alternate;
}
.rs .st-spin {
  transform-origin: 50% 50%;
  animation: st-spin 2.4s linear infinite;
}
.rs .st-flicker {
  transform-origin: 50% 100%;
  animation: st-flicker 0.5s ease-in-out infinite alternate;
}
.rs .st-ring {
  animation: st-ring 1.4s ease-out infinite;
}
.rs .st-wave1,
.rs .st-wave2,
.rs .st-wave3 {
  animation: st-fade 1.2s ease-in-out infinite;
}
.rs .st-wave2 {
  animation-delay: 0.2s;
}
.rs .st-wave3 {
  animation-delay: 0.4s;
}
.rs .st-twinkle {
  animation: st-twinkle 1.2s ease-in-out infinite;
}
@keyframes st-wave {
  0%,
  100% {
    transform: rotate(0deg);
  }
  50% {
    transform: rotate(-22deg);
  }
}
@keyframes st-sway {
  from {
    transform: rotate(-6deg);
  }
  to {
    transform: rotate(6deg);
  }
}
@keyframes st-float {
  0%,
  100% {
    transform: translateY(0);
    opacity: 1;
  }
  50% {
    transform: translateY(-7px);
    opacity: 0.75;
  }
}
@keyframes st-beat {
  0%,
  100% {
    transform: scale(1);
  }
  15% {
    transform: scale(1.14);
  }
  30% {
    transform: scale(0.98);
  }
  45% {
    transform: scale(1.08);
  }
}
@keyframes st-drip {
  0% {
    transform: translateY(-4px);
    opacity: 0;
  }
  30% {
    opacity: 1;
  }
  100% {
    transform: translateY(10px);
    opacity: 0;
  }
}
@keyframes st-pop {
  0% {
    opacity: 0;
    transform: scale(0.6);
  }
  40% {
    opacity: 1;
    transform: scale(1.05);
  }
  100% {
    opacity: 0;
    transform: scale(1.15);
  }
}
@keyframes st-glint {
  0%,
  70%,
  100% {
    opacity: 0.15;
  }
  80% {
    opacity: 0.9;
  }
}
@keyframes st-spin {
  to {
    transform: rotate(360deg);
  }
}
@keyframes st-flicker {
  from {
    transform: scaleY(0.94) scaleX(1.03);
  }
  to {
    transform: scaleY(1.04) scaleX(0.98);
  }
}
@keyframes st-ring {
  0% {
    opacity: 0.8;
    transform: scale(0.85);
  }
  100% {
    opacity: 0;
    transform: scale(1.12);
  }
}
@keyframes st-fade {
  0%,
  100% {
    opacity: 0.25;
  }
  50% {
    opacity: 1;
  }
}
@keyframes st-twinkle {
  0%,
  100% {
    opacity: 0.4;
    transform: scale(0.8) rotate(0deg);
  }
  50% {
    opacity: 1;
    transform: scale(1.1) rotate(20deg);
  }
}
.rs.is-still *,
.rs.is-still [class^='st-'] {
  animation: none !important;
}
@media (prefers-reduced-motion: reduce) {
  .rs * {
    animation: none !important;
  }
}
</style>
