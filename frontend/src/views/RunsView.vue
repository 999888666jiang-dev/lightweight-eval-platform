<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import Modal from '../components/Modal.vue'
import { api, fmtTime, query } from '../api'
import { toast, toastError } from '../toast'

const router = useRouter()
const loading = ref(true)
const runs = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const filter = ref({ dataset_id: '', status: '' })
const datasets = ref([])
const rubrics = ref([])
const targets = ref([])
const showForm = ref(false)
const saving = ref(false)

const statusText = {
  pending: '排队中', running: '运行中', succeeded: '已完成', failed: '已失败', canceled: '已取消', interrupted: '已中断',
}
const statusClass = {
  pending: 'badge', running: 'badge run', succeeded: 'badge success', failed: 'badge danger', canceled: 'badge warn', interrupted: 'badge warn',
}

const form = ref(blank())
function blank() {
  return {
    dataset_id: '',
    rubric_id: '',
    target_ids: [],
    concurrency: 2,
    timeout_seconds: 60,
    retry_count: 1,
    rule: {
      non_empty: true,
      max_length: '',
      require_json: false,
      must_include_keyword: '',
      forbidden_words: '',
      reference_match: 'none',
    },
  }
}

async function load() {
  loading.value = true
  try {
    const data = await api.get('/api/runs' + query({ dataset_id: filter.value.dataset_id, status: filter.value.status, page: page.value, page_size: pageSize }))
    runs.value = data.items
    total.value = data.total
  } catch (error) {
    toastError(error)
  } finally {
    loading.value = false
  }
}

async function loadOptions() {
  try {
    const [datasetData, rubricData, targetData] = await Promise.all([
      api.get('/api/datasets?page_size=100'),
      api.get('/api/rubrics'),
      api.get('/api/targets'),
    ])
    datasets.value = datasetData.items
    rubrics.value = rubricData.items
    targets.value = targetData.items
  } catch (error) {
    toastError(error)
  }
}

function openForm() {
  if (!datasets.value.length) return toast('请先创建数据集', 'error')
  if (!targets.value.length) return toast('请先创建评测版本', 'error')
  form.value = blank()
  form.value.dataset_id = datasets.value[0].id
  const rubric = rubrics.value.find((item) => item.enabled_dimension_count > 0) || rubrics.value[0]
  form.value.rubric_id = rubric ? rubric.id : ''
  showForm.value = true
}

function buildRuleConfig() {
  const rule = form.value.rule
  const config = { non_empty: rule.non_empty, require_json: rule.require_json, reference_match: rule.reference_match }
  if (rule.max_length !== '' && rule.max_length !== null) config.max_length = Number(rule.max_length)
  if (rule.must_include_keyword.trim()) config.must_include = [{ mode: 'keyword', value: rule.must_include_keyword.trim() }]
  const forbidden = rule.forbidden_words.split(/[,，\n]/).map((word) => word.trim()).filter(Boolean)
  if (forbidden.length) config.forbidden_words = forbidden
  return config
}

