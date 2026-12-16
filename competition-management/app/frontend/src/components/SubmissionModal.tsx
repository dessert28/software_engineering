import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  CheckCircleOutlined,
  InboxOutlined,
  SafetyCertificateOutlined,
  SendOutlined,
} from '@ant-design/icons'
import {
  Alert,
  App,
  Button,
  Checkbox,
  Input,
  Modal,
  Space,
  Steps,
  Table,
  Tag,
  Tooltip,
  Typography,
  Upload,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'

import { api, type Submission, type SubmissionVersion } from '../api/client'
import CountdownBadge from './CountdownBadge'
import {
  SCHOOL_REVIEW_COLOR,
  SCHOOL_REVIEW_LABEL,
  SUBMISSION_LABEL,
  formatBytes,
} from '../lib/labels'

const ALLOWED_EXTENSIONS = '.pdf,.docx,.doc,.zip,.rar,.7z,.xlsx,.csv,.py,.md,.txt'

interface SubmissionModalProps {
  submission: Submission | null
  competitionState?: string
  submissionClosesAt?: string | null
  requireSchoolReview?: boolean
  teamRole?: string | null
  onClose: () => void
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

export default function SubmissionModal({
  submission,
  competitionState,
  submissionClosesAt,
  requireSchoolReview = false,
  teamRole,
  onClose,
}: SubmissionModalProps) {
  const { message } = App.useApp()
  const qc = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [note, setNote] = useState('')
  const [downloadingId, setDownloadingId] = useState<string | null>(null)
  const [selfChecks, setSelfChecks] = useState<string[]>([])

  useEffect(() => {
    setFile(null)
    setNote('')
    setSelfChecks([])
  }, [submission?.id])

  const detail = useQuery({
    queryKey: ['submission', submission?.id],
    queryFn: () => api.submission(submission!.id),
    enabled: !!submission,
    initialData: submission ?? undefined,
  })
  const current = detail.data ?? submission

  const canUpload =
    competitionState === 'RUNNING' || competitionState === 'SUBMISSION_OPEN'
  // FR 角色口径：上传/提交/撤回仅队长；队员可管理（切换）版本；指导教师只读
  const canUploadVersion = teamRole === 'CAPTAIN'
  const canManageVersions = teamRole === 'CAPTAIN' || teamRole === 'MEMBER'
  const canSubmitFinal = teamRole === 'CAPTAIN'

  const isPastDeadline =
    !!submissionClosesAt && Date.now() > new Date(submissionClosesAt).getTime()

  const invalidateAll = () => {
    if (!current) return
    void qc.invalidateQueries({ queryKey: ['submission', current.id] })
    void qc.invalidateQueries({ queryKey: ['enrollments'] })
    void qc.invalidateQueries({ queryKey: ['competition-submissions'] })
    void qc.invalidateQueries({ queryKey: ['school-review-queue'] })
  }

  const upload = useMutation({
    mutationFn: () => api.uploadVersion(current!.id, file!, note.trim() || undefined),
    onSuccess: (v) => {
      message.success(
        requireSchoolReview
          ? `已上传 v${v.version_no}，请点击「提交学校审核」完成校级核验`
          : `已上传 v${v.version_no}`,
      )
      setFile(null)
      setNote('')
      invalidateAll()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const requestSchoolReview = useMutation({
    mutationFn: () => api.requestSchoolReview(current!.id),
    onSuccess: () => {
      message.success('已提交学校审核，等待本校教师/审核员核查')
      invalidateAll()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const submit = useMutation({
    mutationFn: () => api.submitSubmission(current!.id),
    onSuccess: () => {
      message.success('已正式提交并生成锁窗凭证')
      invalidateAll()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const withdraw = useMutation({
    mutationFn: () => api.withdrawSubmission(current!.id),
    onSuccess: () => {
      message.success('已撤回提交')
      invalidateAll()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const activate = useMutation({
    mutationFn: (versionId: string) => api.activateVersion(current!.id, versionId),
    onSuccess: () => {
      message.success('已切换当前提交版本')
      invalidateAll()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const handleDownloadVersion = async (v: SubmissionVersion) => {
    if (!current) return
    setDownloadingId(v.id)
    try {
      const { blob, fileName } = await api.downloadSubmissionVersion(current.id, v.id)
      triggerBrowserDownload(blob, fileName)
    } catch (e) {
      message.error(e instanceof Error ? e.message : '下载失败')
    } finally {
      setDownloadingId(null)
    }
  }

  if (!current) return null

  const schoolApprovedForCurrent =
    current.school_review_status === 'APPROVED' &&
    current.school_reviewed_version_id === current.current_version_id
  const schoolPendingForCurrent =
    current.school_review_status === 'PENDING' &&
    current.school_reviewed_version_id === current.current_version_id

  const checklistComplete = selfChecks.length === 3
  const needsSchoolGate = requireSchoolReview && !schoolApprovedForCurrent
  const isFinalSubmitted = current.status === 'SUBMITTED' || current.status === 'LOCKED'

  const activeStep = isFinalSubmitted
    ? 3
    : requireSchoolReview
      ? schoolApprovedForCurrent
        ? 2
        : schoolPendingForCurrent
          ? 1
          : current.versions.length > 0
            ? 1
            : 0
      : current.versions.length > 0
        ? 2
        : 0

  const columns: ColumnsType<SubmissionVersion> = [
    {
      title: '版本',
      dataIndex: 'version_no',
      width: 96,
      render: (no: number, row) => (
        <Space size={4}>
          <span className="mmcm-mono">v{no}</span>
          {row.id === current.current_version_id && <Tag color="blue">当前</Tag>}
        </Space>
      ),
    },
    {
      title: '文件名',
      dataIndex: 'file_name',
      ellipsis: true,
      render: (name: string | null | undefined) => name ?? '—',
    },
    {
      title: 'MD5 指纹',
      dataIndex: 'md5',
      width: 128,
      render: (md5: string | null | undefined) =>
        md5 ? (
          <Tooltip title={`内容寻址校验和：${md5}`}>
            <span className="mmcm-mono" style={{ fontSize: 12 }}>
              {md5.slice(0, 10)}…
            </span>
          </Tooltip>
        ) : (
          '—'
        ),
    },
    {
      title: '大小',
      dataIndex: 'file_size',
      width: 90,
      render: (size: number | null | undefined) => formatBytes(size ?? null),
    },
    {
      title: '解析',
      dataIndex: 'parse_status',
      width: 118,
      render: (s: string | undefined, row) => {
        if (!s || s === 'NOT_PARSED') return <Tag>未解析</Tag>
        if (s === 'PARSED')
          return (
            <Tooltip title={`解析方式：${row.parse_method ?? '—'} · 正文字数：${row.parsed_chars ?? 0}`}>
              <Tag color="success">已解析</Tag>
            </Tooltip>
          )
        if (s === 'OCR_REQUIRED')
          return (
            <Tooltip title="已进入 OCR 队列，等待管理员回填正文">
              <Tag color="warning">需 OCR</Tag>
            </Tooltip>
          )
        if (s === 'FAILED') return <Tag color="error">解析失败</Tag>
        return <Tag>{s}</Tag>
      },
    },
    {
      title: '上传时间',
      dataIndex: 'created_at',
      width: 162,
      render: (t: string) => new Date(t).toLocaleString('zh-CN'),
    },
    {
      title: '操作',
      key: 'actions',
      width: 156,
      render: (_: unknown, row) => (
        <Space size={4}>
          <Button
            type="link"
            size="small"
            style={{ padding: 0 }}
            loading={downloadingId === row.id}
            onClick={() => void handleDownloadVersion(row)}
          >
            下载核对
          </Button>
          {canManageVersions &&
            canUpload &&
            !isFinalSubmitted &&
            row.id !== current.current_version_id && (
              <Button
                type="link"
                size="small"
                style={{ padding: 0 }}
                loading={activate.isPending}
                onClick={() => activate.mutate(row.id)}
              >
                设为当前
              </Button>
            )}
        </Space>
      ),
    },
  ]

  const deadlineText = submissionClosesAt
    ? new Date(submissionClosesAt).toLocaleString('zh-CN')
    : null

  return (
    <Modal
      title={
        <Space>
          <span>作品提交与版本管理</span>
          {requireSchoolReview && <Tag color="cyan">需提交前学校审核</Tag>}
        </Space>
      }
      open
      onCancel={onClose}
      footer={null}
      width={820}
      destroyOnClose
    >
      <Space direction="vertical" size={14} style={{ width: '100%' }}>
        <Steps
          size="small"
          current={activeStep}
          items={
            requireSchoolReview
              ? [
                  { title: '上传论文版本' },
                  { title: '提交学校审核' },
                  { title: '校审通过' },
                  { title: '正式提交锁窗' },
                ]
              : [
                  { title: '上传论文版本' },
                  { title: '脱敏自检' },
                  { title: '正式提交锁窗' },
                ]
          }
        />

        <Space wrap style={{ width: '100%', justifyContent: 'space-between' }}>
          <Space wrap>
            <Tag
              color={
                current.status === 'SUBMITTED'
                  ? 'success'
                  : current.status === 'LOCKED'
                    ? 'default'
                    : 'processing'
              }
            >
              作品：{SUBMISSION_LABEL[current.status] ?? current.status}
            </Tag>
            {(requireSchoolReview || current.school_review_status !== 'NOT_SUBMITTED') && (
              <Tag color={SCHOOL_REVIEW_COLOR[current.school_review_status] ?? 'default'}>
                校审：{SCHOOL_REVIEW_LABEL[current.school_review_status] ?? current.school_review_status}
              </Tag>
            )}
            <Typography.Text type="secondary">
              共 {current.versions.length} 个版本
            </Typography.Text>
          </Space>
          <CountdownBadge submissionClosesAt={submissionClosesAt} state={competitionState} />
        </Space>

        {!canUpload ? (
          <Alert
            type="warning"
            showIcon
            message="当前赛事阶段不可上传或变更提交"
            description={
              deadlineText
                ? `仅「进行中」或「提交开放」阶段可上传/校审/提交（提交截止时间：${deadlineText}）。你仍可下载核对已上传的版本。`
                : '仅「进行中」或「提交开放」阶段可上传/校审/提交。你仍可下载核对已上传的版本。'
            }
          />
        ) : isPastDeadline && deadlineText ? (
          <Alert
            type="error"
            showIcon
            message={`已过提交截止时间（${deadlineText}）`}
            description="服务端将拒绝超过截止时间的上传、送审与提交操作。"
          />
        ) : requireSchoolReview ? (
          current.school_review_status === 'REJECTED' ? (
            <Alert
              type="error"
              showIcon
              message="学校审核已退回修改"
              description={current.school_review_comment ?? '请根据校审意见修改并重新上传版本后再次提交学校审核。'}
            />
          ) : schoolPendingForCurrent ? (
            <Alert
              type="info"
              showIcon
              message="当前版本正在等待学校审核"
              description="已自动通知本校指导教师与校审员；审核通过后即可点击「正式提交」。若此时重新上传新版本，旧校审申请将自动作废。"
            />
          ) : schoolApprovedForCurrent ? (
            <Alert
              type="success"
              showIcon
              message="当前版本已通过学校审核"
              description={
                current.school_review_comment
                  ? `校审意见：${current.school_review_comment}。请完成下方脱敏自检后点击「正式提交」。`
                  : '请完成下方脱敏自检后点击「正式提交」锁定最终评阅版本。'
              }
            />
          ) : (
            <Alert
              type="warning"
              showIcon
              message="本赛事已开启「提交前学校审核」"
              description="上传论文最新版本后，请先点击「提交学校审核」由本校教师核查格式与脱敏，校审通过后才能正式提交。"
            />
          )
        ) : (
          <Alert
            type="info"
            showIcon
            message={
              deadlineText
                ? `当前开放上传与提交 · 截止时间：${deadlineText}`
                : '当前开放上传与提交'
            }
            description="上传新版本后，请核对 MD5 指纹并完成脱敏自检，再点击「正式提交」锁定最终评阅版本。"
          />
        )}

        {!canUploadVersion && canUpload && !isFinalSubmitted && (
          <Alert
            type="info"
            showIcon
            message={canManageVersions ? '队员权限：可管理版本，不可上传或正式提交' : '只读视图'}
            description={
              canManageVersions
                ? '按 FR 口径：队员可查看版本并切换当前版本；上传新版本、送校审、正式提交与撤回仅队长可操作。'
                : '指导教师仅可查看与下载作品版本，不能修改提交。'
            }
          />
        )}

        <Table
          rowKey="id"
          size="small"
          columns={columns}
          dataSource={current.versions}
          pagination={false}
          locale={{ emptyText: '暂未上传任何版本' }}
        />

        {canUpload && !isFinalSubmitted && canUploadVersion && (
          <>
            <Upload.Dragger
              maxCount={1}
              accept={ALLOWED_EXTENSIONS}
              disabled={!canUpload}
              fileList={
                file
                  ? [{ uid: '-1', name: file.name, size: file.size, status: 'done' }]
                  : []
              }
              beforeUpload={(f) => {
                setFile(f)
                return false
              }}
              onRemove={() => setFile(null)}
            >
              <p className="ant-upload-drag-icon">
                <InboxOutlined />
              </p>
              <p className="ant-upload-text">点击或拖拽论文 / 支撑材料到此区域待上传</p>
              <p className="ant-upload-hint">
                支持格式：.pdf / .docx / .doc / .zip / .rar / .7z / .xlsx / .csv / .py / .md / .txt（单文件 ≤ 50MB）
              </p>
            </Upload.Dragger>

            <Input
              placeholder="版本说明（选填，例如：已完成正文与页眉脱敏，修正模型三灵敏度分析）"
              value={note}
              disabled={!canUpload}
              onChange={(e) => setNote(e.target.value)}
            />

            <div
              style={{
                background: '#f8fafc',
                border: '1px solid #e2e8f0',
                borderRadius: 10,
                padding: '10px 14px',
              }}
            >
              <Typography.Text strong style={{ fontSize: 13, display: 'block', marginBottom: 6 }}>
                <SafetyCertificateOutlined style={{ color: '#0d9488', marginRight: 6 }} />
                数模论文脱敏与规范自检（送校审 / 正式提交前必勾）
              </Typography.Text>
              <Checkbox.Group
                value={selfChecks}
                onChange={(vals) => setSelfChecks(vals as string[])}
                style={{ display: 'flex', flexDirection: 'column', gap: 4 }}
                options={[
                  {
                    label: '已确认论文正文、页眉、页脚与文件名不包含学校名称、队员姓名或指导教师姓名',
                    value: 'anon',
                  },
                  {
                    label: '已确认论文包含摘要、问题重述、模型假设、求解验证与参考文献',
                    value: 'structure',
                  },
                  {
                    label: '已通过 MD5 指纹或下载核对确认上传文件可正常打开且为最终待审稿',
                    value: 'integrity',
                  },
                ]}
              />
            </div>
          </>
        )}

        <Space wrap style={{ width: '100%', justifyContent: 'space-between' }}>
          <Space wrap>
            {canUploadVersion && (
              <Button
                disabled={!file || !canUpload || isFinalSubmitted}
                loading={upload.isPending}
                onClick={() => upload.mutate()}
              >
                上传新版本
              </Button>
            )}

            {canSubmitFinal && canUpload && !isFinalSubmitted && (
              <Button
                type={requireSchoolReview && !schoolApprovedForCurrent ? 'primary' : 'default'}
                icon={<CheckCircleOutlined />}
                disabled={
                  current.versions.length === 0 ||
                  schoolPendingForCurrent ||
                  schoolApprovedForCurrent ||
                  !checklistComplete
                }
                loading={requestSchoolReview.isPending}
                onClick={() => requestSchoolReview.mutate()}
              >
                {schoolPendingForCurrent
                  ? '等待学校审核'
                  : schoolApprovedForCurrent
                    ? '当前版本已校审通过'
                    : '提交学校审核'}
              </Button>
            )}

            {canSubmitFinal && (
              <Button
                type="primary"
                icon={<SendOutlined />}
                loading={submit.isPending}
                disabled={
                  !canUpload ||
                  current.versions.length === 0 ||
                  isFinalSubmitted ||
                  needsSchoolGate ||
                  !checklistComplete
                }
                onClick={() => submit.mutate()}
              >
                正式提交
              </Button>
            )}

            {canSubmitFinal && current.status === 'SUBMITTED' && canUpload && (
              <Button danger loading={withdraw.isPending} onClick={() => withdraw.mutate()}>
                撤回提交
              </Button>
            )}
          </Space>

          {canSubmitFinal && !isFinalSubmitted && !checklistComplete && canUpload && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              请先勾选上方 3 项脱敏与规范自检
            </Typography.Text>
          )}
        </Space>
      </Space>
    </Modal>
  )
}
