import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { Dayjs } from 'dayjs'
import {
  App,
  Badge,
  Button,
  Card,
  DatePicker,
  Descriptions,
  Empty,
  Form,
  Input,
  Modal,
  Popconfirm,
  Radio,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'

import { api, type Notification } from '../api/client'
import { useAuth } from '../components/AuthContext'
import { NOTIFICATION_STATUS_LABEL, ROLE_LABEL } from '../lib/labels'

const ROLE_OPTIONS = ['ADMIN', 'JUDGE', 'TEACHER', 'CAPTAIN', 'MEMBER'].map((r) => ({
  value: r,
  label: ROLE_LABEL[r] ?? r,
}))

const ADMIN_ROLE_FILTER_OPTIONS = [{ value: 'ALL', label: '全体用户' }, ...ROLE_OPTIONS]

interface SendForm {
  title: string
  body?: string
  competition_id?: string
  targetType: 'all' | 'role' | 'user'
  target_role?: string
  recipient_id?: string
  channel?: 'IN_APP' | 'EMAIL' | 'WEBHOOK'
  scheduled_at?: Dayjs | null
}

export default function NotificationsPage() {
  const { hasRole } = useAuth()
  const isAdmin = hasRole('ADMIN')
  const { message } = App.useApp()
  const qc = useQueryClient()
  const [form] = Form.useForm<SendForm>()

  const [scope, setScope] = useState<'mine' | 'all'>('mine')
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [filterCid, setFilterCid] = useState<string | undefined>()
  const [filterRole, setFilterRole] = useState<string | undefined>()
  const [sendOpen, setSendOpen] = useState(false)
  const [markingId, setMarkingId] = useState<string | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const [detail, setDetail] = useState<{ item: Notification; from: 'mine' | 'all' } | null>(null)

  const comps = useQuery({ queryKey: ['competition-options'], queryFn: api.competitionOptions })
  const unread = useQuery({ queryKey: ['unread-count'], queryFn: api.unreadCount })
  const recipients = useQuery({
    queryKey: ['notification-recipients'],
    queryFn: api.notificationRecipients,
    enabled: isAdmin && sendOpen,
  })
  const mine = useQuery({
    queryKey: ['notifications', 'mine', unreadOnly],
    queryFn: () => api.myNotifications(unreadOnly),
  })
  const all = useQuery({
    queryKey: ['notifications', 'all', filterCid ?? '', filterRole ?? '', unreadOnly],
    queryFn: () =>
      api.allNotifications({
        competition_id: filterCid,
        role: filterRole,
        unread_only: unreadOnly,
      }),
    enabled: isAdmin && scope === 'all',
  })

  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ['notifications'] })
    void qc.invalidateQueries({ queryKey: ['unread-count'] })
  }

  const markRead = useMutation({
    mutationFn: (id: string) => api.markNotificationRead(id),
    onSuccess: (updated) => {
      setDetail((prev) => (prev && prev.item.id === updated.id ? { ...prev, item: updated } : prev))
      invalidate()
    },
    onError: (e: Error) => message.error(e.message),
    onSettled: () => setMarkingId(null),
  })

  const markAllRead = useMutation({
    mutationFn: () => api.markAllNotificationsRead(),
    onSuccess: (res) => {
      message.success(res.updated ? `已将 ${res.updated} 条通知标记为已读` : '当前没有未读通知')
      invalidate()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const send = useMutation({
    mutationFn: (v: SendForm) =>
      api.sendNotification({
        title: v.title,
        body: v.body,
        competition_id: v.competition_id,
        target_role:
          v.targetType === 'all' ? 'ALL' : v.targetType === 'role' ? v.target_role : undefined,
        recipient_id: v.targetType === 'user' ? v.recipient_id : undefined,
        channel: v.channel ?? 'IN_APP',
        scheduled_at: v.scheduled_at ? v.scheduled_at.toISOString() : undefined,
      }),
    onSuccess: (rows) => {
      message.success(`已发送 ${rows.length} 条通知`)
      setSendOpen(false)
      form.resetFields()
      setScope('all')
      invalidate()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const retryNote = useMutation({
    mutationFn: (id: string) => api.retryNotification(id),
    onSuccess: () => {
      message.success('外部通知已重试')
      invalidate()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const deleteNote = useMutation({
    mutationFn: (id: string) => api.deleteNotification(id),
    onSuccess: () => {
      message.success('通知已删除')
      invalidate()
    },
    onError: (e: Error) => message.error(e.message),
    onSettled: () => setDeletingId(null),
  })

  const mineRows = useMemo(() => {
    const list = mine.data ?? []
    return filterCid ? list.filter((n) => n.competition_id === filterCid) : list
  }, [mine.data, filterCid])

  const allRows = all.data ?? []
  const unreadTotal = unread.data?.count ?? 0

  const compTitle = (id: string | null) =>
    id ? comps.data?.find((c) => c.id === id)?.title ?? id.slice(0, 8) : '全站'

  const renderTarget = (r: Notification) => {
    if (r.recipient_name || r.recipient_email) {
      return (
        <Space size={4} wrap>
          <span>
            {r.recipient_name ?? '用户'}
            {r.recipient_email ? ` (${r.recipient_email})` : ''}
          </span>
          {r.target_role === 'ALL' && <Tag>全员</Tag>}
        </Space>
      )
    }
    if (r.recipient_id) return `用户 ${r.recipient_id.slice(0, 8)}…`
    if (r.target_role === 'ALL') return '全体用户'
    return ROLE_LABEL[r.target_role ?? ''] ?? r.target_role ?? '—'
  }

  const openDetail = (item: Notification, from: 'mine' | 'all') => {
    setDetail({ item, from })
    if (from === 'mine' && item.status !== 'READ') {
      setMarkingId(item.id)
      markRead.mutate(item.id)
    }
  }

  const sharedPrefixColumns = (from: 'mine' | 'all'): ColumnsType<Notification> => [
    {
      title: '标题',
      dataIndex: 'title',
      width: 220,
      ellipsis: true,
      render: (title: string, r) => (
        <Button
          type="link"
          style={{ padding: 0, height: 'auto', fontWeight: r.status !== 'READ' ? 600 : 400 }}
          onClick={() => openDetail(r, from)}
        >
          <Space size={6}>
            {r.status !== 'READ' && from === 'mine' && <Badge status="processing" />}
            <span>{title}</span>
          </Space>
        </Button>
      ),
    },
    { title: '正文', dataIndex: 'body', ellipsis: true },
    {
      title: '赛事',
      dataIndex: 'competition_id',
      width: 170,
      ellipsis: true,
      render: (v: string | null) =>
        v ? <Link to={`/competitions/${v}`}>{compTitle(v)}</Link> : '全站',
    },
  ]

  const mineColumns: ColumnsType<Notification> = [
    ...sharedPrefixColumns('mine'),
    {
      title: '来源',
      width: 110,
      render: (_: unknown, r) =>
        r.target_role === 'ALL'
          ? '全员广播'
          : r.recipient_id
            ? '个人通知'
            : `${ROLE_LABEL[r.target_role ?? ''] ?? r.target_role ?? ''}通知`,
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 90,
      render: (v: string) => (
        <Tag color={v === 'READ' ? 'success' : v === 'FAILED' ? 'error' : 'processing'}>
          {NOTIFICATION_STATUS_LABEL[v] ?? v}
        </Tag>
      ),
    },
    {
      title: '时间',
      dataIndex: 'created_at',
      width: 165,
      render: (v: string) => new Date(v).toLocaleString('zh-CN'),
    },
    {
      title: '操作',
      key: 'actions',
      width: 145,
      render: (_: unknown, r) => (
        <Space size={4}>
          <Button type="link" size="small" onClick={() => openDetail(r, 'mine')}>
            详情
          </Button>
          {r.status !== 'READ' && (
            <Button
              type="link"
              size="small"
              loading={markingId === r.id}
              onClick={() => {
                setMarkingId(r.id)
                markRead.mutate(r.id, {
                  onSuccess: () => message.success('已标记为已读'),
                })
              }}
            >
              标记已读
            </Button>
          )}
        </Space>
      ),
    },
  ]

  const adminColumns: ColumnsType<Notification> = [
    ...sharedPrefixColumns('all'),
    {
      title: '接收对象',
      width: 210,
      ellipsis: true,
      render: (_: unknown, r) => renderTarget(r),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 90,
      render: (v: string) => (
        <Tag color={v === 'READ' ? 'success' : v === 'FAILED' ? 'error' : 'processing'}>
          {NOTIFICATION_STATUS_LABEL[v] ?? v}
        </Tag>
      ),
    },
    {
      title: '时间',
      dataIndex: 'created_at',
      width: 165,
      render: (v: string) => new Date(v).toLocaleString('zh-CN'),
    },
    {
      title: '操作',
      key: 'actions',
      width: 120,
      render: (_: unknown, r) => (
        <Space size={4}>
          <Button type="link" size="small" onClick={() => openDetail(r, 'all')}>
            详情
          </Button>
          <Popconfirm
            title="确认删除这条通知？"
            okText="删除"
            cancelText="取消"
            onConfirm={() => {
              setDeletingId(r.id)
              deleteNote.mutate(r.id)
            }}
          >
            <Button type="link" size="small" danger loading={deletingId === r.id}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ]

  const filterBar = (
    <Space wrap style={{ marginBottom: 12 }}>
      <Radio.Group size="small" value={unreadOnly} onChange={(e) => setUnreadOnly(e.target.value)}>
        <Radio.Button value={false}>全部</Radio.Button>
        <Radio.Button value={true}>仅未读</Radio.Button>
      </Radio.Group>
      <Select
        allowClear
        size="small"
        style={{ width: 220 }}
        placeholder="按赛事筛选"
        value={filterCid}
        onChange={setFilterCid}
        options={(comps.data ?? []).map((c) => ({ value: c.id, label: c.title }))}
      />
      {scope === 'all' && isAdmin && (
        <Select
          allowClear
          size="small"
          style={{ width: 150 }}
          placeholder="按接收角色筛选"
          value={filterRole}
          onChange={setFilterRole}
          options={ADMIN_ROLE_FILTER_OPTIONS}
        />
      )}
    </Space>
  )

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
        <div>
          <Typography.Title level={4} style={{ marginBottom: 4 }}>
            通知中心
          </Typography.Title>
          <Typography.Text type="secondary">
            支持赛事公告、报名审核、评审任务、成绩发布自动通知及站内广播；点击通知可阅读正文并跳转对应赛事。
          </Typography.Text>
        </div>
        <Space>
          <Button
            disabled={unreadTotal === 0}
            loading={markAllRead.isPending}
            onClick={() => markAllRead.mutate()}
          >
            全部标为已读
          </Button>
          {isAdmin && (
            <Button type="primary" onClick={() => setSendOpen(true)}>
              发送通知
            </Button>
          )}
        </Space>
      </Space>

      <Card size="small">
        <Tabs
          activeKey={scope}
          onChange={(k) => setScope(k as 'mine' | 'all')}
          items={[
            {
              key: 'mine',
              label: (
                <Space size={6}>
                  <span>我的收件箱</span>
                  {unreadTotal > 0 && <Badge count={unreadTotal} size="small" />}
                </Space>
              ),
              children: (
                <>
                  {filterBar}
                  <Table
                    rowKey="id"
                    size="small"
                    loading={mine.isLoading}
                    columns={mineColumns}
                    dataSource={mineRows}
                    pagination={{ pageSize: 20, showSizeChanger: false }}
                    locale={{ emptyText: <Empty description="暂无收到的通知" /> }}
                  />
                </>
              ),
            },
            ...(isAdmin
              ? [
                  {
                    key: 'all',
                    label: '全部发送记录',
                    children: (
                      <>
                        {filterBar}
                        <Table
                          rowKey="id"
                          size="small"
                          loading={all.isLoading}
                          columns={adminColumns}
                          dataSource={allRows}
                          pagination={{ pageSize: 20, showSizeChanger: false }}
                          locale={{ emptyText: <Empty description="暂无通知发送记录" /> }}
                        />
                      </>
                    ),
                  },
                ]
              : []),
          ]}
        />
      </Card>

      <Modal
        title="发送通知"
        open={sendOpen}
        onCancel={() => setSendOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={send.isPending}
        okText="发送"
        destroyOnClose
      >
        <Form<SendForm>
          form={form}
          layout="vertical"
          initialValues={{ targetType: 'all' }}
          onFinish={(v) => send.mutate(v)}
        >
          <Form.Item
            name="title"
            label="标题"
            rules={[
              { required: true, message: '请输入标题' },
              { min: 2, message: '标题至少 2 个字' },
            ]}
          >
            <Input maxLength={200} placeholder="通知标题" />
          </Form.Item>
          <Form.Item name="body" label="正文">
            <Input.TextArea rows={4} placeholder="通知正文（可选，支持多行展示）" />
          </Form.Item>
          <Form.Item name="competition_id" label="关联赛事（可选）">
            <Select
              allowClear
              placeholder="全站通知（不绑定赛事）"
              options={(comps.data ?? []).map((c) => ({ value: c.id, label: c.title }))}
            />
          </Form.Item>
          <Form.Item name="channel" label="通知通道" initialValue="IN_APP">
            <Select
              options={[
                { value: 'IN_APP', label: '站内通知' },
                { value: 'EMAIL', label: '邮件（SMTP）' },
                { value: 'WEBHOOK', label: 'Webhook（短信/IM 网关）' },
              ]}
            />
          </Form.Item>
          <Form.Item
            name="scheduled_at"
            label="定时发送时间（选填）"
            extra="留空立即发送；未来时间先进入待发送状态，到期后由派发接口或收件箱读取触发"
          >
            <DatePicker showTime style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="targetType" label="接收方式">
            <Radio.Group>
              <Radio value="all">全员广播</Radio>
              <Radio value="role">按角色广播</Radio>
              <Radio value="user">指定用户</Radio>
            </Radio.Group>
          </Form.Item>
          <Form.Item noStyle shouldUpdate={(prev, cur) => prev.targetType !== cur.targetType}>
            {({ getFieldValue }) => {
              const mode = getFieldValue('targetType')
              if (mode === 'all') return null
              if (mode === 'role') {
                return (
                  <Form.Item
                    name="target_role"
                    label="目标角色"
                    rules={[{ required: true, message: '请选择目标角色' }]}
                  >
                    <Select placeholder="选择角色" options={ROLE_OPTIONS} />
                  </Form.Item>
                )
              }
              return (
                <Form.Item
                  name="recipient_id"
                  label="接收用户"
                  rules={[{ required: true, message: '请选择接收用户' }]}
                >
                  <Select
                    showSearch
                    loading={recipients.isLoading}
                    placeholder="按姓名或邮箱搜索用户"
                    optionFilterProp="label"
                    options={(recipients.data ?? []).map((u) => ({
                      value: u.id,
                      label: `${u.name}（${u.email} · ${ROLE_LABEL[u.role] ?? u.role}）`,
                    }))}
                  />
                </Form.Item>
              )
            }}
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={detail?.item.title ?? '通知详情'}
        open={!!detail}
        onCancel={() => setDetail(null)}
        footer={
          detail && (
            <Space>
              {detail.from === 'mine' && detail.item.status !== 'READ' && (
                <Button
                  loading={markingId === detail.item.id}
                  onClick={() => {
                    setMarkingId(detail.item.id)
                    markRead.mutate(detail.item.id)
                  }}
                >
                  标记已读
                </Button>
              )}
              {detail.from === 'all' &&
                detail.item.channel !== 'IN_APP' &&
                detail.item.status === 'FAILED' && (
                  <Button
                    loading={retryNote.isPending}
                    onClick={async () => {
                      const updated = await retryNote.mutateAsync(detail.item.id)
                      setDetail({ ...detail, item: updated })
                    }}
                  >
                    重试发送
                  </Button>
                )}
              <Button type="primary" onClick={() => setDetail(null)}>
                关闭
              </Button>
            </Space>
          )
        }
        width={620}
      >
        {detail && (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Descriptions size="small" column={2} bordered>
              <Descriptions.Item label="状态">
                <Tag color={detail.item.status === 'READ' ? 'success' : 'processing'}>
                  {NOTIFICATION_STATUS_LABEL[detail.item.status] ?? detail.item.status}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="发送时间">
                {new Date(detail.item.created_at).toLocaleString('zh-CN')}
              </Descriptions.Item>
              <Descriptions.Item label="接收对象">{renderTarget(detail.item)}</Descriptions.Item>
              <Descriptions.Item label="通道">
                {detail.item.channel === 'IN_APP'
                  ? '站内'
                  : detail.item.channel === 'EMAIL'
                    ? '邮件'
                    : detail.item.channel === 'WEBHOOK'
                      ? 'Webhook'
                      : detail.item.channel}
                {detail.item.channel !== 'IN_APP' && ` · 尝试 ${detail.item.attempts ?? 0} 次`}
              </Descriptions.Item>
              <Descriptions.Item label="定时时间">
                {detail.item.scheduled_at
                  ? new Date(detail.item.scheduled_at).toLocaleString('zh-CN')
                  : '—'}
              </Descriptions.Item>
              {detail.item.last_error && (
                <Descriptions.Item label="最近错误" span={2}>
                  <Typography.Text type="danger">{detail.item.last_error}</Typography.Text>
                </Descriptions.Item>
              )}
              <Descriptions.Item label="关联赛事">
                {detail.item.competition_id ? (
                  <Link
                    to={`/competitions/${detail.item.competition_id}`}
                    onClick={() => setDetail(null)}
                  >
                    {compTitle(detail.item.competition_id)}
                  </Link>
                ) : (
                  '全站通知'
                )}
              </Descriptions.Item>
            </Descriptions>
            <Card size="small" type="inner" title="通知正文">
              <Typography.Paragraph style={{ marginBottom: 0, whiteSpace: 'pre-wrap' }}>
                {detail.item.body || '（无正文内容）'}
              </Typography.Paragraph>
            </Card>
          </Space>
        )}
      </Modal>
    </Space>
  )
}
