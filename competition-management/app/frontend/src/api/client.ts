/**
 * 接口客户端。
 *
 * 只有这一层碰 fetch 与 token；页面组件不直接写 URL。
 * token 存 localStorage，401 时统一清掉并回登录页。
 */

export interface User {
  id: string
  email: string
  name: string
  role: 'ADMIN' | 'JUDGE' | 'TEACHER' | 'CAPTAIN' | 'MEMBER'
  school: string | null
  is_active: boolean
  can_review: boolean
  expertise: string | null
}

export interface Competition {
  id: string
  title: string
  edition: string | null
  organizer: string | null
  description: string | null
  state: string
  registration_opens_at: string | null
  registration_closes_at: string | null
  submission_opens_at: string | null
  submission_closes_at: string | null
  min_team_size: number
  max_team_size: number
  require_school_review: boolean
  rule_profile_id: string | null
  appeal_opens_at?: string | null
  appeal_closes_at?: string | null
  is_paused?: boolean
  paused_at?: string | null
  pause_reason?: string | null
}

export interface CompetitionPayload {
  title: string
  edition?: string | null
  organizer?: string | null
  description?: string | null
  min_team_size?: number
  max_team_size?: number
  require_school_review?: boolean
  registration_opens_at?: string | null
  registration_closes_at?: string | null
  submission_opens_at?: string | null
  submission_closes_at?: string | null
  review_closes_at?: string | null
  result_publishes_at?: string | null
  rule_profile_id?: string | null
  appeal_opens_at?: string | null
  appeal_closes_at?: string | null
}

export interface ProblemAttachment {
  id: string
  problem_id: string
  display_name: string
  file_size: number
  mime_type: string | null
  created_at: string
}

export interface ProblemSet {
  id: string
  competition_id: string
  code: string
  title: string
  statement: string
  is_published: boolean
  attachments: ProblemAttachment[]
}

export interface Announcement {
  id: string
  competition_id: string
  title: string
  body: string
  visible_to: string
  is_withdrawn: boolean
  created_at: string
}

export interface AdminSubmissionItem {
  id: string
  enrollment_id: string
  team_id: string
  team_name: string
  team_school: string | null
  status: string
  school_review_status: string
  school_review_comment: string | null
  version_count: number
  submitted_at: string | null
}

export interface SubmittedPaper {
  submission_id: string
  paper_code: string
  version_id: string | null
  version_no: number | null
  file_name: string | null
  file_size: number | null
  parse_status: string | null
  submitted_at: string | null
  status: string
  school_review_status: string
  team_name: string | null
  team_school: string | null
  content_preview: string | null
  my_task_id: string | null
  my_task_status: string | null
  material_ref: string | null
  can_review: boolean
  block_reason: string | null
}

export interface TeamMemberRow {
  id: string
  user_id: string
  role_in_team: string
  name: string | null
  email: string | null
  confirmed_at?: string | null
}

export interface Team {
  id: string
  competition_id: string
  name: string
  school: string | null
  invite_code: string | null
  members: TeamMemberRow[]
}

export interface Enrollment {
  id: string
  competition_id: string
  team_id: string
  status: string
  review_comment: string | null
  team_name?: string | null
  team_school?: string | null
}

export interface Submission {
  id: string
  enrollment_id: string
  status: string
  current_version_id: string | null
  submitted_at: string | null
  school_review_status: 'NOT_SUBMITTED' | 'PENDING' | 'APPROVED' | 'REJECTED'
  school_reviewed_version_id: string | null
  school_review_comment: string | null
  school_reviewed_by: string | null
  school_reviewed_at: string | null
  school_review_requested_at: string | null
  versions: SubmissionVersion[]
}

export interface SubmissionVersion {
  id: string
  version_no: number
  blob_id: string
  note: string | null
  created_at: string
  file_name?: string | null
  file_size?: number | null
  md5?: string | null
  parse_status?: string
  parse_method?: string | null
  parsed_chars?: number
}

export interface OcrTask {
  id: string
  version_id: string
  competition_id: string
  submission_id: string
  status: string
  reason: string | null
  error_message: string | null
  extracted_chars: number
  file_name: string | null
  version_no: number | null
  engine?: string | null
  handled_by: string | null
  handled_at: string | null
  created_at: string
  updated_at: string
}

export interface SchoolReviewQueueItem {
  submission_id: string
  enrollment_id: string
  competition_id: string
  competition_title: string
  competition_state: string
  require_school_review: boolean
  submission_closes_at: string | null
  team_id: string
  team_name: string
  team_school: string | null
  status: string
  school_review_status: 'NOT_SUBMITTED' | 'PENDING' | 'APPROVED' | 'REJECTED'
  school_review_comment: string | null
  school_review_requested_at: string | null
  school_reviewed_at: string | null
  school_reviewed_by_name: string | null
  current_version_id: string | null
  current_version_no: number | null
  current_file_name: string | null
  current_file_size: number | null
  current_md5: string | null
  version_count: number
}

export interface ReviewTask {
  id: string
  competition_id: string
  submission_id: string
  reviewer_id: string
  status: string
  material_ref: string
  due_at: string | null
  reviewer_name?: string | null
  reviewer_email?: string | null
}

export interface AnonymousMaterial {
  task_id: string
  competition_title: string
  problem_code: string
  version_no: number
  file_name: string | null
  file_size: number | null
  note: string | null
  rubric: { key: string; label: string; weight: number }[]
}

export interface ResultRow {
  id: string
  competition_id: string
  team_id: string
  team_name: string
  final_score: number | null
  rank: number | null
  award: string | null
  status: string
  review_count: number
  comments?: string[]
}

export interface AuditRow {
  id: string
  action: string
  object_type: string
  object_id: string
  actor_email: string | null
  reason: string | null
  created_at: string
}

export interface ReviewProgress {
  competition_id: string
  total_tasks: number
  submitted: number
  in_progress: number
  assigned: number
  overdue: number
  completion_rate: number
}

