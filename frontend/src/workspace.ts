import { computed, reactive, ref } from 'vue'

export interface Filters {
  years?: number[]
  exclude_years?: number[]
  terms?: string
  department?: string
  exclude_departments?: string[]
  min_cents?: number
  max_cents?: number
}

export interface Usage {
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

export interface Trace {
  request_id?: string
  model_calls: number
  mode: string
  tokens: number
  budget?: number
  usage?: Usage
  window: number
  cursor: number
  elapsed_ms?: number
  fields: string[]
  rules: string[]
  nodes: string[]
  summary: string
  rewritten?: string
  action?: string
  candidates?: string[]
  hyde?: boolean
}

export interface Answer {
  reply: string
  timestamp?: string
  status: 'ok' | 'pending' | 'error'
  filters: Filters
  result_id: string | null
  total: number
  amount_cents: number
  download: string | null
  answer?: {
    kind: string
    metric?: string
    scope?: string
    group_by?: string
    current_result?: number
    database?: number
    total?: number
    result_id?: string
  } | null
  trace: Trace
}

export interface ChatMessage {
  text: string
  user?: boolean
  error?: boolean
  url?: string
  timestamp?: string
  trace?: Trace
}

export interface SessionSummary {
  sid: string
  title: string
  updated_at?: string
  turn_count: number
  filters: Filters
  total: number
}

export interface SessionDetail {
  sid: string
  title: string
  created_at?: string
  updated_at?: string
  state: {
    filters?: Filters
    pending?: Filters | null
    summary?: string
    cursor?: number
    result_id?: string | null
    total?: number
    amount_cents?: number
  }
  messages: {
    v: number
    question: string
    reply: string
    created_at?: string
  }[]
}

export interface Session {
  sid: string
  title: string
  draft: string
  busy: boolean
  pending: boolean
  loaded: boolean
  turnCount: number
  filters: Filters
  resultId: string | null
  total: number
  amountCents: number
  summary: string
  cursor: number
  messages: ChatMessage[]
  trace?: Trace
}

export const steps = [
  '查询2025年的合同',
  '只看30天账期',
  '金额超过10万元',
  '只要销售部',
]

export const money = (n: number) =>
  (n / 100).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

export function labels(f: Filters = {}): string[] {
  return [
    f.years?.length ? f.years.map(y => `${y} 年`).join('、') : '',
    f.exclude_years?.length ? `排除 ${f.exclude_years.map(y => `${y} 年`).join('、')}` : '',
    f.terms || '',
    f.department || '',
    f.exclude_departments?.length ? `排除 ${f.exclude_departments.join('、')}` : '',
    f.min_cents != null ? `金额 ≥ ¥${money(f.min_cents)}` : '',
    f.max_cents != null ? `金额 ≤ ¥${money(f.max_cents)}` : '',
  ].filter(Boolean)
}

export function formatTime(iso?: string): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const now = new Date()
  const sameDay =
    date.getFullYear() === now.getFullYear() &&
    date.getMonth() === now.getMonth() &&
    date.getDate() === now.getDate()
  const hh = String(date.getHours()).padStart(2, '0')
  const mm = String(date.getMinutes()).padStart(2, '0')
  const ss = String(date.getSeconds()).padStart(2, '0')
  if (sameDay) return `${hh}:${mm}:${ss}`
  const mon = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${mon}-${day} ${hh}:${mm}`
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { signal: AbortSignal.timeout(90000), ...init })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json()
}

const empty = (sid: string, title = '新会话'): Session => ({
  sid,
  title,
  draft: '',
  busy: false,
  pending: false,
  loaded: false,
  turnCount: 0,
  filters: {},
  resultId: null,
  total: 0,
  amountCents: 0,
  summary: '',
  cursor: 0,
  messages: [],
})

function applyDetail(s: Session, detail: SessionDetail) {
  const st = detail.state || {}
  s.title = detail.title || s.title
  s.filters = st.filters || {}
  s.pending = Boolean(st.pending)
  s.resultId = st.result_id ?? null
  s.total = st.total ?? 0
  s.amountCents = st.amount_cents ?? 0
  s.summary = st.summary || ''
  s.cursor = st.cursor ?? 0
  s.messages = detail.messages.flatMap(m => [
    { user: true, text: m.question, timestamp: m.created_at },
    { text: m.reply, timestamp: m.created_at },
  ])
  s.turnCount = detail.messages.length
  s.loaded = true
}

export function useWorkspace() {
  const sessions = ref<Session[]>([])
  const selected = ref('')
  const creating = ref(false)
  const loadingSession = ref(false)
  const failure = ref('')
  const placeholder = reactive(empty(''))
  const current = computed(() => sessions.value.find(item => item.sid === selected.value) ?? placeholder)

  async function selectSession(sid: string) {
    if (!sid) return
    selected.value = sid
    const target = sessions.value.find(item => item.sid === sid)
    if (!target || target.loaded) return
    loadingSession.value = true
    failure.value = ''
    try {
      const detail = await request<SessionDetail>(`/api/sessions/${encodeURIComponent(sid)}`)
      applyDetail(target, detail)
    } catch {
      failure.value = '无法加载历史会话记录，请检查服务连接。'
    } finally {
      loadingSession.value = false
    }
  }

  async function create() {
    if (creating.value) return
    creating.value = true
    failure.value = ''
    try {
      const { sid } = await request<{ sid: string }>('/api/sessions', { method: 'POST' })
      const item = reactive(empty(sid, '新会话'))
      item.loaded = true
      sessions.value.unshift(item)
      selected.value = sid
    } catch {
      failure.value = '无法新建会话，请检查服务连接。'
    } finally {
      creating.value = false
    }
  }

  async function init() {
    creating.value = true
    failure.value = ''
    try {
      const data = await request<{ sessions: SessionSummary[] }>('/api/sessions')
      const list = Array.isArray(data.sessions) ? data.sessions : []
      if (!list.length) {
        creating.value = false
        await create()
        return
      }
      sessions.value = list.map(item => {
        const s = reactive(empty(item.sid, item.title || '新会话'))
        s.turnCount = item.turn_count || 0
        s.filters = item.filters || {}
        s.total = item.total || 0
        return s
      })
      creating.value = false
      if (!selected.value) await selectSession(list[0].sid)
    } catch {
      creating.value = false
      await create()
    }
  }

  async function send(input?: string) {
    const s = current.value
    const text = (input ?? s.draft).trim()
    if (!s.sid || !text || s.busy) return
    if (input === undefined) s.draft = ''
    if (!s.messages.length) s.title = text.slice(0, 24)
    const nowIso = new Date().toISOString()
    s.busy = true
    s.messages.push({ user: true, text, timestamp: nowIso })
    try {
      const a = await request<Answer>('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sid: s.sid, text }),
      })
      const msgTime = a.timestamp || new Date().toISOString()
      s.trace = a.trace
      s.summary = a.trace.summary || ''
      s.cursor = a.trace.cursor ?? 0
      if (a.status !== 'error') {
        s.pending = a.status === 'pending'
        s.filters = a.filters || {}
        s.resultId = a.result_id ?? null
        s.total = a.total ?? 0
        s.amountCents = a.amount_cents ?? 0
        s.turnCount += 1
        // Sync user bubble timestamp with persisted server timestamp when available
        const lastUser = s.messages[s.messages.length - 1]
        if (lastUser?.user && a.timestamp) lastUser.timestamp = a.timestamp
      }
      const link = a.download && new URL(a.download, location.origin)
      const url = link && link.origin === location.origin ? link.href : undefined
      s.messages.push({
        text: a.reply,
        error: a.status === 'error',
        url,
        timestamp: msgTime,
        trace: a.trace,
      })
      if (a.status !== 'ok') return
      if (url && current.value === s) {
        try {
          const file = await fetch(url, { signal: AbortSignal.timeout(90000) })
          if (!file.ok) throw new Error('Download failed')
          const disposition = file.headers.get('content-disposition') ?? ''
          const anchor = document.createElement('a')
          anchor.download =
            disposition.match(/filename="?([^";]+)/i)?.[1] ||
            (/csv/i.test(text + url + file.headers.get('content-type')) ? '合同.csv' : '合同.xlsx')
          anchor.href = URL.createObjectURL(await file.blob())
          anchor.click()
          setTimeout(() => URL.revokeObjectURL(anchor.href), 60000)
        } catch {
          s.messages.push({
            text: '自动下载失败，请点击上方下载链接重试。',
            error: true,
            timestamp: new Date().toISOString(),
          })
        }
      }
    } catch {
      s.messages.push({
        text: '请求失败，请检查连接后重试。',
        error: true,
        timestamp: new Date().toISOString(),
      })
      if (!s.draft && input === undefined) s.draft = text
    } finally {
      s.busy = false
    }
  }

  return {
    sessions,
    selected,
    creating,
    loadingSession,
    failure,
    current,
    init,
    create,
    selectSession,
    send,
  }
}
