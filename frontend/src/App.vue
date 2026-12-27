<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  Layers,
  Plus,
  MessagesSquare,
  Sparkles,
  ArrowUp,
  ArrowUpRight,
  Download,
  SlidersHorizontal,
  Clock,
  Activity,
} from 'lucide-vue-next'
import { steps, labels, formatTime, useWorkspace, type Trace } from './workspace'

const {
  sessions,
  selected,
  creating,
  loadingSession,
  failure,
  current: s,
  init,
  create,
  selectSession,
  send,
} = useWorkspace()

const filterLabels = computed(() => labels(s.value.filters))
const locked = computed(() => !s.value.sid || s.value.busy || s.value.pending || loadingSession.value)
const feed = ref<HTMLElement>()

watch(
  () => [selected.value, s.value.messages.length, s.value.busy],
  () => {
    if (feed.value) feed.value.scrollTop = feed.value.scrollHeight
  },
  { flush: 'post' },
)

function keydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    if (!locked.value) send()
  }
}

function onSelectChange(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  selectSession(value)
}

function budgetLimit(trace: Trace): number {
  return trace.budget || 26624
}

function budgetPct(trace: Trace): number {
  return Math.min(100, Math.round((trace.tokens / budgetLimit(trace)) * 100))
}

onMounted(init)
</script>

