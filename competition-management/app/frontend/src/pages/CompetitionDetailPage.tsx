import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import dayjs, { type Dayjs } from 'dayjs'
import {
  Alert,
  App,
  Button,
  Card,
  DatePicker,
  Descriptions,
  Empty,
  Form,
  Input,
  InputNumber,
  List,
  Modal,
  Popconfirm,
  Select,
  Space,
  Statistic,
  Steps,
  Switch,
  Table,
  Tag,
  Typography,
  Upload,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'

import {
  api,
  type AdminSubmissionItem,
  type Announcement,
  type CompetitionPayload,
  type Enrollment,
  type ExpertProgress,
  type ProblemAttachment,
  type ProblemSet,
  type ReviewTask,
  type Submission,
} from '../api/client'
import { useAuth } from '../components/AuthContext'
import CountdownBadge from '../components/CountdownBadge'
import SubmissionModal from '../components/SubmissionModal'
import {
  ENROLLMENT_LABEL,
  SCHOOL_REVIEW_COLOR,
  SCHOOL_REVIEW_LABEL,
  SUBMISSION_LABEL,
  TASK_LABEL,
  formatBytes,
  stateColor,
  stateLabel,
} from '../lib/labels'

const MAIN_LINE = [
  'DRAFT',
  'REGISTRATION_OPEN',
  'REGISTRATION_CLOSED',
  'QUALIFICATION_REVIEW',
  'RUNNING',
  'SUBMISSION_OPEN',
  'SUBMISSION_CLOSED',
  'REVIEWING',
  'RESULT_PENDING',
  'RESULT_PUBLISHED',
  'APPEAL',
  'ARCHIVED',
]

const PRE_RUNNING_STATES = new Set([
  'DRAFT',
  'REGISTRATION_OPEN',
  'REGISTRATION_CLOSED',
  'QUALIFICATION_REVIEW',
])

function enrollmentStatusLabel(status: string): string {
  if (status === 'NEEDS_INFO') return '待补充材料'
  return ENROLLMENT_LABEL[status] ?? status
}

function enrollmentStatusColor(status: string): string {
  if (status === 'APPROVED') return 'success'
  if (status === 'REJECTED') return 'error'
  if (status === 'NEEDS_INFO') return 'warning'
  return 'processing'
}

function triggerBrowserDownload(blob: Blob, fileName: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = fileName
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

interface EditCompetitionFormValues {
  title: string
  edition?: string
  organizer?: string
  description?: string
  min_team_size?: number
  max_team_size?: number
  require_school_review?: boolean
  rule_profile_id?: string | null
  registration_opens_at?: Dayjs | null
  registration_closes_at?: Dayjs | null
  submission_opens_at?: Dayjs | null
  submission_closes_at?: Dayjs | null
  appeal_opens_at?: Dayjs | null
  appeal_closes_at?: Dayjs | null
}

export default function CompetitionDetailPage() {
  const { id = '' } = useParams()
  const { hasRole, user } = useAuth()
  const isAdmin = hasRole('ADMIN')
  const isStudent = hasRole('CAPTAIN', 'MEMBER')
  const { message, modal } = App.useApp()
  const qc = useQueryClient()

  const [reason, setReason] = useState('')
  const [editOpen, setEditOpen] = useState(false)
  const [editForm] = Form.useForm<EditCompetitionFormValues>()
  const [pauseOpen, setPauseOpen] = useState(false)
  const [pauseReason, setPauseReason] = useState('')

  const [annOpen, setAnnOpen] = useState(false)
  const [annForm] = Form.useForm<{ title: string; body: string }>()

  const [probOpen, setProbOpen] = useState(false)
  const [editingProblem, setEditingProblem] = useState<ProblemSet | null>(null)
  const [probForm] = Form.useForm<{
    code?: string
    title: string
    statement?: string
    is_published: boolean
  }>()

  const [downloadingAttId, setDownloadingAttId] = useState<string | null>(null)
  const [studentSubmission, setStudentSubmission] = useState<Submission | null>(null)

  const [reviewingEnrollment, setReviewingEnrollment] = useState<Enrollment | null>(null)
  const [reviewComment, setReviewComment] = useState('')
  const [overrideSubmission, setOverrideSubmission] = useState<AdminSubmissionItem | null>(null)
  const [overrideReason, setOverrideReason] = useState('')

  const [assignOpen, setAssignOpen] = useState(false)
  const [assignForm] = Form.useForm<{
    submission_id: string
    reviewer_id: string
    due_at?: Dayjs | null
  }>()

  const comp = useQuery({ queryKey: ['competition', id], queryFn: () => api.competition(id) })
  const meta = useQuery({ queryKey: ['lifecycle'], queryFn: api.lifecycle })
  const ruleProfiles = useQuery({
    queryKey: ['rule-profiles'],
    queryFn: api.ruleProfiles,
    enabled: isAdmin,
  })
  const announcements = useQuery({
    queryKey: ['announcements', id],
    queryFn: () => api.announcements(id),
    enabled: !!id,
  })
  const problems = useQuery({
    queryKey: ['problems', id],
    queryFn: () => api.problems(id),
    enabled: !!id,
  })
  const progress = useQuery({
    queryKey: ['progress', id],
    queryFn: () => api.progress(id),
    enabled: isAdmin && !!id,
  })
  const expertProgress = useQuery({
    queryKey: ['progress-expert', id],
    queryFn: () => api.progressByExpert(id),
    enabled: isAdmin && !!id,
  })
  const enrollments = useQuery({
    queryKey: ['enrollments', id],
    queryFn: () => api.enrollments(id),
    enabled: !!id,
  })
  const myTeams = useQuery({
    queryKey: ['my-teams'],
    queryFn: api.myTeams,
    enabled: isStudent,
  })

  const showReviewAssignment =
    isAdmin &&
    (comp.data?.state === 'SUBMISSION_CLOSED' || comp.data?.state === 'REVIEWING')

  const competitionSubmissions = useQuery({
    queryKey: ['competition-submissions', id],
    queryFn: () => api.competitionSubmissions(id),
    enabled: showReviewAssignment,
  })
  const competitionReviewTasks = useQuery({
    queryKey: ['competition-review-tasks', id],
    queryFn: () => api.competitionReviewTasks(id),
    enabled: showReviewAssignment,
  })
  const judges = useQuery({
    queryKey: ['judges'],
    queryFn: api.judges,
    enabled: showReviewAssignment,
  })

  const transition = useMutation({
    mutationFn: ({ target, why }: { target: string; why?: string }) =>
      api.transition(id, target, why),
    onSuccess: (r) => {
      message.success(`已迁移到「${stateLabel(r.competition.state)}」`)
      setReason('')
      void qc.invalidateQueries({ queryKey: ['competition', id] })
      void qc.invalidateQueries({ queryKey: ['competitions'] })
      void qc.invalidateQueries({ queryKey: ['problems', id] })
      void qc.invalidateQueries({ queryKey: ['audit'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const updateCompetition = useMutation({
    mutationFn: (v: EditCompetitionFormValues) => {
      const payload: Partial<CompetitionPayload> = {
        title: v.title.trim(),
        edition: v.edition?.trim() || null,
        organizer: v.organizer?.trim() || null,
        description: v.description?.trim() || null,
        min_team_size: v.min_team_size,
        max_team_size: v.max_team_size,
        require_school_review: v.require_school_review,
        registration_opens_at: v.registration_opens_at
          ? v.registration_opens_at.toISOString()
          : null,
        registration_closes_at: v.registration_closes_at
          ? v.registration_closes_at.toISOString()
          : null,
        submission_opens_at: v.submission_opens_at
          ? v.submission_opens_at.toISOString()
          : null,
        submission_closes_at: v.submission_closes_at
          ? v.submission_closes_at.toISOString()
          : null,
        appeal_opens_at: v.appeal_opens_at
          ? v.appeal_opens_at.toISOString()
          : null,
        appeal_closes_at: v.appeal_closes_at
          ? v.appeal_closes_at.toISOString()
          : null,
        rule_profile_id: v.rule_profile_id ?? null,
      }
      return api.updateCompetition(id, payload)
    },
    onSuccess: () => {
      message.success('赛事信息已更新')
      setEditOpen(false)
      void qc.invalidateQueries({ queryKey: ['competition', id] })
      void qc.invalidateQueries({ queryKey: ['competitions'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const pauseComp = useMutation({
    mutationFn: (why: string) => api.pauseCompetition(id, why),
    onSuccess: () => {
      message.success('赛事已暂停')
      setPauseOpen(false)
      setPauseReason('')
      void qc.invalidateQueries({ queryKey: ['competition', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const remindReviewers = useMutation({
    mutationFn: () => api.reviewReminders(id),
    onSuccess: (res) => {
      message.success(
        `已向 ${res.reviewers} 位专家发送提醒（待办 ${res.tasks} 项，其中逾期 ${res.overdue} 项）`,
      )
    },
    onError: (e: Error) => message.error(e.message),
  })

  const resumeComp = useMutation({
    mutationFn: () => api.resumeCompetition(id),
    onSuccess: () => {
      message.success('赛事已恢复')
      void qc.invalidateQueries({ queryKey: ['competition', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const createAnnouncement = useMutation({
    mutationFn: (v: { title: string; body: string }) =>
      api.createAnnouncement(id, { title: v.title.trim(), body: v.body.trim() }),
    onSuccess: () => {
      message.success('公告已发布')
      setAnnOpen(false)
      annForm.resetFields()
      void qc.invalidateQueries({ queryKey: ['announcements', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const withdrawAnnouncement = useMutation({
    mutationFn: (aid: string) => api.withdrawAnnouncement(id, aid),
    onSuccess: () => {
      message.success('公告已撤回')
      void qc.invalidateQueries({ queryKey: ['announcements', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const createProblem = useMutation({
    mutationFn: (v: { code: string; title: string; statement?: string; is_published: boolean }) =>
      api.createProblem(id, {
        code: v.code.trim(),
        title: v.title.trim(),
        statement: v.statement ?? '',
        is_published: v.is_published,
      }),
    onSuccess: () => {
      message.success('赛题已创建')
      setProbOpen(false)
      probForm.resetFields()
      void qc.invalidateQueries({ queryKey: ['problems', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const updateProblem = useMutation({
    mutationFn: ({
      pid,
      body,
    }: {
      pid: string
      body: { title?: string; statement?: string; is_published?: boolean }
    }) => api.updateProblem(id, pid, body),
    onSuccess: () => {
      message.success('赛题已更新')
      setEditingProblem(null)
      setProbOpen(false)
      probForm.resetFields()
      void qc.invalidateQueries({ queryKey: ['problems', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const deleteProblem = useMutation({
    mutationFn: (pid: string) => api.deleteProblem(id, pid),
    onSuccess: () => {
      message.success('赛题已删除')
      void qc.invalidateQueries({ queryKey: ['problems', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const uploadAttachment = useMutation({
    mutationFn: ({ pid, file }: { pid: string; file: File }) =>
      api.uploadProblemAttachment(id, pid, file),
    onSuccess: () => {
      message.success('附件已上传')
      void qc.invalidateQueries({ queryKey: ['problems', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const deleteAttachment = useMutation({
    mutationFn: ({ pid, aid }: { pid: string; aid: string }) =>
      api.deleteProblemAttachment(id, pid, aid),
    onSuccess: () => {
      message.success('附件已删除')
      void qc.invalidateQueries({ queryKey: ['problems', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const openStudentSubmission = useMutation({
    mutationFn: (enrollmentId: string) => api.createSubmission(enrollmentId),
    onSuccess: (sub) => setStudentSubmission(sub),
    onError: (e: Error) => message.error(e.message),
  })

  const reviewEnrollment = useMutation({
    mutationFn: ({ eid, status, comment }: { eid: string; status: string; comment?: string }) =>
      api.reviewEnrollment(eid, status, comment),
    onSuccess: () => {
      message.success('已更新报名审核状态')
      setReviewingEnrollment(null)
      setReviewComment('')
      void qc.invalidateQueries({ queryKey: ['enrollments', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const adminOverride = useMutation({
    mutationFn: ({ submissionId, reason }: { submissionId: string; reason: string }) =>
      api.adminOverrideSubmit(submissionId, reason),
    onSuccess: () => {
      message.success('作品已由管理员特批提交')
      setOverrideSubmission(null)
      setOverrideReason('')
      void qc.invalidateQueries({ queryKey: ['competition-submissions', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const createReviewTask = useMutation({
    mutationFn: (v: { submission_id: string; reviewer_id: string; due_at?: Dayjs | null }) =>
      api.createReviewTask({
        competition_id: id,
        submission_id: v.submission_id,
        reviewer_id: v.reviewer_id,
        due_at: v.due_at ? v.due_at.toISOString() : undefined,
      }),
    onSuccess: () => {
      message.success('评审任务已分配')
      setAssignOpen(false)
      assignForm.resetFields()
      void qc.invalidateQueries({ queryKey: ['competition-review-tasks', id] })
      void qc.invalidateQueries({ queryKey: ['progress', id] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const calculate = useMutation({
    mutationFn: () => api.calculate(id),
    onSuccess: (r) =>
      message.success(
        `已汇总 ${r.computed} 支队伍${r.skipped.length ? `，跳过 ${r.skipped.length} 项` : ''}`,
      ),
    onError: (e: Error) => message.error(e.message),
  })

  const publish = useMutation({
    mutationFn: () => api.publish(id),
    onSuccess: (rows) => message.success(`已发布 ${rows.length} 条成绩`),
    onError: (e: Error) => message.error(e.message),
  })

  const handleDownloadAttachment = async (pid: string, att: ProblemAttachment) => {
    setDownloadingAttId(att.id)
    try {
      const { blob, fileName } = await api.downloadProblemAttachment(id, pid, att.id)
      triggerBrowserDownload(blob, fileName)
    } catch (e) {
      message.error(e instanceof Error ? e.message : '下载失败')
    } finally {
      setDownloadingAttId(null)
    }
  }

  if (comp.isLoading || !comp.data) return <Card loading />

  const c = comp.data
  const isArchived = c.state === 'ARCHIVED'
  const allowed = meta.data?.transitions[c.state] ?? []
  const stepIndex = MAIN_LINE.indexOf(c.state)
  const visibleAnnouncements = (announcements.data ?? []).filter((a) => !a.is_withdrawn)
  const problemsVisibleToStudent = !PRE_RUNNING_STATES.has(c.state)
  const visibleProblems = isAdmin
    ? (problems.data ?? [])
    : (problems.data ?? []).filter((p) => p.is_published)

  const approvedEnrollment = isStudent
    ? (enrollments.data ?? []).find((e) => e.status === 'APPROVED')
    : undefined
  const studentTeam = (myTeams.data ?? []).find((t) => t.id === approvedEnrollment?.team_id)
  const studentTeamRole =
    studentTeam?.members.find((m) => m.user_id === user?.id)?.role_in_team ?? null
  const canStudentSubmit = c.state === 'RUNNING' || c.state === 'SUBMISSION_OPEN'

  function confirmForce(target: string) {
    if (allowed.includes('ARCHIVED') && target === 'ARCHIVED' && !reason.trim()) {
      message.warning('强制归档必须填写原因')
      return
    }
    modal.confirm({
      title: `确认迁移到「${stateLabel(target)}」？`,
      content: reason ? `原因：${reason}` : '该操作会写入审计日志。',
      onOk: () => transition.mutateAsync({ target, why: reason || undefined }),
    })
  }

  function openEditCompetitionModal() {
    editForm.setFieldsValue({
      title: c.title,
      edition: c.edition ?? undefined,
      organizer: c.organizer ?? undefined,
      description: c.description ?? undefined,
      min_team_size: c.min_team_size,
      max_team_size: c.max_team_size,
      require_school_review: c.require_school_review,
      registration_opens_at: c.registration_opens_at ? dayjs(c.registration_opens_at) : null,
      registration_closes_at: c.registration_closes_at ? dayjs(c.registration_closes_at) : null,
      submission_opens_at: c.submission_opens_at ? dayjs(c.submission_opens_at) : null,
      submission_closes_at: c.submission_closes_at ? dayjs(c.submission_closes_at) : null,
      appeal_opens_at: c.appeal_opens_at ? dayjs(c.appeal_opens_at) : null,
      appeal_closes_at: c.appeal_closes_at ? dayjs(c.appeal_closes_at) : null,
      rule_profile_id: c.rule_profile_id ?? null,
    })
    setEditOpen(true)
  }

  function openNewProblemModal() {
    setEditingProblem(null)
    probForm.resetFields()
    probForm.setFieldsValue({ is_published: true })
    setProbOpen(true)
  }

  function openEditProblemModal(p: ProblemSet) {
    setEditingProblem(p)
    probForm.setFieldsValue({
      code: p.code,
      title: p.title,
      statement: p.statement,
      is_published: p.is_published,
    })
    setProbOpen(true)
  }

  const adminSubmissionColumns: ColumnsType<AdminSubmissionItem> = [
    {
      title: '队伍',
      dataIndex: 'team_name',
      render: (name: string, row) => (
        <Space>
          <span>{name}</span>
          {row.team_school && <Tag>{row.team_school}</Tag>}
        </Space>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 110,
      render: (s: string) => (
        <Tag color={s === 'SUBMITTED' ? 'success' : s === 'LOCKED' ? 'default' : 'warning'}>
          {SUBMISSION_LABEL[s] ?? s}
        </Tag>
      ),
    },
    {
      title: '学校审核',
      dataIndex: 'school_review_status',
      width: 120,
      render: (s: string) => (
        <Tag color={SCHOOL_REVIEW_COLOR[s] ?? 'default'}>{SCHOOL_REVIEW_LABEL[s] ?? s}</Tag>
      ),
    },
    {
      title: '版本数',
      dataIndex: 'version_count',
      width: 90,
    },
    {
      title: '最近提交时间',
      dataIndex: 'submitted_at',
      width: 170,
      render: (v: string | null) => (v ? new Date(v).toLocaleString('zh-CN') : '—'),
    },
    {
      title: '操作',
      key: 'actions',
      width: 190,
      render: (_: unknown, row) => (
        <Space size={0} wrap>
          <Button
            type="link"
            size="small"
            onClick={() => {
              assignForm.setFieldsValue({ submission_id: row.id })
              setAssignOpen(true)
            }}
          >
            分配评审
          </Button>
          {['SUBMITTED', 'LOCKED'].includes(row.status) && (
            <Button
              type="link"
              size="small"
              onClick={() => {
                void api
                  .downloadSubmittedPaper(id, row.id)
                  .then(({ blob, fileName }) => triggerBrowserDownload(blob, fileName))
                  .catch((e: Error) => message.error(e.message))
              }}
            >
              下载论文
            </Button>
          )}
          {!['SUBMITTED', 'LOCKED'].includes(row.status) && (
            <Button
              type="link"
              size="small"
              onClick={() => {
                setOverrideReason('')
                setOverrideSubmission(row)
              }}
            >
              特批提交
            </Button>
          )}
        </Space>
      ),
    },
  ]

  const reviewTaskColumns: ColumnsType<ReviewTask> = [
    {
      title: '材料编号',
      dataIndex: 'material_ref',
      width: 160,
      render: (ref: string) => <Tag color="blue">{ref}</Tag>,
    },
    {
      title: '评审专家',
      key: 'reviewer',
      render: (_: unknown, row) => (
        <Space>
          <span>{row.reviewer_name ?? row.reviewer_id.slice(0, 8)}</span>
          {row.reviewer_email && (
            <Typography.Text type="secondary">{row.reviewer_email}</Typography.Text>
          )}
        </Space>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 110,
      render: (s: string) => (
        <Tag color={s === 'SUBMITTED' ? 'success' : s === 'OVERDUE' ? 'error' : 'default'}>
          {s === 'REPLACED' ? '已替换' : (TASK_LABEL[s] ?? s)}
        </Tag>
      ),
    },
    {
      title: '截止时间',
      dataIndex: 'due_at',
      width: 170,
      render: (v: string | null) => (v ? new Date(v).toLocaleString('zh-CN') : '未设置'),
    },
  ]

  const activeJudges = (judges.data ?? []).filter((j) => j.can_review)

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div className="mmcm-hero-banner mmcm-grid-bg">
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
            <Space direction="vertical" size={6}>
              <Space wrap size={8}>
                <Tag color={stateColor(c.state)}>{stateLabel(c.state)}</Tag>
                {c.is_paused && <Tag color="error">已暂停</Tag>}
                {c.require_school_review && <Tag color="cyan">提交前学校审核已开启</Tag>}
                {c.edition && <span className="mmcm-hero-chip">{c.edition}</span>}
                {c.organizer && <span className="mmcm-hero-chip">{c.organizer}</span>}
              </Space>
              <Typography.Title level={3} style={{ margin: 0, color: '#ffffff' }}>
                {c.title}
              </Typography.Title>
            </Space>
            <Space wrap>
              <CountdownBadge
                submissionClosesAt={c.submission_closes_at}
                state={c.state}
                variant="banner"
              />
              {isAdmin && (
                <>
                  <Button disabled={isArchived} onClick={openEditCompetitionModal}>
                    编辑赛事
                  </Button>
                  {!isArchived &&
                    (c.is_paused ? (
                      <Button loading={resumeComp.isPending} onClick={() => resumeComp.mutate()}>
                        恢复赛事
                      </Button>
                    ) : (
                      <Button danger onClick={() => setPauseOpen(true)}>
                        暂停赛事
                      </Button>
                    ))}
                </>
              )}
            </Space>
          </div>
          {c.description && (
            <Typography.Paragraph style={{ marginBottom: 0, color: '#cbd5e1', maxWidth: 920 }}>
              {c.description}
            </Typography.Paragraph>
          )}
        </Space>
      </div>

      <Card className="mmcm-card">
        <Space direction="vertical" size={14} style={{ width: '100%' }}>
          <div style={{ overflowX: 'auto', paddingBottom: 4 }}>
            <Steps
              size="small"
              current={stepIndex < 0 ? 0 : stepIndex}
              items={MAIN_LINE.map((s) => ({ title: stateLabel(s) }))}
              style={{ marginTop: 4, minWidth: 1080 }}
            />
          </div>

          {c.is_paused && (
            <Alert
              type="warning"
              showIcon
              message="赛事已暂停"
              description={`暂停原因：${c.pause_reason ?? '—'}。暂停期间禁止状态迁移、建队报名、上传提交与评审操作。`}
            />
          )}
          <Descriptions size="small" column={{ xs: 1, sm: 2, md: 3 }}>
            <Descriptions.Item label="届次">{c.edition ?? '—'}</Descriptions.Item>
            <Descriptions.Item label="主办方">{c.organizer ?? '—'}</Descriptions.Item>
            <Descriptions.Item label="队伍规模">
              {c.min_team_size}–{c.max_team_size} 人
            </Descriptions.Item>
            <Descriptions.Item label="报名时间">
              {c.registration_opens_at
                ? `${new Date(c.registration_opens_at).toLocaleDateString('zh-CN')} 至 ${
                    c.registration_closes_at
                      ? new Date(c.registration_closes_at).toLocaleDateString('zh-CN')
                      : '—'
                  }`
                : '未设置'}
            </Descriptions.Item>
            <Descriptions.Item label="开赛 / 提交开始">
              {c.submission_opens_at
                ? new Date(c.submission_opens_at).toLocaleString('zh-CN')
                : '未设置'}
            </Descriptions.Item>
            <Descriptions.Item label="提交截止">
              {c.submission_closes_at
                ? new Date(c.submission_closes_at).toLocaleString('zh-CN')
                : '未设置'}
            </Descriptions.Item>
            <Descriptions.Item label="允许的下一步">
              {allowed.length ? allowed.map((s) => stateLabel(s)).join(' / ') : '无（终态）'}
            </Descriptions.Item>
          </Descriptions>

          {isAdmin && allowed.length > 0 && (
            <Card size="small" title="状态迁移" type="inner">
              <Space direction="vertical" size={10} style={{ width: '100%' }}>
                <Input.TextArea
                  rows={2}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="迁移原因（强制归档时必填，其他情况可选）"
                />
                <Space wrap>
                  {allowed.map((s) => (
                    <Button
                      key={s}
                      type={s === 'ARCHIVED' ? 'default' : 'primary'}
                      danger={s === 'ARCHIVED'}
                      loading={transition.isPending}
                      onClick={() => confirmForce(s)}
                    >
                      迁到「{stateLabel(s)}」
                    </Button>
                  ))}
                </Space>
              </Space>
            </Card>
          )}
        </Space>
      </Card>

      {isStudent && c.state === 'REGISTRATION_OPEN' && (
        <Card title="参赛报名" size="small">
          <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
            <Typography.Text>
              当前处于报名开放阶段，请前往「我的队伍」创建队伍并提交报名申请。
            </Typography.Text>
            <Link to="/my-team">
              <Button type="primary">前往我的队伍</Button>
            </Link>
          </Space>
        </Card>
      )}

      {isStudent && approvedEnrollment && (canStudentSubmit || problemsVisibleToStudent) && (
        <Card title="我的参赛作品提交" size="small">
          <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
            <Space direction="vertical" size={2}>
              <Typography.Text>
                队伍「{approvedEnrollment.team_name ?? approvedEnrollment.team_id}」已通过报名审核。
              </Typography.Text>
              {c.submission_closes_at && (
                <Typography.Text type="secondary">
                  提交截止时间：{new Date(c.submission_closes_at).toLocaleString('zh-CN')}
                </Typography.Text>
              )}
            </Space>
            <Button
              type={canStudentSubmit && studentTeamRole === 'CAPTAIN' ? 'primary' : 'default'}
              loading={openStudentSubmission.isPending}
              onClick={() => openStudentSubmission.mutate(approvedEnrollment.id)}
            >
              {canStudentSubmit && studentTeamRole === 'CAPTAIN' ? '上传 / 提交作品' : '查看提交记录'}
            </Button>
          </Space>
        </Card>
      )}

      <Card
        title="公告"
        size="small"
        extra={
          isAdmin && (
            <Button
              type="primary"
              size="small"
              onClick={() => {
                annForm.resetFields()
                setAnnOpen(true)
              }}
            >
              发布公告
            </Button>
          )
        }
      >
        <List
          loading={announcements.isLoading}
          dataSource={visibleAnnouncements}
          locale={{ emptyText: <Empty description="暂无公告" /> }}
          renderItem={(a: Announcement) => (
            <List.Item
              actions={
                isAdmin
                  ? [
                      <Popconfirm
                        key="withdraw"
                        title="确认撤回该公告？"
                        description="撤回后参赛者将不再看到此公告。"
                        onConfirm={() => withdrawAnnouncement.mutate(a.id)}
                      >
                        <Button type="link" size="small" danger>
                          撤回
                        </Button>
                      </Popconfirm>,
                    ]
                  : []
              }
            >
              <List.Item.Meta
                title={
                  <Space wrap>
                    <span>{a.title}</span>
                    <Typography.Text type="secondary" style={{ fontSize: 12, fontWeight: 400 }}>
                      {new Date(a.created_at).toLocaleString('zh-CN')}
                    </Typography.Text>
                  </Space>
                }
                description={
                  <Typography.Paragraph style={{ marginBottom: 0, whiteSpace: 'pre-wrap' }}>
                    {a.body}
                  </Typography.Paragraph>
                }
              />
            </List.Item>
          )}
        />
      </Card>

      <Card
        title="赛题与附件"
        size="small"
        extra={
          isAdmin && (
            <Button
              type="primary"
              size="small"
              disabled={isArchived}
              onClick={openNewProblemModal}
            >
              新增赛题
            </Button>
          )
        }
      >
        {!isAdmin && !problemsVisibleToStudent ? (
          <Alert
            type="info"
            showIcon
            message="比赛进入「比赛进行中」阶段后开放赛题下载"
          />
        ) : visibleProblems.length === 0 ? (
          <Empty description={isAdmin ? '暂未添加赛题' : '暂未公布赛题'} />
        ) : (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            {visibleProblems.map((p) => (
              <Card
                key={p.id}
                type="inner"
                size="small"
                title={
                  <Space>
                    <Tag color="blue">{p.code} 题</Tag>
                    <span>{p.title}</span>
                    {isAdmin && (
                      <Tag color={p.is_published ? 'success' : 'default'}>
                        {p.is_published ? '已发布' : '未发布'}
                      </Tag>
                    )}
                  </Space>
                }
                extra={
                  isAdmin && (
                    <Space size={8} wrap>
                      <Switch
                        size="small"
                        checked={p.is_published}
                        disabled={isArchived}
                        checkedChildren="已发布"
                        unCheckedChildren="草稿"
                        onChange={(checked) =>
                          updateProblem.mutate({ pid: p.id, body: { is_published: checked } })
                        }
                      />
                      <Button
                        type="link"
                        size="small"
                        disabled={isArchived}
                        onClick={() => openEditProblemModal(p)}
                      >
                        编辑
                      </Button>
                      <Popconfirm
                        title={`确认删除「${p.code} 题：${p.title}」？`}
                        onConfirm={() => deleteProblem.mutate(p.id)}
                      >
                        <Button type="link" size="small" danger disabled={isArchived}>
                          删除
                        </Button>
                      </Popconfirm>
                    </Space>
                  )
                }
              >
                <Space direction="vertical" size={10} style={{ width: '100%' }}>
                  {p.statement && (
                    <Typography.Paragraph style={{ marginBottom: 0, whiteSpace: 'pre-wrap' }}>
                      {p.statement}
                    </Typography.Paragraph>
                  )}

                  <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
                    <Typography.Text strong style={{ fontSize: 13 }}>
                      赛题附件（{p.attachments.length}）
                    </Typography.Text>
                    {isAdmin && !isArchived && (
                      <Upload
                        showUploadList={false}
                        beforeUpload={(file) => {
                          uploadAttachment.mutate({ pid: p.id, file })
                          return false
                        }}
                      >
                        <Button size="small" loading={uploadAttachment.isPending}>
                          上传附件
                        </Button>
                      </Upload>
                    )}
                  </Space>

                  {p.attachments.length === 0 ? (
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      暂无附件
                    </Typography.Text>
                  ) : (
                    <List
                      size="small"
                      bordered
                      dataSource={p.attachments}
                      renderItem={(att) => (
                        <List.Item
                          actions={[
                            <Button
                              key="dl"
                              type="link"
                              size="small"
                              loading={downloadingAttId === att.id}
                              onClick={() => void handleDownloadAttachment(p.id, att)}
                            >
                              下载
                            </Button>,
                            ...(isAdmin && !isArchived
                              ? [
                                  <Popconfirm
                                    key="del"
                                    title={`确认删除附件「${att.display_name}」？`}
                                    onConfirm={() =>
                                      deleteAttachment.mutate({ pid: p.id, aid: att.id })
                                    }
                                  >
                                    <Button type="link" size="small" danger>
                                      删除
                                    </Button>
                                  </Popconfirm>,
                                ]
                              : []),
                          ]}
                        >
                          <Space>
                            <span>{att.display_name}</span>
                            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                              {formatBytes(att.file_size)}
                            </Typography.Text>
                          </Space>
                        </List.Item>
                      )}
                    />
                  )}
                </Space>
              </Card>
            ))}
          </Space>
        )}
      </Card>

      {isAdmin && (
        <>
          {showReviewAssignment && (
            <Card
              title="作品列表与评审任务分配"
              size="small"
              extra={
                <Button
                  type="primary"
                  size="small"
                  onClick={() => {
                    assignForm.resetFields()
                    setAssignOpen(true)
                  }}
                >
                  分配评审任务
                </Button>
              }
            >
              <Space direction="vertical" size={16} style={{ width: '100%' }}>
                <div>
                  <Typography.Text strong style={{ display: 'block', marginBottom: 8 }}>
                    参赛作品提交列表
                  </Typography.Text>
                  <Table
                    rowKey="id"
                    size="small"
                    loading={competitionSubmissions.isLoading}
                    columns={adminSubmissionColumns}
                    dataSource={competitionSubmissions.data ?? []}
                    pagination={{ pageSize: 10, showSizeChanger: false }}
                    locale={{ emptyText: <Empty description="暂无作品提交记录" /> }}
                  />
                </div>

                <div>
                  <Typography.Text strong style={{ display: 'block', marginBottom: 8 }}>
                    已分配评审任务
                  </Typography.Text>
                  <Table
                    rowKey="id"
                    size="small"
                    loading={competitionReviewTasks.isLoading}
                    columns={reviewTaskColumns}
                    dataSource={competitionReviewTasks.data ?? []}
                    pagination={{ pageSize: 10, showSizeChanger: false }}
                    locale={{ emptyText: <Empty description="暂未分配评审任务" /> }}
                  />
                </div>
              </Space>
            </Card>
          )}

          <Card title="评审与成绩" size="small">
            <Space size="large" wrap direction="vertical" style={{ width: '100%' }}>
              <Space size="large" wrap>
                <Statistic title="评审任务" value={progress.data?.total_tasks ?? 0} />
                <Statistic title="已完成" value={progress.data?.submitted ?? 0} />
                <Statistic title="待评审" value={progress.data?.assigned ?? 0} />
                <Statistic title="已逾期" value={progress.data?.overdue ?? 0} />
                <Statistic
                  title="完成率"
                  value={Math.round((progress.data?.completion_rate ?? 0) * 100)}
                  suffix="%"
                />
              </Space>
              <Table<ExpertProgress>
                rowKey="reviewer_id"
                size="small"
                loading={expertProgress.isLoading}
                dataSource={expertProgress.data ?? []}
                pagination={false}
                locale={{ emptyText: <Empty description="暂无专家评审任务" /> }}
                columns={[
                  {
                    title: '评审专家',
                    render: (_: unknown, r: ExpertProgress) =>
                      r.reviewer_name ?? r.reviewer_email ?? r.reviewer_id.slice(0, 8),
                  },
                  { title: '任务数', dataIndex: 'total_tasks', width: 80 },
                  { title: '已完成', dataIndex: 'submitted', width: 80 },
                  { title: '已逾期', dataIndex: 'overdue', width: 80 },
                  {
                    title: '完成率',
                    dataIndex: 'completion_rate',
                    width: 90,
                    render: (v: number) => `${Math.round(v * 100)}%`,
                  },
                ]}
              />
              <Space wrap>
                <Button loading={remindReviewers.isPending} onClick={() => remindReviewers.mutate()}>
                  发送评审提醒
                </Button>
                <Button loading={calculate.isPending} onClick={() => calculate.mutate()}>
                  汇总成绩
                </Button>
                <Button
                  type="primary"
                  loading={publish.isPending}
                  onClick={() =>
                    modal.confirm({
                      title: '发布成绩？',
                      content: '发布后参赛方即可查询，且不能撤销。',
                      onOk: () => publish.mutateAsync(),
                    })
                  }
                >
                  发布成绩
                </Button>
              </Space>
            </Space>
          </Card>

          <Card title="报名审核" size="small">
            <List
              dataSource={enrollments.data ?? []}
              locale={{ emptyText: <Empty description="暂无报名记录" /> }}
              renderItem={(e: Enrollment) => (
                <List.Item
                  actions={[
                    <Button
                      key="review"
                      type="link"
                      size="small"
                      onClick={() => {
                        setReviewingEnrollment(e)
                        setReviewComment(e.review_comment ?? '')
                      }}
                    >
                      {e.status === 'PENDING' || e.status === 'NEEDS_INFO' ? '审核' : '调整审核'}
                    </Button>,
                  ]}
                >
                  <List.Item.Meta
                    title={
                      <Space wrap>
                        <span>{e.team_name ?? `队伍 ${e.team_id.slice(0, 8)}…`}</span>
                        {e.team_school && <Tag>{e.team_school}</Tag>}
                      </Space>
                    }
                    description={
                      <Space wrap>
                        <Tag color={enrollmentStatusColor(e.status)}>
                          {enrollmentStatusLabel(e.status)}
                        </Tag>
                        {e.review_comment && <span>{e.review_comment}</span>}
                      </Space>
                    }
                  />
                </List.Item>
              )}
            />
          </Card>
        </>
      )}

      <Modal
        title="暂停赛事"
        open={pauseOpen}
        onCancel={() => setPauseOpen(false)}
        onOk={() => pauseComp.mutate(pauseReason.trim())}
        confirmLoading={pauseComp.isPending}
        okButtonProps={{ disabled: pauseReason.trim().length < 2 }}
        okText="确认暂停"
        cancelText="取消"
      >
        <Typography.Paragraph type="secondary">
          暂停后保留当前生命周期状态，但会禁止状态迁移、建队报名、上传提交与评审操作。
        </Typography.Paragraph>
        <Input.TextArea
          rows={3}
          value={pauseReason}
          onChange={(e) => setPauseReason(e.target.value)}
          placeholder="请填写暂停原因（至少 2 个字）"
        />
      </Modal>

      <Modal
        title="编辑赛事"
        open={editOpen}
        onCancel={() => setEditOpen(false)}
        onOk={() => editForm.submit()}
        confirmLoading={updateCompetition.isPending}
        width={640}
        destroyOnClose
      >
        <Form
          form={editForm}
          layout="vertical"
          onFinish={(v) => updateCompetition.mutate(v)}
        >
          <Form.Item
            name="title"
            label="赛事名称"
            rules={[{ required: true, message: '请输入赛事名称' }]}
          >
            <Input />
          </Form.Item>
          <Space style={{ width: '100%' }} size={12} wrap>
            <Form.Item name="edition" label="届次" style={{ width: 200 }}>
              <Input placeholder="例如：2026 春季" />
            </Form.Item>
            <Form.Item name="organizer" label="主办方" style={{ width: 260 }}>
              <Input />
            </Form.Item>
          </Space>
          <Space style={{ width: '100%' }} size={12} wrap>
            <Form.Item name="min_team_size" label="最少人数">
              <InputNumber min={1} max={10} />
            </Form.Item>
            <Form.Item name="max_team_size" label="最多人数">
              <InputNumber min={1} max={10} />
            </Form.Item>
            <Form.Item
              name="require_school_review"
              label="提交前学校审核"
              valuePropName="checked"
            >
              <Switch checkedChildren="开启" unCheckedChildren="关闭" />
            </Form.Item>
          </Space>
          <Space style={{ width: '100%' }} size={12} wrap>
            <Form.Item name="registration_opens_at" label="报名开始时间">
              <DatePicker showTime />
            </Form.Item>
            <Form.Item name="registration_closes_at" label="报名截止时间">
              <DatePicker showTime />
            </Form.Item>
          </Space>
          <Space style={{ width: '100%' }} size={12} wrap>
            <Form.Item name="submission_opens_at" label="提交开始时间">
              <DatePicker showTime />
            </Form.Item>
            <Form.Item name="submission_closes_at" label="提交截止时间">
              <DatePicker showTime />
            </Form.Item>
          </Space>
          <Space style={{ width: '100%' }} size={12} wrap>
            <Form.Item name="appeal_opens_at" label="申诉开始时间">
              <DatePicker showTime />
            </Form.Item>
            <Form.Item name="appeal_closes_at" label="申诉截止时间">
              <DatePicker showTime />
            </Form.Item>
          </Space>
          <Form.Item name="rule_profile_id" label="规则档案（评分细则 / 汇总策略 / AI 阈值）">
            <Select
              allowClear
              placeholder="留空使用默认评分细则"
              options={(ruleProfiles.data ?? []).map((p) => ({
                value: p.id,
                label: `${p.name} · v${p.version}（${p.aggregation}）`,
              }))}
            />
          </Form.Item>
          <Form.Item name="description" label="赛事简介">
            <Input.TextArea rows={3} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="发布公告"
        open={annOpen}
        onCancel={() => setAnnOpen(false)}
        onOk={() => annForm.submit()}
        confirmLoading={createAnnouncement.isPending}
        destroyOnClose
      >
        <Form
          form={annForm}
          layout="vertical"
          onFinish={(v) => createAnnouncement.mutate(v)}
        >
          <Form.Item
            name="title"
            label="公告标题"
            rules={[{ required: true, message: '请输入公告标题' }]}
          >
            <Input />
          </Form.Item>
          <Form.Item
            name="body"
            label="公告正文"
            rules={[{ required: true, message: '请输入公告正文' }]}
          >
            <Input.TextArea rows={4} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={editingProblem ? `编辑赛题 · ${editingProblem.code} 题` : '新增赛题'}
        open={probOpen}
        onCancel={() => {
          setProbOpen(false)
          setEditingProblem(null)
        }}
        onOk={() => probForm.submit()}
        confirmLoading={createProblem.isPending || updateProblem.isPending}
        width={640}
        destroyOnClose
      >
        <Form
          form={probForm}
          layout="vertical"
          onFinish={(v) => {
            if (editingProblem) {
              updateProblem.mutate({
                pid: editingProblem.id,
                body: {
                  title: v.title.trim(),
                  statement: v.statement ?? '',
                  is_published: v.is_published,
                },
              })
            } else {
              createProblem.mutate({
                code: v.code ?? '',
                title: v.title,
                statement: v.statement,
                is_published: v.is_published,
              })
            }
          }}
        >
          {!editingProblem && (
            <Form.Item
              name="code"
              label="题号"
              rules={[{ required: true, message: '请输入题号，例如 A / B' }]}
            >
              <Input placeholder="例如：A" maxLength={20} />
            </Form.Item>
          )}
          <Form.Item
            name="title"
            label="赛题标题"
            rules={[{ required: true, message: '请输入赛题标题' }]}
          >
            <Input />
          </Form.Item>
          <Form.Item name="statement" label="赛题说明">
            <Input.TextArea rows={5} placeholder="支持多行文本说明；详细附件可在创建后上传" />
          </Form.Item>
          <Form.Item name="is_published" label="发布状态" valuePropName="checked">
            <Switch checkedChildren="已发布" unCheckedChildren="草稿" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={
          reviewingEnrollment
            ? `审核报名 · ${reviewingEnrollment.team_name ?? reviewingEnrollment.team_id.slice(0, 8)}`
            : '审核报名'
        }
        open={!!reviewingEnrollment}
        onCancel={() => {
          setReviewingEnrollment(null)
          setReviewComment('')
        }}
        footer={
          reviewingEnrollment
            ? [
                <Button
                  key="cancel"
                  onClick={() => {
                    setReviewingEnrollment(null)
                    setReviewComment('')
                  }}
                >
                  取消
                </Button>,
                <Button
                  key="reject"
                  danger
                  loading={reviewEnrollment.isPending}
                  onClick={() =>
                    reviewEnrollment.mutate({
                      eid: reviewingEnrollment.id,
                      status: 'REJECTED',
                      comment: reviewComment.trim() || undefined,
                    })
                  }
                >
                  驳回
                </Button>,
                <Button
                  key="needs-info"
                  loading={reviewEnrollment.isPending}
                  onClick={() =>
                    reviewEnrollment.mutate({
                      eid: reviewingEnrollment.id,
                      status: 'NEEDS_INFO',
                      comment: reviewComment.trim() || undefined,
                    })
                  }
                >
                  待补充材料
                </Button>,
                <Button
                  key="approve"
                  type="primary"
                  loading={reviewEnrollment.isPending}
                  onClick={() =>
                    reviewEnrollment.mutate({
                      eid: reviewingEnrollment.id,
                      status: 'APPROVED',
                      comment: reviewComment.trim() || undefined,
                    })
                  }
                >
                  通过
                </Button>,
              ]
            : null
        }
        destroyOnClose
      >
        {reviewingEnrollment && (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            <Descriptions size="small" column={1} bordered>
              <Descriptions.Item label="队伍名称">
                {reviewingEnrollment.team_name ?? reviewingEnrollment.team_id}
              </Descriptions.Item>
              <Descriptions.Item label="所属学校">
                {reviewingEnrollment.team_school ?? '—'}
              </Descriptions.Item>
              <Descriptions.Item label="当前状态">
                <Tag color={enrollmentStatusColor(reviewingEnrollment.status)}>
                  {enrollmentStatusLabel(reviewingEnrollment.status)}
                </Tag>
              </Descriptions.Item>
            </Descriptions>
            <Input.TextArea
              rows={3}
              value={reviewComment}
              onChange={(e) => setReviewComment(e.target.value)}
              placeholder="审核意见（选填；驳回或要求补充材料时建议说明原因）"
            />
          </Space>
        )}
      </Modal>

      <Modal
        title={`管理员特批提交${overrideSubmission ? ` · ${overrideSubmission.team_name}` : ''}`}
        open={!!overrideSubmission}
        onCancel={() => setOverrideSubmission(null)}
        onOk={() => {
          if (!overrideSubmission) return
          adminOverride.mutate({
            submissionId: overrideSubmission.id,
            reason: overrideReason.trim(),
          })
        }}
        confirmLoading={adminOverride.isPending}
        okButtonProps={{ disabled: overrideReason.trim().length < 4 }}
        okText="确认特批提交"
        cancelText="取消"
      >
        <Typography.Paragraph type="secondary">
          特批提交会绕过截止时间 / 时间窗限制，并记录授权原因到审计日志。
        </Typography.Paragraph>
        <Input.TextArea
          rows={3}
          value={overrideReason}
          onChange={(e) => setOverrideReason(e.target.value)}
          placeholder="请填写特批授权原因（至少 4 个字）"
        />
      </Modal>

      <Modal
        title="分配评审任务"
        open={assignOpen}
        onCancel={() => setAssignOpen(false)}
        onOk={() => assignForm.submit()}
        confirmLoading={createReviewTask.isPending}
        destroyOnClose
      >
        <Form
          form={assignForm}
          layout="vertical"
          onFinish={(v) => createReviewTask.mutate(v)}
        >
          <Form.Item
            name="submission_id"
            label="选择作品"
            rules={[{ required: true, message: '请选择待评审作品' }]}
          >
            <Select
              showSearch
              optionFilterProp="label"
              placeholder="选择已提交作品的队伍"
              options={(competitionSubmissions.data ?? []).map((s) => ({
                value: s.id,
                label: `${s.team_name}${s.team_school ? ` (${s.team_school})` : ''} · ${SUBMISSION_LABEL[s.status] ?? s.status} (${s.version_count} 个版本)`,
              }))}
            />
          </Form.Item>
          <Form.Item
            name="reviewer_id"
            label="选择评审专家"
            rules={[{ required: true, message: '请选择评审专家' }]}
          >
            <Select
              showSearch
              optionFilterProp="label"
              placeholder="仅显示可评审专家"
              options={activeJudges.map((j) => ({
                value: j.id,
                label: `${j.name}${j.school ? ` · ${j.school}` : ''}${j.expertise ? ` (${j.expertise})` : ''}`,
              }))}
            />
          </Form.Item>
          <Form.Item name="due_at" label="评审截止时间（选填）">
            <DatePicker showTime style={{ width: '100%' }} />
          </Form.Item>
        </Form>
      </Modal>

      <SubmissionModal
        submission={studentSubmission}
        competitionState={c.state}
        submissionClosesAt={c.submission_closes_at}
        requireSchoolReview={c.require_school_review}
        teamRole={studentTeamRole}
        onClose={() => setStudentSubmission(null)}
      />
    </Space>
  )
}
