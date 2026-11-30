'use client'

import { useState, useEffect, useCallback } from 'react'
import { useAuth } from '@/lib/auth'
import { knowledgeApi } from '@/lib/api'
import type { KnowledgeDoc } from '@/lib/types'
import { Plus, Trash2, Upload, Database, Search, Pencil, RefreshCw } from 'lucide-react'

const DOC_TYPES = [
  { value: 'regulation', label: '规章制度' },
  { value: 'program', label: '培养方案' },
  { value: 'notice', label: '通知公告' },
  { value: 'faq', label: '常见问题' },
]

const STATUS_STYLE: Record<string, { text: string; className: string }> = {
  ready: { text: '已索引', className: 'bg-green-50 text-green-700' },
  pending: { text: '待索引', className: 'bg-yellow-50 text-yellow-700' },
  indexing: { text: '索引中', className: 'bg-blue-50 text-blue-700' },
  failed: { text: '索引失败', className: 'bg-red-50 text-red-700' },
}

export default function AdminPage() {
  const { canManage } = useAuth()
  const [docs, setDocs] = useState<KnowledgeDoc[]>([])
  const [search, setSearch] = useState('')
  const [showForm, setShowForm] = useState(false)
  const [title, setTitle] = useState('')
  const [content, setContent] = useState('')
  const [docType, setDocType] = useState('regulation')
  const [gradeYears, setGradeYears] = useState('all')
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const [dragOver, setDragOver] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')
  const [editContent, setEditContent] = useState('')

  // 支持的文件类型
  const ACCEPTED_TYPES = '.pdf,.docx,.md,.markdown,.txt,.text,.csv'

  const loadDocs = useCallback(async () => {
    try {
      const list = await knowledgeApi.list()
      setDocs(list)
    } catch {}
  }, [])

  useEffect(() => { loadDocs() }, [loadDocs])

  const handleCreate = async () => {
    if (!title || !content) return
    setLoading(true)
    try {
      await knowledgeApi.create(title, content, docType, gradeYears)
      setShowForm(false)
      setTitle('')
      setContent('')
      setMessage('添加成功')
      loadDocs()
    } catch (err: any) {
      setMessage(err.message)
    } finally {
      setLoading(false)
    }
  }

  const handleReindex = async (id: string) => {
    try {
      const result = await knowledgeApi.reindex(id)
      setMessage(result.message)
      loadDocs()
    } catch (err: any) {
      setMessage(err.message)
    }
  }

  const handleDelete = async (id: string) => {
    if (!confirm('确定要删除这条知识吗？')) return
    try {
      await knowledgeApi.delete(id)
      setMessage('删除成功')
      loadDocs()
    } catch (err: any) {
      setMessage(err.message)
    }
  }

  const handleEdit = (doc: KnowledgeDoc) => {
    setEditingId(doc.id)
    setEditTitle(doc.title)
    setEditContent('') // 需要从详情接口获取完整内容
    // 先获取完整文档内容
    knowledgeApi.list().then(() => {
      // 用 GET /{id} 获取完整内容
      fetch(`/api/v1/admin/knowledge/${doc.id}`, {
        headers: {
          'Authorization': `Bearer ${localStorage.getItem('access_token')}`,
        },
      })
        .then(res => res.json())
        .then(data => {
          setEditContent(data.content_preview || '')
        })
        .catch(() => setEditContent(doc.content_preview))
    })
  }

  const handleUpdate = async () => {
    if (!editingId || !editTitle || !editContent) return
    setLoading(true)
    try {
      await knowledgeApi.update(editingId, editTitle, editContent)
      setMessage('更新成功')
      setEditingId(null)
      loadDocs()
    } catch (err: any) {
      setMessage(err.message)
    } finally {
      setLoading(false)
    }
  }

  const handleImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setLoading(true)
    try {
      const result = await knowledgeApi.import(file)
      setMessage(result.message || '导入成功')
      loadDocs()
    } catch (err: any) {
      setMessage(err.message)
    } finally {
      setLoading(false)
      e.target.value = ''
    }
  }

  // 拖拽上传处理
  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault()
    setDragOver(true)
  }

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault()
    setDragOver(false)
  }

  const handleDrop = async (e: React.DragEvent) => {
    e.preventDefault()
    setDragOver(false)
    const file = e.dataTransfer.files?.[0]
    if (file) await uploadFile(file)
  }

  const handleFileSelect = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) {
      await uploadFile(file)
      e.target.value = ''
    }
  }

  const uploadFile = async (file: File) => {
    // 校验文件类型
    const ext = '.' + file.name.split('.').pop()?.toLowerCase()
    const supported = ACCEPTED_TYPES.split(',')
    if (!supported.includes(ext)) {
      setMessage(`不支持的文件格式: ${ext}。支持: PDF, Word, Markdown, TXT`)
      return
    }
    // 校验大小 (10MB)
    if (file.size > 10 * 1024 * 1024) {
      setMessage(`文件过大 (${(file.size / 1024 / 1024).toFixed(1)}MB)，最大 10MB`)
      return
    }

    setUploading(true)
    setMessage('')
    try {
      const result = await knowledgeApi.upload(file, docType, gradeYears)
      const hint = result.doc?.status === 'pending' ? '，后台索引中' : ''
      setMessage(`✅ ${result.message}: "${result.doc.title}" (${result.doc.chunk_count} 个分块${hint})`)
      loadDocs()
    } catch (err: any) {
      setMessage(`❌ ${err.message}`)
    } finally {
      setUploading(false)
    }
  }

  if (!canManage) {
    return (
      <div className="flex items-center justify-center h-full text-gray-400">
        <p>仅管理员或教务人员可访问此页面</p>
      </div>
    )
  }

  const filteredDocs = search
    ? docs.filter((d) => d.title.toLowerCase().includes(search.toLowerCase()))
    : docs

  return (
    <div className="max-w-6xl mx-auto p-8">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-2xl font-bold text-gray-800 flex items-center gap-2">
            <Database size={24} /> 教务资料管理
          </h2>
          <p className="text-sm text-gray-500 mt-1">管理规章、培养方案与通知（共 {docs.length} 条）</p>
        </div>
        <div className="flex gap-3">
          <label className="flex items-center gap-2 px-4 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 cursor-pointer transition text-sm">
            <Upload size={16} />
            批量导入
            <input type="file" accept=".json" onChange={handleImport} className="hidden" />
          </label>
          <button onClick={() => setShowForm(!showForm)}
            className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition text-sm">
            <Plus size={16} />
            添加文档
          </button>
        </div>
      </div>

      {message && (
        <div className="mb-4 p-3 bg-blue-50 text-blue-700 rounded-lg text-sm">{message}</div>
      )}

      {/* 添加表单 */}
      {showForm && (
        <div className="mb-6 bg-white rounded-xl border border-gray-200 p-6">
          <h3 className="font-medium text-gray-800 mb-4">添加教务资料</h3>
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">标题（文件或规章名称）</label>
              <input value={title} onChange={(e) => setTitle(e.target.value)}
                className="w-full px-4 py-2 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-blue-500 text-sm"
                placeholder="如: 本科生学籍管理规定" />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">资料类型</label>
                <select value={docType} onChange={(e) => setDocType(e.target.value)}
                  className="w-full px-4 py-2 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-blue-500 text-sm">
                  {DOC_TYPES.map((t) => (
                    <option key={t.value} value={t.value}>{t.label}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">适用年级</label>
                <input value={gradeYears} onChange={(e) => setGradeYears(e.target.value)}
                  className="w-full px-4 py-2 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-blue-500 text-sm"
                  placeholder="all 或 2023,2024" />
              </div>
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">内容（条文正文）</label>
              <textarea value={content} onChange={(e) => setContent(e.target.value)} rows={6}
                className="w-full px-4 py-2 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-blue-500 text-sm"
                placeholder="建议按「第一条 …… 第二条 ……」逐条录入，便于引用到具体条款" />
            </div>
            <div className="flex gap-3">
              <button onClick={handleCreate} disabled={loading || !title || !content}
                className="px-6 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:bg-blue-300 transition text-sm">
                {loading ? '添加中...' : '确认添加'}
              </button>
              <button onClick={() => setShowForm(false)}
                className="px-6 py-2 border border-gray-300 text-gray-700 rounded-lg hover:bg-gray-50 transition text-sm">
                取消
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 编辑表单 */}
      {editingId && (
        <div className="mb-6 bg-white rounded-xl border-2 border-orange-300 p-6">
          <h3 className="font-medium text-gray-800 mb-4">✏️ 编辑文档</h3>
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">标题</label>
              <input value={editTitle} onChange={(e) => setEditTitle(e.target.value)}
                className="w-full px-4 py-2 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-orange-500 text-sm" />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">内容</label>
              <textarea value={editContent} onChange={(e) => setEditContent(e.target.value)} rows={8}
                className="w-full px-4 py-2 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-orange-500 text-sm" />
            </div>
            <div className="flex gap-3">
              <button onClick={handleUpdate} disabled={loading || !editTitle || !editContent}
                className="px-6 py-2 bg-orange-600 text-white rounded-lg hover:bg-orange-700 disabled:bg-orange-300 transition text-sm">
                {loading ? '更新中...' : '确认修改'}
              </button>
              <button onClick={() => setEditingId(null)}
                className="px-6 py-2 border border-gray-300 text-gray-700 rounded-lg hover:bg-gray-50 transition text-sm">
                取消
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 上传分类：上传的文件按这里的类型/年级打标，供检索时过滤 */}
      <div className="mb-3 flex items-center gap-3 text-sm">
        <span className="text-gray-500">上传分类</span>
        <select value={docType} onChange={(e) => setDocType(e.target.value)}
          className="px-3 py-1.5 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-blue-500">
          {DOC_TYPES.map((t) => (
            <option key={t.value} value={t.value}>{t.label}</option>
          ))}
        </select>
        <input value={gradeYears} onChange={(e) => setGradeYears(e.target.value)}
          className="px-3 py-1.5 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-blue-500 w-40"
          placeholder="适用年级 all" />
      </div>

      {/* 文件上传区域 */}
      <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={`mb-6 border-2 border-dashed rounded-xl p-8 text-center transition cursor-pointer ${
          dragOver
            ? 'border-blue-500 bg-blue-50'
            : 'border-gray-300 hover:border-gray-400 bg-gray-50/50'
        }`}
        onClick={() => document.getElementById('file-upload-input')?.click()}
      >
        <input
          id="file-upload-input"
          type="file"
          accept={ACCEPTED_TYPES}
          onChange={handleFileSelect}
          className="hidden"
        />
        {uploading ? (
          <div className="flex flex-col items-center gap-2">
            <div className="w-8 h-8 border-2 border-blue-600 border-t-transparent rounded-full animate-spin" />
            <p className="text-sm text-gray-600">正在解析文件并建立索引...</p>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-2">
            <div className="w-12 h-12 bg-blue-100 rounded-full flex items-center justify-center">
              <Upload size={24} className="text-blue-600" />
            </div>
            <p className="text-sm font-medium text-gray-700">
              拖拽文件到这里上传，或点击选择文件
            </p>
            <p className="text-xs text-gray-400">
              支持 PDF / Word (.docx) / Markdown / TXT，最大 10MB
            </p>
          </div>
        )}
      </div>

      {/* 搜索 */}
      <div className="mb-4 relative">
        <Search size={18} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
        <input
          value={search} onChange={(e) => setSearch(e.target.value)}
          placeholder="搜索教务资料..."
          className="w-full pl-10 pr-4 py-2.5 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-blue-500 text-sm"
        />
      </div>

      {/* 文档列表 */}
      <div className="space-y-3">
        {filteredDocs.map((doc) => (
          <div key={doc.id} className="bg-white rounded-xl border border-gray-200 p-5 hover:border-gray-300 transition">
            <div className="flex items-start justify-between">
              <div className="flex-1 min-w-0">
                <h4 className="font-medium text-gray-800">{doc.title}</h4>
                <p className="text-sm text-gray-500 mt-1 line-clamp-2">{doc.content_preview}</p>
                <div className="flex items-center gap-4 mt-2 text-xs text-gray-400">
                  <span className="px-2 py-0.5 bg-gray-100 text-gray-600 rounded">
                    {DOC_TYPES.find((t) => t.value === doc.doc_type)?.label || doc.doc_type}
                  </span>
                  <span>分块数: {doc.chunk_count}</span>
                  <span>年级: {doc.grade_years}</span>
                  <span>来源: {doc.file_type}</span>
                  <span>时间: {new Date(doc.created_at).toLocaleDateString('zh-CN')}</span>
                  {(() => {
                    const s = STATUS_STYLE[doc.status] || { text: doc.status, className: 'bg-gray-100 text-gray-600' }
                    return <span className={`px-2 py-0.5 rounded ${s.className}`}>{s.text}</span>
                  })()}
                </div>
                {doc.status === 'failed' && doc.error_msg && (
                  <p className="text-xs text-red-500 mt-1">失败原因: {doc.error_msg}</p>
                )}
              </div>
              <div className="flex items-center gap-1">
                <button onClick={() => handleReindex(doc.id)}
                  title="重建索引"
                  className="p-2 text-gray-400 hover:text-blue-500 hover:bg-blue-50 rounded-lg transition flex-shrink-0">
                  <RefreshCw size={16} />
                </button>
                <button onClick={() => handleEdit(doc)}
                  className="p-2 text-gray-400 hover:text-orange-500 hover:bg-orange-50 rounded-lg transition flex-shrink-0">
                  <Pencil size={16} />
                </button>
                <button onClick={() => handleDelete(doc.id)}
                  className="p-2 text-gray-400 hover:text-red-500 hover:bg-red-50 rounded-lg transition flex-shrink-0">
                  <Trash2 size={16} />
                </button>
              </div>
            </div>
          </div>
        ))}
        {filteredDocs.length === 0 && (
          <div className="text-center py-12 text-gray-400">
            <Database size={48} className="mx-auto mb-3 opacity-30" />
            <p>{search ? '没有匹配的文档' : '知识库为空，点击"添加文档"开始'}</p>
          </div>
        )}
      </div>
    </div>
  )
}
