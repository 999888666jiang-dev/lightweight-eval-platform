<script setup>
import { onMounted, ref } from 'vue'
import Modal from '../components/Modal.vue'
import { api } from '../api'
import { toast, toastError } from '../toast'

const loading = ref(true)
const rubrics = ref([])
const currentId = ref(null)
const form = ref(null)
const saving = ref(false)
const showCreate = ref(false)
const newName = ref('')

function blankDimension() {
  return {
    name: '新维度',
    description: '',
    weight: 20,
    anchors: { 1: '很差', 2: '较差', 3: '一般', 4: '较好', 5: '很好' },
    enabled: true,
  }
}

async function load() {
  loading.value = true
  try {
    const data = await api.get('/api/rubrics')
    rubrics.value = data.items
    if (!currentId.value && data.items.length) currentId.value = data.items[0].id
    if (currentId.value) await loadDetail()
  } catch (error) {
    toastError(error)
  } finally {
    loading.value = false
  }
}

async function loadDetail() {
  try {
    form.value = await api.get('/api/rubrics/' + currentId.value)
  } catch (error) {
    toastError(error)
  }
}

function selectRubric(rubric) {
  currentId.value = rubric.id
  loadDetail()
}

async function save() {
  if (!form.value) return
  if (!form.value.name.trim()) return toast('Rubric 名称不能为空', 'error')
  const bad = form.value.dimensions.find((dimension) => !dimension.name.trim())
  if (bad) return toast('维度名称不能为空', 'error')
  saving.value = true
  try {
    const payload = {
      name: form.value.name,
      judge_prompt: form.value.judge_prompt,
      dimensions: form.value.dimensions.map((dimension) => ({
        name: dimension.name,
        description: dimension.description,
        weight: Number(dimension.weight),
        anchors: dimension.anchors,
        enabled: dimension.enabled,
      })),
    }
    await api.put('/api/rubrics/' + currentId.value, payload)
    toast('Rubric 已保存', 'success')
    await load()
  } catch (error) {
    toastError(error)
  } finally {
    saving.value = false
  }
}

async function createRubric() {
  if (!newName.value.trim()) return toast('请输入名称', 'error')
  saving.value = true
  try {
    const payload = {
      name: newName.value.trim(),
      judge_prompt: '请严格按维度评分，仅输出 JSON。',
      dimensions: [
        { name: '准确性', description: '答案是否正确', weight: 100, anchors: { 1: '很差', 2: '较差', 3: '一般', 4: '较好', 5: '很好' }, enabled: true },
      ],
    }
    const created = await api.post('/api/rubrics', payload)
    toast('Rubric 已创建', 'success')
    showCreate.value = false
    newName.value = ''
    await load()
    currentId.value = created.id
    await loadDetail()
  } catch (error) {
    toastError(error)
  } finally {
    saving.value = false
  }
}

async function removeRubric() {
  if (!form.value || form.value.is_builtin) return toast('默认五维不可删除', 'error')
  if (!window.confirm('删除 Rubric「' + form.value.name + '」？被运行引用时会被拒绝。')) return
  try {
    await api.del('/api/rubrics/' + currentId.value)
    toast('Rubric 已删除', 'success')
    currentId.value = null
    form.value = null
    await load()
  } catch (error) {
    toastError(error)
  }
}

function addDimension() {
  form.value.dimensions.push(blankDimension())
}

function removeDimension(index) {
  form.value.dimensions.splice(index, 1)
}

const anchorPoints = ['1', '2', '3', '4', '5']

onMounted(load)
</script>

<template>
  <section>
    <div class="page-head">
      <div>
        <h1>Rubric</h1>
        <p class="sub">五维默认 Rubric；维度、权重、1–5 锚点可编辑，保存为全量替换。</p>
      </div>
      <div class="actions">
        <button class="btn secondary" type="button" @click="showCreate = true">新建 Rubric</button>
        <button class="btn" type="button" :disabled="saving || !form" @click="save">保存修改</button>
      </div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <div v-else class="grid cols-2" style="align-items: start">
      <div class="card tight">
        <h2>列表</h2>
        <div v-for="rubric in rubrics" :key="rubric.id" class="kv" style="cursor: pointer" @click="selectRubric(rubric)">
          <div>
            <div>{{ rubric.name }}</div>
            <div class="small muted">{{ rubric.dimension_count }} 维 · 启用 {{ rubric.enabled_dimension_count }} 维<span v-if="rubric.is_builtin"> · 默认</span></div>
          </div>
          <span :class="['badge', currentId === rubric.id ? 'run' : '']">{{ currentId === rubric.id ? '编辑中' : '查看' }}</span>
        </div>
      </div>

      <div v-if="form" class="card">
        <div class="page-head" style="margin-bottom: 8px">
          <h2>编辑：{{ form.name }}</h2>
          <button v-if="!form.is_builtin" class="btn small danger" type="button" @click="removeRubric">删除</button>
        </div>
        <label class="field"><span>名称</span><input v-model="form.name" maxlength="50" /></label>
        <label class="field"><span>裁判提示词</span><textarea v-model="form.judge_prompt" maxlength="2000" /></label>

        <div v-for="(dimension, index) in form.dimensions" :key="index" class="card tight" style="margin-top: 12px">
          <div class="form-row" style="justify-content: space-between">
            <strong>维度 {{ index + 1 }}</strong>
            <div class="actions">
              <label class="inline"><input v-model="dimension.enabled" type="checkbox" />启用</label>
              <button class="btn small danger" type="button" @click="removeDimension(index)">删除</button>
            </div>
          </div>
          <div class="form-grid">
            <label class="field"><span>名称</span><input v-model="dimension.name" maxlength="30" /></label>
            <label class="field"><span>权重</span><input v-model.number="dimension.weight" type="number" min="1" max="100" /></label>
            <label class="field full"><span>说明</span><input v-model="dimension.description" maxlength="200" /></label>
          </div>
          <div v-for="point in anchorPoints" :key="point" class="field" style="margin-top: 6px">
            <span>{{ point }} 分锚点</span>
            <input v-model="dimension.anchors[point]" maxlength="200" />
          </div>
        </div>

        <button class="btn secondary" type="button" style="margin-top: 12px" @click="addDimension">添加维度</button>
      </div>
      <div v-else class="card empty">选择左侧 Rubric 进行编辑。</div>
    </div>

    <Modal v-if="showCreate" title="新建 Rubric" @close="showCreate = false">
      <label class="field"><span>名称</span><input v-model="newName" maxlength="50" /></label>
      <template #footer>
        <button class="btn secondary" type="button" @click="showCreate = false">取消</button>
        <button class="btn" type="button" :disabled="saving" @click="createRubric">创建</button>
      </template>
    </Modal>
  </section>
</template>
