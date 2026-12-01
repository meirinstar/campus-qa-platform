'use client'

import { useEffect } from 'react'
import { useRouter } from 'next/navigation'
import { useAuth } from '@/lib/auth'

export default function Home() {
  const { isLoggedIn, ready } = useAuth()
  const router = useRouter()

  useEffect(() => {
    // ready 之前 store 还是空的，此时判断会把已登录用户弹回登录页
    if (!ready) return
    router.replace(isLoggedIn ? '/chat' : '/login')
  }, [isLoggedIn, ready, router])

  return null
}
