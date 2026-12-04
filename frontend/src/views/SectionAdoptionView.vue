<template>
  <section class="page">
    <header class="page-head">
      <div>
        <h2>标段评审采用工作台</h2>
        <p class="page-desc">
          按工程与标段关联工程列表和评审工作台：开工时确认每个标段采用哪份已核意见；
          补报撤回只作用于意见写明的工程标段，独立排水段等未撤回部分继续可办。
        </p>
      </div>
    </header>

    <form class="filter-bar" @submit.prevent="reload">
      <label class="filter-item">
        <span>工程编号</span>
        <input v-model="projectFilter" data-testid="filter-project" placeholder="如 GC-2601" />
      </label>
      <label class="filter-item">
        <span>标段编号</span>
        <input v-model="sectionFilter" data-testid="filter-section" placeholder="如 WT-285" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" type="button" @click="resetFilters">重置条件</button>
    </form>

    <p v-if="state === 'error'" role="alert" class="error-text">
      采用链路读取失败。 <button class="btn" @click="reload">重试</button>
    </p>
    <p v-else-if="state === 'loading'" role="status">正在读取标段采用链路…</p>

    <div v-if="state === 'ready'" class="stat-row">
      <article class="stat-card">
        <span class="stat-label">标段采用表</span>
        <strong class="stat-value">{{ rows.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">可办理/已开工</span>
        <strong class="stat-value">{{ rows.filter((r) => r.开工资格 === '可办理').length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待核（不能开工）</span>
        <strong class="stat-value">{{ rows.filter((r) => r.开工资格 === '待核').length }}</strong>
      </article>
    </div>

    <div v-if="state === 'ready' && !rows.length" class="table-scroll">
      <table class="data-table"><tbody><tr><td class="empty-state">没有符合条件的标段采用表</td></tr></tbody></table>
    </div>

    <div v-for="row in rows" :key="`${row.工程编号}-${row.标段编号}`" class="adoption-card" data-testid="adoption-card">
      <div class="adoption-head">
        <div>
          <strong>{{ row.工程名称 }} · {{ row.标段编号 }}</strong>
          <span class="muted">（{{ row.工程编号 }} / 隐患点 {{ row.关联隐患点 }}）</span>
        </div>
        <span class="badge" :class="row.开工资格 === '可办理' ? 'badge-ok' : 'badge-hold'">
          开工资格：{{ row.开工资格 }}
        </span>
      </div>

      <dl class="adoption-meta">
        <div><dt>采用表编号</dt><dd>{{ row.采用表编号 }}（{{ row.采用表状态 }}）</dd></div>
        <div><dt>采用意见/版本</dt><dd>{{ row.采用意见编号 }} / {{ row.采用版本 }}</dd></div>
        <div><dt>采用范围</dt><dd>{{ row.采用范围 || '—' }}</dd></div>
        <div><dt>失效范围</dt><dd>{{ row.失效范围 ? `${row.失效范围}（依据 ${row.失效依据编号}）` : '无' }}</dd></div>
        <div><dt>核定结论</dt><dd>{{ row.核定结论 || '—' }}</dd></div>
        <div>
          <dt>工程记录</dt>
          <dd v-if="row.工程记录">
            {{ row.工程记录.状态 }} · 采用 {{ row.工程记录.采用意见编号 || '—' }}
            /{{ row.工程记录.采用版本 || '—' }}
            <span v-if="row.工程记录.开工日期"> · 开工 {{ row.工程记录.开工日期 }}</span>
          </dd>
          <dd v-else>—</dd>
        </div>
      </dl>

      <h4>逐部分开工资格（原因逐标段可见）</h4>
      <div class="table-scroll"><table class="data-table">
        <thead><tr><th>施工部分</th><th>结论</th><th>依据</th></tr></thead>
        <tbody>
          <tr v-for="part in row.逐部分结论" :key="part.部分">
            <td>{{ part.部分 }}</td>
            <td>
              <span class="badge" :class="part.结论 === '可办理' ? 'badge-ok' : 'badge-hold'">{{ part.结论 }}</span>
            </td>
            <td>{{ part.依据 }}</td>
          </tr>
        </tbody>
      </table></div>

      <ul v-if="row.不通过原因.length" class="reason-list" data-testid="reject-reasons">
        <li v-for="reason in row.不通过原因" :key="reason">{{ reason }}</li>
      </ul>
      <ul v-if="row.补报留痕.length" class="trace-list">
        <li v-for="trace in row.补报留痕" :key="trace">{{ trace }}</li>
      </ul>

      <h4>本标段意见清单（不含其他标段意见）</h4>
      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr><th>意见编号</th><th>版本</th><th>类型</th><th>状态</th><th>适用范围</th><th>撤回范围</th><th>处置状态</th></tr>
        </thead>
        <tbody>
          <tr v-for="op in row.标段意见清单" :key="op.意见编号">
            <td>{{ op.意见编号 }}</td>
            <td>{{ op.意见版本 || '—' }}</td>
            <td>{{ op.意见类型 }}</td>
            <td>{{ op.状态 }}</td>
            <td>{{ op.适用范围 || '—' }}</td>
            <td>{{ op.撤回范围 || '—' }}</td>
            <td>{{ op.处置状态 || '—' }}</td>
          </tr>
        </tbody>
      </table></div>

      <h4>采用表历史（重新核定会核发新表，旧表留痕）</h4>
      <div class="table-scroll"><table class="data-table">
        <thead><tr><th>采用表</th><th>状态</th><th>采用意见/版本</th><th>失效范围</th><th>未通过原因</th></tr></thead>
        <tbody>
          <tr v-for="hist in row.历史采用表" :key="hist.采用表编号">
            <td>{{ hist.采用表编号 }}</td>
            <td>{{ hist.状态 }}</td>
            <td>{{ hist.采用意见编号 }} / {{ hist.采用版本 }}</td>
            <td>{{ hist.失效范围 || '—' }}</td>
            <td>{{ hist.未通过原因 || '—' }}</td>
          </tr>
        </tbody>
      </table></div>
    </div>

    <footer class="page-foot">
      <span>共 {{ rows.length }} 个工程标段</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { fetchJson } from '@/api/client'

type PartConclusion = { 部分: string; 结论: string; 依据: string }
type AdoptionTrace = {
  工程编号: string
  工程名称: string
  标段编号: string
  关联隐患点: string
  采用表编号: string
  采用表状态: string
  采用意见编号: string
  采用版本: string
  采用范围: string
  失效范围: string
  失效依据编号: string
  核定结论: string
  开工资格: string
  逐部分结论: PartConclusion[]
  不通过原因: string[]
  补报留痕: string[]
  历史采用表: { 采用表编号: string; 状态: string; 采用意见编号: string; 采用版本: string; 失效范围: string; 未通过原因: string }[]
  工程记录: { id: number; 状态: string; 采用意见编号: string; 采用版本: string; 开工日期: string; 未通过原因: string } | null
  标段意见清单: { 意见编号: string; 意见版本: string; 意见类型: string; 状态: string; 适用范围: string; 撤回范围: string; 处置状态: string }[]
}

const rows = ref<AdoptionTrace[]>([])
const projectFilter = ref('')
const sectionFilter = ref('')
const state = ref<'loading' | 'ready' | 'error'>('loading')

function resetFilters() {
  projectFilter.value = ''
  sectionFilter.value = ''
  void reload()
}

async function reload() {
  state.value = 'loading'
  try {
    const params = new URLSearchParams()
    if (projectFilter.value.trim()) params.set('project', projectFilter.value.trim())
    if (sectionFilter.value.trim()) params.set('section', sectionFilter.value.trim())
    const query = params.toString()
    const payload = await fetchJson<{ total: number; items: AdoptionTrace[] }>(
      `/api/cross/section-adoption${query ? `?${query}` : ''}`,
    )
    rows.value = payload.items
    state.value = 'ready'
  } catch {
    state.value = 'error'
  }
}

onMounted(reload)
</script>

<style scoped>
.adoption-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
  margin-bottom: 16px;
}
.adoption-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
}
.adoption-head .muted {
  color: var(--muted);
  font-size: 12px;
  font-weight: normal;
}
.adoption-meta {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px 16px;
  margin: 0 0 12px;
}
.adoption-meta dt {
  font-size: 12px;
  color: var(--muted);
}
.adoption-meta dd {
  margin: 2px 0 0;
  font-size: 13px;
}
.badge {
  display: inline-block;
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 12px;
}
.badge-ok {
  background: #dcfae6;
  color: #067647;
}
.badge-hold {
  background: #fef0c7;
  color: #b54708;
}
.reason-list,
.trace-list {
  margin: 8px 0;
  padding-left: 18px;
  font-size: 13px;
}
.reason-list {
  color: #b42318;
}
.trace-list {
  color: var(--muted);
}
h4 {
  margin: 14px 0 6px;
  font-size: 13px;
}
</style>
