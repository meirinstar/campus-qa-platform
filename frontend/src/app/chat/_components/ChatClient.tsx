'use client'

import { useState, useEffect, useRef, useCallback } from 'react'
import { useRouter } from 'next/navigation'
import { Plus, Trash2, Send, Loader2, Bot, User } from 'lucide-react'
import { sessionApi, chatStream } from '@/lib/api'
import type { Session, Message, Citation } from '@/lib/types'

interface ChatClientProps {
  /** 初始要选中的会话 ID（从 URL 参数传入，可选） */
  initialSessionId?: string
}

export default function ChatClient({ initialSessionId }: ChatClientProps) {
  const [sessions, setSessions] = useState<Session[]>([])
  const [activeSession, setActiveSession] = useState<string | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [streamText, setStreamText] = useState('')
  const [streamCitations, setStreamCitations] = useState<Citation[]>([])
  const [streamNotice, setStreamNotice] = useState('')
  const router = useRouter()
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const doneGuard = useRef(false)
  const streamCache = useRef({ text: '', citations: [] as Citation[] })
  const noticeRef = useRef('')

  // 加载会话列表
  const loadSessions = useCallback(async () => {
    try {
      const list = await sessionApi.list()
      setSessions(list)
      return list
    } catch {
      return []
    }
  }, [])

  // 加载指定会话的消息
  const loadSessionMessages = useCallback(async (sessionId: string) => {
    try {
      const msgs = await sessionApi.getMessages(sessionId)
      setMessages(msgs)
    } catch {
      setMessages([])
    }
  }, [])

  // 初始化：加载会话列表 → 如果有 initialSessionId 则自动选中
  useEffect(() => {
    const init = async () => {
      const list = await loadSessions()
      if (initialSessionId) {
        // 检查该会话是否存在于列表中
        const exists = list.some((s) => s.id === initialSessionId)
        if (exists) {
          setActiveSession(initialSessionId)
          await loadSessionMessages(initialSessionId)
        }
      }
    }
    init()
  }, [initialSessionId, loadSessions, loadSessionMessages])

  // 滚动到底部
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, streamText])

  // 创建新会话
  const handleNewSession = async () => {
    try {
      const session = await sessionApi.create()
      setSessions((prev) => [session, ...prev])
      setActiveSession(session.id)
      setMessages([])
      // 更新 URL 到不带 ID 的聊天页
      router.replace('/chat')
    } catch {}
  }

  // 选择会话
  const handleSelectSession = async (sessionId: string) => {
    setActiveSession(sessionId)
    await loadSessionMessages(sessionId)
    // 更新 URL 以反映当前会话
    router.replace(`/chat/${sessionId}`)
  }

  // 删除会话
  const handleDeleteSession = async (e: React.MouseEvent, sessionId: string) => {
    e.stopPropagation()
    try {
      await sessionApi.delete(sessionId)
      setSessions((prev) => prev.filter((s) => s.id !== sessionId))
      if (activeSession === sessionId) {
        setActiveSession(null)
        setMessages([])
        router.replace('/chat')
      }
    } catch {}
  }

  // 发送问题
  const handleSend = async () => {
    if (!input.trim() || streaming) return

    let sessionId = activeSession
    if (!sessionId) {
      const session = await sessionApi.create()
      setSessions((prev) => [session, ...prev])
      sessionId = session.id
      setActiveSession(session.id)
      router.replace(`/chat/${session.id}`)
    }

    const userMsg: Message = {
      id: Date.now().toString(),
      role: 'user',
      content: input,
      citations: [],
      created_at: new Date().toISOString(),
    }
    setMessages((prev) => [...prev, userMsg])
    setInput('')
    setStreaming(true)
    setStreamText('')
    setStreamCitations([])
    setStreamNotice('')
    doneGuard.current = false
    streamCache.current = { text: '', citations: [] }
    noticeRef.current = ''

    chatStream(
      sessionId,
      userMsg.content,
      (token) => {
        streamCache.current.text += token
        setStreamText(streamCache.current.text)
      },
      (citations) => {
        streamCache.current.citations = citations
        setStreamCitations(citations)
      },
      () => {
        if (doneGuard.current) return
        doneGuard.current = true
        const finalText = streamCache.current.text
        const finalCitations = streamCache.current.citations
        const assistantMsg: Message = {
          id: (Date.now() + 1).toString(),
          role: 'assistant',
          content: finalText,
          citations: finalCitations,
          created_at: new Date().toISOString(),
          notice: noticeRef.current || undefined,
        }
        setMessages((prev) => [...prev, assistantMsg])
        setStreamText('')
        setStreamCitations([])
        setStreamNotice('')
        noticeRef.current = ''
        setStreaming(false)
        loadSessions()
      },
      () => {
        setStreaming(false)
        setStreamText('')
        setStreamNotice('')
      },
      {
        onReset: () => {
          // 后端判定引用非法：丢弃已输出正文，等待拒答文案
          streamCache.current.text = ''
          streamCache.current.citations = []
          setStreamText('')
          setStreamCitations([])
        },
        onNotice: (message) => {
          noticeRef.current = message
          setStreamNotice(message)
        },
      },
    )
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  return (
    <div className="flex h-full">
      {/* 会话列表 */}
      <div className="w-72 border-r border-gray-200 bg-white flex flex-col">
        <div className="p-4 border-b border-gray-100">
          <button
            onClick={handleNewSession}
            className="w-full flex items-center justify-center gap-2 px-4 py-2.5 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition text-sm font-medium"
          >
            <Plus size={16} /> 新会话
          </button>
        </div>
        <div className="flex-1 overflow-y-auto">
          {sessions.map((session) => (
            <div
              key={session.id}
              onClick={() => handleSelectSession(session.id)}
              className={`group flex items-center justify-between px-4 py-3 cursor-pointer transition border-l-2 ${
                activeSession === session.id
                  ? 'border-l-blue-600 bg-blue-50'
                  : 'border-l-transparent hover:bg-gray-50'
              }`}
            >
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-gray-700 truncate">{session.title}</p>
                <p className="text-xs text-gray-400 mt-0.5">{session.message_count} 条消息</p>
              </div>
              <button
                onClick={(e) => handleDeleteSession(e, session.id)}
                className="opacity-0 group-hover:opacity-100 p-1 text-gray-400 hover:text-red-500 transition"
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* 聊天区 */}
      <div className="flex-1 flex flex-col bg-white">
        {activeSession ? (
          <>
            <div className="flex-1 overflow-y-auto p-6 space-y-4">
              {messages.length === 0 && (
                <div className="text-center text-gray-400 mt-20">
                  <Bot size={48} className="mx-auto mb-4 opacity-50" />
                  <p className="text-lg">你好！我是教务咨询助手</p>
                  <p className="text-sm mt-2">可以问我学籍、选课、考试、毕业相关的规定，比如：</p>
                  <div className="flex flex-wrap justify-center gap-2 mt-3">
                    {['重修怎么报名？', '一学期最多能选多少学分？', '转专业需要什么条件？'].map((q) => (
                      <button key={q} onClick={() => { setInput(q); handleSend() }}
                        className="px-3 py-1.5 bg-gray-100 text-gray-600 text-xs rounded-full hover:bg-gray-200 transition">
                        {q}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {messages.map((msg) => (
                <div key={msg.id} className={`flex gap-3 ${msg.role === 'user' ? 'justify-end' : ''}`}>
                  {msg.role === 'assistant' && (
                    <div className="w-8 h-8 bg-blue-100 rounded-full flex items-center justify-center flex-shrink-0">
                      <Bot size={16} className="text-blue-600" />
                    </div>
                  )}
                  <div className={`max-w-[75%] ${msg.role === 'user' ? 'bg-blue-600 text-white' : 'bg-gray-50 text-gray-800'} rounded-2xl px-4 py-3`}>
                    <div className="text-sm whitespace-pre-wrap prose">{msg.content}</div>
                    {msg.role === 'assistant' && (msg.citations?.length ?? 0) > 0 && (
                      <div className="mt-3 pt-2 border-t border-gray-200 space-y-1">
                        <p className="text-[11px] text-gray-400">依据</p>
                        {msg.citations.map((c, i) => (
                          <p key={`${c.chunk_id}-${i}`} className="text-[11px] text-gray-500 leading-relaxed">
                            [{c.index ?? i + 1}]《{c.title || '相关文档'}》{c.clause_no || ''}
                            {c.page ? `（第 ${c.page} 页）` : ''}
                          </p>
                        ))}
                      </div>
                    )}
                    {msg.role === 'assistant' && msg.notice && (
                      <p className="mt-2 text-[11px] text-amber-700">{msg.notice}</p>
                    )}
                  </div>
                  {msg.role === 'user' && (
                    <div className="w-8 h-8 bg-gray-600 rounded-full flex items-center justify-center flex-shrink-0">
                      <User size={16} className="text-white" />
                    </div>
                  )}
                </div>
              ))}

              {/* 流式回复 */}
              {streaming && streamText && (
                <div className="flex gap-3">
                  <div className="w-8 h-8 bg-blue-100 rounded-full flex items-center justify-center flex-shrink-0">
                    <Bot size={16} className="text-blue-600" />
                  </div>
                  <div className="max-w-[75%] bg-gray-50 text-gray-800 rounded-2xl px-4 py-3">
                    <div className="text-sm whitespace-pre-wrap prose">{streamText}</div>
                    {streamCitations.length > 0 && (
                      <div className="mt-3 pt-2 border-t border-gray-200 space-y-1">
                        <p className="text-[11px] text-gray-400">依据</p>
                        {streamCitations.map((c, i) => (
                          <p key={`${c.chunk_id}-${i}`} className="text-[11px] text-gray-500 leading-relaxed">
                            [{c.index ?? i + 1}]《{c.title || '相关文档'}》{c.clause_no || ''}
                            {c.page ? `（第 ${c.page} 页）` : ''}
                          </p>
                        ))}
                      </div>
                    )}
                    {streamNotice && <p className="mt-2 text-[11px] text-amber-700">{streamNotice}</p>}
                    <Loader2 size={14} className="animate-spin text-blue-500 mt-2" />
                  </div>
                </div>
              )}
              {streaming && !streamText && (
                <div className="flex gap-3">
                  <div className="w-8 h-8 bg-blue-100 rounded-full flex items-center justify-center">
                    <Bot size={16} className="text-blue-600" />
                  </div>
                  <div className="bg-gray-50 rounded-2xl px-4 py-3">
                    <Loader2 size={20} className="animate-spin text-blue-500" />
                  </div>
                </div>
              )}

              <div ref={messagesEndRef} />
            </div>

            {/* 输入框 */}
            <div className="p-4 border-t border-gray-200">
              <div className="flex gap-3 max-w-4xl mx-auto">
                <textarea
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={handleKeyDown}
                  placeholder="输入教务相关问题，例如：缓考怎么申请..."
                  rows={1}
                  className="flex-1 resize-none px-4 py-3 border border-gray-300 rounded-xl outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 text-sm"
                  disabled={streaming}
                />
                <button
                  onClick={handleSend}
                  disabled={!input.trim() || streaming}
                  className="px-5 py-3 bg-blue-600 text-white rounded-xl hover:bg-blue-700 disabled:bg-gray-300 transition flex items-center gap-2"
                >
                  <Send size={18} />
                </button>
              </div>
            </div>
          </>
        ) : (
          <div className="flex-1 flex items-center justify-center text-gray-400">
            <div className="text-center">
              <Bot size={64} className="mx-auto mb-4 opacity-30" />
              <p className="text-xl mb-2">选择会话或创建新会话</p>
              <p className="text-sm">点击左侧"新会话"开始教务咨询</p>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
