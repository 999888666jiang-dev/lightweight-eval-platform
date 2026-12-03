<script setup>
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { api, fmt, fmtTime, query } from '../api'
import { toast, toastError } from '../toast'

const route = useRoute()
const router = useRouter()

const loading = ref(true)
const loadingCompare = ref(false)
const runs = ref([])
const selected = ref([])
const data = ref(null)
const errorMessage = ref('')
const samplePage = ref(1)
const samplePageSize = 20
let lineChart = null
let radarChart = null
let barChart = null

const axes = [
  { key: 'instruction_following', label: '指令跟随' },
  { key: 'task_completion', label: '任务完成' },
  { key: 'compliance', label: '合规' },
  { key: 'hallucination_suppression', label: '幻觉抑制' },
  { key: 'quality', label: '内容质量' },
]

async function loadRuns() {
  loading.value = true
  try {
    const result = await api.get('/api/runs' + query({ status: 'succeeded', page: 1, page_size: 100 }))
    runs.value = result.items
    const fromQuery = String(route.query.run_ids || '')
      .split(',')
      .map((value) => Number(value))
      .filter((value) => Number.isInteger(value) && value > 0)
    const available = new Set(runs.value.map((run) => run.id))
    selected.value = fromQuery.filter((id) => available.has(id)).slice(0, 5)
    loading.value = false // 先退出加载态，页面渲染出图表容器后再对比
    if (selected.value.length >= 2) await runCompare(1)
  } catch (error) {
    toastError(error)
  } finally {
    loading.value = false
  }
}

function toggleRun(run) {
  const index = selected.value.indexOf(run.id)
  if (index >= 0) selected.value.splice(index, 1)
  else {
    if (selected.value.length >= 5) return toast('单次对比最多选择 5 个运行', 'error')
    selected.value.push(run.id)
  }
}

async function runCompare(page = samplePage.value) {
  if (selected.value.length < 2) {
    data.value = null
    return toast('请至少选择 2 个已完成的运行', 'error')
  }
  samplePage.value = page
  loadingCompare.value = true
  errorMessage.value = ''
  try {
    const result = await api.get('/api/compare' + query({ run_ids: selected.value.join(','), page, page_size: samplePageSize }))
    data.value = result
    router.replace({ path: '/compare', query: { run_ids: selected.value.join(',') } })
    await nextTick()
    renderCharts()
    // 兼容首次渲染时折线图容器尚未挂载的时序：短暂延迟后再渲染一次（幂等）
    setTimeout(renderCharts, 120)
  } catch (error) {
    data.value = null
    errorMessage.value = error.message
    toastError(error)
  } finally {
    loadingCompare.value = false
  }
}

