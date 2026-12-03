<script setup>
import { onMounted, ref } from 'vue'
import { api } from '../api'
import { toast, toastError } from '../toast'

const loading = ref(true)
const saving = ref(false)
const testing = ref('')
const importingSeed = ref(false)
const seedSummary = ref('')
const settings = ref(null)
const form = ref({
  ollama: { base_url: '', model: '' },
  openai: { base_url: '', model: '', api_key: '' },
})

async function load() {
  loading.value = true
  try {
    settings.value = await api.get('/api/settings')
    form.value = {
      ollama: { base_url: settings.value.ollama.base_url, model: settings.value.ollama.model },
      openai: { base_url: settings.value.openai.base_url, model: settings.value.openai.model, api_key: '' },
    }
  } catch (error) {
    toastError(error)
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  try {
    const payload = {
      ollama: { base_url: form.value.ollama.base_url, model: form.value.ollama.model },
      openai: { base_url: form.value.openai.base_url, model: form.value.openai.model },
    }
    if (form.value.openai.api_key.trim()) payload.openai.api_key = form.value.openai.api_key.trim()
    settings.value = await api.put('/api/settings', payload)
    form.value.openai.api_key = ''
    toast('设置已保存', 'success')
  } catch (error) {
    toastError(error)
  } finally {
    saving.value = false
  }
}

async function test(provider) {
  testing.value = provider
  try {
    const result = await api.post('/api/settings/test', { provider })
    if (result.ok) toast('连通成功（' + result.elapsed_ms + 'ms）', 'success')
    else toast('连通失败：' + (result.error || '未知错误'), 'error')
  } catch (error) {
    toastError(error)
  } finally {
    testing.value = ''
  }
}

async function importSeed() {
  importingSeed.value = true
  try {
    const data = await api.post('/api/seed')
    const targetCount = (data.targets || []).length
    seedSummary.value =
      '数据库：' + data.dataset.name + '（' + data.dataset.sample_count + ' 条样本）· Rubric：' +
      data.rubric.name + ' · 示例版本：' + targetCount + ' 个'
    toast(data.already ? '示例数据已导入' : '示例数据已导入成功', 'success')
  } catch (error) {
    toastError(error)
  } finally {
    importingSeed.value = false
  }
}

onMounted(load)
</script>

<template>
  <section>
    <div class="page-head">
      <div>
        <h1>设置</h1>
        <p class="sub">Ollama 本地与 OpenAI 兼容配置；API key 只存本机 SQLite 并以掩码显示。</p>
      </div>
      <div class="actions"><button class="btn" type="button" :disabled="saving" @click="save">保存设置</button></div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <template v-else>
      <div class="grid cols-2" style="align-items: start">
        <div class="card">
          <div class="page-head" style="margin-bottom: 8px">
            <h2>Ollama 本地</h2>
            <button class="btn small secondary" type="button" :disabled="testing === 'ollama'" @click="test('ollama')">
              {{ testing === 'ollama' ? '测试中…' : '测试连通' }}
            </button>
          </div>
          <label class="field"><span>Base URL</span><input v-model="form.ollama.base_url" placeholder="http://127.0.0.1:11434" /></label>
          <label class="field"><span>模型</span><input v-model="form.ollama.model" placeholder="qwen2.5:7b" /></label>
          <p class="small muted">探活：GET /api/tags 且模型存在才视为可用。</p>
        </div>

        <div class="card">
          <div class="page-head" style="margin-bottom: 8px">
            <h2>OpenAI 兼容</h2>
            <button class="btn small secondary" type="button" :disabled="testing === 'openai_compatible'" @click="test('openai_compatible')">
              {{ testing === 'openai_compatible' ? '测试中…' : '测试连通' }}
            </button>
          </div>
          <label class="field"><span>Base URL</span><input v-model="form.openai.base_url" placeholder="https://api.deepseek.com/v1" /></label>
          <label class="field"><span>模型</span><input v-model="form.openai.model" placeholder="deepseek-chat" /></label>
          <label class="field">
            <span>API Key（当前：{{ settings.openai.api_key_masked || '未配置' }}）</span>
            <input v-model="form.openai.api_key" type="password" autocomplete="new-password" placeholder="留空表示不修改" />
          </label>
          <p class="small muted">key 不进日志/URL/仓库；接口只返回掩码。</p>
        </div>
      </div>

      <div class="card">
        <h2>示例数据</h2>
        <p class="small muted">导入示例数据集「示例-中文指令」、默认五维 Rubric 与 2 个示例版本；重复导入不会产生重复记录，仅补缺失部分。</p>
        <button class="btn secondary" type="button" :disabled="importingSeed" @click="importSeed">
          {{ importingSeed ? '导入中…' : '导入示例数据' }}
        </button>
        <p v-if="seedSummary" class="small muted" style="margin-top: 8px">{{ seedSummary }}</p>
      </div>
    </template>
  </section>
</template>
