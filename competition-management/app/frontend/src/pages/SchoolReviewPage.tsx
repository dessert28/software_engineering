import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  DownloadOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons'
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  Empty,
  Input,
  Modal,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'

import { api, type SchoolReviewQueueItem, type SubmittedPaper } from '../api/client'
import { useAuth } from '../components/AuthContext'
import CountdownBadge from '../components/CountdownBadge'
import {
  SCHOOL_REVIEW_COLOR,
  SCHOOL_REVIEW_LABEL,
  SUBMISSION_LABEL,
  formatBytes,
} from '../lib/labels'

const QUICK_COMMENTS = [
  '格式规范、已核查无校名与队员信息泄密，准予提交。',
  '论文结构完整、摘要与求解验证齐备，同意通过学校审核。',
  '页眉或封面残留学校/队员姓名信息，请脱敏后重新上传。',
  '缺少摘要或模型假设与灵敏度分析章节，请完善后重审。',
]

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

export default function SchoolReviewPage() {
  const { user, hasRole } = useAuth()
  const isAdmin = hasRole('ADMIN')
  const { message } = App.useApp()
  const qc = useQueryClient()

  const [cid, setCid] = useState<string | undefined>()
  const [statusFilter, setStatusFilter] = useState<string | undefined>()
  const [reviewing, setReviewing] = useState<SchoolReviewQueueItem | null>(null)
  const [comment, setComment] = useState('')
  const [downloadingId, setDownloadingId] = useState<string | null>(null)
  const [downloadingPaperId, setDownloadingPaperId] = useState<string | null>(null)
  const [previewPaper, setPreviewPaper] = useState<SubmittedPaper | null>(null)

  const comps = useQuery({ queryKey: ['competition-options'], queryFn: api.competitionOptions })
  useEffect(() => {
    if (!cid && comps.data?.length) setCid(comps.data[0].id)
  }, [comps.data, cid])
  const submittedPapers = useQuery({
    queryKey: ['submitted-papers', cid],
    queryFn: () => api.submittedPapers(cid!, true),
    enabled: !!cid,
  })
  const queue = useQuery({
    queryKey: ['school-review-queue', cid ?? 'ALL', statusFilter ?? 'ALL'],
    queryFn: () => api.schoolReviewQueue(cid, statusFilter),
  })

  const allQueue = useQuery({
    queryKey: ['school-review-queue', 'SUMMARY'],
    queryFn: () => api.schoolReviewQueue(),
  })

  const decide = useMutation({
    mutationFn: ({
      submissionId,
      decision,
      reason,
    }: {
      submissionId: string
      decision: 'APPROVED' | 'REJECTED'
      reason?: string
    }) => api.schoolReview(submissionId, decision, reason),
    onSuccess: (_sub, vars) => {
      message.success(vars.decision === 'APPROVED' ? '已通过学校审核，已通知参赛队' : '已退回参赛队修改')
      setReviewing(null)
      setComment('')
      void qc.invalidateQueries({ queryKey: ['school-review-queue'] })
      void qc.invalidateQueries({ queryKey: ['enrollments'] })
      void qc.invalidateQueries({ queryKey: ['competition-submissions'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const handleDownload = async (row: SchoolReviewQueueItem) => {
    if (!row.current_version_id) return
    setDownloadingId(row.submission_id)
    try {
      const { blob, fileName } = await api.downloadSubmissionVersion(
        row.submission_id,
        row.current_version_id,
      )
      triggerBrowserDownload(blob, fileName)
    } catch (e) {
      message.error(e instanceof Error ? e.message : '下载失败')
    } finally {
      setDownloadingId(null)
    }
  }

  const handleDownloadPaper = async (row: SubmittedPaper) => {
    if (!cid) return
    setDownloadingPaperId(row.submission_id)
    try {
      const { blob, fileName } = await api.downloadSubmittedPaper(cid, row.submission_id)
      triggerBrowserDownload(blob, `${row.team_name ?? row.paper_code}_${fileName}`)
    } catch (e) {
      message.error(e instanceof Error ? e.message : '下载失败')
    } finally {
      setDownloadingPaperId(null)
    }
  }

  const submittedColumns: ColumnsType<SubmittedPaper> = [
    {
      title: '参赛队伍 / 学校',
      key: 'team',
      width: 220,
      render: (_, r) => (
        <Space direction="vertical" size={2}>
          <Typography.Text strong>{r.team_name ?? r.paper_code}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {r.team_school ?? '未填写学校'}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: '已提交论文',
      key: 'file',
      render: (_, r) => (
        <Space direction="vertical" size={2}>
          <Space size={6} wrap>
            {r.version_no != null && <Tag color="blue">v{r.version_no}</Tag>}
            <Typography.Text>{r.file_name ?? '—'}</Typography.Text>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              ({formatBytes(r.file_size)})
            </Typography.Text>
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>
            {r.submitted_at
              ? `正式提交：${new Date(r.submitted_at).toLocaleString('zh-CN')}`
              : r.school_review_status === 'PENDING'
                ? '学生已送学校审核，等待教师审核'
                : r.school_review_status === 'APPROVED'
                  ? '校审已通过，等待学生点击正式提交'
                  : r.school_review_status === 'REJECTED'
                    ? '学校审核已退回，等待学生修改重传'
                    : '尚未正式提交'}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: '流程状态（教师审核 → 专家可见）',
      key: 'status',
      width: 230,
      render: (_, r) => {
        if (['SUBMITTED', 'LOCKED'].includes(r.status)) {
          return (
            <Space direction="vertical" size={2}>
              <Tag color="success">已正式提交 · 专家端可评阅</Tag>
              <Tag color={SCHOOL_REVIEW_COLOR[r.school_review_status] ?? 'default'}>
                {SCHOOL_REVIEW_LABEL[r.school_review_status] ?? r.school_review_status}
              </Tag>
            </Space>
          )
        }
        if (r.school_review_status === 'PENDING') {
          return (
            <Space direction="vertical" size={2}>
              <Tag color="processing">待学校审核 · 专家端暂不可见</Tag>
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                请在上方校审队列点击「审核」
              </Typography.Text>
            </Space>
          )
        }
        if (r.school_review_status === 'APPROVED') {
          return (
            <Space direction="vertical" size={2}>
              <Tag color="blue">校审通过 · 待学生正式提交</Tag>
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                学生正式提交后专家端才可见
              </Typography.Text>
            </Space>
          )
        }
        return (
          <Space direction="vertical" size={2}>
            <Tag color="error">学校审核已退回</Tag>
            <Typography.Text type="secondary" style={{ fontSize: 11 }}>
              等待学生修改后重新送审
            </Typography.Text>
          </Space>
        )
      },
    },
    {
      title: '操作',
      key: 'actions',
      width: 190,
      render: (_, r) => (
        <Space size={4}>
          <Button
            size="small"
            disabled={!r.content_preview}
            onClick={() => setPreviewPaper(r)}
          >
            查看正文
          </Button>
          <Button
            size="small"
            icon={<DownloadOutlined />}
            loading={downloadingPaperId === r.submission_id}
            onClick={() => void handleDownloadPaper(r)}
          >
            下载
          </Button>
        </Space>
      ),
    },
  ]

  const rows = queue.data ?? []
  const summaryRows = allQueue.data ?? []
  const pendingCount = summaryRows.filter((r) => r.school_review_status === 'PENDING').length
  const approvedCount = summaryRows.filter((r) => r.school_review_status === 'APPROVED').length
  const rejectedCount = summaryRows.filter((r) => r.school_review_status === 'REJECTED').length

  const columns: ColumnsType<SchoolReviewQueueItem> = [
    {
      title: '参赛队伍 / 学校',
      key: 'team',
      render: (_, r) => (
        <Space direction="vertical" size={2}>
          <Typography.Text strong>{r.team_name}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {r.team_school ?? '未填写学校'} · {r.competition_title}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: '待审论文版本',
      key: 'version',
      render: (_, r) =>
        r.current_version_no ? (
          <Space direction="vertical" size={2}>
            <Space size={6}>
              <Tag color="blue">v{r.current_version_no}</Tag>
              <Typography.Text>{r.current_file_name ?? '—'}</Typography.Text>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                ({formatBytes(r.current_file_size)})
              </Typography.Text>
            </Space>
            {r.current_md5 && (
              <Tooltip title={`完整 MD5：${r.current_md5}`}>
                <Typography.Text type="secondary" className="mmcm-mono" style={{ fontSize: 11 }}>
                  MD5: {r.current_md5.slice(0, 12)}…
                </Typography.Text>
              </Tooltip>
            )}
          </Space>
        ) : (
          <Typography.Text type="secondary">尚未上传版本</Typography.Text>
        ),
    },
    {
      title: '校审状态',
      dataIndex: 'school_review_status',
      width: 140,
      render: (s: string, r) => (
        <Space direction="vertical" size={2}>
          <Tag color={SCHOOL_REVIEW_COLOR[s] ?? 'default'}>{SCHOOL_REVIEW_LABEL[s] ?? s}</Tag>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>
            作品：{SUBMISSION_LABEL[r.status] ?? r.status}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: '送审 / 锁窗时间',
      key: 'time',
      width: 210,
      render: (_, r) => (
        <Space direction="vertical" size={4}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            送审：{r.school_review_requested_at ? new Date(r.school_review_requested_at).toLocaleString('zh-CN') : '—'}
          </Typography.Text>
          <CountdownBadge
            submissionClosesAt={r.submission_closes_at}
            state={r.competition_state}
          />
        </Space>
      ),
    },
    {
      title: '审核意见',
      dataIndex: 'school_review_comment',
      ellipsis: true,
      render: (c: string | null, r) =>
        c ? (
          <Tooltip title={c}>
            <span>
              {r.school_reviewed_by_name ? `${r.school_reviewed_by_name}：` : ''}
              {c}
            </span>
          </Tooltip>
        ) : (
          '—'
        ),
    },
    {
      title: '操作',
      key: 'actions',
      width: 185,
      render: (_, r) => (
        <Space size={6}>
          <Button
            size="small"
            icon={<DownloadOutlined />}
            disabled={!r.current_version_id}
            loading={downloadingId === r.submission_id}
            onClick={() => void handleDownload(r)}
          >
            核验论文
          </Button>
          <Button
            size="small"
            type="primary"
            disabled={r.school_review_status !== 'PENDING' || r.status === 'SUBMITTED' || r.status === 'LOCKED'}
            onClick={() => {
              setComment('')
              setReviewing(r)
            }}
          >
            审核
          </Button>
        </Space>
      ),
    },
  ]

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div className="mmcm-hero-banner mmcm-grid-bg">
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          <Space wrap>
            <span className="mmcm-hero-chip">
              <SafetyCertificateOutlined /> 提交前学校审核（校级初审与脱敏拦截）
            </span>
            {!isAdmin && user?.school && (
              <span className="mmcm-hero-chip">审核范围：{user.school} 及本人指导队伍</span>
            )}
          </Space>
          <Typography.Title level={3} style={{ color: '#fff', margin: 0 }}>
            提交前学校审核工作台
          </Typography.Title>
          <Typography.Text style={{ color: '#cbd5e1' }}>
            重点核查参赛论文的匿名脱敏合规性（页眉/封面/正文无校名与队员姓名泄密）、摘要完整性与附件一致性。审核通过后队长方可触发正式提交锁窗；若学生重传新版本，旧校审结论将自动作废防篡改。
          </Typography.Text>
        </Space>
      </div>

      <Row gutter={[16, 16]}>
        <Col xs={12} sm={6}>
          <Card className="mmcm-card" size="small">
            <Statistic title="待学校审核" value={pendingCount} valueStyle={{ color: '#1e40af' }} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card className="mmcm-card" size="small">
            <Statistic title="校审已通过" value={approvedCount} valueStyle={{ color: '#0d9488' }} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card className="mmcm-card" size="small">
            <Statistic title="已退回修改" value={rejectedCount} valueStyle={{ color: '#dc2626' }} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card className="mmcm-card" size="small">
            <Statistic title="队列总计" value={summaryRows.length} />
          </Card>
        </Col>
      </Row>

      <Card className="mmcm-card" size="small">
        <Space wrap size={12}>
          <Select
            allowClear
            style={{ width: 280 }}
            placeholder="选择赛事（2027 起 5 类评级赛事）"
            value={cid}
            onChange={setCid}
            options={(comps.data ?? []).map((c) => ({ value: c.id, label: c.title }))}
          />
          <Select
            allowClear
            style={{ width: 180 }}
            placeholder="按校审状态筛选"
            value={statusFilter}
            onChange={setStatusFilter}
            options={[
              { value: 'PENDING', label: '待学校审核' },
              { value: 'APPROVED', label: '校审通过' },
              { value: 'REJECTED', label: '校审退回' },
              { value: 'NOT_SUBMITTED', label: '未提交校审' },
            ]}
          />
        </Space>
      </Card>

      <Card className="mmcm-card" styles={{ body: { padding: 0 } }}>
        <Table
          rowKey="submission_id"
          loading={queue.isLoading}
          columns={columns}
          dataSource={rows}
          pagination={false}
          locale={{ emptyText: <Empty description="暂无学校审核任务" /> }}
        />
      </Card>

      <Card
        className="mmcm-card"
        size="small"
        title={
          <Space wrap>
            <span>本赛事学生提交的论文（含待校审）</span>
            <Tag color="blue">{submittedPapers.data?.length ?? 0} 篇</Tag>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              学生上传并送审后教师即可查看/下载；须教师审核通过、学生正式提交后，专家端匿名评审池才可见
            </Typography.Text>
          </Space>
        }
        styles={{ body: { padding: 0 } }}
      >
        <Table
          rowKey="submission_id"
          loading={submittedPapers.isLoading}
          columns={submittedColumns}
          dataSource={submittedPapers.data ?? []}
          pagination={false}
          locale={{ emptyText: <Empty description="该赛事暂无学生提交的论文" /> }}
        />
      </Card>

      <Modal
        title={`论文正文预览 · ${previewPaper?.team_name ?? previewPaper?.paper_code ?? ''}`}
        open={!!previewPaper}
        onCancel={() => setPreviewPaper(null)}
        footer={
          <Button type="primary" onClick={() => setPreviewPaper(null)}>
            关闭
          </Button>
        }
        width={760}
      >
        {previewPaper && (
          <Space direction="vertical" size={10} style={{ width: '100%' }}>
            <Alert
              type="info"
              showIcon
              message={`${previewPaper.file_name ?? ''} · v${previewPaper.version_no ?? '-'} · 正文预览（前 1500 字）`}
            />
            <Typography.Paragraph
              style={{
                whiteSpace: 'pre-wrap',
                maxHeight: 420,
                overflow: 'auto',
                background: '#f8fafc',
                border: '1px solid #e2e8f0',
                borderRadius: 8,
                padding: 12,
              }}
            >
              {previewPaper.content_preview}
            </Typography.Paragraph>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              完整内容请点击「下载」获得原文件；评审专家端仅展示匿名编号与匿名材料。
            </Typography.Text>
          </Space>
        )}
      </Modal>

      <Modal
        title={`学校审核 · ${reviewing?.team_name ?? ''}`}
        open={!!reviewing}
        onCancel={() => setReviewing(null)}
        footer={null}
        width={640}
        destroyOnClose
      >
        {reviewing && (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Alert
              type="info"
              showIcon
              message={`正在核验 v${reviewing.current_version_no ?? '-'}：${reviewing.current_file_name ?? '—'}`}
              description={
                <span>
                  所属学校：{reviewing.team_school ?? '未填写'} ·{' '}
                  <span className="mmcm-mono">MD5: {reviewing.current_md5 ?? '—'}</span>
                </span>
              }
            />

            <div>
              <Typography.Text strong style={{ display: 'block', marginBottom: 8 }}>
                常用校审意见（点击快速填入）
              </Typography.Text>
              <Space wrap size={[6, 6]}>
                {QUICK_COMMENTS.map((txt) => (
                  <Button key={txt} size="small" onClick={() => setComment(txt)}>
                    {txt.slice(0, 18)}…
                  </Button>
                ))}
              </Space>
            </div>

            <div>
              <Typography.Text strong style={{ display: 'block', marginBottom: 6 }}>
                审核意见（退回时必填且不少于 4 字）
              </Typography.Text>
              <Input.TextArea
                rows={4}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="例如：第 3 页页眉仍包含学校名称，请去除后再重新送校审。"
              />
            </div>

            <Space style={{ width: '100%', justifyContent: 'space-between' }}>
              <Button
                icon={<DownloadOutlined />}
                disabled={!reviewing.current_version_id}
                loading={downloadingId === reviewing.submission_id}
                onClick={() => void handleDownload(reviewing)}
              >
                下载论文核对
              </Button>
              <Space>
                <Button
                  danger
                  icon={<CloseCircleOutlined />}
                  loading={decide.isPending}
                  onClick={() =>
                    decide.mutate({
                      submissionId: reviewing.submission_id,
                      decision: 'REJECTED',
                      reason: comment,
                    })
                  }
                >
                  退回修改
                </Button>
                <Button
                  type="primary"
                  icon={<CheckCircleOutlined />}
                  loading={decide.isPending}
                  onClick={() =>
                    decide.mutate({
                      submissionId: reviewing.submission_id,
                      decision: 'APPROVED',
                      reason: comment || '已核查通过学校审核',
                    })
                  }
                >
                  通过校审
                </Button>
              </Space>
            </Space>
          </Space>
        )}
      </Modal>
    </Space>
  )
}
