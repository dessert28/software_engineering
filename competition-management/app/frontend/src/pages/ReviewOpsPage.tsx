import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PlusOutlined } from '@ant-design/icons'
import {
  App,
  Button,
  Card,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'

import {
  api,
  type Recheck,
  type ReviewException,
  type User,
} from '../api/client'
import { useAuth } from '../components/AuthContext'
import {
  EXCEPTION_ACTION_LABEL,
  RECHECK_STATUS_LABEL,
  REVIEW_EXCEPTION_STATUS_LABEL,
  REVIEW_EXCEPTION_TYPE_LABEL,
  TASK_LABEL,
} from '../lib/labels'

const EXCEPTION_TYPES = ['OVERDUE', 'REFUSAL', 'CONFLICT', 'OTHER']
const ACTIONS = ['REPLACE', 'EXTEND', 'MANUAL']

interface CreateJudgeForm {
  name: string
  email: string
  password: string
  school?: string
  expertise?: string
}

export default function ReviewOpsPage() {
  const { hasRole } = useAuth()
  const isAdmin = hasRole('ADMIN')
  const { message } = App.useApp()
  const qc = useQueryClient()

  const [cid, setCid] = useState<string>()
  const [judgeModalOpen, setJudgeModalOpen] = useState(false)
  const [judgeForm] = Form.useForm<CreateJudgeForm>()

  const [excTaskId, setExcTaskId] = useState<string>()
  const [excType, setExcType] = useState('OVERDUE')
  const [excReason, setExcReason] = useState('')
  const [resolving, setResolving] = useState<ReviewException | null>(null)
  const [resolveAction, setResolveAction] = useState<'REPLACE' | 'EXTEND' | 'MANUAL'>('MANUAL')
  const [resolveNote, setResolveNote] = useState('')
  const [replacementReviewerId, setReplacementReviewerId] = useState<string>()
  const [dueAt, setDueAt] = useState('')

  const [rkTaskId, setRkTaskId] = useState<string>()
  const [rkReason, setRkReason] = useState('')
  const [deciding, setDeciding] = useState<Recheck | null>(null)
  // 复核决定需提交三个维度分（modeling/solving/writing），总分由后端按 weight 计算
  const [dimModeling, setDimModeling] = useState<number | null>(null)
  const [dimSolving, setDimSolving] = useState<number | null>(null)
  const [dimWriting, setDimWriting] = useState<number | null>(null)
  const [recheckComment, setRecheckComment] = useState('')

  const comps = useQuery({ queryKey: ['competition-options'], queryFn: api.competitionOptions })
  const judges = useQuery({
    queryKey: ['judges'],
    queryFn: api.judges,
    enabled: isAdmin,
  })
  const reviewTasks = useQuery({
    queryKey: ['competition-review-tasks', cid],
    queryFn: () => api.competitionReviewTasks(cid!),
    enabled: isAdmin && !!cid,
  })
  const exceptions = useQuery({
    queryKey: ['review-exceptions', cid],
    queryFn: () => api.reviewExceptions(cid!),
    enabled: isAdmin && !!cid,
  })
  const rechecks = useQuery({
    queryKey: ['rechecks', cid],
    queryFn: () => api.rechecks(cid!),
    enabled: isAdmin && !!cid,
  })

  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ['review-exceptions'] })
    void qc.invalidateQueries({ queryKey: ['rechecks'] })
    void qc.invalidateQueries({ queryKey: ['competition-review-tasks', cid] })
  }

  const createJudge = useMutation({
    mutationFn: (values: CreateJudgeForm) =>
      api.createJudge({
        name: values.name.trim(),
        email: values.email.trim(),
        password: values.password,
        school: values.school?.trim() || undefined,
        expertise: values.expertise?.trim() || undefined,
      }),
    onSuccess: () => {
      message.success('评审专家已添加')
      setJudgeModalOpen(false)
      judgeForm.resetFields()
      void qc.invalidateQueries({ queryKey: ['judges'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const setJudgeAvailability = useMutation({
    mutationFn: ({ id, can_review }: { id: string; can_review: boolean }) =>
      api.setJudgeAvailability(id, can_review),
    onSuccess: (u) => {
      message.success(`${u.name} 已${u.can_review ? '启用' : '停用'}接单评审`)
      void qc.invalidateQueries({ queryKey: ['judges'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const createException = useMutation({
    mutationFn: () =>
      api.createReviewException(excTaskId!, {
        exception_type: excType,
        reason: excReason,
      }),
    onSuccess: () => {
      message.success('评审异常已登记')
      setExcTaskId(undefined)
      setExcReason('')
      invalidate()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const resolve = useMutation({
    mutationFn: () =>
      api.resolveReviewException(resolving!.id, {
        action: resolveAction,
        handling_note: resolveNote,
        replacement_reviewer_id:
          resolveAction === 'REPLACE' ? replacementReviewerId || undefined : undefined,
        due_at: resolveAction === 'EXTEND' && dueAt ? new Date(dueAt).toISOString() : undefined,
      }),
    onSuccess: () => {
      message.success('异常已处理')
      setResolving(null)
      setResolveNote('')
      setReplacementReviewerId(undefined)
      setDueAt('')
      invalidate()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const createRecheck = useMutation({
    mutationFn: () =>
      api.createRecheck(cid!, { task_id: rkTaskId!, reason: rkReason }),
    onSuccess: () => {
      message.success('复核已发起')
      setRkTaskId(undefined)
      setRkReason('')
      invalidate()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const decide = useMutation({
    mutationFn: () =>
      api.decideRecheck(deciding!.id, {
        dimension: {
          modeling: dimModeling ?? 0,
          solving: dimSolving ?? 0,
          writing: dimWriting ?? 0,
        },
        comment: recheckComment,
      }),
    onSuccess: () => {
      message.success('复核决定已提交')
      setDeciding(null)
      setDimModeling(null)
      setDimSolving(null)
      setDimWriting(null)
      setRecheckComment('')
      invalidate()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const decideReady =
    dimModeling != null && dimSolving != null && dimWriting != null && recheckComment.trim().length >= 10
  const resolveReady =
    resolveNote.trim().length > 0 &&
    (resolveAction !== 'REPLACE' || !!replacementReviewerId) &&
    (resolveAction !== 'EXTEND' || !!dueAt)

  const taskOptions = (reviewTasks.data ?? []).map((t) => ({
    value: t.id,
    label: `${t.material_ref} · ${t.reviewer_name ?? t.reviewer_id.slice(0, 8)} (${TASK_LABEL[t.status] ?? t.status})`,
  }))

  const availableJudgeOptions = (judges.data ?? [])
    .filter((j) => j.can_review)
    .map((j) => ({
      value: j.id,
      label: `${j.name} (${j.email})${j.expertise ? ` · ${j.expertise}` : ''}`,
    }))

  const judgeColumns: ColumnsType<User> = [
    { title: '姓名', dataIndex: 'name', width: 120 },
    { title: '邮箱', dataIndex: 'email', width: 200 },
    { title: '单位/学校', dataIndex: 'school', width: 160, render: (v: string | null) => v ?? '—' },
    { title: '擅长方向', dataIndex: 'expertise', ellipsis: true, render: (v: string | null) => v ?? '—' },
    {
      title: '可接评审',
      dataIndex: 'can_review',
      width: 110,
      render: (canReview: boolean, r: User) => (
        <Switch
          checked={canReview}
          checkedChildren="可评审"
          unCheckedChildren="暂停"
          loading={setJudgeAvailability.isPending && setJudgeAvailability.variables?.id === r.id}
          onChange={(checked) => setJudgeAvailability.mutate({ id: r.id, can_review: checked })}
        />
      ),
    },
  ]

  const exceptionColumns: ColumnsType<ReviewException> = [
    { title: '任务 ID', dataIndex: 'task_id', width: 150, ellipsis: true },
    {
      title: '异常类型',
      dataIndex: 'exception_type',
      width: 110,
      render: (v: string) => REVIEW_EXCEPTION_TYPE_LABEL[v] ?? v,
    },
    { title: '原因', dataIndex: 'reason', ellipsis: true },
    {
      title: '处理方式',
      dataIndex: 'action',
      width: 110,
      render: (v: string | null) => (v ? EXCEPTION_ACTION_LABEL[v] ?? v : '—'),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 100,
      render: (v: string) => (
        <Tag color={v === 'RESOLVED' ? 'success' : 'processing'}>
          {REVIEW_EXCEPTION_STATUS_LABEL[v] ?? v}
        </Tag>
      ),
    },
    {
      title: '操作',
      key: 'actions',
      width: 80,
      render: (_: unknown, r: ReviewException) =>
        r.status === 'OPEN' ? (
          <Button
            type="link"
            size="small"
            onClick={() => {
              setResolving(r)
              setResolveAction('MANUAL')
              setResolveNote('')
              setReplacementReviewerId(undefined)
              setDueAt('')
            }}
          >
            处理
          </Button>
        ) : (
          '—'
        ),
    },
  ]

  const recheckColumns: ColumnsType<Recheck> = [
    { title: '任务 ID', dataIndex: 'task_id', width: 150, ellipsis: true },
    { title: '原因', dataIndex: 'reason', ellipsis: true },
    {
      title: '状态',
      dataIndex: 'status',
      width: 100,
      render: (v: string) => (
        <Tag color={v === 'COMPLETED' ? 'success' : 'processing'}>
          {RECHECK_STATUS_LABEL[v] ?? v}
        </Tag>
      ),
    },
    {
      title: '复核得分',
      dataIndex: 'revised_total',
      width: 100,
      render: (v: number | null) => (v == null ? '—' : v.toFixed(2)),
    },
    {
      title: '操作',
      key: 'actions',
      width: 80,
      render: (_: unknown, r: Recheck) =>
        r.status !== 'COMPLETED' ? (
          <Button
            type="link"
            size="small"
            onClick={() => {
              setDeciding(r)
              setDimModeling(null)
              setDimSolving(null)
              setDimWriting(null)
              setRecheckComment('')
            }}
          >
            复核决定
          </Button>
        ) : (
          '—'
        ),
    },
  ]

  if (!isAdmin) {
    return (
      <Card>
        <Typography.Text type="secondary">评审工作台仅管理员可用。</Typography.Text>
      </Card>
    )
  }

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div>
        <Typography.Title level={4} style={{ marginBottom: 4 }}>
          评审工作台
        </Typography.Title>
        <Typography.Text type="secondary">
          管理评审专家池，登记并处理评审异常（替换 / 延时 / 人工），发起评分复核并提交复核决定。
        </Typography.Text>
      </div>

      <Card
        title="评审专家管理"
        size="small"
        extra={
          <Button type="primary" size="small" icon={<PlusOutlined />} onClick={() => setJudgeModalOpen(true)}>
            新增专家
          </Button>
        }
      >
        <Table
          rowKey="id"
          size="small"
          loading={judges.isLoading}
          columns={judgeColumns}
          dataSource={judges.data ?? []}
          pagination={{ pageSize: 8, showSizeChanger: false }}
          locale={{ emptyText: <Empty description="暂无评审专家" /> }}
        />
      </Card>

      <Select
        style={{ width: '100%', maxWidth: 460 }}
        placeholder="选择赛事"
        value={cid}
        onChange={(v) => {
          setCid(v)
          setExcTaskId(undefined)
          setRkTaskId(undefined)
        }}
        options={(comps.data ?? []).map((c) => ({ value: c.id, label: c.title }))}
      />

      <Card title="评审异常" size="small">
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Space wrap>
            <Select
              showSearch
              allowClear
              optionFilterProp="label"
              style={{ width: 280 }}
              value={excTaskId}
              onChange={setExcTaskId}
              loading={reviewTasks.isLoading}
              disabled={!cid}
              placeholder={cid ? '选择评审任务' : '请先选择赛事'}
              options={taskOptions}
            />
            <Select
              style={{ width: 140 }}
              value={excType}
              onChange={setExcType}
              options={EXCEPTION_TYPES.map((t) => ({
                value: t,
                label: REVIEW_EXCEPTION_TYPE_LABEL[t],
              }))}
            />
            <Input
              style={{ width: 220 }}
              value={excReason}
              onChange={(e) => setExcReason(e.target.value)}
              placeholder="异常原因"
            />
            <Button
              type="primary"
              loading={createException.isPending}
              disabled={!excTaskId || !excReason.trim()}
              onClick={() => createException.mutate()}
            >
              登记异常
            </Button>
          </Space>
          <Table
            rowKey="id"
            size="small"
            loading={exceptions.isLoading}
            columns={exceptionColumns}
            dataSource={exceptions.data ?? []}
            pagination={{ pageSize: 10, showSizeChanger: false }}
            locale={{ emptyText: <Empty description={cid ? '暂无评审异常' : '请先选择赛事'} /> }}
          />
        </Space>
      </Card>

      <Card title="评审复核" size="small">
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Space wrap>
            <Select
              showSearch
              allowClear
              optionFilterProp="label"
              style={{ width: 280 }}
              value={rkTaskId}
              onChange={setRkTaskId}
              loading={reviewTasks.isLoading}
              disabled={!cid}
              placeholder={cid ? '选择评审任务' : '请先选择赛事'}
              options={taskOptions}
            />
            <Input
              style={{ width: 260 }}
              value={rkReason}
              onChange={(e) => setRkReason(e.target.value)}
              placeholder="复核原因"
            />
            <Button
              type="primary"
              loading={createRecheck.isPending}
              disabled={!cid || !rkTaskId || !rkReason.trim()}
              onClick={() => createRecheck.mutate()}
            >
              发起复核
            </Button>
          </Space>
          <Table
            rowKey="id"
            size="small"
            loading={rechecks.isLoading}
            columns={recheckColumns}
            dataSource={rechecks.data ?? []}
            pagination={{ pageSize: 10, showSizeChanger: false }}
            locale={{ emptyText: <Empty description={cid ? '暂无复核记录' : '请先选择赛事'} /> }}
          />
        </Space>
      </Card>

      <Modal
        title="新增评审专家"
        open={judgeModalOpen}
        onCancel={() => setJudgeModalOpen(false)}
        onOk={() => judgeForm.submit()}
        confirmLoading={createJudge.isPending}
        okText="创建"
        cancelText="取消"
      >
        <Form form={judgeForm} layout="vertical" onFinish={(v) => createJudge.mutate(v)}>
          <Form.Item
            name="name"
            label="姓名"
            rules={[{ required: true, message: '请输入专家姓名' }]}
          >
            <Input placeholder="例如：张教授" />
          </Form.Item>
          <Form.Item
            name="email"
            label="邮箱"
            rules={[
              { required: true, message: '请输入邮箱' },
              { type: 'email', message: '请输入有效邮箱地址' },
            ]}
          >
            <Input placeholder="例如：judge2@example.edu" />
          </Form.Item>
          <Form.Item
            name="password"
            label="初始密码"
            rules={[
              { required: true, message: '请输入初始密码' },
              { min: 6, message: '密码至少 6 位' },
            ]}
          >
            <Input.Password placeholder="至少 6 位" />
          </Form.Item>
          <Form.Item name="school" label="单位 / 学校">
            <Input placeholder="例如：浙江大学数学科学学院" />
          </Form.Item>
          <Form.Item name="expertise" label="擅长方向">
            <Input placeholder="例如：优化建模、随机过程" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="处理评审异常"
        open={!!resolving}
        onCancel={() => setResolving(null)}
        onOk={() => resolve.mutate()}
        confirmLoading={resolve.isPending}
        okText="确认处理"
        cancelText="取消"
        okButtonProps={{ disabled: !resolveReady }}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Typography.Paragraph type="secondary">
            异常原因：{resolving?.reason}
          </Typography.Paragraph>
          <Select
            style={{ width: '100%' }}
            value={resolveAction}
            onChange={setResolveAction}
            options={ACTIONS.map((a) => ({ value: a, label: EXCEPTION_ACTION_LABEL[a] }))}
          />
          {resolveAction === 'REPLACE' && (
            <Select
              showSearch
              allowClear
              optionFilterProp="label"
              style={{ width: '100%' }}
              value={replacementReviewerId}
              onChange={setReplacementReviewerId}
              placeholder="选择替换专家（仅显示可评审专家，必填）"
              options={availableJudgeOptions}
            />
          )}
          {resolveAction === 'EXTEND' && (
            <Input
              type="datetime-local"
              value={dueAt}
              onChange={(e) => setDueAt(e.target.value)}
              placeholder="新的截止时间（必填）"
            />
          )}
          <Input.TextArea
            rows={3}
            value={resolveNote}
            onChange={(e) => setResolveNote(e.target.value)}
            placeholder="处理说明（必填）"
          />
        </Space>
      </Modal>

      <Modal
        title="提交复核决定"
        open={!!deciding}
        onCancel={() => setDeciding(null)}
        onOk={() => decide.mutate()}
        confirmLoading={decide.isPending}
        okText="确认提交"
        cancelText="取消"
        okButtonProps={{ disabled: !decideReady }}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Typography.Paragraph type="secondary">
            复核原因：{deciding?.reason}
          </Typography.Paragraph>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
            请重新给出各维度分（0–100），最终得分将由后端按评分权重计算。
          </Typography.Paragraph>
          <Space wrap>
            <Space direction="vertical" size={4}>
              <Typography.Text type="secondary">模型建立</Typography.Text>
              <InputNumber min={0} max={100} precision={1} value={dimModeling} onChange={setDimModeling} placeholder="建模" />
            </Space>
            <Space direction="vertical" size={4}>
              <Typography.Text type="secondary">求解与验证</Typography.Text>
              <InputNumber min={0} max={100} precision={1} value={dimSolving} onChange={setDimSolving} placeholder="求解" />
            </Space>
            <Space direction="vertical" size={4}>
              <Typography.Text type="secondary">论文表达</Typography.Text>
              <InputNumber min={0} max={100} precision={1} value={dimWriting} onChange={setDimWriting} placeholder="论文" />
            </Space>
          </Space>
          <Input.TextArea
            rows={3}
            value={recheckComment}
            onChange={(e) => setRecheckComment(e.target.value)}
            placeholder="复核意见（至少 10 个字）"
          />
        </Space>
      </Modal>
    </Space>
  )
}
