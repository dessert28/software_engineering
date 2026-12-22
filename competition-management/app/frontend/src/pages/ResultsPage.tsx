import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { TrophyOutlined } from '@ant-design/icons'
import { Alert, Card, Col, Empty, Row, Select, Space, Statistic, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'

import { api, type ResultRevision, type ResultRow } from '../api/client'
import { useAuth } from '../components/AuthContext'

const AWARD_COLOR: Record<string, string> = {
  一等奖: 'red',
  二等奖: 'orange',
  三等奖: 'blue',
  成功参赛奖: 'default',
}

export default function ResultsPage() {
  const { hasRole } = useAuth()
  const [cid, setCid] = useState<string | undefined>()
  const comps = useQuery({ queryKey: ['competition-options'], queryFn: api.competitionOptions })

  useEffect(() => {
    if (!cid && comps.data?.length) {
      const preferred =
        comps.data.find((c) => ['RESULT_PUBLISHED', 'APPEAL', 'ARCHIVED', 'RESULT_PENDING'].includes(c.state)) ??
        comps.data[0]
      setCid(preferred.id)
    }
  }, [cid, comps.data])

  const runner = hasRole('ADMIN') && cid ? api.allResults : api.results
  const rows = useQuery({
    queryKey: ['results', cid, hasRole('ADMIN')],
    queryFn: () => runner(cid!),
    enabled: !!cid,
  })
  const revisions = useQuery({
    queryKey: ['result-revisions', cid],
    queryFn: () => api.resultRevisions(cid!),
    enabled: hasRole('ADMIN') && !!cid,
  })

  const data = rows.data ?? []
  const firstCount = data.filter((r) => r.award === '一等奖').length
  const secondCount = data.filter((r) => r.award === '二等奖').length
  const thirdCount = data.filter((r) => r.award === '三等奖').length
  const avgScore =
    data.length > 0
      ? (data.reduce((sum, r) => sum + (r.final_score ?? 0), 0) / data.length).toFixed(2)
      : '—'

  const columns: ColumnsType<ResultRow> = [
    {
      title: '名次',
      dataIndex: 'rank',
      width: 90,
      render: (v: number | null) => (
        <span className="mmcm-mono" style={{ fontWeight: v && v <= 3 ? 700 : 500 }}>
          {v ?? '—'}
        </span>
      ),
    },
    { title: '队伍', dataIndex: 'team_name', render: (name: string) => <Typography.Text strong>{name}</Typography.Text> },
    {
      title: '专家汇总分',
      dataIndex: 'final_score',
      width: 130,
      render: (v: number | null) => (
        <span className="mmcm-mono" style={{ fontWeight: 600 }}>
          {v == null ? '—' : v.toFixed(2)}
        </span>
      ),
    },
    {
      title: '比例划线奖项',
      dataIndex: 'award',
      width: 140,
      render: (v: string | null) => (v ? <Tag color={AWARD_COLOR[v] ?? 'default'}>{v}</Tag> : '—'),
    },
    {
      title: '有效参评数',
      dataIndex: 'review_count',
      width: 110,
      render: (v: number) => <span className="mmcm-mono">{v}</span>,
    },
    {
      title: '发布状态',
      dataIndex: 'status',
      width: 120,
      render: (v: string) => (
        <Tag color={v === 'PUBLISHED' ? 'success' : 'warning'}>
          {v === 'PUBLISHED' ? '已正式发布' : '待发布草稿'}
        </Tag>
      ),
    },
    {
      title: '专家评语',
      dataIndex: 'comments',
      width: 320,
      render: (v?: string[]) =>
        v && v.length ? (
          <Space direction="vertical" size={4}>
            {v.map((comment, idx) => (
              <Typography.Paragraph
                key={idx}
                style={{ marginBottom: 0 }}
                ellipsis={{ rows: 3, expandable: true }}
              >
                {comment}
              </Typography.Paragraph>
            ))}
          </Space>
        ) : (
          '—'
        ),
    },
  ]

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div className="mmcm-hero-banner mmcm-grid-bg">
        <Space direction="vertical" size={8}>
          <span className="mmcm-hero-chip">
            <TrophyOutlined /> 名额比例划线 · 人工裁定后统一公示
          </span>
          <Typography.Title level={3} style={{ color: '#fff', margin: 0 }}>
            成绩公示与奖项划线
          </Typography.Title>
          <Typography.Text style={{ color: '#cbd5e1' }}>
            数学建模竞赛不设赛中实时排行榜；成绩由多位盲审专家打分汇总（完全排除 AI ADVISORY 参考分），按前 10% 一等奖、10%–25% 二等奖、25%–45% 三等奖名额比例划线并经边界复审确认后发布。
          </Typography.Text>
        </Space>
      </div>

      <Alert
        type="info"
        showIcon
        message={
          hasRole('ADMIN')
            ? '管理员视角：可预览待发布草稿榜单，确认边界复审闭环后再点击发布。'
            : '参赛方与教师视角：仅可查看所在队伍已正式发布的获奖结果与分数。'
        }
      />

      <Row gutter={[16, 16]}>
        <Col xs={12} sm={6}>
          <Card className="mmcm-card" size="small">
            <Statistic title="一等奖（≤10%）" value={firstCount} valueStyle={{ color: '#dc2626' }} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card className="mmcm-card" size="small">
            <Statistic title="二等奖（10%–25%）" value={secondCount} valueStyle={{ color: '#d97706' }} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card className="mmcm-card" size="small">
            <Statistic title="三等奖（25%–45%）" value={thirdCount} valueStyle={{ color: '#1e40af' }} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card className="mmcm-card" size="small">
            <Statistic title="当前列表均分" value={avgScore} valueStyle={{ color: '#0d9488' }} />
          </Card>
        </Col>
      </Row>

      <Select
        style={{ maxWidth: 480, width: '100%' }}
        placeholder="选择赛事"
        value={cid}
        onChange={setCid}
        options={(comps.data ?? []).map((c) => ({ value: c.id, label: c.title }))}
      />

      <Card className="mmcm-card" styles={{ body: { padding: 0 } }}>
        <Table
          rowKey="id"
          loading={rows.isLoading}
          columns={columns}
          dataSource={data}
          pagination={false}
          locale={{ emptyText: <Empty description={cid ? '暂无已发布成绩记录' : '请先选择赛事'} /> }}
        />
      </Card>

      {hasRole('ADMIN') && (
        <Card className="mmcm-card" size="small" title="成绩汇总修订历史">
          <Table<ResultRevision>
            rowKey="id"
            size="small"
            loading={revisions.isLoading}
            pagination={{ pageSize: 10, showSizeChanger: false }}
            dataSource={revisions.data ?? []}
            locale={{ emptyText: <Empty description="暂无汇总记录" /> }}
            columns={[
              { title: '修订版本', dataIndex: 'revision_no', width: 90, render: (v: number) => `v${v}` },
              {
                title: '原因',
                dataIndex: 'reason',
                render: (v: string | null) => v ?? '—',
              },
              {
                title: '结果条数',
                dataIndex: 'results',
                width: 90,
                render: (v: ResultRevision['results']) => v.length,
              },
              {
                title: '时间',
                dataIndex: 'created_at',
                width: 170,
                render: (v: string) => new Date(v).toLocaleString('zh-CN'),
              },
            ]}
          />
        </Card>
      )}
    </Space>
  )
}
