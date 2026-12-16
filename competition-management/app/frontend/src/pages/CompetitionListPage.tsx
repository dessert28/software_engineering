import { useState, type CSSProperties } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import {
  AppstoreOutlined,
  ArrowRightOutlined,
  PlusOutlined,
  SafetyCertificateOutlined,
  TableOutlined,
  TeamOutlined,
} from '@ant-design/icons'
import {
  App,
  Button,
  Card,
  Col,
  DatePicker,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Row,
  Segmented,
  Select,
  Space,
  Steps,
  Switch,
  Table,
  Tag,
  Typography,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import type { Dayjs } from 'dayjs'

import { api, type Competition, type CompetitionPayload } from '../api/client'
import { useAuth } from '../components/AuthContext'
import CountdownBadge from '../components/CountdownBadge'
import { stateColor, stateLabel } from '../lib/labels'
import { useCountUp } from '../lib/useCountUp'

interface CompetitionFormValues {
  title: string
  edition?: string
  organizer?: string
  description?: string
  min_team_size?: number
  max_team_size?: number
  require_school_review?: boolean
  rule_profile_id?: string | null
  registration_opens_at?: Dayjs
  registration_closes_at?: Dayjs
  submission_opens_at?: Dayjs
  submission_closes_at?: Dayjs
  appeal_opens_at?: Dayjs
  appeal_closes_at?: Dayjs
}

function stageStepIndex(state: string): number {
  if (['DRAFT', 'REGISTRATION_OPEN', 'REGISTRATION_CLOSED', 'QUALIFICATION_REVIEW'].includes(state))
    return 0
  if (['RUNNING', 'SUBMISSION_OPEN', 'SUBMISSION_CLOSED'].includes(state)) return 1
  if (['REVIEWING', 'RESULT_PENDING'].includes(state)) return 2
  return 3
}

export default function CompetitionListPage() {
  const { hasRole } = useAuth()
  const isAdmin = hasRole('ADMIN')
  const { message } = App.useApp()
  const qc = useQueryClient()
  const [createOpen, setCreateOpen] = useState(false)
  const [viewMode, setViewMode] = useState<'cards' | 'table'>('cards')
  const [form] = Form.useForm<CompetitionFormValues>()

  const { data, isLoading } = useQuery({ queryKey: ['competitions'], queryFn: api.competitions })
  const ruleProfiles = useQuery({
    queryKey: ['rule-profiles'],
    queryFn: api.ruleProfiles,
    enabled: isAdmin,
  })

  const createComp = useMutation({
    mutationFn: (values: CompetitionFormValues) => {
      const payload: CompetitionPayload = {
        title: values.title.trim(),
        edition: values.edition?.trim() || undefined,
        organizer: values.organizer?.trim() || undefined,
        description: values.description?.trim() || undefined,
        min_team_size: values.min_team_size,
        max_team_size: values.max_team_size,
        require_school_review: values.require_school_review ?? false,
        registration_opens_at: values.registration_opens_at?.toISOString(),
        registration_closes_at: values.registration_closes_at?.toISOString(),
        submission_opens_at: values.submission_opens_at?.toISOString(),
        submission_closes_at: values.submission_closes_at?.toISOString(),
        appeal_opens_at: values.appeal_opens_at?.toISOString(),
        appeal_closes_at: values.appeal_closes_at?.toISOString(),
        rule_profile_id: values.rule_profile_id ?? null,
      }
      return api.createCompetition(payload)
    },
    onSuccess: () => {
      message.success('赛事已创建')
      setCreateOpen(false)
      form.resetFields()
      void qc.invalidateQueries({ queryKey: ['competitions'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const autoAdvance = useMutation({
    mutationFn: api.autoAdvanceCompetitions,
    onSuccess: (rows) => {
      message.success(
        rows.length ? `已自动推进 ${rows.length} 个状态节点` : '当前没有到期需要推进的赛事',
      )
      void qc.invalidateQueries({ queryKey: ['competitions'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const deleteComp = useMutation({
    mutationFn: (id: string) => api.deleteCompetition(id),
    onSuccess: () => {
      message.success('赛事已删除')
      void qc.invalidateQueries({ queryKey: ['competitions'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const list = data ?? []
  const activeSubmissionCount = list.filter((c) =>
    ['REGISTRATION_OPEN', 'RUNNING', 'SUBMISSION_OPEN'].includes(c.state),
  ).length
  const reviewingCount = list.filter((c) =>
    ['SUBMISSION_CLOSED', 'REVIEWING', 'RESULT_PENDING'].includes(c.state),
  ).length
  const publishedCount = list.filter((c) =>
    ['RESULT_PUBLISHED', 'APPEAL', 'ARCHIVED'].includes(c.state),
  ).length

  const totalShown = useCountUp(list.length)
  const activeShown = useCountUp(activeSubmissionCount)
  const reviewingShown = useCountUp(reviewingCount)
  const publishedShown = useCountUp(publishedCount)

  const columns: ColumnsType<Competition> = [
    {
      title: '赛事名称',
      dataIndex: 'title',
      render: (title: string, row) => (
        <Space direction="vertical" size={2}>
          <Link to={`/competitions/${row.id}`} style={{ fontWeight: 600 }}>
            {title}
          </Link>
          <Space size={6}>
            {row.organizer && (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {row.organizer}
              </Typography.Text>
            )}
            {row.require_school_review && <Tag color="cyan">需学校审核</Tag>}
          </Space>
        </Space>
      ),
    },
    { title: '届次', dataIndex: 'edition', width: 140, render: (v: string | null) => v ?? '—' },
    {
      title: '状态',
      dataIndex: 'state',
      width: 130,
      filters: [...new Set(list.map((c) => c.state))].map((s) => ({
        text: stateLabel(s),
        value: s,
      })),
      onFilter: (value, row) => row.state === value,
      render: (s: string) => <Tag color={stateColor(s)}>{stateLabel(s)}</Tag>,
    },
    {
      title: '队伍规模',
      width: 110,
      render: (_, row) => `${row.min_team_size}–${row.max_team_size} 人`,
    },
    {
      title: '提交锁窗倒计时',
      dataIndex: 'submission_closes_at',
      width: 230,
      render: (v: string | null, row) =>
        v ? (
          <CountdownBadge submissionClosesAt={v} state={row.state} />
        ) : (
          <Typography.Text type="secondary">未设置</Typography.Text>
        ),
    },
    ...(isAdmin
      ? [
          {
            title: '操作',
            key: 'actions',
            width: 90,
            render: (_: unknown, row: Competition) =>
              row.state === 'DRAFT' ? (
                <Popconfirm
                  title="确认删除该草稿赛事？"
                  okText="删除"
                  cancelText="取消"
                  onConfirm={() => deleteComp.mutate(row.id)}
                >
                  <Button type="link" size="small" danger loading={deleteComp.isPending}>
                    删除
                  </Button>
                </Popconfirm>
              ) : (
                '—'
              ),
          },
        ]
      : []),
  ]

  return (
    <Space direction="vertical" size={18} style={{ width: '100%' }}>
      <div className="mmcm-hero-banner mmcm-grid-bg">
        <Row gutter={[20, 16]} align="middle">
          <Col xs={24} lg={14}>
            <Space direction="vertical" size={8}>
              <Space wrap>
                <span className="mmcm-hero-chip">校内赛 · 校际选拔赛 · 72h 赛期规范</span>
                <span className="mmcm-hero-chip">核心机制：双盲评阅 + 名额划线</span>
              </Space>
              <Typography.Title level={3} style={{ color: '#fff', margin: 0 }}>
                数学建模赛事中心
              </Typography.Title>
              <Typography.Text style={{ color: '#cbd5e1', fontSize: 13 }}>
                完整串联「报名资格审 → 72h 集中赛期与版本迭代 → 提交前学校审核 → MaterialRef 双盲评审 → 名额比例划线与边界复审」。
              </Typography.Text>
            </Space>
          </Col>
          <Col xs={24} lg={10}>
            <Row gutter={[10, 10]}>
              <Col span={12}>
                <div className="mmcm-stat-tile">
                  <div style={{ fontSize: 12, color: '#94a3b8' }}>平台赛事总数</div>
                  <div className="mmcm-mono" style={{ fontSize: 22, fontWeight: 700, color: '#fff' }}>
                    {totalShown}
                  </div>
                </div>
              </Col>
              <Col span={12}>
                <div className="mmcm-stat-tile">
                  <div style={{ fontSize: 12, color: '#94a3b8' }}>报名 / 提交进行中</div>
                  <div className="mmcm-mono" style={{ fontSize: 22, fontWeight: 700, color: '#38bdf8' }}>
                    {activeShown}
                  </div>
                </div>
              </Col>
              <Col span={12}>
                <div className="mmcm-stat-tile">
                  <div style={{ fontSize: 12, color: '#94a3b8' }}>双盲评审 / 复核中</div>
                  <div className="mmcm-mono" style={{ fontSize: 22, fontWeight: 700, color: '#2dd4bf' }}>
                    {reviewingShown}
                  </div>
                </div>
              </Col>
              <Col span={12}>
                <div className="mmcm-stat-tile">
                  <div style={{ fontSize: 12, color: '#94a3b8' }}>已发布成绩 / 归档</div>
                  <div className="mmcm-mono" style={{ fontSize: 22, fontWeight: 700, color: '#fbbf24' }}>
                    {publishedShown}
                  </div>
                </div>
              </Col>
            </Row>
          </Col>
        </Row>
      </div>

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
        <Space>
          <Segmented
            value={viewMode}
            onChange={(v) => setViewMode(v as 'cards' | 'table')}
            options={[
              { label: '卡片视图', value: 'cards', icon: <AppstoreOutlined /> },
              { label: '表格视图', value: 'table', icon: <TableOutlined /> },
            ]}
          />
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>
            {isAdmin
              ? '管理员可创建赛事、配置学校审核开关并推进 12 态生命周期。'
              : '点击进入赛事查看公告与赛题；校审与作品提交在「我的队伍」或赛事详情内完成。'}
          </Typography.Text>
        </Space>
        {isAdmin && (
          <Space>
            <Button loading={autoAdvance.isPending} onClick={() => autoAdvance.mutate()}>
              自动推进到期赛事
            </Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
              新建赛事
            </Button>
          </Space>
        )}
      </div>

      {viewMode === 'table' ? (
        <Card className="mmcm-card" styles={{ body: { padding: 0 } }}>
          <Table
            rowKey="id"
            loading={isLoading}
            columns={columns}
            dataSource={list}
            pagination={false}
            locale={{ emptyText: '暂无赛事' }}
          />
        </Card>
      ) : list.length === 0 && !isLoading ? (
        <Card className="mmcm-card">
          <Empty description="暂无赛事" />
        </Card>
      ) : (
        <Row gutter={[16, 16]}>
          {list.map((c, i) => (
            <Col xs={24} lg={12} key={c.id} style={{ '--stagger': i } as CSSProperties}>
              <Card className="mmcm-comp-card" loading={isLoading}>
                <Space direction="vertical" size={12} style={{ width: '100%' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
                    <Space direction="vertical" size={4}>
                      <Space wrap size={6}>
                        <Tag color={stateColor(c.state)}>{stateLabel(c.state)}</Tag>
                        {c.require_school_review && (
                          <Tag color="cyan" icon={<SafetyCertificateOutlined />}>
                            提交前学校审核
                          </Tag>
                        )}
                        {c.edition && <Tag>{c.edition}</Tag>}
                      </Space>
                      <Typography.Title level={5} style={{ margin: 0 }}>
                        <Link to={`/competitions/${c.id}`} style={{ color: '#0f172a' }}>
                          {c.title}
                        </Link>
                      </Typography.Title>
                    </Space>
                    {isAdmin && c.state === 'DRAFT' && (
                      <Popconfirm
                        title="确认删除该草稿赛事？"
                        okText="删除"
                        cancelText="取消"
                        onConfirm={() => deleteComp.mutate(c.id)}
                      >
                        <Button type="link" size="small" danger>
                          删除
                        </Button>
                      </Popconfirm>
                    )}
                  </div>

                  {c.description && (
                    <Typography.Paragraph
                      type="secondary"
                      ellipsis={{ rows: 2 }}
                      style={{ marginBottom: 0, fontSize: 13 }}
                    >
                      {c.description}
                    </Typography.Paragraph>
                  )}

                  <Steps
                    size="small"
                    current={stageStepIndex(c.state)}
                    items={[
                      { title: '组队资格审' },
                      { title: '72h赛期/校审' },
                      { title: '双盲评阅' },
                      { title: '划线公示' },
                    ]}
                  />

                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      gap: 10,
                      paddingTop: 10,
                      borderTop: '1px solid #edf1f7',
                      flexWrap: 'wrap',
                    }}
                  >
                    <Space wrap size={10}>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        <TeamOutlined /> {c.min_team_size}–{c.max_team_size} 人
                      </Typography.Text>
                      {c.organizer && (
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          {c.organizer}
                        </Typography.Text>
                      )}
                      <CountdownBadge submissionClosesAt={c.submission_closes_at} state={c.state} />
                    </Space>
                    <Link to={`/competitions/${c.id}`}>
                      <Button type="primary" size="small" ghost icon={<ArrowRightOutlined />} iconPosition="end">
                        进入工作台
                      </Button>
                    </Link>
                  </div>
                </Space>
              </Card>
            </Col>
          ))}
        </Row>
      )}

      <Modal
        title="新建数模赛事"
        open={createOpen}
        width={660}
        onCancel={() => setCreateOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={createComp.isPending}
        okText="创建"
        cancelText="取消"
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{ min_team_size: 1, max_team_size: 3, require_school_review: true }}
          onFinish={(values) => createComp.mutate(values)}
        >
          <Form.Item
            name="title"
            label="赛事名称"
            rules={[{ required: true, message: '请输入赛事名称' }]}
          >
            <Input placeholder="例如：2026 全国大学生数学建模校际选拔赛" />
          </Form.Item>
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="edition" label="届次">
                <Input placeholder="例如：2026 秋季赛 · 72h" />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="organizer" label="主办方">
                <Input placeholder="例如：数理学院建模竞赛组委会" />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="description" label="赛事简介">
            <Input.TextArea rows={3} placeholder="赛事说明、命题范围与提交要求等" />
          </Form.Item>
          <Row gutter={12} align="middle">
            <Col span={8}>
              <Form.Item name="min_team_size" label="最少队员数">
                <InputNumber min={1} max={10} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="max_team_size" label="最多队员数">
                <InputNumber min={1} max={10} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item
                name="require_school_review"
                label="提交前学校审核"
                valuePropName="checked"
                tooltip="开启后，学生正式提交论文前须先经过本校教师/审核员脱敏与格式审核通过"
              >
                <Switch checkedChildren="开启" unCheckedChildren="关闭" />
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="registration_opens_at" label="报名开始时间">
                <DatePicker showTime style={{ width: '100%' }} placeholder="选择时间" />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="registration_closes_at" label="报名截止时间">
                <DatePicker showTime style={{ width: '100%' }} placeholder="选择时间" />
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="submission_opens_at" label="提交开始时间">
                <DatePicker showTime style={{ width: '100%' }} placeholder="选择时间" />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="submission_closes_at" label="提交截止时间">
                <DatePicker showTime style={{ width: '100%' }} placeholder="选择时间" />
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="appeal_opens_at" label="申诉开始时间（选填）">
                <DatePicker showTime style={{ width: '100%' }} placeholder="选择时间" />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="appeal_closes_at" label="申诉截止时间（选填）">
                <DatePicker showTime style={{ width: '100%' }} placeholder="选择时间" />
              </Form.Item>
            </Col>
          </Row>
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
        </Form>
      </Modal>
    </Space>
  )
}
