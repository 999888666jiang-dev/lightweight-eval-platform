<script setup>
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { toastState } from './toast'

const route = useRoute()
const navOpen = ref(false)

const navItems = [
  { to: '/dashboard', label: '概览' },
  { to: '/datasets', label: '数据集' },
  { to: '/rubrics', label: 'Rubric' },
  { to: '/targets', label: '评测版本' },
  { to: '/runs', label: '评测运行' },
  { to: '/compare', label: '版本对比' },
  { to: '/badcases', label: 'BadCase' },
  { to: '/settings', label: '设置' },
]

function isActive(item) {
  return route.path === item.to || route.path.startsWith(item.to + '/')
}

function onKeydown(event) {
  if (event.key === 'Escape' && navOpen.value) navOpen.value = false
}

watch(navOpen, (open) => {
  document.body.style.overflow = open ? 'hidden' : ''
  nextTick(() => {
    const target = open ? document.querySelector('.nav-link') : document.querySelector('.nav-toggle')
    if (target) target.focus()
  })
})

watch(
  () => route.path,
  () => {
    navOpen.value = false
  },
)

onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown)
  document.body.style.overflow = ''
})
</script>

<template>
  <div class="layout">
    <header class="topbar">
      <button
        class="nav-toggle"
        type="button"
        aria-label="打开导航"
        aria-controls="main-nav"
        :aria-expanded="navOpen ? 'true' : 'false'"
        @click="navOpen = !navOpen"
      >
        ☰
      </button>
      <router-link to="/dashboard" class="brand">轻量化评测中台</router-link>
      <nav id="main-nav" class="nav" :class="{ open: navOpen }">
        <router-link
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="nav-link"
          :aria-current="isActive(item) ? 'page' : undefined"
        >
          {{ item.label }}
        </router-link>
      </nav>
      <div class="topbar-right"><span class="muted small">127.0.0.1</span></div>
    </header>
    <div v-if="navOpen" class="nav-mask" @click="navOpen = false"></div>

    <main class="main">
      <router-view />
    </main>

    <div class="toast-host" role="status" aria-live="polite">
      <div v-for="item in toastState.items.slice(-3)" :key="item.id" :class="['toast', 'toast-' + item.kind]">
        {{ item.message }}
      </div>
    </div>
  </div>
</template>