function renderCharts() {
  const value = data.value
  const lineEl = document.getElementById('compare-line')
  const radarEl = document.getElementById('compare-radar')
  const barEl = document.getElementById('compare-bar')
  if (!value || !value.comparable || !lineEl || !radarEl || !barEl) return

  // 页面切换/重渲染后容器可能被替换：以 DOM 上的实例为准
  function ensureChart(element, current) {
    const existing = echarts.getInstanceByDom(element)
    if (existing) return existing
    if (current) current.dispose()
    return echarts.init(element)
  }
  lineChart = ensureChart(lineEl, lineChart)
  radarChart = ensureChart(radarEl, radarChart)
  barChart = ensureChart(barEl, barChart)

  const labels = value.runs.map((item) => item.target_label + ' · #' + item.run_id)
  lineChart.setOption(
    {
      tooltip: {
        trigger: 'axis',
        formatter: (params) => {
          const point = params[0]
          const run = value.runs[point.dataIndex]
          return run.target_label + ' · #' + run.run_id + '（' + fmtTime(run.created_at) + '）<br/>综合分：' + fmt(point.value)
        },
      },
      grid: { left: 44, right: 18, top: 24, bottom: 40 },
      xAxis: { type: 'category', data: labels, axisLabel: { color: '#6b7280', interval: 0 } },
      yAxis: { type: 'value', max: 100, axisLabel: { color: '#6b7280' } },
      series: [
        {
          name: '综合分',
          type: 'line',
          data: value.runs.map((item) => item.metrics.composite_score),
          showSymbol: true,
          symbolSize: 8,
          lineStyle: { color: '#2563eb' },
          itemStyle: { color: '#2563eb' },
          areaStyle: { color: '#2563eb', opacity: 0.1 },
        },
      ],
    },
    true,
  )

  radarChart.setOption(
    {
      tooltip: {},
      legend: { bottom: 0, textStyle: { color: '#6b7280' } },
      radar: {
        indicator: axes.map((axis) => ({ name: axis.label, max: 100 })),
        radius: '62%',
        splitLine: { lineStyle: { color: '#e3e8f0' } },
      },
      series: [
        {
          type: 'radar',
          data: value.radar.map((item) => ({
            name: item.target_label + ' · #' + item.run_id,
            value: axes.map((axis) => item.axes[axis.key] ?? 0),
          })),
        },
      ],
    },
    true,
  )

  const sampleRows = value.samples.items
  barChart.setOption(
    {
      tooltip: { trigger: 'axis' },
      legend: { bottom: 0, textStyle: { color: '#6b7280' } },
      grid: { left: 40, right: 16, top: 24, bottom: 56 },
      xAxis: {
        type: 'category',
        data: sampleRows.map((sample) => '样本 ' + (sample.sample_index + 1)),
        axisLabel: { color: '#6b7280' },
      },
      yAxis: { type: 'value', max: 5, axisLabel: { color: '#6b7280' } },
      series: value.runs.map((item, index) => ({
        name: item.target_label + ' · #' + item.run_id,
        type: 'bar',
        barMaxWidth: 24,
        data: sampleRows.map((sample) => {
          const version = sample.versions[index]
          return version && version.weighted_score !== null && version.weighted_score !== undefined
            ? version.weighted_score
            : 0
        }),
      })),
    },
    true,
  )
}

function isRecommended(item) {
  if (!data.value) return false
  return (
    item.run_id === data.value.recommended_run_id &&
    item.target_id === data.value.recommended_target_id
  )
}

function changeSamplePage(delta) {
  const next = samplePage.value + delta
  if (!data.value || next < 1 || (next - 1) * samplePageSize >= data.value.samples.total) return
  runCompare(next)
}

function resizeCharts() {
  if (lineChart) lineChart.resize()
  if (radarChart) radarChart.resize()
  if (barChart) barChart.resize()
}

watch(data, () => nextTick(renderCharts), { flush: 'post' })

onMounted(() => {
  loadRuns()
  window.addEventListener('resize', resizeCharts)
})
onUnmounted(() => {
  window.removeEventListener('resize', resizeCharts)
  if (lineChart) lineChart.dispose()
  if (radarChart) radarChart.dispose()
  if (barChart) barChart.dispose()
  lineChart = null
  radarChart = null
  barChart = null
})
</script>

