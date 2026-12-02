import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { PlusOutlined } from '@ant-design/icons'
import {
  App,
  Button,
  Card,
  Col,
  DatePicker,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Row,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import type { Dayjs } from 'dayjs'

import { api, type Competition, type CompetitionPayload } from '../api/client'
import { useAuth } from '../components/AuthContext'
import { stateColor, stateLabel } from '../lib/labels'

interface CompetitionFormValues {
  title: string
  edition?: string
  organizer?: string
  description?: string
  min_team_size?: number
  max_team_size?: number
  registration_opens_at?: Dayjs
  registration_closes_at?: Dayjs
  submission_opens_at?: Dayjs
  submission_closes_at?: Dayjs
}

export default function CompetitionListPage() {
  const { hasRole } = useAuth()
  const isAdmin = hasRole('ADMIN')
  const { message } = App.useApp()
  const qc = useQueryClient()
  const [createOpen, setCreateOpen] = useState(false)
  const [form] = Form.useForm<CompetitionFormValues>()

  const { data, isLoading } = useQuery({ queryKey: ['competitions'], queryFn: api.competitions })

  const createComp = useMutation({
    mutationFn: (values: CompetitionFormValues) => {
      const payload: CompetitionPayload = {
        title: values.title.trim(),
        edition: values.edition?.trim() || undefined,
        organizer: values.organizer?.trim() || undefined,
        description: values.description?.trim() || undefined,
        min_team_size: values.min_team_size,
        max_team_size: values.max_team_size,
        registration_opens_at: values.registration_opens_at?.toISOString(),
        registration_closes_at: values.registration_closes_at?.toISOString(),
        submission_opens_at: values.submission_opens_at?.toISOString(),
        submission_closes_at: values.submission_closes_at?.toISOString(),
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

  const deleteComp = useMutation({
    mutationFn: (id: string) => api.deleteCompetition(id),
    onSuccess: () => {
      message.success('赛事已删除')
      void qc.invalidateQueries({ queryKey: ['competitions'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const columns: ColumnsType<Competition> = [
    {
      title: '赛事名称',
      dataIndex: 'title',
      render: (title: string, row) => <Link to={`/competitions/${row.id}`}>{title}</Link>,
    },
    { title: '届次', dataIndex: 'edition', width: 120, render: (v: string | null) => v ?? '—' },
    {
      title: '状态',
      dataIndex: 'state',
      width: 130,
      filters: [...new Set((data ?? []).map((c) => c.state))].map((s) => ({
        text: stateLabel(s),
        value: s,
      })),
      onFilter: (value, row) => row.state === value,
      render: (s: string) => <Tag color={stateColor(s)}>{stateLabel(s)}</Tag>,
    },
    {
      title: '队伍规模',
      width: 120,
      render: (_, row) => `${row.min_team_size}–${row.max_team_size} 人`,
    },
    {
      title: '提交截止',
      dataIndex: 'submission_closes_at',
      width: 180,
      render: (v: string | null) => (v ? new Date(v).toLocaleString('zh-CN') : '未设置'),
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
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 16 }}>
        <div>
          <Typography.Title level={4} style={{ marginBottom: 4 }}>
            赛事列表
          </Typography.Title>
          <Typography.Text type="secondary">
            {isAdmin
              ? '点击赛事进入详情，可在详情页执行状态迁移、分配评审与发布成绩。'
              : '点击赛事查看详情与公告；报名请在「我的队伍」中操作。'}
          </Typography.Text>
        </div>
        {isAdmin && (
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
            新建赛事
          </Button>
        )}
      </div>

      <Card styles={{ body: { padding: 0 } }}>
        <Table
          rowKey="id"
          loading={isLoading}
          columns={columns}
          dataSource={data ?? []}
          pagination={false}
          locale={{ emptyText: '暂无赛事' }}
        />
      </Card>

      <Modal
        title="新建赛事"
        open={createOpen}
        width={640}
        onCancel={() => setCreateOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={createComp.isPending}
        okText="创建"
        cancelText="取消"
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{ min_team_size: 1, max_team_size: 3 }}
          onFinish={(values) => createComp.mutate(values)}
        >
          <Form.Item
            name="title"
            label="赛事名称"
            rules={[{ required: true, message: '请输入赛事名称' }]}
          >
            <Input placeholder="例如：2026 全国大学生数学建模校内选拔赛" />
          </Form.Item>
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="edition" label="届次">
                <Input placeholder="例如：2026 春季赛" />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="organizer" label="主办方">
                <Input placeholder="例如：数理学院建模竞赛组委会" />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="description" label="赛事简介">
            <Input.TextArea rows={3} placeholder="赛事说明、参赛要求等" />
          </Form.Item>
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="min_team_size" label="最少队员数">
                <InputNumber min={1} max={10} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="max_team_size" label="最多队员数">
                <InputNumber min={1} max={10} style={{ width: '100%' }} />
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
        </Form>
      </Modal>
    </Space>
  )
}
