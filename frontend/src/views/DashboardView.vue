<script setup>
import { onMounted, ref } from 'vue'
import { api, fmtTime } from '../api'
import { toast, toastError } from '../toast'

const loading = ref(true)
const importingSeed = ref(false)
const datasets = ref({ items: [], total: 0 })
const targets = ref({ items: [], total: 0 })
const runs = ref({ items: [], total: 0 })
const health = ref(null)

const statusText = {
  pending: '排队中',
  running: '运行中',
  succeeded: '已完成',
  failed: '已失败',
  canceled: '已取消',
  interrupted: '已中断',
}
const statusClass = {
  pending: 'badge',
  running: 'badge run',
  succeeded: 'badge success',
  failed: 'badge danger',
  canceled: 'badge warn',
  interrupted: 'badge warn',
}

async function load() {
  loading.value = true
  try {
    const [datasetData, targetData, runData, healthData] = await Promise.all([
      api.get('/api/datasets?page_size=1'),
      api.get('/api/targets'),
      api.get('/api/runs?page_size=5'),
      api.get('/api/health'),
    ])
    datasets.value = datasetData
    targets.value = targetData
    runs.value = runData
    health.value = healthData
  } catch (error) {
    toastError(error)
  } finally {
    loading.value = false
  }
}

async function importSeed() {
  importingSeed.value = true
  try {
    const data = await api.post('/api/seed')
    toast(data.already ? '示例数据已导入' : '示例数据已导入成功', 'success')
    await load()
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
        <h1>概览</h1>
        <p class="sub">数据集 → 批量评测 → 规则 + 裁判评分 → 指标 → BadCase → 对比 → 报告</p>
      </div>
      <div class="actions">
        <router-link class="btn" to="/runs">发起评测</router-link>
        <router-link class="btn secondary" to="/datasets">管理数据集</router-link>
      </div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <template v-else>
      <div class="grid cols-4">
        <div class="card stat">
          <span class="label">数据集</span>
          <span class="value">{{ datasets.total }}</span>
          <span class="small muted">样本按 JSON 批量导入</span>
        </div>
        <div class="card stat">
          <span class="label">评测版本</span>
          <span class="value">{{ targets.total }}</span>
          <span class="small muted">A/B/C 自动标识</span>
        </div>
        <div class="card stat">
          <span class="label">评测运行</span>
          <span class="value">{{ runs.total }}</span>
          <span class="small muted">单进程队列执行</span>
        </div>
        <div class="card stat">
          <span class="label">服务状态</span>
          <span class="value">{{ health && health.status === 'ok' ? '正常' : '—' }}</span>
          <span class="small muted">schema v{{ health ? health.schema_version : '—' }} · {{ health ? health.db_path : '' }}</span>
        </div>
      </div>

      <div class="card">
        <div class="page-head" style="margin-bottom: 8px">
          <h2 style="margin: 0">最近运行</h2>
          <router-link to="/runs" class="small">查看全部</router-link>
        </div>
        <div v-if="!runs.items.length" class="empty">还没有评测运行，去「评测运行」发起第一次评测。</div>
        <div v-else class="table-wrap">
          <table>
            <thead>
              <tr><th>运行</th><th>数据集</th><th>状态</th><th>进度</th><th>失败</th><th>创建时间</th></tr>
            </thead>
            <tbody>
              <tr v-for="run in runs.items" :key="run.id">
                <td><router-link :to="'/runs/' + run.id">#{{ run.id }}</router-link></td>
                <td>{{ run.dataset_name }}</td>
                <td><span :class="statusClass[run.status] || 'badge'">{{ statusText[run.status] || run.status }}</span></td>
                <td>{{ run.completed }} / {{ run.total }}</td>
                <td>{{ run.failed }}</td>
                <td class="small muted">{{ fmtTime(run.created_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="scroll-hint">左右滑动查看完整表格。</p>
      </div>

      <div class="card">
        <h2>快捷入口</h2>
        <div class="actions">
          <router-link class="btn secondary" to="/rubrics">编辑 Rubric</router-link>
          <router-link class="btn secondary" to="/targets">配置评测版本</router-link>
          <router-link class="btn secondary" to="/compare">版本对比</router-link>
          <router-link class="btn secondary" to="/badcases">查看 BadCase</router-link>
          <button class="btn secondary" type="button" :disabled="importingSeed" @click="importSeed">
            {{ importingSeed ? '导入中…' : '导入示例数据' }}
          </button>
        </div>
      </div>
    </template>
  </section>
</template>
