/**
 * 认证状态管理（Zustand）
 *
 * 角色来源：登录时写入 localStorage 的 access_token payload。
 * 服务端鉴权以数据库为准（见 /auth/me），所以即使前端角色显示过期，
 * 越权请求仍会被后端 403 拦住 —— 前端 isAdmin/canManage 只用于隐藏入口。
 */
import { create } from 'zustand'

export type Role = 'admin' | 'teacher' | 'student'

interface AuthState {
  user: { id: string; username: string; role: Role; is_admin: boolean } | null
  isLoggedIn: boolean
  /** 仅管理员：可管理用户角色 */
  isAdmin: boolean
  /** 管理员或教务人员：可管理知识库 */
  canManage: boolean
  login: (accessToken: string, refreshToken: string, user: any) => void
  logout: () => void
  loadUser: () => void
}

function roleOf(payload: any): Role {
  if (payload.role) return payload.role as Role
  // 兼容旧 token：只有 is_admin 字段
  return payload.is_admin ? 'admin' : 'student'
}

export const useAuth = create<AuthState>((set) => ({
  user: null,
  isLoggedIn: false,
  isAdmin: false,
  canManage: false,

  login: (accessToken: string, refreshToken: string, user: any) => {
    localStorage.setItem('access_token', accessToken)
    localStorage.setItem('refresh_token', refreshToken)
    const role = roleOf(user)
    set({
      user,
      isLoggedIn: true,
      isAdmin: role === 'admin',
      canManage: role === 'admin' || role === 'teacher',
    })
  },

  logout: () => {
    localStorage.removeItem('access_token')
    localStorage.removeItem('refresh_token')
    set({ user: null, isLoggedIn: false, isAdmin: false, canManage: false })
  },

  loadUser: () => {
    const token = localStorage.getItem('access_token')
    if (!token) return
    try {
      const payload = JSON.parse(atob(token.split('.')[1]))
      const role = roleOf(payload)
      set({
        user: {
          id: payload.sub,
          username: payload.username,
          role,
          is_admin: role === 'admin',
        },
        isLoggedIn: true,
        isAdmin: role === 'admin',
        canManage: role === 'admin' || role === 'teacher',
      })
    } catch {
      localStorage.removeItem('access_token')
    }
  },
}))
