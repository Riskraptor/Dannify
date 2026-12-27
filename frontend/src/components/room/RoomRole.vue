<template>
  <!-- What someone is in the room, or what they are doing: an icon and a word
       with a shape of its own, never colour alone. The same everywhere it is
       shown (the room's header, People, the chat). -->
  <span class="rrole" :class="[`is-${kind}`, { 'is-small': small }]"><Icon :icon="look.icon" class="rrole-icon" aria-hidden="true" />{{ t(look.word) }}</span>
</template>

<script setup>
import { computed } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'

const props = defineProps({
  // 'admin', 'co', 'member', 'away', 'reconnecting' or 'typing'.
  kind: { type: String, required: true },
  small: { type: Boolean, default: false },
})
const { t } = useI18n()
const LOOKS = {
  admin: { icon: 'ph:crown-simple-fill', word: 'rooms.roleAdmin' },
  co: { icon: 'ph:shield-star-fill', word: 'rooms.roleCo' },
  member: { icon: 'ph:user', word: 'rooms.roleMember' },
  away: { icon: 'ph:wifi-slash', word: 'rooms.away' },
  reconnecting: { icon: 'ph:arrows-clockwise', word: 'rooms.reconnecting' },
  typing: { icon: 'ph:dots-three-bold', word: 'rooms.typingBadge' },
}
const look = computed(() => LOOKS[props.kind] || LOOKS.member)
</script>

<style>
/* A face's ring says the same as the badge, by its shape: two lines for the
   admin, a broken line for a co-admin, one thin line for a member, dots for
   someone away, and a thick line while typing. */
.room-ring {
  outline-offset: 2px;
}
.room-ring.is-admin {
  outline: 3px double rgb(var(--c-accent));
  outline-offset: 1px;
}
.room-ring.is-co {
  outline: 2px dashed rgb(var(--c-accent));
}
.room-ring.is-member {
  outline: 1px solid rgb(var(--c-fg) / 0.35);
}
.room-ring.is-away {
  outline: 2px dotted rgb(var(--c-fg) / 0.5);
  opacity: 0.65;
}
.room-ring.is-typing {
  outline: 3px solid rgb(var(--c-accent));
}
</style>

<style scoped>
.rrole {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  gap: 4px;
  padding: 2px 8px 2px 6px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  line-height: 1.3;
  white-space: nowrap;
}
.rrole.is-small {
  padding: 0 6px 0 4px;
  font-size: 11px;
}
.rrole-icon {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
}
.rrole.is-small .rrole-icon {
  width: 12px;
  height: 12px;
}
.is-admin {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}
.is-co {
  border: 1px dashed rgb(var(--c-accent));
  color: rgb(var(--c-fg));
}
.is-member {
  border-color: rgb(var(--c-tint) / 0.2);
  color: rgb(var(--c-fg) / 0.7);
}
.is-away,
.is-reconnecting {
  border: 1px dotted rgb(var(--c-fg) / 0.5);
  color: rgb(var(--c-fg) / 0.75);
}
.is-typing {
  background: rgb(var(--c-tint) / 0.12);
  color: rgb(var(--c-fg));
}
</style>
