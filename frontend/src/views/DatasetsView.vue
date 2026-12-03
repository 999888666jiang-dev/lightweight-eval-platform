<script setup>
import { onMounted, ref } from 'vue'
import Modal from '../components/Modal.vue'
import { api, fmtTime, query } from '../api'
import { toast, toastError } from '../toast'

const loading = ref(true)
const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const keyword = ref('')
const showCreate = ref(false)
const newName = ref('')
const saving = ref(false)
const importingSeed = ref(false)

const statusText = { pending: '排队中', running: '运行中', succeeded: '已完成' }

async function load() {
  loading.value = true
  try {
    const data = await api.get('/api/datasets' + query({ keyword: keyword.value, page: page.value, page_size: pageSize }))
    items.value = data.items
    total.value = data.total
  } catch (error) {
    toastError(error)
  } finally {
    loading.value = false
  }
}

function nextPage(delta) {
  const next = page.value + delta
  if (next < 1 || (next - 1) * pageSize >= total.value) return
  page.value = next
  load()
}

async function createDataset() {
  if (!newName.value.trim()) return toast('请输入数据集名称', 'error')
  saving.value = true
  try {
    const dataset = await api.post('/api/datasets', { name: newName.value.trim() })
    toast('数据集已创建', 'success')
    showCreate.value = false
    newName.value = ''
    page.value = 1
    await load()
    window.location.hash = '#/datasets/' + dataset.id
  } catch (error) {
    toastError(error)
  } finally {
    saving.value = false
  }
}

async function removeDataset(dataset) {
  if (!window.confirm('删除数据集「' + dataset.name + '」？其样本会一并删除，已有运行引用时会被拒绝。')) return
  try {
    await api.del('/api/datasets/' + dataset.id)
    toast('数据集已删除', 'success')
    await load()
  } catch (error) {
    toastError(error)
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
        <h1>数据集</h1>
        <p class="sub">管理评测输入样本，支持 JSON 批量导入。</p>
      </div>
      <div class="actions">
        <button class="btn" type="button" @click="showCreate = true">新建数据集</button>
      </div>
    </div>

    <div class="card tight">
      <div class="form-row">
        <input v-model="keyword" placeholder="按名称搜索" style="max-width: 260px" @keyup.enter="page = 1; load()" />
        <button class="btn secondary" type="button" @click="page = 1; load()">搜索</button>
        <button class="btn secondary" type="button" @click="keyword = ''; page = 1; load()">重置</button>
      </div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <div v-else-if="!items.length" class="card empty">
      <p>还没有数据集，点击「新建数据集」开始，或导入示例数据。</p>
      <button class="btn secondary" type="button" :disabled="importingSeed" @click="importSeed">
        {{ importingSeed ? '导入中…' : '导入示例数据' }}
      </button>
    </div>
    <template v-else>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>ID</th><th>名称</th><th>样本数</th><th>创建时间</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="dataset in items" :key="dataset.id">
              <td>{{ dataset.id }}</td>
              <td><router-link :to="'/datasets/' + dataset.id">{{ dataset.name }}</router-link></td>
              <td>{{ dataset.sample_count }}</td>
              <td class="small muted">{{ fmtTime(dataset.created_at) }}</td>
              <td>
                <div class="actions">
                  <router-link class="btn small secondary" :to="'/datasets/' + dataset.id">查看</router-link>
                  <button class="btn small danger" type="button" @click="removeDataset(dataset)">删除</button>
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

    <Modal v-if="showCreate" title="新建数据集" @close="showCreate = false">
      <label class="field">
        <span>数据集名称</span>
        <input v-model="newName" maxlength="50" placeholder="例如：客服问答集" />
      </label>
      <template #footer>
        <button class="btn secondary" type="button" @click="showCreate = false">取消</button>
        <button class="btn" type="button" :disabled="saving" @click="createDataset">创建</button>
      </template>
    </Modal>
  </section>
</template>
