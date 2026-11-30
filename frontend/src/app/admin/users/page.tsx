'use client'

import { useCallback, useEffect, useState } from 'react'
import { useAuth } from '@/lib/auth'
import { userApi } from '@/lib/api'
import type { UserItem } from '@/lib/types'
import { ShieldCheck, Users } from 'lucide-react'

const ROLES = [
  { value: 'admin', label: '管理员' },
  { value: 'teacher', label: '教务人员' },
  { value: 'student', label: '学生' },
]

export default function UsersPage() {
  const { isAdmin, user } = useAuth()
  const [users, setUsers] = useState<UserItem[]>([])
  const [message, setMessage] = useState('')

  const load = useCallback(async () => {
    try {
      setUsers(await userApi.list())
    } catch (err: any) {
      setMessage(err.message)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const changeRole = async (item: UserItem, role: string) => {
    try {
      await userApi.setRole(item.id, role)
      setMessage(`已将 ${item.username} 设为「${ROLES.find((r) => r.value === role)?.label}」`)
      load()
    } catch (err: any) {
      setMessage(err.message)
    }
  }

  if (!isAdmin) {
    return (
      <div className="flex items-center justify-center h-full text-gray-400">
        <p>仅管理员可访问此页面</p>
      </div>
    )
  }

  return (
    <div className="max-w-4xl mx-auto p-8">
      <div className="mb-6">
        <h2 className="text-2xl font-bold text-gray-800 flex items-center gap-2">
          <ShieldCheck size={24} /> 用户与权限
        </h2>
        <p className="text-sm text-gray-500 mt-1">
          管理员可管理资料与用户；教务人员可管理资料；学生只能提问。共 {users.length} 名用户
        </p>
      </div>

      {message && (
        <div className="mb-4 p-3 bg-blue-50 text-blue-700 rounded-lg text-sm">{message}</div>
      )}

      <div className="bg-white rounded-xl border border-gray-200 divide-y divide-gray-100">
        {users.map((item) => (
          <div key={item.id} className="flex items-center justify-between px-5 py-4">
            <div className="flex items-center gap-3">
              <div className="w-9 h-9 bg-gray-100 rounded-full flex items-center justify-center">
                <Users size={16} className="text-gray-500" />
              </div>
              <div>
                <p className="text-sm font-medium text-gray-800">
                  {item.username}
                  {item.id === user?.id && <span className="ml-2 text-xs text-gray-400">（我）</span>}
                </p>
                <p className="text-xs text-gray-400">
                  {item.role_label} · 注册于 {item.created_at ? new Date(item.created_at).toLocaleDateString('zh-CN') : '-'}
                </p>
              </div>
            </div>
            <select
              value={item.role}
              disabled={item.id === user?.id}
              onChange={(e) => changeRole(item, e.target.value)}
              className="px-3 py-1.5 border border-gray-300 rounded-lg text-sm outline-none focus:ring-2 focus:ring-blue-500 disabled:bg-gray-50 disabled:text-gray-400"
            >
              {ROLES.map((r) => (
                <option key={r.value} value={r.value}>{r.label}</option>
              ))}
            </select>
          </div>
        ))}
        {users.length === 0 && (
          <p className="text-center py-10 text-gray-400 text-sm">暂无用户</p>
        )}
      </div>
    </div>
  )
}
