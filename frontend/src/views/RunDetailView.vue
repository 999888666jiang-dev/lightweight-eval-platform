<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api, fmt, fmtTime, query, saveText } from '../api'
import { toast, toastError } from '../toast'

const route = useRoute()
const runId = Number(route.params.id)

const loading = ref(true)
const detail = ref(null)
const samples = ref([])
const sampleTotal = ref(0)
const samplePage = ref(1)
const samplePageSize = 20
let timer = null

const statusText = {
  pending: '排队中', running: '运行中', succeeded: '已完成', failed: '已失败', canceled: '已取消', interrupted: '已中断',
}
const statusClass = {
  pending: 'badge', running: 'badge run', succeeded: 'badge success', failed: 'badge danger', canceled: 'badge warn', interrupted: 'badge warn',
}

const run = computed(() => (detail.value ? detail.value.run : null))
const progress = computed(() => (detail.value ? detail.value.progress : null))
const metricsRows = computed(() => {
  if (!detail.value) return []
  return detail.value.targets.filter((target) => target.metrics)
})

function schedule() {
  if (timer) clearTimeout(timer)
  if (run.value && ['pending', 'running'].includes(run.value.status)) {
    timer = setTimeout(refresh, 1500)
  }
}

async function refresh() {
  try {
    detail.value = await api.get('/api/runs/' + runId)
    schedule()
  } catch (error) {
    toastError(error)
  }
}

async function loadSamples() {
  try {
    const data = await api.get('/api/runs/' + runId + '/samples' + query({ page: samplePage.value, page_size: samplePageSize }))
    samples.value = data.items
    sampleTotal.value = data.total
  } catch (error) {
    toastError(error)
  }
}

async function load() {
  loading.value = true
  try {
    detail.value = await api.get('/api/runs/' + runId)
    await loadSamples()
    schedule()
  } catch (error) {
    toastError(error)
  } finally {
    loading.value = false
  }
}

async function cancelRun() {
  if (!window.confirm('取消这次运行？已产生的结果会保留。')) return
  try {
    await api.post('/api/runs/' + runId + '/cancel')
    toast('已取消运行', 'success')
    await refresh()
  } catch (error) {
    toastError(error)
  }
}

async function rerun() {
  try {
    const data = await api.post('/api/runs/' + runId + '/rerun')
    toast('已创建重跑运行 #' + data.run.id, 'success')
    window.location.hash = '#/runs/' + data.run.id
  } catch (error) {
    toastError(error)
  }
}

async function downloadReport() {
  try {
    const data = await api.post('/api/runs/' + runId + '/report')
    saveText(data.filename, data.markdown, 'text/markdown;charset=utf-8')
    toast('报告已生成并下载', 'success')
  } catch (error) {
    toastError(error)
  }
}

function nextSamplePage(delta) {
  const next = samplePage.value + delta
  if (next < 1 || (next - 1) * samplePageSize >= sampleTotal.value) return
  samplePage.value = next
  loadSamples()
}

onMounted(load)
onUnmounted(() => {
  if (timer) clearTimeout(timer)
})
</script>