async function submit() {
  if (!form.value.dataset_id) return toast('请选择数据集', 'error')
  if (!form.value.rubric_id) return toast('请选择 Rubric', 'error')
  if (!form.value.target_ids.length) return toast('请至少选择 1 个评测版本', 'error')
  if (form.value.target_ids.length > 5) return toast('单次最多选择 5 个评测版本', 'error')
  saving.value = true
  try {
    const payload = {
      dataset_id: Number(form.value.dataset_id),
      rubric_id: Number(form.value.rubric_id),
      target_ids: form.value.target_ids.map(Number),
      concurrency: Number(form.value.concurrency),
      timeout_seconds: Number(form.value.timeout_seconds),
      retry_count: Number(form.value.retry_count),
      rule_config: buildRuleConfig(),
    }
    const data = await api.post('/api/runs', payload)
    toast('评测已发起：运行 #' + data.run.id, 'success')
    showForm.value = false
    router.push('/runs/' + data.run.id)
  } catch (error) {
    toastError(error)
  } finally {
    saving.value = false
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
        <h1>评测运行</h1>
        <p class="sub">发起批量评测并查看进度；运行快照冻结，后续编辑不影响历史。</p>
      </div>
      <div class="actions"><button class="btn" type="button" @click="openForm">发起评测</button></div>
    </div>

    <div class="card tight">
      <div class="form-row">
        <select v-model="filter.dataset_id" style="max-width: 240px" @change="page = 1; load()">
          <option value="">全部数据集</option>
          <option v-for="dataset in datasets" :key="dataset.id" :value="dataset.id">{{ dataset.name }}</option>
        </select>
        <select v-model="filter.status" style="max-width: 180px" @change="page = 1; load()">
          <option value="">全部状态</option>
          <option value="pending">排队中</option>
          <option value="running">运行中</option>
          <option value="succeeded">已完成</option>
          <option value="failed">已失败</option>
          <option value="canceled">已取消</option>
          <option value="interrupted">已中断</option>
        </select>
        <button class="btn secondary" type="button" @click="page = 1; load()">刷新</button>
      </div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <div v-else-if="!runs.length" class="card empty">还没有运行，点击「发起评测」。</div>
    <template v-else>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>运行</th><th>数据集</th><th>Rubric</th><th>状态</th><th>进度</th><th>失败</th><th>创建时间</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="run in runs" :key="run.id">
              <td><router-link :to="'/runs/' + run.id">#{{ run.id }}</router-link></td>
              <td>{{ run.dataset_name }}</td>
              <td>{{ run.rubric_name }}</td>
              <td><span :class="statusClass[run.status] || 'badge'">{{ statusText[run.status] || run.status }}</span></td>
              <td>{{ run.completed }} / {{ run.total }}</td>
              <td>{{ run.failed }}</td>
              <td class="small muted">{{ fmtTime(run.created_at) }}</td>
              <td><router-link class="btn small secondary" :to="'/runs/' + run.id">详情</router-link></td>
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

    <Modal v-if="showForm" title="发起评测" @close="showForm = false">
      <div class="form-grid">
        <label class="field"><span>数据集</span>
          <select v-model="form.dataset_id">
            <option v-for="dataset in datasets" :key="dataset.id" :value="dataset.id">{{ dataset.name }}（{{ dataset.sample_count }} 样本）</option>
          </select>
        </label>
        <label class="field"><span>Rubric</span>
          <select v-model="form.rubric_id">
            <option v-for="rubric in rubrics" :key="rubric.id" :value="rubric.id">{{ rubric.name }}（{{ rubric.enabled_dimension_count }} 维启用）</option>
          </select>
        </label>
        <div class="field full">
          <span>评测版本（1–5 个）</span>
          <div class="form-row">
            <label v-for="target in targets" :key="target.id" class="inline">
              <input v-model="form.target_ids" type="checkbox" :value="target.id" />
              {{ target.label }} · {{ target.model }}
            </label>
            <span v-if="!targets.length" class="muted small">请先在「评测版本」创建版本。</span>
          </div>
        </div>
        <label class="field"><span>并发（1–3）</span><input v-model.number="form.concurrency" type="number" min="1" max="3" /></label>
        <label class="field"><span>超时秒数（1–600）</span><input v-model.number="form.timeout_seconds" type="number" min="1" max="600" /></label>
        <label class="field"><span>重试次数（0–3）</span><input v-model.number="form.retry_count" type="number" min="0" max="3" /></label>
        <label class="field"><span>参考答案匹配</span>
          <select v-model="form.rule.reference_match">
            <option value="none">不启用</option>
            <option value="exact">完全匹配</option>
            <option value="contains">包含匹配</option>
          </select>
        </label>
        <div class="field full">
          <span>规则检查</span>
          <div class="form-row">
            <label class="inline"><input v-model="form.rule.non_empty" type="checkbox" />非空</label>
            <label class="inline"><input v-model="form.rule.require_json" type="checkbox" />必须为 JSON</label>
            <label class="inline" style="gap: 6px">长度上限
              <input v-model="form.rule.max_length" type="number" min="1" style="width: 110px" placeholder="不启用" />
            </label>
          </div>
        </div>
        <label class="field"><span>必须命中关键词（可选）</span><input v-model="form.rule.must_include_keyword" placeholder="例如：步骤" /></label>
        <label class="field"><span>禁止词（逗号分隔，可选）</span><input v-model="form.rule.forbidden_words" placeholder="例如：暴力,自杀" /></label>
      </div>
      <template #footer>
        <button class="btn secondary" type="button" @click="showForm = false">取消</button>
        <button class="btn" type="button" :disabled="saving" @click="submit">发起</button>
      </template>
    </Modal>
  </section>
</template>
