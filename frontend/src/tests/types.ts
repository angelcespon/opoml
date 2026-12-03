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

/** A question as the browser keeps it. There is no field for the solution:
 * `readPractice` copies only these, so even a solution that arrived by
 * mistake never reaches the state. */
export type Question = {
  question_id: number
  position: number
  statement: string
  options: { id: number; content: string }[]
  selected_option_id: number | null
  is_flagged: boolean
}

/** GET /practices/{id}. While generating (or a timed test not yet started) the
 * questions are empty: only the progress is shown. */
export type Practice = {
  id: number
  status: 'generating' | 'ready' | 'in_progress' | 'submitted' | 'failed'
  question_count: number // the questions asked for
  generated_count: number // the ones saved so far
  error_message: string | null
  correction_mode: string
  penalty_mode: string
  time_limit_seconds: number | null
  started_at: string | null
  deadline_at: string | null
  server_now: string
  submit_reason: string | null
  questions: Question[]
}

/** The result of a submitted test (the summary part of GET /practices/{id}/review). */
export type Result = {
  id: number
  submit_reason: 'user' | 'timeout'
  submitted_at: string
  penalty_mode: string
  option_count: number
  correct: number
  incorrect: number
  unanswered: number
  accuracy_percentage: number
  score: number // out of 10
}

export type ReviewSource = { document_name: string; page_numbers: number[]; quote: string }

/** A graded question: only after the test is submitted does the browser get one. */
export type ReviewQuestion = {
  question_id: number
  position: number
  statement: string
  options: { id: number; content: string }[]
  selected_option_id: number | null
  correct_option_id: number
  is_correct: boolean | null // null: left blank
  is_flagged: boolean
  explanation: string
  sources: ReviewSource[]
}

/** One test of GET /practices. */
export type HistoryItem = {
  id: number
  status: Practice['status']
  created_at: string
  started_at: string | null
  submitted_at: string | null
  submit_reason: string | null
  question_count: number // the questions the test really has so far
  requested_question_count: number
  document_names: string[]
  correct: number | null
  incorrect: number | null
  unanswered: number | null
  accuracy_percentage: number | null
  score: number | null
}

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
