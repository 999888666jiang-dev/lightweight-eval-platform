<script setup>
import { nextTick, onMounted, onUnmounted, ref } from 'vue'

defineProps({ title: { type: String, default: '' } })
const emit = defineEmits(['close'])
const dialogEl = ref(null)

function onKeydown(event) {
  if (event.key === 'Escape') emit('close')
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  nextTick(() => {
    const focusable = dialogEl.value && dialogEl.value.querySelector('input, textarea, select, button')
    if (focusable) focusable.focus()
  })
})
onUnmounted(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <div class="modal-mask" @click.self="$emit('close')">
    <div ref="dialogEl" class="modal" role="dialog" aria-modal="true" :aria-label="title || '弹窗'">
      <header>
        <h3>{{ title }}</h3>
        <button class="icon-btn" type="button" aria-label="关闭" @click="$emit('close')">×</button>
      </header>
      <div class="modal-body">
        <slot />
      </div>
      <footer v-if="$slots.footer">
        <slot name="footer" />
      </footer>
    </div>
  </div>
</template>
