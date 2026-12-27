<script setup lang="ts">
// The file for the device the page is opened on, with how to install it.
// On Android the processor decides the file (arm64 unless plainly Intel or
// AMD); the other one stays offered as "Other phones".
import { computed, onMounted, ref } from 'vue';
import { detect, apkArch, type Device } from '../lib/detect';

type F = { url: string; github?: string; size: number; version: string; name: string } | undefined | null;
const props = defineProps<{
  mode: 'all' | 'android';
  picks: { version: string; windows: F; macArm: F; macIntel: F; linux: F; apkArm: F; apkX86: F };
  t: Record<string, any>;
}>();

const device = ref<Device | null>(null);
onMounted(async () => {
  device.value = await detect();
});

const mb = (n: number) => (n > 0 ? `${Math.round(n / 1048576)} MB` : '');
const fill = (s: string, v: Record<string, string>) => s.replace(/\{(\w+)\}/g, (m, k) => v[k] ?? m);

const pick = computed(() => {
  const d = device.value;
  if (!d) return null;
  const t = props.t;
  const p = props.picks;
  const os = props.mode === 'android' && d.os !== 'tv' ? 'android' : d.os;
  if (os === 'android' || os === 'tv') {
    const x86 = apkArch(d) === 'x86_64';
    const main = x86 ? p.apkX86 : p.apkArm;
    const other = x86 ? p.apkArm : p.apkX86;
    const onPhone = d.os === 'android' || d.os === 'tv';
    let why = t.unsure;
    if (onPhone && d.arch === 'arm64') why = t.arm64;
    if (onPhone && x86) why = t.x86;
    // A 32-bit browser can run on a 64-bit phone: say so only when sure.
    if (onPhone && d.arch === 'arm32') why = d.sure ? t.arm32 : t.unsure;
    return {
      icon: os === 'tv' ? 'tv' : 'android', name: os === 'tv' ? t.names.tv : t.names.android,
      sub: os === 'tv' ? t.tvSub : t.androidSub, file: main, steps: os === 'tv' ? t.howTv : t.howAndroid,
      note: why, alt: other ? { label: x86 ? t.phonesSub : t.otherPhones + ': ' + t.otherPhonesSub, file: other } : null,
      yours: onPhone,
    };
  }
  if (os === 'windows') return { icon: 'windows', name: t.names.windows, sub: t.windowsSub, file: p.windows, steps: t.howWindows, note: d.arch === 'arm64' ? t.winArm : '', alt: null, yours: true };
  if (os === 'macos') {
    const intel = d.arch === 'x86_64';
    const main = intel ? p.macIntel : p.macArm;
    const other = intel ? p.macArm : p.macIntel;
    const note = main && main.version !== p.version ? fill(t.macVersion, { v: main.version }) : '';
    return {
      icon: 'macos', name: `${t.names.macos} · ${intel ? t.intel : t.appleSilicon}`, sub: t.macosSub, file: main, steps: t.howMac, note,
      alt: other ? { label: intel ? t.macPickArm : t.macPick, file: other } : null, yours: true,
    };
  }
  if (os === 'linux') return { icon: 'linux', name: t.names.linux, sub: t.linuxSub, file: p.linux, steps: t.howLinux, note: '', alt: null, yours: true };
  return null;
});

const steps = computed(() =>
  (pick.value?.steps || []).map((s: string) => s.replace('{file}', pick.value?.file?.name || '').replace('{url}', props.t.tvUrl)),
);
</script>

<template>
  <div class="pick" aria-live="polite">
    <div v-if="!device" class="skeleton" :aria-label="t.detecting"><i></i><i></i><i></i></div>
    <template v-else-if="pick && pick.file">
      <div class="pick-top">
        <span class="pi" aria-hidden="true">
          <svg v-if="pick.icon === 'windows'" width="26" height="26" viewBox="0 0 24 24"><path d="M4 5.5 11 4.5v7H4zM13 4.2l7-1v8.3h-7zM4 12.5h7v7l-7-1zM13 12.5h7v8.3l-7-1z" fill="currentColor" /></svg>
          <svg v-else-if="pick.icon === 'macos'" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M15 6v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3V6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3" /></svg>
          <svg v-else-if="pick.icon === 'linux'" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="4" width="19" height="16" rx="3" /><path d="M7 9.5l3 2.5-3 2.5M12.5 15h4.5" /></svg>
          <svg v-else-if="pick.icon === 'tv'" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="4" width="19" height="13" rx="2.4" /><path d="M8 21h8M12 17v4" /></svg>
          <svg v-else width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="2.5" width="12" height="19" rx="2.8" /><path d="M10.5 18.3h3" /></svg>
        </span>
        <div>
          <h2>{{ pick.name }}</h2>
          <small>{{ pick.sub }}</small>
        </div>
        <span v-if="pick.yours" class="pick-tag">{{ t.thisDevice }}</span>
      </div>
      <div class="pick-actions">
        <a class="btn btn-primary btn-lg" :href="pick.file.url">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4v11m0 0-4.5-4.5M12 15l4.5-4.5M4.5 19.5h15" /></svg>
          {{ fill(t.downloadFor, { p: pick.name.split(' · ')[0] }) }}
        </a>
      </div>
      <p class="pick-meta">{{ fill(t.versionSize, { v: pick.file.version, size: mb(pick.file.size) }) }} · {{ pick.file.name }}<template v-if="pick.file.github && pick.file.github !== pick.file.url"> · <a :href="pick.file.github" rel="noopener">GitHub</a></template></p>
      <p v-if="pick.note" class="pick-note">{{ pick.note }}</p>
      <p v-if="pick.alt && pick.alt.file" class="pick-alt">
        {{ pick.alt.label }}
        <a :href="pick.alt.file.url">{{ pick.alt.file.name }}</a> ({{ mb(pick.alt.file.size) }})
      </p>
      <ol class="steps"><li v-for="(s, i) in steps" :key="i" v-html="s"></li></ol>
    </template>
    <template v-else>
      <p class="pick-note" style="margin-top:0">{{ device.os === 'ios' ? t.ios : t.notYours }}</p>
    </template>
  </div>
</template>

<style>
.pick-meta a { color: var(--accent-text); }
/* On the download page, the room the file for this device will take, kept
   while the device is worked out, so the page does not jump when it shows. */
@media (max-width: 720px) {
  .pick-slot[data-os='android'] .pick, .pick-slot[data-os='other'] .pick { min-height: 620px; }
}
@media (min-width: 721px) {
  .pick-slot .pick { min-height: 340px; }
  .pick-slot[data-os='macos'] .pick { min-height: 440px; }
  .pick-slot[data-os='ios'] .pick { min-height: 210px; }
}
</style>
