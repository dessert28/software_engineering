import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  App,
  Button,
  Card,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'

import {
  api,
  type AdminUser,
  type OcrTask,
  type RuleProfile,
  type RuleProfileItem,
} from '../api/client'
import { useAuth } from '../components/AuthContext'
import { roleLabel } from '../lib/labels'

const DEFAULT_ITEMS = JSON.stringify(
  [
    { key: 'modeling', label: '模型建立', weight: 40 },
    { key: 'solving', label: '模型求解', weight: 40 },
    { key: 'writing', label: '论文表达', weight: 20 },
  ],
  null,
  2,
)

export default function AdminPage() {
  const { hasRole } = useAuth()
  const isAdmin = hasRole('ADMIN')
  const { message } = App.useApp()
  const qc = useQueryClient()

  const [roleFilter, setRoleFilter] = useState<string | undefined>()
  const [userOpen, setUserOpen] = useState(false)
  const [userForm] = Form.useForm()
  const [profileOpen, setProfileOpen] = useState(false)
  const [profileForm] = Form.useForm()
  const [ocrStatus, setOcrStatus] = useState<string | undefined>('PENDING')
  const [ocrAction, setOcrAction] = useState<{ task: OcrTask; type: 'complete' | 'fail' } | null>(
    null,
  )
  const [ocrText, setOcrText] = useState('')

  const users = useQuery({
    queryKey: ['admin-users', roleFilter],
    queryFn: () => api.users({ role: roleFilter }),
    enabled: isAdmin,
  })
  const profiles = useQuery({
    queryKey: ['rule-profiles'],
    queryFn: api.ruleProfiles,
    enabled: isAdmin,
  })
  const ocrTasks = useQuery({
    queryKey: ['ocr-tasks', ocrStatus],
    queryFn: () => api.ocrTasks({ status: ocrStatus }),
    enabled: isAdmin,
  })

  const createUser = useMutation({
    mutationFn: (v: {
      email: string
      name: string
      password: string
      role: 'ADMIN' | 'TEACHER' | 'JUDGE'
      school?: string
      expertise?: string
    }) => api.createUser(v),
    onSuccess: () => {
      message.success('账号已创建')
      setUserOpen(false)
      userForm.resetFields()
      void qc.invalidateQueries({ queryKey: ['admin-users'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const updateUser = useMutation({
    mutationFn: ({ id, body }: { id: string; body: { is_active?: boolean } }) =>
      api.updateUser(id, body),
    onSuccess: () => {
      message.success('账号已更新')
      void qc.invalidateQueries({ queryKey: ['admin-users'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const createProfile = useMutation({
    mutationFn: (v: {
      name: string
      version: number
      aggregation: 'MEAN' | 'TRIMMED_MEAN' | 'MEDIAN'
      itemsText: string
      thresholdsText?: string
    }) => {
      let items: RuleProfileItem[]
      try {
        items = JSON.parse(v.itemsText)
      } catch {
        throw new Error('评分维度不是合法 JSON')
      }
      let thresholds: Record<string, number> | undefined
      if (v.thresholdsText?.trim()) {
        try {
          thresholds = JSON.parse(v.thresholdsText)
        } catch {
          throw new Error('AI 阈值不是合法 JSON')
        }
      }
      return api.createRuleProfile({
        name: v.name,
        version: v.version,
        aggregation: v.aggregation,
        items,
        ai_thresholds: thresholds,
      })
    },
    onSuccess: () => {
      message.success('规则档案版本已创建')
      setProfileOpen(false)
      profileForm.resetFields()
      void qc.invalidateQueries({ queryKey: ['rule-profiles'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const resolveOcr = useMutation({
    mutationFn: (v: { taskId: string; action: 'complete' | 'fail'; text: string }) =>
      v.action === 'complete'
        ? api.completeOcrTask(v.taskId, v.text)
        : api.failOcrTask(v.taskId, v.text),
    onSuccess: () => {
      message.success('OCR 任务已更新')
      setOcrAction(null)
      setOcrText('')
      void qc.invalidateQueries({ queryKey: ['ocr-tasks'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const retryOcr = useMutation({
    mutationFn: (taskId: string) => api.retryOcrTask(taskId),
    onSuccess: () => {
      message.success('OCR 任务已重新入队')
      void qc.invalidateQueries({ queryKey: ['ocr-tasks'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const toggleProfile = useMutation({
    mutationFn: ({ id, is_active }: { id: string; is_active: boolean }) =>
      api.updateRuleProfile(id, { is_active }),
    onSuccess: () => {
      message.success('规则档案状态已更新')
      void qc.invalidateQueries({ queryKey: ['rule-profiles'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  if (!isAdmin) {
    return (
      <Card>
        <Typography.Text type="secondary">系统管理仅平台管理员可用。</Typography.Text>
      </Card>
    )
  }

  const userColumns: ColumnsType<AdminUser> = [
    { title: '姓名', dataIndex: 'name', width: 140 },
    { title: '邮箱', dataIndex: 'email', width: 220 },
    { title: '角色', dataIndex: 'role', width: 110, render: (v: string) => roleLabel(v) },
    { title: '学校', dataIndex: 'school', render: (v: string | null) => v ?? '—' },
    {
      title: '状态',
      dataIndex: 'is_active',
      width: 100,
      render: (v: boolean) => <Tag color={v ? 'success' : 'default'}>{v ? '启用' : '停用'}</Tag>,
    },
    {
      title: '操作',
      key: 'actions',
      width: 110,
      render: (_: unknown, r: AdminUser) => (
        <Switch
          size="small"
          checked={r.is_active}
          loading={updateUser.isPending && updateUser.variables?.id === r.id}
          onChange={(checked) => updateUser.mutate({ id: r.id, body: { is_active: checked } })}
        />
      ),
    },
  ]

  const ocrColumns: ColumnsType<OcrTask> = [
    { title: '版本', dataIndex: 'version_no', width: 70, render: (v: number | null) => (v ? `v${v}` : '—') },
    { title: '文件', dataIndex: 'file_name', width: 180, render: (v: string | null) => v ?? '—' },
    {
      title: '状态',
      dataIndex: 'status',
      width: 110,
      render: (v: string) => (
        <Tag color={v === 'PENDING' ? 'warning' : v === 'COMPLETED' ? 'success' : 'error'}>
          {v === 'PENDING' ? '待处理' : v === 'COMPLETED' ? '已完成' : '失败'}
        </Tag>
      ),
    },
    {
      title: '说明',
      dataIndex: 'reason',
      render: (v: string | null, r: OcrTask) =>
        v ?? (r.error_message ? `错误：${r.error_message}` : '—'),
    },
    {
      title: '正文字数',
      dataIndex: 'extracted_chars',
      width: 100,
    },
    {
      title: '引擎',
      dataIndex: 'engine',
      width: 100,
      render: (v: string | null | undefined) => v ?? '—',
    },
    {
      title: '操作',
      key: 'actions',
      width: 180,
      render: (_: unknown, r: OcrTask) => (
        <Space size={0}>
          {r.status === 'PENDING' && (
            <>
              <Button
                type="link"
                size="small"
                onClick={() => {
                  setOcrText('')
                  setOcrAction({ task: r, type: 'complete' })
                }}
              >
                回填文本
              </Button>
              <Button
                type="link"
                size="small"
                danger
                onClick={() => {
                  setOcrText('')
                  setOcrAction({ task: r, type: 'fail' })
                }}
              >
                标记失败
              </Button>
            </>
          )}
          {r.status === 'FAILED' && (
            <Button
              type="link"
              size="small"
              loading={retryOcr.isPending}
              onClick={() => retryOcr.mutate(r.id)}
            >
              重试
            </Button>
          )}
        </Space>
      ),
    },
  ]

  const profileColumns: ColumnsType<RuleProfile> = [
    { title: '名称', dataIndex: 'name', width: 180 },
    { title: '版本', dataIndex: 'version', width: 70, render: (v: number) => `v${v}` },
    { title: '汇总策略', dataIndex: 'aggregation', width: 130 },
    {
      title: '评分维度',
      dataIndex: 'items',
      render: (items: RuleProfileItem[]) =>
        items.map((i) => `${i.label || i.key} ${i.weight}`).join(' / ') || '—',
    },
    {
      title: 'AI 阈值',
      dataIndex: 'ai_thresholds',
      render: (v: Record<string, number>) =>
        Object.keys(v ?? {}).length ? JSON.stringify(v) : '默认',
    },
    {
      title: '启用',
      dataIndex: 'is_active',
      width: 90,
      render: (v: boolean, r: RuleProfile) => (
        <Switch
          size="small"
          checked={v}
          loading={toggleProfile.isPending && toggleProfile.variables?.id === r.id}
          onChange={(checked) => toggleProfile.mutate({ id: r.id, is_active: checked })}
        />
      ),
    },
  ]

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div>
        <Typography.Title level={4} style={{ marginBottom: 4 }}>
          系统管理
        </Typography.Title>
        <Typography.Text type="secondary">
          管理教师 / 管理员 / 评审账号，以及赛事规则档案的版本化配置。
        </Typography.Text>
      </div>

      <Tabs
        items={[
          {
            key: 'users',
            label: '账号管理',
            children: (
              <Card
                size="small"
                title="用户账号"
                extra={
                  <Space>
                    <Select
                      allowClear
                      placeholder="按角色筛选"
                      style={{ width: 150 }}
                      value={roleFilter}
                      onChange={setRoleFilter}
                      options={[
                        { value: 'ADMIN', label: '管理员' },
                        { value: 'TEACHER', label: '指导教师' },
                        { value: 'JUDGE', label: '评审专家' },
                        { value: 'CAPTAIN', label: '队长' },
                        { value: 'MEMBER', label: '队员' },
                      ]}
                    />
                    <Button type="primary" onClick={() => setUserOpen(true)}>
                      新建账号
                    </Button>
                  </Space>
                }
              >
                <Table
                  rowKey="id"
                  size="small"
                  loading={users.isLoading}
                  columns={userColumns}
                  dataSource={users.data ?? []}
                  pagination={{ pageSize: 20, showSizeChanger: false }}
                />
              </Card>
            ),
          },
          {
            key: 'ocr',
            label: 'OCR 队列',
            children: (
              <Card
                size="small"
                title="扫描件 / 不可提取文档 OCR 队列"
                extra={
                  <Select
                    allowClear
                    placeholder="状态筛选"
                    style={{ width: 150 }}
                    value={ocrStatus}
                    onChange={setOcrStatus}
                    options={[
                      { value: 'PENDING', label: '待处理' },
                      { value: 'COMPLETED', label: '已完成' },
                      { value: 'FAILED', label: '失败' },
                    ]}
                  />
                }
              >
                <Table
                  rowKey="id"
                  size="small"
                  loading={ocrTasks.isLoading}
                  columns={ocrColumns}
                  dataSource={ocrTasks.data ?? []}
                  pagination={{ pageSize: 20, showSizeChanger: false }}
                />
              </Card>
            ),
          },
          {
            key: 'profiles',
            label: '规则档案',
            children: (
              <Card
                size="small"
                title="规则档案版本"
                extra={
                  <Button type="primary" onClick={() => setProfileOpen(true)}>
                    新建规则版本
                  </Button>
                }
              >
                <Table
                  rowKey="id"
                  size="small"
                  loading={profiles.isLoading}
                  columns={profileColumns}
                  dataSource={profiles.data ?? []}
                  pagination={{ pageSize: 20, showSizeChanger: false }}
                />
              </Card>
            ),
          },
        ]}
      />

      <Modal
        title={
          ocrAction?.type === 'complete'
            ? `回填 OCR 文本 · v${ocrAction.task.version_no ?? '?'}`
            : `标记 OCR 失败 · v${ocrAction?.task.version_no ?? '?'}`
        }
        open={!!ocrAction}
        onCancel={() => setOcrAction(null)}
        onOk={() => {
          if (!ocrAction) return
          resolveOcr.mutate({
            taskId: ocrAction.task.id,
            action: ocrAction.type,
            text: ocrText.trim(),
          })
        }}
        confirmLoading={resolveOcr.isPending}
        okButtonProps={{
          disabled: ocrAction?.type === 'complete' ? ocrText.trim().length < 10 : ocrText.trim().length < 2,
        }}
        destroyOnClose
      >
        <Input.TextArea
          rows={8}
          value={ocrText}
          onChange={(e) => setOcrText(e.target.value)}
          placeholder={
            ocrAction?.type === 'complete'
              ? '粘贴 OCR 识别出的论文正文（至少 10 个字）'
              : '填写失败原因（至少 2 个字）'
          }
        />
      </Modal>

      <Modal
        title="新建账号"
        open={userOpen}
        onCancel={() => setUserOpen(false)}
        onOk={() => userForm.submit()}
        confirmLoading={createUser.isPending}
        destroyOnClose
      >
        <Form form={userForm} layout="vertical" onFinish={(v) => createUser.mutate(v)}>
          <Form.Item name="email" label="邮箱" rules={[{ required: true, message: '请输入邮箱' }]}>
            <Input />
          </Form.Item>
          <Form.Item name="name" label="姓名" rules={[{ required: true, message: '请输入姓名' }]}>
            <Input />
          </Form.Item>
          <Form.Item
            name="password"
            label="初始密码"
            rules={[{ required: true, min: 8, message: '至少 8 位' }]}
          >
            <Input.Password />
          </Form.Item>
          <Form.Item name="role" label="角色" rules={[{ required: true, message: '请选择角色' }]}>
            <Select
              options={[
                { value: 'TEACHER', label: '指导教师' },
                { value: 'JUDGE', label: '评审专家' },
                { value: 'ADMIN', label: '管理员' },
              ]}
            />
          </Form.Item>
          <Form.Item name="school" label="学校">
            <Input />
          </Form.Item>
          <Form.Item name="expertise" label="专业方向（评审专家）">
            <Input />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="新建规则档案版本"
        open={profileOpen}
        onCancel={() => setProfileOpen(false)}
        onOk={() => profileForm.submit()}
        confirmLoading={createProfile.isPending}
        width={640}
        destroyOnClose
      >
        <Form
          form={profileForm}
          layout="vertical"
          initialValues={{ version: 1, aggregation: 'MEAN', itemsText: DEFAULT_ITEMS }}
          onFinish={(v) => createProfile.mutate(v)}
        >
          <Form.Item name="name" label="名称" rules={[{ required: true, message: '请输入名称' }]}>
            <Input />
          </Form.Item>
          <Form.Item name="version" label="版本号" rules={[{ required: true }]}>
            <Input type="number" min={1} />
          </Form.Item>
          <Form.Item name="aggregation" label="汇总策略" rules={[{ required: true }]}>
            <Select
              options={[
                { value: 'MEAN', label: '算术平均' },
                { value: 'TRIMMED_MEAN', label: '去最高最低均值' },
                { value: 'MEDIAN', label: '中位数' },
              ]}
            />
          </Form.Item>
          <Form.Item
            name="itemsText"
            label="评分维度 JSON（权重合计必须为 100）"
            rules={[{ required: true, message: '请输入评分维度' }]}
          >
            <Input.TextArea rows={7} style={{ fontFamily: 'monospace' }} />
          </Form.Item>
          <Form.Item name="thresholdsText" label="AI 阈值 JSON（选填）">
            <Input.TextArea rows={3} placeholder='例如 {"score_gap": 12}' style={{ fontFamily: 'monospace' }} />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  )
}