// ─────────────── P1/P2 新增接口类型 ───────────────

/** 站内通知（FR-005） */
export interface Notification {
  id: string
  competition_id: string | null
  recipient_id: string | null
  target_role: string | null
  recipient_name?: string | null
  recipient_email?: string | null
  title: string
  body: string
  status: string
  channel: string
  scheduled_at?: string | null
  attempts?: number
  last_error?: string | null
  sent_at?: string | null
  read_by: string | null
  read_at: string | null
  created_at: string
}
export interface RecipientOption {
  id: string
  name: string
  email: string
  role: string
  school: string | null
}
export interface UnreadCount {
  count: number
}
export interface NotificationCreate {
  competition_id?: string
  recipient_id?: string
  target_role?: string
  title: string
  body?: string
  scheduled_at?: string
  channel?: string
}

/** 申诉（FR-020） */
export interface Appeal {
  id: string
  appeal_no: string
  competition_id: string
  team_id: string
  submitted_by: string | null
  reason: string
  status: string
  resolution: string | null
  decision: string | null
  handled_by: string | null
  handled_at: string | null
  created_at: string
  updated_at: string
  /** 后端可能附带展示字段，缺省时前端以「—」兜底 */
  competition_title?: string | null
  team_name?: string | null
  submitted_by_name?: string | null
}

/** 评审异常（FR-017） */
export interface ReviewException {
  id: string
  competition_id: string
  task_id: string
  exception_type: string
  reason: string
  action: string | null
  status: string
  created_by: string | null
  handled_by: string | null
  handled_at: string | null
  handling_note: string | null
  created_at: string
}

/** 处理评审异常的返回（可能新建一条替换任务） */
export interface ResolveOut {
  exception: ReviewException
  new_task: {
    id: string
    competition_id: string
    submission_id: string
    reviewer_id: string
    status: string
    due_at: string | null
    material_ref: string
  } | null
}

/** 评审复核（FR-018） */
export interface Recheck {
  id: string
  competition_id: string
  task_id: string
  original_score_id: string
  frozen_original_json: string
  reason: string
  status: string
  revised_dimension_json: string | null
  revised_total: number | null
  comment: string | null
  reviewer_id: string | null
  decided_by: string | null
  decided_at: string | null
  created_at: string
}

/** 导出任务摘要（FR-025）。列表不回吐完整 content，下载走专用端点。 */
export interface ExportJob {
  id: string
  competition_id: string
  data_kind: string
  export_format: string
  row_count: number
  status: string
  created_at: string
  content?: string
}

/** 归档记录（FR-027） */
export interface ArchiveRecord {
  id: string
  competition_id: string
  snapshot_key: string | null
  archived_by: string | null
  note: string | null
  created_at: string
}

export interface RuleProfileItem {
  key: string
  label?: string
  weight: number
}

export interface RuleProfile {
  id: string
  name: string
  version: number
  items: RuleProfileItem[]
  aggregation: 'MEAN' | 'TRIMMED_MEAN' | 'MEDIAN'
  ai_thresholds: Record<string, number>
  is_active: boolean
  created_at: string
}

export interface AdminUser {
  id: string
  email: string
  name: string
  role: string
  school: string | null
  is_active: boolean
  can_review: boolean
  expertise: string | null
  created_at: string
}

export interface AppealAttachment {
  id: string
  appeal_id: string
  blob_id: string
  display_name: string
  file_size: number
  mime_type: string | null
  uploaded_by: string | null
  created_at: string
}

export interface ResultRevision {
  id: string
  competition_id: string
  revision_no: number
  reason: string | null
  created_by: string | null
  created_at: string
  results: Array<{
    id: string
    team_id: string
    team_name: string
    final_score: number
    rank: number | null
    award: string | null
    status: string
    review_count: number
  }>
}

export interface ExpertProgress {
  reviewer_id: string
  reviewer_name: string | null
  reviewer_email: string | null
  total_tasks: number
  assigned: number
  in_progress: number
  submitted: number
  overdue: number
  replaced: number
  completion_rate: number
}

/** 队内协作备注（FR-028） */
export interface CollaborationNote {
  id: string
  team_id: string
  author_id: string | null
  content: string
  created_at: string
  updated_at: string
}

/** 复审问题项（FR-028） */
export interface RevisionIssue {
  id: string
  review_id: string
  description: string
  version_id: string | null
  status: string
  resolution_note: string | null
  handled_by: string | null
  created_at: string
  updated_at: string
}

/** 版本复审（FR-028）。列表不含 issues，详情端点单独返回。 */
export interface RevisionReview {
  id: string
  competition_id: string
  team_id: string
  submission_id: string
  version_id: string
  status: string
  summary: string | null
  raised_by: string | null
  created_at: string
  updated_at: string
}

/** 复审详情 = 复审 + 问题项列表 */
export interface ReviewDetail {
  review: RevisionReview
  issues: RevisionIssue[]
}

/** ── 赛事统计（FR-026）精确类型 ── */
export interface EnrollmentStats {
  total: number
  pending: number
  approved: number
  rejected: number
  needs_info: number
}
export interface SubmissionStats {
  total: number
  draft: number
  submitted: number
  withdrawn: number
  locked: number
}
export interface ReviewStats {
  total_tasks: number
  assigned: number
  in_progress: number
  submitted: number
  overdue: number
  replaced: number
  completion_rate: number
}
export interface ResultStats {
  total: number
  draft: number
  published: number
  avg_final_score: number
  max_final_score: number
  min_final_score: number
  award_distribution: Record<string, number>
}
export interface TeamStats {
  total: number
  with_submission: number
}
export interface CompetitionStatistics {
  competition_id: string
  scope: 'ALL' | 'MY_TEAMS'
  computed_at: string
  enrollment: EnrollmentStats
  submission: SubmissionStats
  review: ReviewStats
  result: ResultStats
  team: TeamStats
  notes: string[]
}
export interface OverviewStatistics {
  users: { total: number; by_role: Record<string, number> }
  competitions: { total: number; by_state: Record<string, number> }
  totals: {
    teams: number
    submissions: number
    review_tasks: number
    published_results: number
  }
}

