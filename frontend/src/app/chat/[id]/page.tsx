'use client'

import ChatClient from '../_components/ChatClient'

export default function ChatByIdPage({ params }: { params: { id: string } }) {
  return <ChatClient initialSessionId={params.id} />
}
