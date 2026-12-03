<script setup>
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Modal from '../components/Modal.vue'
import { api, fmtTime, query } from '../api'
import { toast, toastError } from '../toast'

const route = useRoute()
const router = useRouter()
const datasetId = Number(route.params.id)

const loading = ref(true)
const dataset = ref(null)
const samples = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20

const showAdd = ref(false)
const newSample = ref({ input: '', reference: '' })
const editing = ref(null)
const editForm = ref({ input: '', reference: '' })
const importText = ref('')
const importing = ref(false)
const showImport = ref(false)

async function load() {
  loading.value = true
  try {
    const [datasetData, sampleData] = await Promise.all([
      api.get('/api/datasets/' + datasetId),
      api.get('/api/datasets/' + datasetId + '/samples' + query({ page: page.value, page_size: pageSize })),
    ])
    dataset.value = datasetData
    samples.value = sampleData.items
    total.value = sampleData.total
  } catch (error) {
    toastError(error)
  } finally {
    loading.value = false
  }
}

async function addSample() {
  if (!newSample.value.input.trim()) return toast('样本内容不能为空', 'error')
  try {
    await api.post('/api/datasets/' + datasetId + '/samples', {
      input: newSample.value.input,
      reference: newSample.value.reference,
    })
    toast('样本已添加', 'success')
    showAdd.value = false
    newSample.value = { input: '', reference: '' }
    await load()
  } catch (error) {
    toastError(error)
  }
}

function openEdit(sample) {
  editing.value = sample
  editForm.value = { input: sample.input, reference: sample.reference || '' }
}

async function saveEdit() {
  if (!editForm.value.input.trim()) return toast('样本内容不能为空', 'error')
  try {
    await api.patch('/api/samples/' + editing.value.id, {
      input: editForm.value.input,
      reference: editForm.value.reference,
    })
    toast('样本已更新', 'success')
    editing.value = null
    await load()
  } catch (error) {
    toastError(error)
  }
}

async function removeSample(sample) {
  if (!window.confirm('删除这条样本？')) return
  try {
    await api.del('/api/samples/' + sample.id)
    toast('样本已删除', 'success')
    await load()
  } catch (error) {
    toastError(error)
  }
}

async function importSamples() {
  let parsed
  try {
    parsed = JSON.parse(importText.value)
  } catch (error) {
    return toast('JSON 解析失败，请检查格式', 'error')
  }
  if (!Array.isArray(parsed)) return toast('导入内容必须是数组', 'error')
  importing.value = true
  try {
    const result = await api.post('/api/datasets/' + datasetId + '/samples/import', { samples: parsed })
    toast('已导入 ' + result.imported + ' 条样本', 'success')
    showImport.value = false
    importText.value = ''
    page.value = 1
    await load()
  } catch (error) {
    toastError(error)
  } finally {
    importing.value = false
  }
}

async function removeDataset() {
  if (!dataset.value) return
  if (!window.confirm('删除数据集「' + dataset.value.name + '」？已有运行引用时会被拒绝。')) return
  try {
    await api.del('/api/datasets/' + datasetId)
    toast('数据集已删除', 'success')
    router.push('/datasets')
  } catch (error) {
    toastError(error)
  }
}

function nextPage(delta) {
  const next = page.value + delta
  if (next < 1 || (next - 1) * pageSize >= total.value) return
  page.value = next
  load()
}

onMounted(load)
</script>

<template>
  <section>
    <div class="page-head">
      <div>
        <h1>{{ dataset ? dataset.name : '数据集详情' }}</h1>
        <p class="sub">样本总数：{{ dataset ? dataset.sample_count : '—' }}</p>
      </div>
      <div class="actions">
        <router-link class="btn secondary" to="/datasets">返回列表</router-link>
        <button class="btn secondary" type="button" @click="showImport = true">JSON 导入</button>
        <button class="btn" type="button" @click="showAdd = true">新增样本</button>
        <button class="btn danger" type="button" @click="removeDataset">删除数据集</button>
      </div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <div v-else-if="!samples.length" class="card empty">还没有样本，新增或导入 JSON 数组。</div>
    <template v-else>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>#</th><th>输入</th><th>参考答案</th><th>创建时间</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="sample in samples" :key="sample.id">
              <td>{{ sample.position + 1 }}</td>
              <td class="pre">{{ sample.input }}</td>
              <td class="pre small muted">{{ sample.reference || '—' }}</td>
              <td class="small muted">{{ fmtTime(sample.created_at) }}</td>
              <td>
                <div class="actions">
                  <button class="btn small secondary" type="button" @click="openEdit(sample)">编辑</button>
                  <button class="btn small danger" type="button" @click="removeSample(sample)">删除</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="scroll-hint">左右滑动查看完整表格。</p>
      <div class="pager">
        <span>共 {{ total }} 条</span>
        <button class="btn small secondary" :disabled="page <= 1" @click="nextPage(-1)">上一页</button>
        <span>第 {{ page }} 页</span>
        <button class="btn small secondary" :disabled="page * pageSize >= total" @click="nextPage(1)">下一页</button>
      </div>
    </template>

    <Modal v-if="showAdd" title="新增样本" @close="showAdd = false">
      <label class="field">
        <span>输入（必填）</span>
        <textarea v-model="newSample.input" maxlength="4000" />
      </label>
      <label class="field">
        <span>参考答案（可选）</span>
        <textarea v-model="newSample.reference" maxlength="4000" />
      </label>
      <template #footer>
        <button class="btn secondary" type="button" @click="showAdd = false">取消</button>
        <button class="btn" type="button" @click="addSample">保存</button>
      </template>
    </Modal>

    <Modal v-if="editing" title="编辑样本" @close="editing = null">
      <label class="field"><span>输入</span><textarea v-model="editForm.input" maxlength="4000" /></label>
      <label class="field"><span>参考答案</span><textarea v-model="editForm.reference" maxlength="4000" /></label>
      <template #footer>
        <button class="btn secondary" type="button" @click="editing = null">取消</button>
        <button class="btn" type="button" @click="saveEdit">保存</button>
      </template>
    </Modal>

    <Modal v-if="showImport" title="JSON 批量导入" @close="showImport = false">
      <p class="small muted">数组元素格式：{"input": "问题", "reference": "可选参考答案"}。</p>
      <textarea v-model="importText" rows="10" placeholder='[{"input": "问题 1"}, {"input": "问题 2", "reference": "参考答案"}]' />
      <template #footer>
        <button class="btn secondary" type="button" @click="showImport = false">取消</button>
        <button class="btn" type="button" :disabled="importing" @click="importSamples">导入</button>
      </template>
    </Modal>
  </section>
</template>
