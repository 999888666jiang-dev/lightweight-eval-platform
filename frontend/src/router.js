import { createRouter, createWebHashHistory } from 'vue-router'

import DashboardView from './views/DashboardView.vue'
import DatasetsView from './views/DatasetsView.vue'
import DatasetDetailView from './views/DatasetDetailView.vue'
import RubricsView from './views/RubricsView.vue'
import TargetsView from './views/TargetsView.vue'
import RunsView from './views/RunsView.vue'
import RunDetailView from './views/RunDetailView.vue'
import CompareView from './views/CompareView.vue'
import BadcasesView from './views/BadcasesView.vue'
import SettingsView from './views/SettingsView.vue'

const routes = [
  { path: '/', redirect: '/dashboard' },
  { path: '/dashboard', name: 'dashboard', component: DashboardView, meta: { title: '概览' } },
  { path: '/datasets', name: 'datasets', component: DatasetsView, meta: { title: '数据集' } },
  { path: '/datasets/:id', name: 'dataset-detail', component: DatasetDetailView, meta: { title: '数据集详情' } },
  { path: '/rubrics', name: 'rubrics', component: RubricsView, meta: { title: 'Rubric' } },
  { path: '/targets', name: 'targets', component: TargetsView, meta: { title: '评测版本' } },
  { path: '/runs', name: 'runs', component: RunsView, meta: { title: '评测运行' } },
  { path: '/runs/:id', name: 'run-detail', component: RunDetailView, meta: { title: '运行详情' } },
  { path: '/compare', name: 'compare', component: CompareView, meta: { title: '版本对比' } },
  { path: '/badcases', name: 'badcases', component: BadcasesView, meta: { title: 'BadCase' } },
  { path: '/settings', name: 'settings', component: SettingsView, meta: { title: '设置' } },
  { path: '/:pathMatch(.*)*', redirect: '/dashboard' },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

router.afterEach((to) => {
  document.title = (to.meta.title ? to.meta.title + ' · ' : '') + '轻量化评测中台'
})

export default router
