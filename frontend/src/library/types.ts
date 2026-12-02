// What GET /topics and GET /documents return.

export type Topic = {
  id: number
  parent_id: number | null
  name: string
  created_at: string
}

export type DocumentStatus = 'processing' | 'ready' | 'failed'

export type DocumentItem = {
  id: number
  filename: string
  status: DocumentStatus
  error_message: string | null
  page_count: number | null
  chunk_count: number
  question_count: number
  topic_ids: number[]
  created_at: string
}
