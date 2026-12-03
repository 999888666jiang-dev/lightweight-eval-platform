import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import './styles.css'

// 供 E2E/走查收集前端异常（D-0011）；正常浏览时保持空字符串。
window.__error = ''
window.addEventListener('error', (event) => {
  window.__error = String(event.message || event.error || 'error')
})
window.addEventListener('unhandledrejection', (event) => {
  const reason = event.reason
  window.__error = String((reason && reason.message) || reason || 'unhandledrejection')
})

createApp(App).use(router).mount('#app')
