import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { InboxOutlined } from '@ant-design/icons'
import { Alert, App, Button, Input, Modal, Space, Table, Tag, Typography, Upload } from 'antd'
import type { ColumnsType } from 'antd/es/table'

import { api, type Submission, type SubmissionVersion } from '../api/client'
import { SUBMISSION_LABEL, formatBytes } from '../lib/labels'

const ALLOWED_EXTENSIONS = '.pdf,.docx,.doc,.zip,.rar,.7z,.xlsx,.csv,.py,.md,.txt'

interface SubmissionModalProps {
  submission: Submission | null
  competitionState?: string
  submissionClosesAt?: string | null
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
  onClose,
}: SubmissionModalProps) {
  const { message } = App.useApp()
  const qc = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [note, setNote] = useState('')
  const [downloadingId, setDownloadingId] = useState<string | null>(null)

  useEffect(() => {
    setFile(null)
    setNote('')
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

  const isPastDeadline =
    !!submissionClosesAt && Date.now() > new Date(submissionClosesAt).getTime()

  const upload = useMutation({
    mutationFn: () => api.uploadVersion(current!.id, file!, note.trim() || undefined),
    onSuccess: (v) => {
      message.success(`已上传 v${v.version_no}`)
      setFile(null)
      setNote('')
      void qc.invalidateQueries({ queryKey: ['submission', current!.id] })
      void qc.invalidateQueries({ queryKey: ['enrollments'] })
      void qc.invalidateQueries({ queryKey: ['competition-submissions'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const submit = useMutation({
    mutationFn: () => api.submitSubmission(current!.id),
    onSuccess: () => {
      message.success('已正式提交')
      void qc.invalidateQueries({ queryKey: ['submission', current!.id] })
      void qc.invalidateQueries({ queryKey: ['enrollments'] })
      void qc.invalidateQueries({ queryKey: ['competition-submissions'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const withdraw = useMutation({
    mutationFn: () => api.withdrawSubmission(current!.id),
    onSuccess: () => {
      message.success('已撤回提交')
      void qc.invalidateQueries({ queryKey: ['submission', current!.id] })
      void qc.invalidateQueries({ queryKey: ['enrollments'] })
      void qc.invalidateQueries({ queryKey: ['competition-submissions'] })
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

  const columns: ColumnsType<SubmissionVersion> = [
    {
      title: '版本',
      dataIndex: 'version_no',
      width: 96,
      render: (no: number, row) => (
        <Space size={4}>
          <span>v{no}</span>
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
      title: '大小',
      dataIndex: 'file_size',
      width: 96,
      render: (size: number | null | undefined) => formatBytes(size ?? null),
    },
    {
      title: '上传时间',
      dataIndex: 'created_at',
      width: 168,
      render: (t: string) => new Date(t).toLocaleString('zh-CN'),
    },
    {
      title: '说明',
      dataIndex: 'note',
      ellipsis: true,
      render: (n: string | null) => n ?? '—',
    },
    {
      title: '操作',
      key: 'actions',
      width: 100,
      render: (_: unknown, row) => (
        <Button
          type="link"
          size="small"
          style={{ padding: 0 }}
          loading={downloadingId === row.id}
          onClick={() => void handleDownloadVersion(row)}
        >
          下载核对
        </Button>
      ),
    },
  ]

  const deadlineText = submissionClosesAt
    ? new Date(submissionClosesAt).toLocaleString('zh-CN')
    : null

  return (
    <Modal
      title="作品提交与版本管理"
      open
      onCancel={onClose}
      footer={null}
      width={760}
      destroyOnClose
    >
      <Space direction="vertical" size={14} style={{ width: '100%' }}>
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
            {SUBMISSION_LABEL[current.status] ?? current.status}
          </Tag>
          <Typography.Text type="secondary">
            已上传 {current.versions.length} 个版本
          </Typography.Text>
          {current.submitted_at && (
            <Typography.Text type="secondary">
              最近提交：{new Date(current.submitted_at).toLocaleString('zh-CN')}
            </Typography.Text>
          )}
        </Space>

        {!canUpload ? (
          <Alert
            type="warning"
            showIcon
            message="当前赛事阶段不可上传或变更提交"
            description={
              deadlineText
                ? `仅「进行中」或「提交开放」阶段可上传/提交/撤回（提交截止时间：${deadlineText}）。你仍可下载核对已上传的版本。`
                : '仅「进行中」或「提交开放」阶段可上传/提交/撤回。你仍可下载核对已上传的版本。'
            }
          />
        ) : isPastDeadline && deadlineText ? (
          <Alert
            type="warning"
            showIcon
            message={`已过提交截止时间（${deadlineText}）`}
            description="服务端将拒绝超过截止时间的上传与提交操作。"
          />
        ) : (
          <Alert
            type="info"
            showIcon
            message={
              deadlineText
                ? `当前开放上传与提交 · 截止时间：${deadlineText}`
                : '当前开放上传与提交'
            }
            description="上传新版本后，请务必点击「正式提交」按钮锁定最终评阅版本。"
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

        {canUpload && (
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
              <p className="ant-upload-text">点击或拖拽文件到此区域待上传</p>
              <p className="ant-upload-hint">
                支持格式：.pdf / .docx / .doc / .zip / .rar / .7z / .xlsx / .csv / .py / .md / .txt（单文件 ≤ 50MB）
              </p>
            </Upload.Dragger>

            <Input
              placeholder="版本说明（选填，例如：修正模型三求解结果与附图）"
              value={note}
              disabled={!canUpload}
              onChange={(e) => setNote(e.target.value)}
            />
          </>
        )}

        <Space wrap>
          <Button
            type="primary"
            disabled={!file || !canUpload}
            loading={upload.isPending}
            onClick={() => upload.mutate()}
          >
            上传版本
          </Button>
          <Button
            loading={submit.isPending}
            disabled={
              !canUpload ||
              current.versions.length === 0 ||
              current.status === 'SUBMITTED' ||
              current.status === 'LOCKED'
            }
            onClick={() => submit.mutate()}
          >
            正式提交
          </Button>
          {current.status === 'SUBMITTED' && canUpload && (
            <Button danger loading={withdraw.isPending} onClick={() => withdraw.mutate()}>
              撤回提交
            </Button>
          )}
        </Space>
      </Space>
    </Modal>
  )
}
