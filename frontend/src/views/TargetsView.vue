<script setup>
import { onMounted, ref } from 'vue'
import Modal from '../components/Modal.vue'
import { api } from '../api'
import { toast, toastError } from '../toast'

const loading = ref(true)
const targets = ref([])
const showForm = ref(false)
const editingId = ref(null)
const saving = ref(false)
const testingId = ref(null)
const form = ref(blank())

function blank() {
  return {
    provider: 'ollama',
    base_url: 'http://127.0.0.1:11434',
    model: 'qwen2.5:7b',
    system_prompt: '你是严谨的助手，回答简洁准确。',
    temperature: 0.7,
    max_tokens: null,
  }
}

async function load() {
  loading.value = true
  try {
    const data = await api.get('/api/targets')
    targets.value = data.items
  } catch (error) {
    toastError(error)
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  form.value = blank()
  showForm.value = true
}

function openEdit(target) {
  editingId.value = target.id
  form.value = {
    provider: target.provider,
    base_url: target.base_url,
    model: target.model,
    system_prompt: target.system_prompt,
    temperature: target.temperature,
    max_tokens: target.max_tokens,
  }
  showForm.value = true
}

async function save() {
  saving.value = true
  try {
    const payload = { ...form.value, temperature: Number(form.value.temperature) }
    if (payload.max_tokens === '' || payload.max_tokens === null) payload.max_tokens = null
    if (editingId.value) {
      await api.put('/api/targets/' + editingId.value, payload)
      toast('版本已更新', 'success')
    } else {
      await api.post('/api/targets', payload)
      toast('版本已创建', 'success')
    }
    showForm.value = false
    await load()
  } catch (error) {
    toastError(error)
  } finally {
    saving.value = false
  }
}

async function copyTarget(target) {
  try {
    const created = await api.post('/api/targets/' + target.id + '/copy')
    toast('已复制为版本 ' + created.label, 'success')
    await load()
  } catch (error) {
    toastError(error)
  }
}

async function testTarget(target) {
  testingId.value = target.id
  try {
    const result = await api.post('/api/targets/' + target.id + '/test')
    if (result.ok) toast('连通成功（' + result.elapsed_ms + 'ms）', 'success')
    else toast('连通失败：' + (result.error || '未知错误'), 'error')
    await load()
  } catch (error) {
    toastError(error)
  } finally {
    testingId.value = null
  }
}

async function removeTarget(target) {
  if (!window.confirm('删除版本 ' + target.label + '？被运行引用时会被拒绝。')) return
  try {
    await api.del('/api/targets/' + target.id)
    toast('版本已删除', 'success')
    await load()
  } catch (error) {
    toastError(error)
  }
}

const statusText = { untested: '未测试', available: '可用', unreachable: '不可用' }

onMounted(load)
</script>

<template>
  <section>
    <div class="page-head">
      <div>
        <h1>评测版本</h1>
        <p class="sub">被评测的模型配置；同模型不同提示词也是不同版本。</p>
      </div>
      <div class="actions"><button class="btn" type="button" @click="openCreate">新建版本</button></div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <div v-else-if="!targets.length" class="card empty">还没有评测版本，点击「新建版本」。</div>
    <template v-else>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>标识</th><th>Provider</th><th>模型</th><th>状态</th><th>最近测试</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="target in targets" :key="target.id">
              <td><strong>{{ target.label }}</strong></td>
              <td>{{ target.provider === 'ollama' ? 'Ollama 本地' : 'OpenAI 兼容' }}</td>
              <td>
                <div>{{ target.model }}</div>
                <div class="small muted">{{ target.base_url }}</div>
              </td>
              <td>
                <span :class="['badge', target.status === 'available' ? 'success' : target.status === 'unreachable' ? 'danger' : '']">
                  {{ statusText[target.status] || target.status }}
                </span>
              </td>
              <td class="small muted">{{ target.last_test_at || '—' }}</td>
              <td>
                <div class="actions">
                  <button class="btn small secondary" type="button" :disabled="testingId === target.id" @click="testTarget(target)">
                    {{ testingId === target.id ? '测试中…' : '测试' }}
                  </button>
                  <button class="btn small secondary" type="button" @click="openEdit(target)">编辑</button>
                  <button class="btn small secondary" type="button" @click="copyTarget(target)">复制</button>
                  <button class="btn small danger" type="button" @click="removeTarget(target)">删除</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="scroll-hint">左右滑动查看完整表格。</p>
    </template>

    <Modal v-if="showForm" :title="editingId ? '编辑版本' : '新建版本'" @close="showForm = false">
      <div class="form-grid">
        <label class="field"><span>Provider</span>
          <select v-model="form.provider">
            <option value="ollama">Ollama 本地</option>
            <option value="openai_compatible">OpenAI 兼容</option>
          </select>
        </label>
        <label class="field"><span>温度</span><input v-model.number="form.temperature" type="number" step="0.1" min="0" max="2" /></label>
        <label class="field full"><span>Base URL</span><input v-model="form.base_url" placeholder="http://127.0.0.1:11434" /></label>
        <label class="field"><span>模型</span><input v-model="form.model" placeholder="qwen2.5:7b" /></label>
        <label class="field"><span>max tokens（可空）</span><input v-model.number="form.max_tokens" type="number" min="1" /></label>
        <label class="field full"><span>System Prompt</span><textarea v-model="form.system_prompt" maxlength="2000" /></label>
      </div>
      <template #footer>
        <button class="btn secondary" type="button" @click="showForm = false">取消</button>
        <button class="btn" type="button" :disabled="saving" @click="save">保存</button>
      </template>
    </Modal>
  </section>
</template>
