// What POST /practices/estimate, POST /practices and GET /practices/{id} use.

export type Selection = {
  documentIds: number[]
  topicIds: number[]
  /** The folder the test was started from, if any. */
  originTopicId: number | null
}

export type Estimate = {
  max_questions: number
  available_chunks: number
  remaining_today: number
  ignored_documents: number
  few_chunks: boolean
}

export type PracticeCreated = { id: number; status: string }

/** The body of POST /practices (the web always sends every field). */
export type CreateBody = {
  document_ids: number[]
  topic_ids: number[]
  origin_topic_id?: number
  question_count: number
  option_count: 3 | 4 | 5
  penalty_mode: 'none' | 'standard'
  /** Always present: a number, or null for "no limit". */
  time_limit_seconds: number | null
  client_request_id: string
}