<template>
  <div class="shell">
    <header>
      <div class="brand">
        <i><Layers :size="20" /></i>
        <strong>契数</strong>
        <span>合同智能问数</span>
      </div>
      <nav>
        <MessagesSquare />
        <select
          aria-label="切换会话"
          :value="selected"
          :disabled="creating || loadingSession"
          @change="onSelectChange"
        >
          <option v-for="item in sessions" :key="item.sid" :value="item.sid">
            {{ item.title }}（{{ item.turnCount }} 轮）
          </option>
        </select>
        <button class="primary" :disabled="creating" @click="create">
          <Plus />新建会话
        </button>
      </nav>
    </header>

    <div v-if="failure" role="alert" class="alert">
      {{ failure }}
      <button @click="create">重试</button>
    </div>

    <main class="chat-stage">
      <div class="memory-bar" aria-label="当前记忆状态">
        <div class="memory-filters">
          <strong><SlidersHorizontal />当前筛选</strong>
          <span v-if="!filterLabels.length" class="muted">暂无筛选条件</span>
          <em v-for="item in filterLabels" :key="item">{{ item }}</em>
        </div>
        <div class="memory-right">
          <span v-if="s.resultId" class="hit-badge">命中 {{ s.total.toLocaleString() }} 份</span>
          <button
            v-if="s.resultId && s.total > 0"
            class="export-btn"
            :disabled="locked"
            @click="send('把这些合同导出为Excel')"
          >
            <Download />导出 Excel
          </button>
        </div>
      </div>

      <div class="feed" ref="feed" aria-live="polite">
        <div class="intro" v-if="!s.messages.length && !loadingSession">
          <i><Sparkles :size="24" /></i>
          <h1>ContractMind 智能合同问数</h1>
          <p>支持多轮条件追问、32K 有限上下文记忆、按需知识召回与快照直接导出。</p>
          <div class="steps">
            <button
              v-for="(step, index) in steps"
              :key="step"
              :aria-label="step"
              :disabled="locked"
              @click="send(step)"
            >
              <b>0{{ index + 1 }}</b>{{ step }}<ArrowUpRight />
            </button>
          </div>
        </div>

        <p v-if="loadingSession" class="status-hint">正在恢复历史对话记录…</p>

        <article
          v-for="(msg, index) in s.messages"
          :key="index"
          :class="{ user: msg.user, assistant: !msg.user, error: msg.error }"
        >
          <Sparkles v-if="!msg.user" class="avatar-icon" />
          <div class="msg-col">
            <div class="bubble">
              <div class="msg-text">{{ msg.text }}</div>
              <a v-if="msg.url" class="download-link" :href="msg.url" download>
                <Download />下载文件
              </a>
            </div>
            <div class="msg-footer">
              <time v-if="msg.timestamp" :datetime="msg.timestamp">
                <Clock />{{ formatTime(msg.timestamp) }}
              </time>
            </div>
            <details v-if="msg.trace" class="turn-meta">
              <summary><Activity />上下文与记忆追踪（调用模型 {{ msg.trace.model_calls }} 次 · {{ msg.trace.tokens.toLocaleString() }} / {{ budgetLimit(msg.trace).toLocaleString() }} 字节）</summary>
              <div class="meta-body">
                <div class="budget-row">
                  <span>输入预算上界</span>
                  <div class="budget-bar">
                    <div class="budget-fill" :style="{ width: budgetPct(msg.trace) + '%' }"></div>
                  </div>
                  <strong>{{ budgetPct(msg.trace) }}%</strong>
                </div>
                <dl>
                  <dt>运行模式</dt>
                  <dd>{{ msg.trace.mode }}<template v-if="msg.trace.elapsed_ms != null"> · {{ msg.trace.elapsed_ms }} ms</template></dd>
                  <dt>执行动作</dt>
                  <dd>{{ msg.trace.action || '快速路径' }}<template v-if="msg.trace.hyde"> · 已触发 HyDE</template></dd>
                  <dt>查询改写</dt>
                  <dd>{{ msg.trace.rewritten || '—' }}</dd>
                  <dt>模型调用</dt>
                  <dd>
                    {{ msg.trace.model_calls }} 次
                    <template v-if="msg.trace.usage && msg.trace.usage.total_tokens > 0">
                      （真实 Token：输入 {{ msg.trace.usage.prompt_tokens }} / 输出 {{ msg.trace.usage.completion_tokens }} / 合计 {{ msg.trace.usage.total_tokens }}）
                    </template>
                  </dd>
                  <dt>窗口 / 游标</dt>
                  <dd>最近 {{ msg.trace.window }} 条消息 · 摘要游标 {{ msg.trace.cursor }}</dd>
                  <dt>召回字段</dt>
                  <dd>{{ msg.trace.fields.length ? msg.trace.fields.join('、') : '—' }}</dd>
                  <dt>召回规则</dt>
                  <dd>{{ msg.trace.rules.length ? msg.trace.rules.join('；') : '—' }}</dd>
                  <dt>增量摘要</dt>
                  <dd>{{ msg.trace.summary || '（尚未触发摘要压缩）' }}</dd>
                </dl>
              </div>
            </details>
          </div>
        </article>

        <p v-if="s.busy" class="status-hint">正在理解与查询…</p>
        <div class="confirm-bar" v-else-if="s.pending">
          <span>检测到金额条件冲突，请确认是否替换原条件：</span>
          <button class="primary" @click="send('确认替换')">确认替换</button>
          <button @click="send('取消修改')">取消修改</button>
        </div>
      </div>

      <div v-if="s.messages.length" class="quick-steps" aria-label="快捷示例">
        <button
          v-for="(step, index) in steps"
          :key="step"
          :aria-label="step"
          :disabled="locked"
          @click="send(step)"
        >
          <b>0{{ index + 1 }}</b>{{ step }}
        </button>
      </div>

      <div class="composer">
        <textarea
          v-model="s.draft"
          aria-label="输入问题"
          :disabled="locked"
          :placeholder="s.pending ? '请先点击确认替换或取消修改' : '输入合同查询、筛选、统计或导出需求…'"
          @keydown="keydown"
        ></textarea>
        <footer>
          <span>Enter 发送 · Shift + Enter 换行 · {{ s.turnCount }} 轮历史已持久化</span>
          <button class="primary send-btn" aria-label="发送" :disabled="locked || !s.draft.trim()" @click="send()">
            <ArrowUp />
          </button>
        </footer>
      </div>
    </main>
  </div>
</template>