<template>
  <section>
    <div class="page-head">
      <div>
        <h1>运行 #{{ runId }}</h1>
        <p class="sub" v-if="run">{{ run.dataset_name }} · {{ run.rubric_name }} · {{ fmtTime(run.created_at) }}</p>
      </div>
      <div class="actions">
        <router-link class="btn secondary" to="/runs">返回列表</router-link>
        <button v-if="run && ['pending', 'running'].includes(run.status)" class="btn danger" type="button" @click="cancelRun">取消运行</button>
        <button v-if="run && run.status === 'interrupted'" class="btn" type="button" @click="rerun">重跑</button>
        <button class="btn secondary" type="button" :disabled="!run || run.status !== 'succeeded'" @click="downloadReport">下载报告</button>
        <router-link class="btn secondary" :to="'/compare?run_ids=' + runId">版本对比</router-link>
      </div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <template v-else-if="run">
      <div class="card">
        <div class="page-head" style="margin-bottom: 6px">
          <div class="form-row">
            <span :class="statusClass[run.status] || 'badge'">{{ statusText[run.status] || run.status }}</span>
            <span class="small muted">{{ progress ? progress.completed : run.completed }} / {{ progress ? progress.total : run.total }} 完成 · 失败 {{ progress ? progress.failed : run.failed }}</span>
          </div>
          <span class="mono">{{ progress ? fmt(progress.percent) : '0.00' }}%</span>
        </div>
        <div class="progress-track"><div class="progress-fill" :style="{ width: (progress ? progress.percent : 0) + '%' }"></div></div>
        <div class="form-row" style="margin-top: 10px">
          <span v-for="item in progress ? progress.targets : []" :key="item.label" class="badge">
            {{ item.label }}：{{ item.completed }} / {{ item.failed }} 失败
          </span>
        </div>
        <p v-if="run.status === 'running'" class="small muted">每 1.5 秒自动刷新进度…</p>
      </div>

      <div class="card" v-if="metricsRows.length">
        <h2>五项指标与综合分</h2>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>版本</th><th>样本</th><th>有效</th><th>失败率</th><th>指令跟随</th><th>任务完成</th><th>幻觉</th><th>合规</th><th>质量</th><th>综合分</th></tr>
            </thead>
            <tbody>
              <tr v-for="target in metricsRows" :key="target.id">
                <td><strong>{{ target.label }}</strong></td>
                <td>{{ target.metrics.n_total }}</td>
                <td>{{ target.metrics.n_valid }}</td>
                <td>{{ fmt(target.metrics.failure_rate) }}%</td>
                <td>{{ fmt(target.metrics.instruction_following_rate) }}%</td>
                <td>{{ fmt(target.metrics.task_completion_rate) }}%</td>
                <td>{{ fmt(target.metrics.hallucination_rate) }}%</td>
                <td>{{ fmt(target.metrics.compliance_rate) }}%</td>
                <td>{{ fmt(target.metrics.quality_score) }}</td>
                <td><strong>{{ fmt(target.metrics.composite_score) }}</strong></td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="scroll-hint">左右滑动查看完整表格。</p>
      </div>

      <div class="card">
        <h2>样本结果</h2>
        <div v-if="!samples.length" class="empty">还没有样本结果。</div>
        <template v-else>
          <div class="table-wrap">
            <table>
              <thead>
                <tr><th>版本</th><th>输入</th><th>输出</th><th>状态</th><th>规则</th><th>加权分</th><th>标签/错误</th></tr>
              </thead>
              <tbody>
                <tr v-for="sample in samples" :key="sample.id">
                  <td>{{ sample.target_label }}</td>
                  <td class="pre" style="max-width: 220px">{{ sample.input }}</td>
                  <td class="pre small" style="max-width: 280px">{{ sample.output || '—' }}</td>
                  <td>
                    <span :class="['badge', sample.status === 'succeeded' ? 'success' : sample.status === 'failed' ? 'danger' : '']">
                      {{ sample.status }}
                    </span>
                  </td>
                  <td>{{ sample.rule_passed === null ? '—' : sample.rule_passed ? '通过' : '失败' }}</td>
                  <td>{{ fmt(sample.weighted_score) }}</td>
                  <td class="small">
                    <span v-if="sample.judge_tags && sample.judge_tags.length" class="badge warn">{{ sample.judge_tags.join('、') }}</span>
                    <span v-else-if="sample.failure_reason" class="muted">{{ sample.failure_reason }}</span>
                    <span v-else-if="sample.judge_error" class="muted">{{ sample.judge_error }}</span>
                    <span v-else>—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="scroll-hint">左右滑动查看完整表格。</p>
          <div class="pager">
            <span>共 {{ sampleTotal }} 条</span>
            <button class="btn small secondary" :disabled="samplePage <= 1" @click="nextSamplePage(-1)">上一页</button>
            <span>第 {{ samplePage }} 页</span>
            <button class="btn small secondary" :disabled="samplePage * samplePageSize >= sampleTotal" @click="nextSamplePage(1)">下一页</button>
          </div>
        </template>
      </div>

      <div class="card">
        <h2>运行参数</h2>
        <div class="grid cols-3">
          <div class="kv"><span class="muted">并发</span><span>{{ run.concurrency }}</span></div>
          <div class="kv"><span class="muted">超时</span><span>{{ run.timeout_seconds }}s</span></div>
          <div class="kv"><span class="muted">重试</span><span>{{ run.retry_count }}</span></div>
          <div class="kv"><span class="muted">开始</span><span>{{ fmtTime(run.started_at) }}</span></div>
          <div class="kv"><span class="muted">结束</span><span>{{ fmtTime(run.finished_at) }}</span></div>
          <div class="kv"><span class="muted">快照</span><span>{{ detail.snapshot_summary.dataset_name }} / {{ detail.snapshot_summary.rubric_name }}</span></div>
        </div>
      </div>
    </template>
  </section>
</template>