/** ─────────────── AI 预评级（ADVISORY：仅分流参考，永不进入最终成绩）─────────────── */
export interface RiskFlag {
  code: string
  detail: string
}

export interface AIReviewOut {
  id: string
  version_id: string
  submission_id?: string | null
  team_name?: string | null
  /** 产出该条预评级的模型标识，如 heuristic-local-v1 / ollama:qwen3:8b */
  model_id: string
  suggested_score: number | null
  /** 按 4 个一级 / 11 个二级指标标准折算的质量等级 */
  grade?: string | null
  confidence: number | null
  evaluation_level: 'L1' | 'L2'
  status: 'PENDING' | 'SUCCEEDED' | 'FAILED' | 'SKIPPED'
  risk_flags: RiskFlag[]
  authority: string
  level_reason: string | null
  error_message: string | null
  rule_version: string | null
  assessed_at: string | null
  created_at: string
}

/** 批量预评级结果摘要 */
export interface AssessSummary {
  total: number
  succeeded: number
  skipped: number
  failed: number
  records: AIReviewOut[]
}

/** AI 预评级引擎状态：当前 provider / 模型与可用性 */
export interface AIStatus {
  provider: 'heuristic' | 'ollama' | 'openai_compatible' | string
  model_id: string
  prompt_version: string
  reachable: boolean
  available_models: string[]
  detail: string | null
}

/** 上传论文即时评级：4 个一级指标 / 11 个二级指标（按数学建模论文评级标准） */
export interface AIEvidence {
  page: number
  quote: string
}

export interface AIGroupScore {
  key: string
  label: string
  weight: number
  score: number
}

export interface AIIndicatorScore {
  key: string
  label: string
  group_key: string
  group_label: string
  weight: number
  score: number
  evidence: AIEvidence[]
}

export interface AIQuickAssessResult {
  filename: string
  model_id: string
  evaluation_level: 'L1' | 'L2'
  status: string
  total_score: number
  grade: string
  confidence: number
  groups: AIGroupScore[]
  indicators: AIIndicatorScore[]
  ai_trace: Record<string, unknown>
  logic_fault: Record<string, unknown>
  risk_flags: RiskFlag[]
  features: Record<string, unknown>
  level_reason: string | null
  error_message: string | null
}

/** ─────────────── 论文库：按赛事分类收集 + 同赛事全部论文批量评级 ─────────────── */
export interface PaperLibraryEvent {
  id: string
  year: number
  code: string
  name: string
  month: number
  sort_order: number
  title: string
  paper_count: number
  assessed_count: number
  competition_id?: string | null
}

export interface PaperLibraryAssessmentSummary {
  id: string
  model_id: string
  prompt_version: string
  status: string
  evaluation_level: 'L1' | 'L2'
  total_score: number | null
  grade: string | null
  confidence: number | null
  groups: AIGroupScore[]
  assessed_at: string | null
  level_reason: string | null
  error_message: string | null
}

export interface PaperLibraryAssessmentDetail extends PaperLibraryAssessmentSummary {
  indicators: AIIndicatorScore[]
  ai_trace: Record<string, unknown>
  logic_fault: Record<string, unknown>
  risk_flags: RiskFlag[]
  features: Record<string, unknown>
  authority: string
}

export interface PaperLibraryPaper {
  id: string
  event_id: string
  title: string
  original_name: string
  size_bytes: number
  mime_type: string | null
  parse_status: string
  parse_method: string | null
  parse_reason: string | null
  parsed_chars: number
  created_at: string
  latest_assessment: PaperLibraryAssessmentSummary | null
}

export interface PaperLibraryPaperDetail {
  id: string
  event_id: string
  event_title: string
  title: string
  original_name: string
  size_bytes: number
  mime_type: string | null
  parse_status: string
  parse_method: string | null
  parse_reason: string | null
  parsed_chars: number
  created_at: string
  assessment: PaperLibraryAssessmentDetail | null
}

export interface PaperLibraryBatchResult {
  event_id: string
  event_title: string
  total: number
  newly_assessed: number
  reused: number
  failed: number
  papers: PaperLibraryPaper[]
}

/** 确定性复审触发记录 */
export interface EscalationOut {
  id: string
  competition_id: string
  submission_id: string
  rule_code: string
  rule_version: string
  thresholds: Record<string, number>
  observed: Record<string, unknown>
  action: string
  status: 'OPEN' | 'RESOLVED' | 'DISMISSED'
  note: string | null
  handled_at: string | null
  created_at: string
}

/** JUDGE 视角风险提示：绝不含分数或置信度 */
export interface AIRiskFlagsOut {
  task_id: string
  status: string
  risk_flags: RiskFlag[]
  notice: string
}

const TOKEN_KEY = 'mmcm.token'
const REFRESH_KEY = 'mmcm.refresh'

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  getRefresh: () => localStorage.getItem(REFRESH_KEY),
  setTokens: (access: string, refresh?: string | null) => {
    localStorage.setItem(TOKEN_KEY, access)
    if (refresh) localStorage.setItem(REFRESH_KEY, refresh)
    else localStorage.removeItem(REFRESH_KEY)
  },
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => {
    localStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(REFRESH_KEY)
  },
}

let refreshInFlight: Promise<string | null> | null = null

