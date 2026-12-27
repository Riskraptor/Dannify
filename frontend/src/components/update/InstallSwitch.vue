<template>
  <!-- Android's own row, drawn: the switch to turn on, as it will look on
       the page Android opens. A picture says it quicker than a sentence. -->
  <div class="isw" :class="{ 'is-on': on }" aria-hidden="true">
    <img class="isw-icon" src="/android-chrome-192x192.png" alt="" />
    <span class="isw-text">
      <span class="isw-app">Dannify</span>
      <span class="isw-label">{{ t('onboarding.installSwitch') }}</span>
    </span>
    <span class="isw-toggle"><span class="isw-knob" /></span>
  </div>
</template>

<script setup>
import { useI18n } from '/src/i18n'

// *on*: already allowed; otherwise the switch keeps turning itself on, to
// show what to do there.
defineProps({ on: { type: Boolean, default: false } })
const { t } = useI18n()
</script>

<style scoped>
.isw {
  display: flex;
  align-items: center;
  gap: 12px;
  width: min(340px, 100%);
  padding: 12px 14px;
  border-radius: 18px;
  background: rgb(var(--c-tint) / 0.07);
  border: 1px solid rgb(var(--c-tint) / 0.08);
  text-align: left;
}
.isw-icon {
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  border-radius: 10px;
}
.isw-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
}
.isw-app {
  font-size: 12px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.6);
}
.isw-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 15px;
  font-weight: 600;
}
.isw-toggle {
  position: relative;
  flex-shrink: 0;
  width: 46px;
  height: 28px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.22);
  animation: isw-track 2.8s ease-in-out infinite;
}
.isw-knob {
  position: absolute;
  top: 4px;
  left: 4px;
  width: 20px;
  height: 20px;
  border-radius: 999px;
  background: #fff;
  box-shadow: 0 1px 3px rgb(0 0 0 / 0.3);
  animation: isw-knob 2.8s ease-in-out infinite;
}
.isw.is-on .isw-toggle {
  animation: none;
  background: rgb(var(--c-accent));
}
.isw.is-on .isw-knob {
  animation: none;
  transform: translateX(18px);
}
@keyframes isw-track {
  0%,
  30% {
    background: rgb(var(--c-tint) / 0.22);
  }
  45%,
  90% {
    background: rgb(var(--c-accent));
  }
  100% {
    background: rgb(var(--c-tint) / 0.22);
  }
}
@keyframes isw-knob {
  0%,
  30% {
    transform: none;
  }
  45%,
  90% {
    transform: translateX(18px);
  }
  100% {
    transform: none;
  }
}
@media (prefers-reduced-motion: reduce) {
  .isw-toggle,
  .isw-knob {
    animation: none;
  }
}
</style>