<template>
  <section>
    <div class="page-head">
      <div>
        <h1>版本对比</h1>
        <p class="sub">选择 2–5 个同数据集、同 Rubric 的已完成运行。</p>
      </div>
      <div class="actions"><router-link class="btn secondary" to="/runs">返回运行列表</router-link></div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <template v-else>
      <div class="card tight">
        <div class="form-row" style="max-height: 180px; overflow-y: auto">
          <label v-for="run in runs" :key="run.id" class="inline">
            <input type="checkbox" :checked="selected.includes(run.id)" @change="toggleRun(run)" />
            #{{ run.id }} · {{ run.dataset_name }} · {{ run.rubric_name }} · {{ run.completed }}/{{ run.total }}
          </label>
          <span v-if="!runs.length" class="muted small">还没有已完成的运行。</span>
        </div>
        <div class="form-row" style="margin-top: 10px">
          <button class="btn" type="button" :disabled="loadingCompare || selected.length < 2" @click="runCompare(1)">
            {{ loadingCompare ? '对比中…' : '开始对比' }}
          </button>
          <span class="small muted">已选 {{ selected.length }} / 5</span>
        </div>
      </div>

      <div v-if="errorMessage" class="alert error">{{ errorMessage }}</div>
      <div v-if="data && !data.comparable" class="alert info">{{ data.hint }}</div>
      <div v-if="data && !data.comparable" class="card empty">暂无对比数据</div>

      <template v-if="data && data.comparable">
        <div class="card">
          <h2>版本指标</h2>
          <div class="table-wrap">
            <table>
              <thead>
                <tr><th>版本</th><th>样本</th><th>失败率</th><th>指令跟随</th><th>任务完成</th><th>幻觉</th><th>合规</th><th>质量</th><th>综合分</th></tr>
              </thead>
              <tbody>
                <tr v-for="item in data.runs" :key="item.run_id + '-' + item.target_id">
                  <td>
                    <strong>{{ item.target_label }}</strong> · #{{ item.run_id }}
                    <span v-if="isRecommended(item)" class="badge recommend">推荐</span>
                  </td>
                  <td>{{ item.metrics.n_total }}</td>
                  <td>{{ fmt(item.metrics.failure_rate) }}%</td>
                  <td>{{ fmt(item.metrics.instruction_following_rate) }}%</td>
                  <td>{{ fmt(item.metrics.task_completion_rate) }}%</td>
                  <td>{{ fmt(item.metrics.hallucination_rate) }}%</td>
                  <td>{{ fmt(item.metrics.compliance_rate) }}%</td>
                  <td>{{ fmt(item.metrics.quality_score) }}</td>
                  <td><strong>{{ fmt(item.metrics.composite_score) }}</strong></td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="scroll-hint">左右滑动查看完整表格。</p>
        </div>

        <div class="card">
          <h2>综合分折线</h2>
          <div id="compare-line" class="chart"></div>
        </div>

        <div class="grid cols-2">
          <div class="card">
            <h2>雷达（归一化 0–100）</h2>
            <div id="compare-radar" class="chart"></div>
          </div>
          <div class="card">
            <h2>逐样本加权分（当前页）</h2>
            <div id="compare-bar" class="chart"></div>
          </div>
        </div>

        <div class="card">
          <h2>逐样本下钻</h2>
          <div v-if="!data.samples.items.length" class="empty">没有样本数据。</div>
          <template v-else>
            <div class="table-wrap">
              <table>
                <thead>
                  <tr><th>输入</th><th v-for="item in data.runs" :key="item.run_id + '-' + item.target_id">{{ item.target_label }} · #{{ item.run_id }}</th></tr>
                </thead>
                <tbody>
                  <tr v-for="sample in data.samples.items" :key="sample.sample_index">
                    <td class="pre" style="max-width: 240px">{{ sample.input }}</td>
                    <td v-for="(version, index) in sample.versions" :key="index" class="pre small" style="max-width: 280px">
                      <div>{{ version.output || '—' }}</div>
                      <div class="small muted">加权分 {{ fmt(version.weighted_score) }} · {{ version.status }}</div>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p class="scroll-hint">左右滑动查看完整表格。</p>
            <div class="pager">
              <span>共 {{ data.samples.total }} 条</span>
              <button class="btn small secondary" :disabled="samplePage <= 1" @click="changeSamplePage(-1)">上一页</button>
              <span>第 {{ samplePage }} 页</span>
              <button class="btn small secondary" :disabled="samplePage * samplePageSize >= data.samples.total" @click="changeSamplePage(1)">下一页</button>
            </div>
          </template>
        </div>
      </template>
    </template>
  </section>
</template>
