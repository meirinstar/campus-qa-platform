/**
 * API 请求封装
 */
const API_BASE = '/api/v1'

function getToken(): string | null {
  if (typeof window === 'undefined') return null
  return localStorage.getItem('access_token')
}

async function request<T>(
  endpoint: string,
  options: RequestInit = {},
): Promise<T> {
  const token = getToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string> || {}),
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  const res = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    headers,
  })

  if (res.status === 401) {
    const err = await res.json().catch(() => ({ detail: '' }))
    const detail = (err && err.detail) || '用户名或密码错误'

    // 认证类接口返回 401 是「这次登录失败」，不是「登录态过期」：
    // 若照样 window.location.href 跳转，整页刷新会把错误提示冲掉，
    // 表现就是「点登录闪一下又回到登录页」，看不出任何原因。
    if (endpoint.startsWith('/auth/')) {
      throw new Error(detail)
    }

    localStorage.removeItem('access_token')
    localStorage.removeItem('refresh_token')
    if (typeof window !== 'undefined' && !window.location.pathname.startsWith('/login')) {
      window.location.href = '/login'
    }
    throw new Error(detail || '登录已过期，请重新登录')
  }

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: '请求失败' }))
    throw new Error(err.detail || '请求失败')
  }

  return res.json()
}

// --- 认证 ---
export const authApi = {
  register: (username: string, password: string) =>
    request('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),

  login: (username: string, password: string) =>
    request<{ access_token: string; refresh_token: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),

  changePassword: (old_password: string, new_password: string) =>
    request('/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({ old_password, new_password }),
    }),
}

// --- 会话 ---
export const sessionApi = {
  create: (title?: string) =>
    request<import('./types').Session>('/sessions', {
      method: 'POST',
      body: JSON.stringify({ title: title || '新会话' }),
    }),

  list: () =>
    request<import('./types').Session[]>('/sessions'),

  getMessages: (sessionId: string) =>
    request<import('./types').Message[]>(`/sessions/${sessionId}/messages`),

  delete: (sessionId: string) =>
    request(`/sessions/${sessionId}`, { method: 'DELETE' }),

  rename: (sessionId: string, title: string) =>
    request(`/sessions/${sessionId}`, {
      method: 'PATCH',
      body: JSON.stringify({ title }),
    }),
}

// --- 聊天 ---
export function chatStream(
  sessionId: string,
  question: string,
  onToken: (text: string) => void,
  onCitation: (citations: any[]) => void,
  onDone: () => void,
  onError: (err: Error) => void,
  handlers?: {
    /** 丢弃已输出正文（引用校验失败时后端会下发 reset） */
    onReset?: () => void
    /** 提示信息：未标注出处、生成失败等 */
    onNotice?: (message: string, level: string) => void
  },
): AbortController {
  const controller = new AbortController()
  const token = getToken()

  fetch(`${API_BASE}/chat/${sessionId}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ question }),
    signal: controller.signal,
  })
    .then(async (res) => {
      if (!res.ok) throw new Error('请求失败')
      const reader = res.body?.getReader()
      if (!reader) return
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              const data = JSON.parse(line.slice(6))
              if (data.type === 'token') onToken(data.content)
              else if (data.type === 'citation') onCitation(data.data)
              else if (data.type === 'reset') handlers?.onReset?.()
              else if (data.type === 'notice') handlers?.onNotice?.(data.message || '', data.level || 'info')
              else if (data.type === 'done') { onDone(); return }  // done 后不再继续
            } catch {}
          }
        }
      }
      onDone()
    })
    .catch((err) => {
      if (err.name !== 'AbortError') onError(err)
    })

  return controller
}

// --- 知识库 ---
export const knowledgeApi = {
  list: () =>
    request<import('./types').KnowledgeDoc[]>('/admin/knowledge'),

  create: (title: string, content: string, docType = 'regulation', gradeYears = 'all') =>
    request('/admin/knowledge', {
      method: 'POST',
      body: JSON.stringify({ title, content, doc_type: docType, grade_years: gradeYears }),
    }),

  update: (
    id: string,
    title: string,
    content: string,
    docType?: string,
    gradeYears?: string,
  ) =>
    request(`/admin/knowledge/${id}`, {
      method: 'PUT',
      body: JSON.stringify({
        title,
        content,
        ...(docType ? { doc_type: docType } : {}),
        ...(gradeYears ? { grade_years: gradeYears } : {}),
      }),
    }),

  delete: (id: string) =>
    request(`/admin/knowledge/${id}`, { method: 'DELETE' }),

  /** 重建索引（索引失败后的重试入口） */
  reindex: (id: string) =>
    request<{ message: string; status: string; chunk_count?: number }>(
      `/admin/knowledge/${id}/reindex`,
      { method: 'POST' },
    ),

  import: async (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    const token = getToken()
    const res = await fetch(`${API_BASE}/admin/knowledge/import`, {
      method: 'POST',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      body: formData,
    })
    return res.json()
  },

  upload: async (file: File, docType = 'regulation', gradeYears = 'all') => {
    const formData = new FormData()
    formData.append('file', file)
    formData.append('doc_type', docType)
    formData.append('grade_years', gradeYears)
    const token = getToken()
    const res = await fetch(`${API_BASE}/admin/knowledge/upload`, {
      method: 'POST',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      body: formData,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: '上传失败' }))
      throw new Error(err.detail || '上传失败')
    }
    return res.json()
  },

  getFormats: () =>
    request<{
      formats: { extension: string; description: string }[]
      doc_types: { value: string; label: string }[]
    }>('/admin/knowledge/formats'),
}

// --- 用户与角色（仅管理员） ---
export const userApi = {
  list: () => request<import('./types').UserItem[]>('/admin/users'),

  setRole: (id: string, role: string) =>
    request<import('./types').UserItem>(`/admin/users/${id}/role`, {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    }),
}

// --- 我的学业 ---
export const studentApi = {
  getProfile: () =>
    request<import('./types').StudentProfile>('/students/me/profile'),

  bindProfile: (student_no: string, major: string, grade_year: string) =>
    request<import('./types').StudentProfile>('/students/me/profile', {
      method: 'PUT',
      body: JSON.stringify({ student_no, major, grade_year }),
    }),

  listCourses: () =>
    request<import('./types').CourseItem[]>('/students/me/courses'),

  getCredits: () =>
    request<import('./types').CreditSummary>('/students/me/credits'),
}
