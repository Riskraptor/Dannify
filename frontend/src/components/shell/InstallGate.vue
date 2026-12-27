<template>
  <!-- A phone: Dannify keeps itself up to date, so Android's "install from
       this source" has to be on before anything else (the owner's rule).
       Asked for over everything, after the welcome; once it is on, gone by
       itself, here and every time Dannify comes back to the front. A phone
       where Android has no such switch at all ('none') is never held. -->
  <Transition name="ig">
    <div v-if="held" class="ig" role="dialog" aria-modal="true" aria-labelledby="ig-title">
      <div class="ig-card">
        <span class="ig-badge"><Icon icon="ph:hand-tap-fill" class="h-7 w-7" /></span>
        <h1 id="ig-title" class="ig-title">{{ t('onboarding.installTitle') }}</h1>
        <p class="ig-text">{{ t('onboarding.installText') }}</p>
        <InstallSwitch class="ig-switch" />
        <p class="ig-note">{{ t('onboarding.installNote') }}</p>
        <button class="btn-accent btn-pill btn-lg ig-allow" :disabled="allowing" @click="allow">
          <span v-if="allowing" class="spinner h-4 w-4" aria-hidden="true" />
          {{ t('onboarding.installAllow') }}
        </button>
        <p class="ig-need">{{ t('onboarding.installNeeded') }}</p>
      </div>
    </div>
  </Transition>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { installPermission, isAndroid } from '/src/desktop/bridge'
import { useOnboarding, noteResume, clearResume } from '/src/model/onboarding'
import InstallSwitch from '../update/InstallSwitch.vue'

const { t } = useI18n()
const onboarding = useOnboarding()
// 'on', 'ask', 'none', or '' (not known yet, or not a phone).
const state = ref('')
const allowing = ref(false)
// The welcome asks for it itself, on its own step.
const held = computed(() => isAndroid && state.value === 'ask' && !onboarding.show.value)

async function look() {
  if (!isAndroid) return
  const s = await installPermission.state()
  if (s) state.value = s
}

async function allow() {
  allowing.value = true
  // Android may close Dannify as the switch is turned on (from Android 11):
  // the look at start then finds it on.
  noteResume('install')
  try {
    const yes = await installPermission.allow()
    if (yes) state.value = 'on'
    else await look()
  } finally {
    clearResume()
    allowing.value = false
  }
}

function onVisible() {
  if (document.visibilityState === 'visible') look()
}

onMounted(() => {
  look()
  window.addEventListener('dannify:app-resumed', look)
  document.addEventListener('visibilitychange', onVisible)
})
onBeforeUnmount(() => {
  window.removeEventListener('dannify:app-resumed', look)
  document.removeEventListener('visibilitychange', onVisible)
})
</script>

<style scoped>
.ig {
  position: fixed;
  inset: 0;
  z-index: 1080;
  display: grid;
  place-items: center;
  padding: max(24px, env(safe-area-inset-top)) 24px max(24px, env(safe-area-inset-bottom));
  background:
    radial-gradient(120% 70% at 50% 0%, rgb(var(--c-accent) / 0.18), transparent 60%),
    rgb(var(--c-app));
}
.ig-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  width: min(440px, 100%);
  text-align: center;
}
.ig-badge {
  display: grid;
  place-items: center;
  width: 64px;
  height: 64px;
  border-radius: 20px;
  background: rgb(var(--c-accent) / 0.16);
  color: rgb(var(--c-accent));
}
.ig-title {
  margin-top: 20px;
  font-size: 28px;
  font-weight: 800;
  letter-spacing: -0.02em;
  line-height: 1.15;
}
.ig-text {
  margin-top: 10px;
  max-width: 340px;
  font-size: 15px;
  line-height: 1.5;
  color: rgb(var(--c-fg) / 0.7);
}
.ig-switch {
  margin-top: 28px;
}
.ig-note {
  margin-top: 10px;
  font-size: 13px;
  color: rgb(var(--c-fg) / 0.55);
}
.ig-allow {
  margin-top: 32px;
  gap: 8px;
  width: min(340px, 100%);
  height: 54px;
}
.ig-need {
  margin-top: 12px;
  font-size: 12.5px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.5);
}
.ig-enter-active,
.ig-leave-active {
  transition: opacity 0.3s ease;
}
.ig-enter-from,
.ig-leave-to {
  opacity: 0;
}
</style>
