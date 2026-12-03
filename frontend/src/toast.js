import { reactive } from 'vue'

export const toastState = reactive({ items: [] })
let nextId = 0

export function toast(message, kind = 'info') {
  const id = ++nextId
  toastState.items.push({ id, message: String(message), kind })
  setTimeout(() => {
    const index = toastState.items.findIndex((item) => item.id === id)
    if (index >= 0) toastState.items.splice(index, 1)
  }, 3200)
}

export function toastError(error) {
  toast((error && error.message) || String(error), 'error')
}