async function refreshAccessToken(): Promise<string | null> {
  if (refreshInFlight) return refreshInFlight
  const refresh = tokenStore.getRefresh()
  if (!refresh) return null
  refreshInFlight = (async () => {
    try {
      const resp = await fetch('/api/auth/refresh', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refresh }),
      })
      if (!resp.ok) {
        tokenStore.clear()
        return null
      }
      const data = (await resp.json()) as {
        access_token: string
        refresh_token?: string | null
      }
      tokenStore.setTokens(data.access_token, data.refresh_token)
      return data.access_token
    } catch {
      return null
    } finally {
      refreshInFlight = null
    }
  })()
  return refreshInFlight
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const token = tokenStore.get()
  if (token) headers.set('Authorization', `Bearer ${token}`)

  // FormData 需由浏览器自己带 boundary，不能手写 Content-Type
  if (init.body && !(init.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json')
  }

  let resp = await fetch(`/api${path}`, { ...init, headers })
  const isAuthEndpoint =
    path.startsWith('/auth/login') ||
    path.startsWith('/auth/register') ||
    path.startsWith('/auth/refresh') ||
    path.startsWith('/auth/logout')
  if (resp.status === 401 && !isAuthEndpoint && tokenStore.getRefresh()) {
    const fresh = await refreshAccessToken()
    if (fresh) {
      headers.set('Authorization', `Bearer ${fresh}`)
      resp = await fetch(`/api${path}`, { ...init, headers })
    }
  }

  if (resp.status === 401) {
    tokenStore.clear()
    if (!location.pathname.startsWith('/login')) location.assign('/login')
  }

  if (!resp.ok) {
    let detail = `请求失败（${resp.status}）`
    try {
      const body = await resp.json()
      if (typeof body.detail === 'string') detail = body.detail
      else if (Array.isArray(body.detail)) {
        // Pydantic 校验错误是数组，挑第一条说人话
        detail = body.detail.map((e: { msg: string }) => e.msg).join('；')
      }
    } catch {
      /* 保持默认文案 */
    }
    throw new ApiError(detail, resp.status)
  }

  if (resp.status === 204) return undefined as T
  return (await resp.json()) as T
}

async function downloadBlob(
  url: string,
  fallbackName: string,
): Promise<{ blob: Blob; fileName: string }> {
  const headers = new Headers()
  const token = tokenStore.get()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  let resp = await fetch(url, { headers })
  if (resp.status === 401 && tokenStore.getRefresh()) {
    const fresh = await refreshAccessToken()
    if (fresh) {
      headers.set('Authorization', `Bearer ${fresh}`)
      resp = await fetch(url, { headers })
    }
  }
  if (resp.status === 401) {
    tokenStore.clear()
    if (!location.pathname.startsWith('/login')) location.assign('/login')
  }
  if (!resp.ok) {
    let detail = `下载失败（${resp.status}）`
    try {
      const body = await resp.json()
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      /* 保持默认文案 */
    }
    throw new ApiError(detail, resp.status)
  }
  const disposition = resp.headers.get('content-disposition') ?? ''
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i)
  const plainMatch = disposition.match(/filename="?([^";]+)"?/i)
  const rawName = utf8Match?.[1] ?? plainMatch?.[1]
  const fileName = rawName ? decodeURIComponent(rawName) : fallbackName
  return { blob: await resp.blob(), fileName }
}

