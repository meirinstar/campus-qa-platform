'use client'

import './globals.css'
import { useEffect } from 'react'
import Link from 'next/link'
import { useRouter, usePathname } from 'next/navigation'
import { useAuth } from '@/lib/auth'
import { MessageSquare, Database, Settings, LogOut, User, ShieldCheck, GraduationCap } from 'lucide-react'

export default function RootLayout({ children }: { children: React.ReactNode }) {
  const { isLoggedIn, canManage, user, loadUser, logout } = useAuth()
  const router = useRouter()
  const pathname = usePathname()

  useEffect(() => {
    loadUser()
  }, [])

  // 未登录不显示侧栏
  if (!isLoggedIn || !user) {
    return (
      <html lang="zh-CN">
        <body className="bg-gray-50 min-h-screen">{children}</body>
      </html>
    )
  }

  const handleLogout = () => {
    logout()
    router.push('/login')
  }

  const navItems = [
    { href: '/chat', label: '教务咨询', icon: MessageSquare },
    { href: '/academics', label: '我的学业', icon: GraduationCap },
    ...(canManage ? [{ href: '/admin', label: '教务资料管理', icon: Database }] : []),
    ...(user.role === 'admin' ? [{ href: '/admin/users', label: '用户与权限', icon: ShieldCheck }] : []),
    { href: '/settings', label: '个人设置', icon: Settings },
  ]

  return (
    <html lang="zh-CN">
      <body className="bg-gray-50 min-h-screen">
        <div className="flex h-screen">
          {/* 侧边栏 */}
          <aside className="w-64 bg-white border-r border-gray-200 flex flex-col">
            <div className="p-6 border-b border-gray-100">
              <h1 className="text-xl font-bold text-gray-800">智能教务问答</h1>
              <p className="text-xs text-gray-500 mt-1">教务咨询助手</p>
            </div>

            <nav className="flex-1 p-4 space-y-1">
              {navItems.map((item) => {
                const Icon = item.icon
                const active = pathname?.startsWith(item.href)
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={`flex items-center gap-3 px-4 py-2.5 rounded-lg text-sm transition-colors ${
                      active
                        ? 'bg-blue-50 text-blue-700 font-medium'
                        : 'text-gray-600 hover:bg-gray-50 hover:text-gray-900'
                    }`}
                  >
                    <Icon size={18} />
                    {item.label}
                  </Link>
                )
              })}
            </nav>

            <div className="p-4 border-t border-gray-100">
              <div className="flex items-center gap-3 mb-3">
                <div className="w-8 h-8 bg-blue-100 rounded-full flex items-center justify-center">
                  <User size={16} className="text-blue-600" />
                </div>
                <div>
                  <p className="text-sm font-medium text-gray-700">{user.username}</p>
                  <p className="text-xs text-gray-400">
                    {user.role === 'admin' ? '管理员' : user.role === 'teacher' ? '教务人员' : '学生'}
                  </p>
                </div>
              </div>
              <button
                onClick={handleLogout}
                className="flex items-center gap-2 w-full px-4 py-2 text-sm text-red-500 hover:bg-red-50 rounded-lg transition-colors"
              >
                <LogOut size={16} />
                退出登录
              </button>
            </div>
          </aside>

          {/* 主内容区 */}
          <main className="flex-1 overflow-auto">{children}</main>
        </div>
      </body>
    </html>
  )
}
