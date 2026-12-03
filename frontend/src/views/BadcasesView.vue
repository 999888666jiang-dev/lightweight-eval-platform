<script setup>
import { onMounted, ref } from 'vue'
import Modal from '../components/Modal.vue'
import { api, downloadFile, fmt, query } from '../api'
import { toast, toastError } from '../toast'

const LEGAL_TAGS = ['幻觉', '逻辑错误', '理解偏差', '多轮断裂', '格式违规', '越权']

const loading = ref(true)
const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const datasets = ref([])
const targets = ref([])
const filters = ref({ dataset_id: '', target_id: '', tag: '', run_id: '' })
const editing = ref(null)
const editTags = ref([])
const editNote = ref('')
const saving = ref(false)

async function loadOptions() {
  try {
    const [datasetData, targetData] = await Promise.all([api.get('/api/datasets?page_size=100'), api.get('/api/targets')])
    datasets.value = datasetData.items
    targets.value = targetData.items
  } catch (error) {
    toastError(error)
  }
}

function filterQuery() {
  return {
    dataset_id: filters.value.dataset_id,
    target_id: filters.value.target_id,
    tag: filters.value.tag,
    run_id: filters.value.run_id,
  }
}

async function load() {
  loading.value = true
  try {
    const data = await api.get('/api/badcases' + query({ ...filterQuery(), page: page.value, page_size: pageSize }))
    items.value = data.items
    total.value = data.total
  } catch (error) {
    toastError(error)
  } finally {
    loading.value = false
  }
}

function openEdit(badcase) {
  editing.value = badcase
  editTags.value = [...badcase.tags]
  editNote.value = badcase.note || ''
}

function toggleTag(tag) {
  const index = editTags.value.indexOf(tag)
  if (index >= 0) editTags.value.splice(index, 1)
  else editTags.value.push(tag)
}

async function saveEdit() {
  saving.value = true
  try {
    await api.patch('/api/badcases/' + editing.value.id, { tags: editTags.value, note: editNote.value })
    toast('BadCase 已更新', 'success')
    editing.value = null
    await load()
  } catch (error) {
    toastError(error)
  } finally {
    saving.value = false
  }
}

async function exportData(format) {
  try {
    const path = '/api/badcases/export' + query({ format, ...filterQuery() })
    const filename = await downloadFile(path, 'badcases.' + format)
    toast('已导出 ' + filename, 'success')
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

onMounted(async () => {
  await loadOptions()
  await load()
})
</script>

<template>
  <section>
    <div class="page-head">
      <div>
        <h1>BadCase</h1>
        <p class="sub">低分、规则失败或裁判标记的样本自动沉淀；可人工调整标签与备注。</p>
      </div>
      <div class="actions">
        <button class="btn secondary" type="button" @click="exportData('json')">导出 JSON</button>
        <button class="btn secondary" type="button" @click="exportData('csv')">导出 CSV</button>
      </div>
    </div>

    <div class="card tight">
      <div class="form-row">
        <select v-model="filters.dataset_id" style="max-width: 220px">
          <option value="">全部数据集</option>
          <option v-for="dataset in datasets" :key="dataset.id" :value="dataset.id">{{ dataset.name }}</option>
        </select>
        <select v-model="filters.target_id" style="max-width: 160px">
          <option value="">全部版本</option>
          <option v-for="target in targets" :key="target.id" :value="target.id">{{ target.label }} · {{ target.model }}</option>
        </select>
        <select v-model="filters.tag" style="max-width: 150px">
          <option value="">全部标签</option>
          <option v-for="tag in LEGAL_TAGS" :key="tag" :value="tag">{{ tag }}</option>
        </select>
        <input v-model="filters.run_id" placeholder="运行 ID" style="max-width: 120px" />
        <button class="btn secondary" type="button" @click="page = 1; load()">筛选</button>
        <button class="btn secondary" type="button" @click="filters = { dataset_id: '', target_id: '', tag: '', run_id: '' }; page = 1; load()">重置</button>
      </div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <div v-else-if="!items.length" class="card empty">当前筛选下没有 BadCase。</div>
    <template v-else>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>数据集</th><th>版本</th><th>输入</th><th>输出</th><th>加权分</th><th>标签</th><th>备注</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id">
              <td>{{ item.dataset_name }}</td>
              <td>{{ item.target_label }}</td>
              <td class="pre" style="max-width: 200px">{{ item.input }}</td>
              <td class="pre small" style="max-width: 240px">{{ item.output || '—' }}</td>
              <td>{{ fmt(item.weighted_score) }}</td>
              <td><span v-for="tag in item.tags" :key="tag" class="badge warn" style="margin-right: 4px">{{ tag }}</span></td>
              <td class="small" style="max-width: 180px">{{ item.note || '—' }}</td>
              <td><button class="btn small secondary" type="button" @click="openEdit(item)">编辑</button></td>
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

    <Modal v-if="editing" title="编辑 BadCase" @close="editing = null">
      <p class="small muted">运行 #{{ editing.run_id }} · 样本 {{ editing.run_sample_id }} · 加权分 {{ fmt(editing.weighted_score) }}</p>
      <label class="field"><span>标签</span></label>
      <div class="tag-edit">
        <label v-for="tag in LEGAL_TAGS" :key="tag" class="inline">
          <input type="checkbox" :checked="editTags.includes(tag)" @change="toggleTag(tag)" />{{ tag }}
        </label>
      </div>
      <label class="field" style="margin-top: 12px"><span>备注</span><textarea v-model="editNote" maxlength="1000" /></label>
      <template #footer>
        <button class="btn secondary" type="button" @click="editing = null">取消</button>
        <button class="btn" type="button" :disabled="saving" @click="saveEdit">保存</button>
      </template>
    </Modal>
  </section>
</template>
