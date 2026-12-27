<template>
  <Teleport to="body">
    <transition name="dlg">
      <div
        v-if="current"
        :key="current.title + current.message"
        class="dlg-layer"
        :class="{ 'is-sheet': sheet }"
        @mousedown.self="cancel"
      >
        <div
          ref="box"
          class="dlg menu-surface"
          :role="current.kind === 'prompt' ? 'dialog' : 'alertdialog'"
          aria-modal="true"
          :aria-label="current.title"
          @keydown="onKey"
        >
          <span v-if="sheet" class="dlg-grip" aria-hidden="true" />
          <div class="dlg-body">
            <div
              v-if="current.icon"
              class="dlg-icon"
              :class="{ 'is-danger': current.danger }"
            >
              <Icon :icon="current.icon" class="dlg-glyph" />
            </div>
            <div class="dlg-words">
              <h2 class="dlg-title">
                {{ current.title }}
              </h2>
              <p v-if="current.message" class="dlg-message">
                {{ current.message }}
              </p>
              <p v-if="current.detail" class="dlg-detail">
                {{ current.detail }}
              </p>
              <form v-if="current.kind === 'prompt'" class="dlg-form" @submit.prevent="ok">
                <label v-if="current.label" class="dlg-label" :for="inputId">{{ current.label }}</label>
                <input
                  :id="inputId"
                  ref="field"
                  v-model="text"
                  class="dlg-input"
                  type="text"
                  spellcheck="false"
                  autocomplete="off"
                  :maxlength="current.maxLength"
                />
              </form>
            </div>
          </div>
          <div class="dlg-actions">
            <button
              v-if="current.kind === 'confirm' || current.kind === 'prompt'"
              ref="cancelBtn"
              class="btn dlg-btn"
              @click="cancel"
            >
              {{ current.cancelText || t('common.cancel') }}
            </button>
            <button
              ref="okBtn"
              class="dlg-btn"
              :class="current.danger ? 'btn-danger' : 'btn-accent'"
              :disabled="current.kind === 'prompt' && !text.trim()"
              @click="ok"
            >
              {{ current.confirmText || t('common.ok') }}
            </button>
          </div>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<script setup>
import { computed, ref, watch, nextTick } from 'vue'
import { Icon } from '@iconify/vue'
import { useDialogs } from '/src/model/dialog'
import { opensAsSheet } from '/src/model/contextMenu'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const { queue, settleDialog } = useDialogs()
const current = computed(() => queue.value[0] || null)
// On a phone, a question comes up from the bottom, where the thumb is, with
// its answers as big buttons: Android's way, not a window's.
const sheet = computed(() => !!current.value && opensAsSheet(null))
const okBtn = ref(null)
const cancelBtn = ref(null)
const field = ref(null)
const text = ref('')
const inputId = 'dlg-input'

function ok() {
  if (current.value && current.value.kind === 'prompt') {
    if (!text.value.trim()) return
    settleDialog(text.value)
  } else settleDialog(true)
}
function cancel() {
  settleDialog(false)
}

function onKey(e) {
  e.stopPropagation()
  if (e.key === 'Escape') {
    e.preventDefault()
    cancel()
  } else if (e.key === 'Enter' && e.target === field.value && !e.isComposing) {
    // Here rather than left to the form, which some keyboards and input
    // methods never submit.
    e.preventDefault()
    ok()
  } else if (e.key === 'Tab') {
    // Keep focus inside the dialog.
    e.preventDefault()
    const stops = [field.value, cancelBtn.value, okBtn.value].filter(
      (el) => el && !el.disabled
    )
    if (!stops.length) return
    const at = stops.indexOf(document.activeElement)
    const next = (at + (e.shiftKey ? -1 : 1) + stops.length) % stops.length
    stops[next].focus()
  }
}

watch(current, async (d) => {
  if (!d) return
  text.value = d.kind === 'prompt' ? d.value : ''
  await nextTick()
  if (d.kind === 'prompt' && field.value) {
    field.value.focus()
    field.value.select()
    return
  }
  // Destructive actions default to Cancel so Enter can't delete by accident.
  const target = d.danger && cancelBtn.value ? cancelBtn.value : okBtn.value
  target?.focus()
})
</script>

