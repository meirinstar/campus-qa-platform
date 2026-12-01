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
  /** localStorage 是否已读取完毕：路由守卫必须等它变 true 再判断，
   *  否则首次进站/刷新时 store 还是空的，会把已登录用户弹回登录页 */
  ready: boolean
  /** 仅管理员：可管理用户角色 */
  isAdmin: boolean
  /** 管理员或教务人员：可管理知识库 */
  canManage: boolean
  login: (accessToken: string, refreshToken: string, user: any) => void
  logout: () => void
  loadUser: () => void
}

export function roleOf(payload: any): Role {
  if (payload.role) return payload.role as Role
  // 兼容旧 token：只有 is_admin 字段
  return payload.is_admin ? 'admin' : 'student'
}

/**
 * 解析 JWT payload
 *
 * 不能直接用 atob(part)：JWT 用的是 base64url（+ / 换成 - _，且去掉了尾部 =），
 * atob 遇到这两个字符会抛 InvalidCharacterError；用户名含中文时还会解出乱码。
 */
export function decodeTokenPayload(token: string): any {
  const part = token.split('.')[1] || ''
  const b64 = part.replace(/-/g, '+').replace(/_/g, '/')
  const padded = b64 + '='.repeat((4 - (b64.length % 4)) % 4)
  const bin = atob(padded)
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0))
  return JSON.parse(new TextDecoder().decode(bytes))
}

export const useAuth = create<AuthState>((set) => ({
  user: null,
  isLoggedIn: false,
  ready: false,
  isAdmin: false,
  canManage: false,

  login: (accessToken: string, refreshToken: string, user: any) => {
    localStorage.setItem('access_token', accessToken)
    localStorage.setItem('refresh_token', refreshToken)
    const role = roleOf(user)
    set({
      user,
      isLoggedIn: true,
      ready: true,
      isAdmin: role === 'admin',
      canManage: role === 'admin' || role === 'teacher',
    })
  },

  logout: () => {
    localStorage.removeItem('access_token')
    localStorage.removeItem('refresh_token')
    set({ user: null, isLoggedIn: false, ready: true, isAdmin: false, canManage: false })
  },

  loadUser: () => {
    const token = localStorage.getItem('access_token')
    if (!token) {
      set({ ready: true })
      return
    }
    try {
      const payload = decodeTokenPayload(token)
      const role = roleOf(payload)
      set({
        user: {
          id: payload.sub,
          username: payload.username,
          role,
          is_admin: role === 'admin',
        },
        isLoggedIn: true,
        ready: true,
        isAdmin: role === 'admin',
        canManage: role === 'admin' || role === 'teacher',
      })
    } catch {
      localStorage.removeItem('access_token')
      localStorage.removeItem('refresh_token')
      set({ user: null, isLoggedIn: false, ready: true, isAdmin: false, canManage: false })
    }
  },
}))