export const api = {
  login: (email: string, password: string) =>
    request<{ access_token: string; refresh_token?: string | null; user: User }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),

  register: (body: {
    email: string
    password: string
    name: string
    school?: string
    role?: 'CAPTAIN' | 'MEMBER'
  }) =>
    request<{ access_token: string; refresh_token?: string | null; user: User }>('/auth/register', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  logout: () =>
    request<{ revoked: boolean }>('/auth/logout', {
      method: 'POST',
      body: JSON.stringify({ refresh_token: tokenStore.getRefresh() }),
    }),

  me: () => request<User>('/auth/me'),

  // ── 账号管理与个人资料 ──
  updateMe: (body: { name?: string; school?: string }) =>
    request<AdminUser>('/users/me', { method: 'PATCH', body: JSON.stringify(body) }),
  changePassword: (body: { old_password: string; new_password: string }) =>
    request<void>('/users/me/password', { method: 'POST', body: JSON.stringify(body) }),
  users: (params: { role?: string; keyword?: string } = {}) => {
    const q = new URLSearchParams()
    if (params.role) q.set('role', params.role)
    if (params.keyword) q.set('keyword', params.keyword)
    const s = q.toString()
    return request<AdminUser[]>(`/users${s ? `?${s}` : ''}`)
  },
  createUser: (body: {
    email: string
    name: string
    password: string
    role: 'ADMIN' | 'TEACHER' | 'JUDGE'
    school?: string
    expertise?: string
  }) => request<AdminUser>('/users', { method: 'POST', body: JSON.stringify(body) }),
  updateUser: (
    id: string,
    body: { name?: string; school?: string; expertise?: string; can_review?: boolean; is_active?: boolean },
  ) => request<AdminUser>(`/users/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),

  // ── 规则档案 ──
  ruleProfiles: () => request<RuleProfile[]>('/rule-profiles'),
  createRuleProfile: (body: {
    name: string
    version: number
    items: RuleProfileItem[]
    aggregation?: 'MEAN' | 'TRIMMED_MEAN' | 'MEDIAN'
    ai_thresholds?: Record<string, number>
    is_active?: boolean
  }) => request<RuleProfile>('/rule-profiles', { method: 'POST', body: JSON.stringify(body) }),
  updateRuleProfile: (
    id: string,
    body: {
      items?: RuleProfileItem[]
      aggregation?: 'MEAN' | 'TRIMMED_MEAN' | 'MEDIAN'
      ai_thresholds?: Record<string, number>
      is_active?: boolean
    },
  ) =>
    request<RuleProfile>(`/rule-profiles/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),

  competitions: () => request<Competition[]>('/competitions'),
  /** 仅 2027 年起 5 类论文库评级赛事（学生/教师/专家/管理员统一比赛选项） */
  competitionOptions: () => request<Competition[]>('/competitions?event_only=true'),
  submittedPapers: (cid: string, includePending = false) =>
    request<SubmittedPaper[]>(
      `/competitions/${cid}/submitted-papers${includePending ? '?include_pending=true' : ''}`,
    ),
  downloadSubmittedPaper: (cid: string, submissionId: string) =>
    downloadBlob(
      `/api/competitions/${cid}/submitted-papers/${submissionId}/download`,
      `${submissionId.slice(0, 8)}.bin`,
    ),
  competition: (id: string) => request<Competition>(`/competitions/${id}`),
  createCompetition: (body: CompetitionPayload) =>
    request<Competition>('/competitions', { method: 'POST', body: JSON.stringify(body) }),
  updateCompetition: (id: string, body: Partial<CompetitionPayload>) =>
    request<Competition>(`/competitions/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteCompetition: (id: string) =>
    request<void>(`/competitions/${id}`, { method: 'DELETE' }),
  lifecycle: () =>
    request<{ states: string[]; transitions: Record<string, string[]> }>('/meta/lifecycle'),

  transition: (id: string, target: string, reason?: string) =>
    request<{ competition: Competition; previous_state: string; allowed_next: string[] }>(
      `/competitions/${id}/transition`,
      { method: 'POST', body: JSON.stringify({ target, reason }) },
    ),
  pauseCompetition: (id: string, reason: string) =>
    request<Competition>(`/competitions/${id}/pause`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  resumeCompetition: (id: string, reason?: string) =>
    request<Competition>(`/competitions/${id}/resume`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  autoAdvanceCompetitions: () =>
    request<Array<{ competition_id: string; title: string; from: string; to: string }>>(
      '/competitions/auto-advance',
      { method: 'POST' },
    ),
  withdrawResult: (cid: string, resultId: string, reason: string) =>
    request<ResultRow>(`/competitions/${cid}/results/${resultId}/withdraw`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  activateVersion: (submissionId: string, versionId: string) =>
    request<Submission>(`/submissions/${submissionId}/versions/${versionId}/activate`, {
      method: 'POST',
    }),
  reviewReminders: (cid: string) =>
    request<{ tasks: number; reviewers: number; overdue: number; notified: number }>(
      `/competitions/${cid}/review-reminders`,
      { method: 'POST' },
    ),

  announcements: (cid: string) => request<Announcement[]>(`/competitions/${cid}/announcements`),
  createAnnouncement: (cid: string, body: { title: string; body: string; visible_to?: string }) =>
    request<Announcement>(`/competitions/${cid}/announcements`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  withdrawAnnouncement: (cid: string, aid: string) =>
    request<Announcement>(`/competitions/${cid}/announcements/${aid}/withdraw`, {
      method: 'POST',
    }),

  problems: (cid: string) => request<ProblemSet[]>(`/competitions/${cid}/problems`),
  createProblem: (
    cid: string,
    body: { code: string; title: string; statement?: string; is_published?: boolean },
  ) =>
    request<ProblemSet>(`/competitions/${cid}/problems`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateProblem: (
    cid: string,
    pid: string,
    body: { title?: string; statement?: string; is_published?: boolean },
  ) =>
    request<ProblemSet>(`/competitions/${cid}/problems/${pid}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteProblem: (cid: string, pid: string) =>
    request<void>(`/competitions/${cid}/problems/${pid}`, { method: 'DELETE' }),
  uploadProblemAttachment: (cid: string, pid: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<ProblemAttachment>(`/competitions/${cid}/problems/${pid}/attachments`, {
      method: 'POST',
      body: fd,
    })
  },
  deleteProblemAttachment: (cid: string, pid: string, aid: string) =>
    request<void>(`/competitions/${cid}/problems/${pid}/attachments/${aid}`, {
      method: 'DELETE',
    }),
  downloadProblemAttachment: (cid: string, pid: string, aid: string) =>
    downloadBlob(
      `/api/competitions/${cid}/problems/${pid}/attachments/${aid}/download`,
      `${aid.slice(0, 8)}.bin`,
    ),

  myTeams: () => request<Team[]>('/teams'),
  team: (id: string) => request<Team>(`/teams/${id}`),
  createTeam: (competition_id: string, name: string, school?: string) =>
    request<Team>('/teams', {
      method: 'POST',
      body: JSON.stringify({ competition_id, name, school }),
    }),
  joinTeam: (invite_code: string) =>
    request<Team>('/teams/join', {
      method: 'POST',
      body: JSON.stringify({ invite_code }),
    }),
  confirmAdvisor: (teamId: string) =>
    request<Team>(`/teams/${teamId}/confirm-advisor`, { method: 'POST' }),
  addMember: (teamId: string, body: { user_id?: string; email?: string; name?: string; role_in_team?: string }) =>
    request<Team>(`/teams/${teamId}/members`, { method: 'POST', body: JSON.stringify(body) }),

  enrollments: (competitionId?: string) =>
    request<Enrollment[]>(
      `/enrollments${competitionId ? `?competition_id=${competitionId}` : ''}`,
    ),
  enroll: (competition_id: string, team_id: string) =>
    request<Enrollment>('/enrollments', {
      method: 'POST',
      body: JSON.stringify({ competition_id, team_id }),
    }),
  reviewEnrollment: (id: string, status: string, comment?: string) =>
    request<Enrollment>(`/enrollments/${id}/review`, {
      method: 'POST',
      body: JSON.stringify({ status, comment }),
    }),

  submission: (id: string) => request<Submission>(`/submissions/${id}`),
  createSubmission: (enrollmentId: string) =>
    request<Submission>(`/submissions/by-enrollment/${enrollmentId}`, { method: 'POST' }),
  uploadVersion: (submissionId: string, file: File, note?: string) => {
    const fd = new FormData()
    fd.append('file', file)
    if (note) fd.append('note', note)
    return request<SubmissionVersion>(`/submissions/${submissionId}/versions`, {
      method: 'POST',
      body: fd,
    })
  },
  downloadSubmissionVersion: (submissionId: string, versionId: string) =>
    downloadBlob(
      `/api/submissions/${submissionId}/versions/${versionId}/download`,
      `${versionId.slice(0, 8)}.bin`,
    ),
  submitSubmission: (id: string) =>
    request<Submission>(`/submissions/${id}/submit`, { method: 'POST' }),
  withdrawSubmission: (id: string) =>
    request<Submission>(`/submissions/${id}/withdraw`, { method: 'POST' }),
  adminOverrideSubmit: (id: string, reason: string) =>
    request<Submission>(`/submissions/${id}/admin-override-submit`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  requestSchoolReview: (id: string) =>
    request<Submission>(`/submissions/${id}/request-school-review`, { method: 'POST' }),
  schoolReview: (id: string, status: 'APPROVED' | 'REJECTED', comment?: string) =>
    request<Submission>(`/submissions/${id}/school-review`, {
      method: 'POST',
      body: JSON.stringify({ status, comment }),
    }),
  schoolReviewQueue: (competitionId?: string, statusFilter?: string) => {
    const params = new URLSearchParams()
    if (competitionId) params.set('competition_id', competitionId)
    if (statusFilter) params.set('school_review_status', statusFilter)
    const qs = params.toString()
    return request<SchoolReviewQueueItem[]>(`/submissions/school-review/queue${qs ? `?${qs}` : ''}`)
  },
  competitionSubmissions: (cid: string) =>
    request<AdminSubmissionItem[]>(`/competitions/${cid}/submissions`),

  // ── OCR 队列 ──
  ocrTasks: (params: { competition_id?: string; status?: string; limit?: number; offset?: number } = {}) => {
    const q = new URLSearchParams()
    if (params.competition_id) q.set('competition_id', params.competition_id)
    if (params.status) q.set('status', params.status)
    if (params.limit) q.set('limit', String(params.limit))
    if (params.offset) q.set('offset', String(params.offset))
    const s = q.toString()
    return request<OcrTask[]>(`/ocr-tasks${s ? `?${s}` : ''}`)
  },
  completeOcrTask: (id: string, text: string) =>
    request<OcrTask>(`/ocr-tasks/${id}/complete`, {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),
  failOcrTask: (id: string, error: string) =>
    request<OcrTask>(`/ocr-tasks/${id}/fail`, {
      method: 'POST',
      body: JSON.stringify({ error }),
    }),
  retryOcrTask: (id: string) =>
    request<OcrTask>(`/ocr-tasks/${id}/retry`, { method: 'POST' }),

  // ── 队伍维护与补充材料 ──
  updateTeam: (teamId: string, body: { name?: string; school?: string }) =>
    request<Team>(`/teams/${teamId}`, { method: 'PATCH', body: JSON.stringify(body) }),
  removeTeamMember: (teamId: string, userId: string) =>
    request<void>(`/teams/${teamId}/members/${userId}`, { method: 'DELETE' }),
  transferCaptain: (teamId: string, userId: string) =>
    request<Team>(`/teams/${teamId}/transfer-captain`, {
      method: 'POST',
      body: JSON.stringify({ user_id: userId }),
    }),
  resubmitEnrollment: (enrollmentId: string) =>
    request<Enrollment>(`/enrollments/${enrollmentId}/resubmit`, { method: 'POST' }),

  judges: () => request<User[]>('/judges'),
  createJudge: (body: {
    email: string
    name: string
    password: string
    school?: string
    expertise?: string
  }) => request<User>('/judges', { method: 'POST', body: JSON.stringify(body) }),
  setJudgeAvailability: (id: string, can_review: boolean) =>
    request<User>(`/judges/${id}/availability?can_review=${can_review}`, { method: 'PATCH' }),
  competitionReviewTasks: (cid: string) =>
    request<ReviewTask[]>(`/competitions/${cid}/review-tasks`),
  createReviewTask: (body: {
    competition_id: string
    submission_id: string
    reviewer_id: string
    due_at?: string
  }) => request<ReviewTask>('/review-tasks', { method: 'POST', body: JSON.stringify(body) }),

  myTasks: () => request<ReviewTask[]>('/review-tasks/mine'),
  claimReviewTask: (body: { competition_id: string; submission_id: string }) =>
    request<ReviewTask>('/review-tasks/claim', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  material: (taskId: string) => request<AnonymousMaterial>(`/review-tasks/${taskId}/material`),
  downloadMaterial: (taskId: string) =>
    downloadBlob(`/api/review-tasks/${taskId}/material/download`, `${taskId.slice(0, 8)}.bin`),
  score: (taskId: string, dimension: Record<string, number>, comment: string) =>
    request<{ id: string; total_score: number }>(`/review-tasks/${taskId}/score`, {
      method: 'POST',
      body: JSON.stringify({ dimension, comment }),
    }),

  progress: (cid: string) => request<ReviewProgress>(`/competitions/${cid}/review-progress`),
  progressByExpert: (cid: string) =>
    request<ExpertProgress[]>(`/competitions/${cid}/review-progress/by-expert`),
  resultRevisions: (cid: string) =>
    request<ResultRevision[]>(`/competitions/${cid}/result-revisions`),
  results: (cid: string) => request<ResultRow[]>(`/competitions/${cid}/results`),
  allResults: (cid: string) => request<ResultRow[]>(`/competitions/${cid}/results/all`),
  calculate: (cid: string, reason?: string) =>
    request<{ computed: number; skipped: string[]; results: ResultRow[]; revision_no?: number }>(
      `/competitions/${cid}/results/calculate${reason ? `?reason=${encodeURIComponent(reason)}` : ''}`,
      { method: 'POST' },
    ),
  publish: (cid: string) =>
    request<ResultRow[]>(`/competitions/${cid}/results/publish`, { method: 'POST' }),

  audit: (limit = 100) => request<AuditRow[]>(`/audit?limit=${limit}`),

  // ── 通知中心（FR-005）──
  myNotifications: (unreadOnly = false) =>
    request<Notification[]>(`/notifications/mine?unread_only=${unreadOnly}`),
  unreadCount: () => request<UnreadCount>('/notifications/mine/unread-count'),
  markNotificationRead: (id: string) =>
    request<Notification>(`/notifications/${id}/read`, { method: 'POST' }),
  markAllNotificationsRead: () =>
    request<{ updated: number }>('/notifications/mine/read-all', { method: 'POST' }),
  notificationRecipients: () => request<RecipientOption[]>('/notifications/recipients'),
  sendNotification: (body: NotificationCreate) =>
    request<Notification[]>('/notifications', { method: 'POST', body: JSON.stringify(body) }),
  dispatchNotifications: () =>
    request<{ dispatched: number }>('/notifications/dispatch', { method: 'POST' }),
  retryNotification: (id: string) =>
    request<Notification>(`/notifications/${id}/retry`, { method: 'POST' }),
  deleteNotification: (id: string) =>
    request<void>(`/notifications/${id}`, { method: 'DELETE' }),
  allNotifications: (params: { competition_id?: string; role?: string; unread_only?: boolean } = {}) => {
    const q = new URLSearchParams()
    if (params.competition_id) q.set('competition_id', params.competition_id)
    if (params.role) q.set('role', params.role)
    if (params.unread_only) q.set('unread_only', 'true')
    const s = q.toString()
    return request<Notification[]>(`/notifications${s ? `?${s}` : ''}`)
  },

  // ── 申诉（FR-020）──
  createAppeal: (body: { competition_id: string; team_id: string; reason: string }) =>
    request<Appeal>('/appeals', { method: 'POST', body: JSON.stringify(body) }),
  myAppeals: () => request<Appeal[]>('/appeals/mine'),
  competitionAppeals: (cid: string) => request<Appeal[]>(`/competitions/${cid}/appeals`),
  assignAppeal: (id: string, handlerId: string) =>
    request<Appeal>(`/appeals/${id}/assign`, {
      method: 'POST',
      body: JSON.stringify({ handler_id: handlerId }),
    }),
  decideAppeal: (
    id: string,
    decision: 'ACCEPTED' | 'REJECTED' | 'WITHDRAWN',
    resolution: string,
  ) =>
    request<Appeal>(`/appeals/${id}/decide`, {
      method: 'POST',
      body: JSON.stringify({ decision, resolution }),
    }),
  appealAttachments: (appealId: string) =>
    request<AppealAttachment[]>(`/appeals/${appealId}/attachments`),
  uploadAppealAttachment: (appealId: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<AppealAttachment>(`/appeals/${appealId}/attachments`, {
      method: 'POST',
      body: fd,
    })
  },
  downloadAppealAttachment: (appealId: string, attachment: AppealAttachment) =>
    downloadBlob(
      `/api/appeals/${appealId}/attachments/${attachment.id}/download`,
      attachment.display_name,
    ),

  // ── 评审异常与复核（FR-017 / FR-018）──
  reviewExceptions: (cid: string) =>
    request<ReviewException[]>(`/competitions/${cid}/review-exceptions`),
  createReviewException: (
    taskId: string,
    body: { exception_type: string; reason: string },
  ) =>
    request<ReviewException>(`/review-tasks/${taskId}/exceptions`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  resolveReviewException: (
    id: string,
    body: {
      action: 'REPLACE' | 'EXTEND' | 'MANUAL'
      handling_note: string
      replacement_reviewer_id?: string
      due_at?: string
    },
  ) =>
    request<ResolveOut>(`/review-exceptions/${id}/resolve`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  rechecks: (cid: string) => request<Recheck[]>(`/competitions/${cid}/rechecks`),
  createRecheck: (cid: string, body: { task_id: string; reason: string }) =>
    request<Recheck>(`/competitions/${cid}/rechecks`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  decideRecheck: (
    id: string,
    body: { dimension: Record<string, number>; comment: string },
  ) =>
    request<Recheck>(`/rechecks/${id}/decide`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // ── 统计（FR-026）──
  competitionStatistics: (cid: string) =>
    request<CompetitionStatistics>(`/competitions/${cid}/statistics`),
  statisticsOverview: () => request<OverviewStatistics>('/statistics/overview'),

  // ── 导出与归档（FR-025 / FR-027）──
  createExport: (cid: string, body: { data_kind: string; export_format: string }) =>
    request<ExportJob>(`/competitions/${cid}/exports`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  exports: (cid: string) => request<ExportJob[]>(`/competitions/${cid}/exports`),

  /**
   * 取导出文件内容供浏览器下载。后端摘要不回吐 content，
   * 统一走 GET /exports/{id}/content（带 token），media_type 由响应头给出。
   */
  exportContent: async (
    job: Pick<ExportJob, 'id' | 'export_format' | 'data_kind'>,
  ): Promise<{ blob: Blob; fileName: string }> => {
    const headers = new Headers()
    const token = tokenStore.get()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const resp = await fetch(`/api/exports/${job.id}/content`, { headers })
    if (resp.status === 401 && tokenStore.getRefresh()) {
      const fresh = await refreshAccessToken()
      if (fresh) {
        headers.set('Authorization', `Bearer ${fresh}`)
        const retried = await fetch(`/api/exports/${job.id}/content`, { headers })
        if (retried.ok) {
          if (job.export_format.toUpperCase() === 'ZIP') {
            return {
              blob: await retried.blob(),
              fileName: `competition-${job.id.slice(0, 8)}.zip`,
            }
          }
          const content = await retried.text()
          return {
            blob: new Blob([content], {
              type: 'text/csv; charset=utf-8',
            }),
            fileName: `${job.data_kind}-${job.id.slice(0, 8)}.csv`,
          }
        }
      }
    }
    if (!resp.ok) {
      let detail = `下载失败（${resp.status}）`
      try {
        const body = await resp.json()
        if (typeof body.detail === 'string') detail = body.detail
      } catch {
        /* 保持默认文案 */
      }
      throw new ApiError(detail, resp.status)
    }
    const format = job.export_format.toUpperCase()
    if (format === 'ZIP') {
      return {
        blob: await resp.blob(),
        fileName: `competition-${job.id.slice(0, 8)}.zip`,
      }
    }
    const content = await resp.text()
    const mediaType = format === 'JSON' ? 'application/json' : 'text/csv; charset=utf-8'
    const ext = format === 'JSON' ? 'json' : 'csv'
    return {
      blob: new Blob([content], { type: mediaType }),
      fileName: `${job.data_kind}-${job.id.slice(0, 8)}.${ext}`,
    }
  },

  archiveRecords: (cid: string) => request<ArchiveRecord[]>(`/competitions/${cid}/archive`),
  archiveCompetition: (cid: string, note?: string) =>
    request<ArchiveRecord>(`/competitions/${cid}/archive`, {
      method: 'POST',
      body: JSON.stringify({ note }),
    }),
  downloadArchiveSnapshot: (cid: string, archiveId: string) =>
    downloadBlob(
      `/api/competitions/${cid}/archive/${archiveId}/content`,
      `archive-${archiveId.slice(0, 8)}.json`,
    ),
  restoreArchive: (cid: string, archiveId: string) =>
    request<{ competition_id: string; title: string; source_archive_id: string }>(
      `/competitions/${cid}/archive/${archiveId}/restore`,
      { method: 'POST' },
    ),

  // ── 协作与复审（FR-028）──
  createTeamNote: (teamId: string, content: string) =>
    request<CollaborationNote>(`/teams/${teamId}/notes`, {
      method: 'POST',
      body: JSON.stringify({ content }),
    }),
  teamNotes: (teamId: string) => request<CollaborationNote[]>(`/teams/${teamId}/notes`),
  createRevisionReview: (
    cid: string,
    body: { team_id: string; submission_id: string; version_id: string; summary?: string },
  ) =>
    request<RevisionReview>(`/competitions/${cid}/revision-reviews`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  revisionReviews: (cid: string) =>
    request<RevisionReview[]>(`/competitions/${cid}/revision-reviews`),
  revisionReviewDetail: (id: string) => request<ReviewDetail>(`/revision-reviews/${id}`),
  addRevisionIssue: (reviewId: string, body: { description: string; version_id?: string }) =>
    request<RevisionIssue>(`/revision-reviews/${reviewId}/issues`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateRevisionIssue: (
    issueId: string,
    body: { status: string; resolution_note?: string; version_id?: string },
  ) =>
    request<RevisionIssue>(`/revision-issues/${issueId}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),

  // ── AI 预评级（ADVISORY，永不进入成绩）──
  /** 端点0：当前 AI 引擎状态（正在用哪个模型、是否在线） */
  aiStatus: () => request<AIStatus>('/ai/status'),
  /** 上传单篇论文即时评级（按 4 个一级 / 11 个二级指标标准，不落库） */
  aiQuickAssess: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<AIQuickAssessResult>('/ai/quick-assess', { method: 'POST', body: fd })
  },
  /** 端点1：触发该赛事全部已提交作品的预评级 */
  aiAssess: (competitionId: string) =>
    request<AssessSummary>(`/competitions/${competitionId}/ai/assess`, { method: 'POST' }),
  /** 端点2：单个作品评估 */
  aiAssessSubmission: (submissionId: string, versionId?: string) =>
    request<AIReviewOut>(
      `/submissions/${submissionId}/ai-assessment${versionId ? `?version_id=${versionId}` : ''}`,
      { method: 'POST' },
    ),
  /** 端点3：查询赛事的预评级结果 */
  aiAssessments: (competitionId: string, status?: string) =>
    request<AIReviewOut[]>(
      `/competitions/${competitionId}/ai/assessments${status ? `?status=${status}` : ''}`,
    ),
  /** 端点4：JUDGE 视角风险提示（绝不含分数） */
  aiRiskFlags: (taskId: string) =>
    request<AIRiskFlagsOut>(`/review-tasks/${taskId}/ai-risk-flags`),
  /** 端点5：触发确定性复审规则扫描 */
  aiEvaluateEscalations: (competitionId: string) =>
    request<EscalationOut[]>(`/competitions/${competitionId}/ai/escalations/evaluate`, {
      method: 'POST',
    }),
  /** 端点6：查询复审触发队列 */
  aiEscalations: (competitionId: string, status?: string) =>
    request<EscalationOut[]>(
      `/competitions/${competitionId}/ai/escalations${status ? `?status=${status}` : ''}`,
    ),
  /** 端点7：处理复审触发（标记已解决 / 忽略） */
  updateEscalation: (
    id: string,
    body: { status: 'RESOLVED' | 'DISMISSED'; note: string },
  ) =>
    request<EscalationOut>(`/ai/escalations/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),

  // ── 论文库：按赛事分类收集 + 同赛事全部论文批量评级 ──
  paperLibraryEvents: () => request<PaperLibraryEvent[]>('/paper-library/events'),
  paperLibraryPapers: (eventId: string) =>
    request<PaperLibraryPaper[]>(`/paper-library/events/${eventId}/papers`),
  paperLibraryUpload: (eventId: string, file: File, title?: string) => {
    const fd = new FormData()
    fd.append('file', file)
    if (title?.trim()) fd.append('title', title.trim())
    return request<PaperLibraryPaper>(`/paper-library/events/${eventId}/papers`, {
      method: 'POST',
      body: fd,
    })
  },
  paperLibraryAssess: (eventId: string) =>
    request<PaperLibraryBatchResult>(`/paper-library/events/${eventId}/assess`, {
      method: 'POST',
    }),
  paperLibraryPaperDetail: (paperId: string) =>
    request<PaperLibraryPaperDetail>(`/paper-library/papers/${paperId}`),
  paperLibraryDeletePaper: (paperId: string) =>
    request<{ deleted: boolean }>(`/paper-library/papers/${paperId}`, {
      method: 'DELETE',
    }),
}
