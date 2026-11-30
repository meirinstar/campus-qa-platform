/** 用户信息 */
export interface User {
  id: string
  username: string
  /** admin / teacher / student */
  role: 'admin' | 'teacher' | 'student'
  role_label?: string
  is_admin: boolean
}

/** 用户（管理页列表） */
export interface UserItem {
  id: string
  username: string
  role: string
  role_label: string
  is_admin: boolean
  created_at: string
}

/** 会话 */
export interface Session {
  id: string
  title: string
  created_at: string
  updated_at: string
  message_count: number
}

/** 消息 */
export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations: Citation[]
  created_at: string
  /** 客户端提示（如"本条未标注出处"），不回写数据库 */
  notice?: string
}

/** 引用片段 */
export interface Citation {
  index?: number
  doc_id: string
  chunk_id: string
  title?: string
  clause_no?: string
  page?: number | null
  snippet: string
  score: number
}

/** 知识库文档 */
export interface KnowledgeDoc {
  id: string
  title: string
  content_preview: string
  chunk_count: number
  file_type: string
  doc_type: string
  grade_years: string
  /** pending / indexing / ready / failed */
  status: string
  error_msg?: string | null
  created_at: string
}
