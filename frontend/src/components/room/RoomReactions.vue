<template>
  <!-- Reactions in a listening room, rising up the side of every screen in
       it for a few seconds, with who sent them. Nothing to press. -->
  <div class="rr" aria-live="polite">
    <transition-group name="rr">
      <span v-for="(r, i) in room.reactions" :key="r.key" class="rr-item" :style="{ '--x': `${(r.key * 37) % 60}px`, '--d': `${i % 3}` }">
        <span class="rr-emoji" aria-hidden="true">{{ r.e }}</span>
        <span class="rr-name"><bdi>{{ r.name }}</bdi></span>
      </span>
    </transition-group>
  </div>
  <!-- What was just said in the room, while its chat is not on screen: a few
       seconds over the app, and a press opens the chat. -->
  <div class="rb" aria-live="polite">
    <transition-group name="rb">
      <button v-for="b in room.bubbles" :key="b.key" class="rb-item press" :class="{ 'is-mention': b.mentioned }" @click="b.private ? openPrivate(b.private) : openRoom('', 'chat')">
        <span class="rb-name">
          <span class="rb-face" :style="tint(b.name)" aria-hidden="true">{{ initial(b.name) }}</span>
          <span class="min-w-0 truncate"
            ><template v-if="b.private">{{ t('rooms.privateFrom', { name: isolate(b.name) }) }}</template
            ><template v-else-if="b.mentioned">{{ t('rooms.mentionedYou', { name: isolate(b.name) }) }}</template><bdi v-else>{{ b.name }}</bdi></span
          >
        </span>
        <span class="rb-text" dir="auto">{{ b.text }}</span>
      </button>
    </transition-group>
  </div>
</template>

<script setup>
import { room, openRoom, openPrivate } from '/src/model/room/state'
import { initial, isolate, tint } from '/src/model/room/chat'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
</script>

<style scoped>
.rr {
  position: fixed;
  right: 18px;
  bottom: calc(110px + var(--inset-bottom, 0px));
  z-index: 1040;
  width: 120px;
  height: 0;
  pointer-events: none;
}
.rr-item {
  position: absolute;
  right: var(--x);
  bottom: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  animation: rr-rise 3s cubic-bezier(0.2, 0.7, 0.3, 1) forwards;
}
.rr-emoji {
  font-size: 34px;
  filter: drop-shadow(0 6px 14px rgb(0 0 0 / 0.35));
}
.rr-name {
  max-width: 110px;
  overflow: hidden;
  padding: 1px 8px;
  border-radius: 999px;
  background: rgb(0 0 0 / 0.55);
  color: #fff;
  font-size: 11px;
  font-weight: 650;
  text-overflow: ellipsis;
  white-space: nowrap;
}
@keyframes rr-rise {
  0% { opacity: 0; transform: translateY(0) scale(0.6); }
  12% { opacity: 1; transform: translateY(-20px) scale(1.1); }
  80% { opacity: 1; }
  100% { opacity: 0; transform: translateY(-260px) scale(1); }
}
.rb {
  position: fixed;
  left: 50%;
  bottom: calc(118px + var(--inset-bottom, 0px));
  z-index: 1040;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  width: min(360px, calc(100vw - 32px));
  transform: translateX(-50%);
  pointer-events: none;
}
.rb-item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  max-width: 100%;
  padding: 8px 14px;
  border-radius: 18px;
  background: rgb(20 20 24 / 0.92);
  color: #fff;
  text-align: start;
  box-shadow: 0 10px 30px rgb(0 0 0 / 0.35);
  pointer-events: auto;
}
.rb-item.is-mention {
  box-shadow:
    0 0 0 2px rgb(var(--c-accent)),
    0 10px 30px rgb(0 0 0 / 0.35);
}
.rb-name {
  display: flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  margin-bottom: 2px;
  font-size: 11.5px;
  font-weight: 750;
  opacity: 0.8;
}
.rb-face {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  color: #fff;
  font-size: 10px;
  font-weight: 800;
}
.rb-text {
  display: -webkit-box;
  overflow: hidden;
  font-size: 14px;
  line-height: 1.3;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.rb-enter-active,
.rb-leave-active {
  transition: opacity 0.25s, transform 0.25s var(--ease-out);
}
.rb-enter-from,
.rb-leave-to {
  opacity: 0;
  transform: translateY(10px) scale(0.96);
}
@media (prefers-reduced-motion: reduce) {
  .rb-enter-active,
  .rb-leave-active {
    transition: opacity 0.2s;
  }
  .rb-enter-from,
  .rb-leave-to {
    transform: none;
  }
  .rr-item {
    animation: rr-fade 3s linear forwards;
  }
  @keyframes rr-fade {
    0%, 85% { opacity: 1; }
    100% { opacity: 0; }
  }
}
</style>
