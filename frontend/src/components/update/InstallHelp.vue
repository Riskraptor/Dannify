<template>
  <!-- A phone: what Android may say as Dannify installs, and what to tap.
       Dannify comes from its own website, not the Play Store, so Google Play
       Protect may not know it yet; nothing here gets round Play Protect, it
       only shows its own way through. -->
  <div class="ih">
    <p class="ih-lead">{{ t('android.help.lead') }}</p>

    <ol class="ih-screens">
      <li v-for="s in screens" :key="s.id" class="ih-screen">
        <!-- The screen, drawn small, with the button to tap ringed. -->
        <div class="ih-mock" aria-hidden="true">
          <span class="ih-mock-head">
            <Icon :icon="s.icon" class="ih-mock-icon" />
            <span class="ih-mock-title">{{ t(`android.help.${s.id}Screen`) }}</span>
          </span>
          <span class="ih-mock-lines"><i /><i /></span>
          <span class="ih-mock-buttons">
            <span
              v-for="b in s.buttons"
              :key="b.key"
              class="ih-mock-btn"
              :class="{ 'is-tap': b.tap, 'is-link': b.link }"
            >
              {{ t(`android.help.${b.key}`) }}
              <Icon v-if="b.tap" icon="ph:hand-tap-fill" class="ih-tap" />
            </span>
          </span>
        </div>
        <div class="ih-words">
          <p class="ih-title">{{ t(`android.help.${s.id}Title`) }}</p>
          <p class="ih-text">{{ t(`android.help.${s.id}Text`) }}</p>
        </div>
      </li>
    </ol>

    <div class="ih-how">
      <p class="ih-how-title">{{ t('android.help.howTitle') }}</p>
      <ol>
        <li v-for="(h, i) in how" :key="h.key">
          <span class="ih-how-n">{{ i + 1 }}</span>
          <Icon :icon="h.icon" class="ih-how-icon" aria-hidden="true" />
          <span>{{ t(`android.help.${h.key}`) }}</span>
        </li>
      </ol>
    </div>

    <p class="ih-safe">
      <Icon icon="ph:seal-check-fill" class="h-5 w-5 shrink-0" aria-hidden="true" />
      <span>{{ t('android.help.safe') }}</span>
    </p>
  </div>
</template>

<script setup>
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'

const { t } = useI18n()

// The three screens, in the order they may come.
const screens = [
  {
    id: 'source',
    icon: 'ph:shield-warning-fill',
    buttons: [{ key: 'cancel' }, { key: 'settings', tap: true }],
  },
  {
    id: 'scan',
    icon: 'ph:shield-check-fill',
    buttons: [{ key: 'noScan', link: true }, { key: 'scanApp', tap: true }],
  },
  {
    id: 'unknown',
    icon: 'ph:shield-warning-fill',
    buttons: [{ key: 'moreDetails', link: true, tap: true }, { key: 'installAnyway', tap: true }],
  },
]

const how = [
  { key: 'how1', icon: 'ph:magnifying-glass-bold' },
  { key: 'how2', icon: 'ph:download-simple-bold' },
  { key: 'how3', icon: 'ph:hand-tap-bold' },
]
</script>

<style scoped>
.ih {
  display: grid;
  gap: 14px;
}
.ih-lead {
  font-size: 13.5px;
  line-height: 1.55;
  color: rgb(var(--c-fg) / 0.78);
}
.ih-screens {
  display: grid;
  gap: 10px;
}
.ih-screen {
  display: grid;
  grid-template-columns: 132px minmax(0, 1fr);
  align-items: center;
  gap: 14px;
  padding: 12px;
  border-radius: 18px;
  background: rgb(var(--c-tint) / 0.045);
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.07);
}
/* A system dialog, drawn small: Android's surface, whatever Dannify's theme. */
.ih-mock {
  display: grid;
  gap: 7px;
  padding: 10px 10px 9px;
  border-radius: 14px;
  color: #1f1f1f;
  background: #f3f1f6;
  box-shadow: 0 6px 18px rgb(0 0 0 / 0.25);
  font-size: 8.5px;
  line-height: 1.25;
}
.ih-mock-head {
  display: grid;
  justify-items: center;
  gap: 4px;
  text-align: center;
}
.ih-mock-icon {
  width: 16px;
  height: 16px;
  color: #1a73e8;
}
.ih-mock-title {
  font-weight: 700;
}
.ih-mock-lines {
  display: grid;
  gap: 3px;
}
.ih-mock-lines i {
  display: block;
  height: 3px;
  border-radius: 2px;
  background: #d6d3dc;
}
.ih-mock-lines i:last-child {
  width: 70%;
}
.ih-mock-buttons {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 4px;
}
.ih-mock-btn {
  position: relative;
  padding: 3px 6px;
  border-radius: 999px;
  font-weight: 700;
  color: #1a73e8;
}
.ih-mock-btn.is-link {
  margin-right: auto;
  padding-left: 0;
  font-weight: 600;
  color: #5f6368;
}
.ih-mock-btn.is-tap {
  color: #fff;
  background: #1a73e8;
  box-shadow: 0 0 0 2px rgb(var(--c-accent));
}
.ih-mock-btn.is-link.is-tap {
  padding-left: 6px;
  color: #1a73e8;
  background: #dbe7fb;
}
.ih-tap {
  position: absolute;
  right: -5px;
  bottom: -9px;
  width: 13px;
  height: 13px;
  color: rgb(var(--c-accent));
  filter: drop-shadow(0 1px 1px rgb(0 0 0 / 0.5));
}
.ih-title {
  font-size: 14px;
  font-weight: 700;
  line-height: 1.3;
}
.ih-text {
  margin-top: 3px;
  font-size: 12.5px;
  line-height: 1.5;
  color: rgb(var(--c-fg) / var(--fg-60, 0.62));
}
.ih-how {
  padding: 14px 16px;
  border-radius: 18px;
  background: rgb(var(--c-tint) / 0.045);
}
.ih-how-title {
  margin-bottom: 10px;
  font-size: 11.5px;
  font-weight: 800;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: rgb(var(--c-fg) / var(--fg-50, 0.5));
}
.ih-how ol {
  display: grid;
  gap: 10px;
}
.ih-how li {
  display: grid;
  grid-template-columns: 22px 20px minmax(0, 1fr);
  align-items: start;
  gap: 8px;
  font-size: 13px;
  line-height: 1.45;
}
.ih-how-n {
  display: grid;
  width: 22px;
  height: 22px;
  place-items: center;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 800;
  color: rgb(var(--c-accent-fg, 0 0 0));
  background: rgb(var(--c-accent));
}
.ih-how-icon {
  width: 18px;
  height: 18px;
  margin-top: 2px;
  color: rgb(var(--c-accent));
}
.ih-safe {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 0 4px;
  font-size: 12.5px;
  line-height: 1.5;
  color: rgb(var(--c-fg) / var(--fg-60, 0.62));
}
.ih-safe svg {
  color: rgb(var(--c-accent));
}
</style>