<style scoped>
.dlg-layer {
  position: fixed;
  inset: 0;
  z-index: 1100;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgb(0 0 0 / 0.45);
}
.dlg {
  width: min(440px, 100%);
  overflow: hidden;
}
.dlg-body {
  display: flex;
  gap: 16px;
  padding: 20px 20px 16px;
}
.dlg-words {
  min-width: 0;
  flex: 1;
}
.dlg-glyph {
  width: 20px;
  height: 20px;
}
.dlg-title {
  font-size: 15px;
  font-weight: 600;
  line-height: 1.375;
}
.dlg-message {
  margin-top: 6px;
  white-space: pre-line;
  font-size: 13px;
  line-height: 1.625;
  color: rgb(var(--c-fg) / 0.7);
}
.dlg-detail {
  margin-top: 8px;
  font-size: 12px;
  color: rgb(var(--c-fg) / 0.45);
}
.dlg-form {
  margin-top: 12px;
}
.dlg-btn {
  min-width: 88px;
}
.dlg-icon {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  border-radius: 999px;
  background: rgb(var(--c-accent) / 0.14);
  color: rgb(var(--c-accent));
}
.dlg-icon.is-danger {
  background: rgb(var(--c-danger) / 0.14);
  color: rgb(var(--c-danger));
}
.dlg-label {
  display: block;
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 600;
  color: rgb(var(--c-fg) / var(--fg-60));
}
.dlg-input {
  width: 100%;
  height: 36px;
  padding: 0 10px;
  border-radius: 6px;
  border: 1px solid rgb(var(--c-tint) / 0.14);
  background: rgb(var(--c-tint) / 0.05);
  color: rgb(var(--c-fg));
  font-size: 14px;
  outline: none;
}
.dlg-input:focus {
  border-color: rgb(var(--c-accent));
  box-shadow: 0 0 0 1px rgb(var(--c-accent));
}
.dlg-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 12px 20px;
  background: rgb(var(--c-tint) / 0.03);
  border-top: 1px solid rgb(var(--c-tint) / 0.07);
}
.dlg-enter-active,
.dlg-leave-active {
  transition: opacity 0.14s ease;
}
.dlg-enter-active .dlg,
.dlg-leave-active .dlg {
  transition: transform 0.18s var(--ease-out);
}
.dlg-enter-from,
.dlg-leave-to {
  opacity: 0;
}
.dlg-enter-from .dlg,
.dlg-leave-to .dlg {
  transform: scale(0.96);
}

/* --- On a phone: a sheet from the bottom ----------------------------------- */
.dlg-layer.is-sheet {
  place-items: end center;
  padding: 0;
  background: rgb(0 0 0 / 0.5);
}
.is-sheet .dlg {
  width: 100%;
  max-width: 560px;
  max-height: 90dvh;
  overflow-y: auto;
  padding-bottom: var(--inset-bottom, env(safe-area-inset-bottom, 0px));
  border: 0;
  border-radius: 28px 28px 0 0;
  background: rgb(var(--c-raised));
  box-shadow: 0 -10px 40px rgb(0 0 0 / 0.35);
}
.dlg-grip {
  display: block;
  width: 36px;
  height: 4px;
  margin: 10px auto 4px;
  border-radius: 999px;
  background: rgb(var(--c-fg) / 0.3);
}
.is-sheet .dlg-body {
  flex-direction: column;
  align-items: center;
  gap: 14px;
  padding: 16px 24px 4px;
  text-align: center;
}
.is-sheet .dlg-words {
  width: 100%;
}
.is-sheet .dlg-icon {
  width: 56px;
  height: 56px;
}
.is-sheet .dlg-glyph {
  width: 28px;
  height: 28px;
}
.is-sheet .dlg-title {
  font-size: 20px;
  font-weight: 700;
  line-height: 1.3;
  letter-spacing: -0.01em;
}
.is-sheet .dlg-message {
  margin-top: 8px;
  font-size: 15px;
  line-height: 1.5;
}
.is-sheet .dlg-detail {
  font-size: 13px;
}
.is-sheet .dlg-form {
  margin-top: 16px;
  text-align: left;
}
.is-sheet .dlg-input {
  height: 50px;
  padding: 0 14px;
  border-radius: 14px;
  font-size: 16px;
}
/* The answer on top, the way back under it, both a thumb wide. */
.is-sheet .dlg-actions {
  flex-direction: column-reverse;
  gap: 10px;
  padding: 18px 20px 14px;
  border-top: 0;
  background: none;
}
.is-sheet .dlg-btn {
  width: 100%;
  height: 52px;
  border-radius: 999px;
  font-size: 16px;
  font-weight: 700;
}
.is-sheet .dlg-btn.btn {
  border: 0;
  background: rgb(var(--c-tint) / 0.08);
}
.dlg-enter-active.is-sheet .dlg {
  transition: transform 0.32s cubic-bezier(0.05, 0.7, 0.1, 1);
}
.dlg-leave-active.is-sheet .dlg {
  transition: transform 0.2s cubic-bezier(0.3, 0, 0.8, 0.15);
}
.dlg-enter-from.is-sheet .dlg,
.dlg-leave-to.is-sheet .dlg {
  transform: translateY(100%);
}
</style>
