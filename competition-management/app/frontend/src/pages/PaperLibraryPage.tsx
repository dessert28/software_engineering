import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  DeleteOutlined,
  FileTextOutlined,
  InboxOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  Descriptions,
  Drawer,
  Empty,
  Input,
  Popconfirm,
  Row,
  Space,
  Spin,
  Statistic,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  Upload,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'

import {
  api,
  type AIEvidence,
  type AIIndicatorScore,
  type PaperLibraryAssessmentDetail,
  type PaperLibraryBatchResult,
  type PaperLibraryEvent,
  type PaperLibraryPaper,
  type PaperLibraryPaperDetail,
  type RiskFlag,
} from '../api/client'
import { useAuth } from '../components/AuthContext'
import {
  AI_REVIEW_STATUS_LABEL,
  EVALUATION_LEVEL_LABEL,
  RISK_FLAG_CODE_LABEL,
} from '../lib/labels'

const { Dragger } = Upload

function formatTime(v: string | null): string {
  return v ? new Date(v).toLocaleString('zh-CN') : '—'
}

function gradeColor(grade: string | null | undefined): string {
  switch (grade) {
    case '优秀':
      return 'gold'
    case '良好':
      return 'green'
    case '中等':
      return 'cyan'
    case '及格':
      return 'orange'
    case '不及格':
      return 'red'
    default:
      return 'default'
  }
}

function parseStatusTag(status: string): { label: string; color: string } {
  switch (status) {
    case 'PARSED':
      return { label: '已解析', color: 'success' }
    case 'OCR_REQUIRED':
      return { label: '需 OCR（规则兜底）', color: 'orange' }
    case 'FAILED':
      return { label: '解析失败（规则兜底）', color: 'red' }
    case 'UNSUPPORTED':
      return { label: '类型不支持（规则兜底）', color: 'default' }
    default:
      return { label: status, color: 'default' }
  }
}

function riskFlagTags(flags: RiskFlag[]) {
  if (!flags.length) return <Typography.Text type="secondary">无</Typography.Text>
  return (
    <Space size={[4, 4]} wrap>
      {flags.map((f, i) => (
        <Tooltip title={f.detail} key={`${f.code}-${i}`}>
          <Tag color="orange">{RISK_FLAG_CODE_LABEL[f.code] ?? f.code}</Tag>
        </Tooltip>
      ))}
    </Space>
  )
}

export default function PaperLibraryPage() {
  const { hasRole } = useAuth()
  const isAdmin = hasRole('ADMIN')
  const { message } = App.useApp()
  const qc = useQueryClient()

  const [selectedEventId, setSelectedEventId] = useState<string>()
  const [detailPaperId, setDetailPaperId] = useState<string | null>(null)
  const [uploadTitle, setUploadTitle] = useState('')
  const [batchResult, setBatchResult] = useState<PaperLibraryBatchResult | null>(null)

  const events = useQuery({
    queryKey: ['paper-library-events'],
    queryFn: api.paperLibraryEvents,
    enabled: isAdmin,
  })
  const papers = useQuery({
    queryKey: ['paper-library-papers', selectedEventId],
    queryFn: () => api.paperLibraryPapers(selectedEventId!),
    enabled: isAdmin && !!selectedEventId,
  })
  const detail = useQuery({
    queryKey: ['paper-library-paper', detailPaperId],
    queryFn: () => api.paperLibraryPaperDetail(detailPaperId!),
    enabled: isAdmin && !!detailPaperId,
  })

  useEffect(() => {
    if (selectedEventId || !events.data?.length) return
    // 默认定位到已有论文的赛事，否则选 2027 年第一场
    const preferred = events.data.find((e) => e.paper_count > 0) ?? events.data[0]
    setSelectedEventId(preferred.id)
  }, [events.data, selectedEventId])

  const years = useMemo(
    () => Array.from(new Set((events.data ?? []).map((e) => e.year))).sort((a, b) => a - b),
    [events.data],
  )
  const selectedEvent = events.data?.find((e) => e.id === selectedEventId)
  const activeYear = selectedEvent?.year ?? years[0] ?? 2027

  const invalidateAll = () => {
    void qc.invalidateQueries({ queryKey: ['paper-library-events'] })
    void qc.invalidateQueries({ queryKey: ['paper-library-papers', selectedEventId] })
    void qc.invalidateQueries({ queryKey: ['paper-library-paper'] })
  }

  const upload = useMutation({
    mutationFn: ({ file, title }: { file: File; title: string }) =>
      api.paperLibraryUpload(selectedEventId!, file, title),
    onSuccess: (paper) => {
      message.success(`已入库：${paper.title}（${selectedEvent?.title ?? ''}）`)
      setUploadTitle('')
      setBatchResult(null)
      invalidateAll()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const batch = useMutation({
    mutationFn: () => api.paperLibraryAssess(selectedEventId!),
    onSuccess: (result) => {
      setBatchResult(result)
      message.success(
        `批量评级完成：共 ${result.total} 篇，新评级 ${result.newly_assessed} 篇，复用 ${result.reused} 篇，失败 ${result.failed} 篇`,
      )
      invalidateAll()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const remove = useMutation({
    mutationFn: (paperId: string) => api.paperLibraryDeletePaper(paperId),
    onSuccess: () => {
      message.success('论文已删除')
      if (detailPaperId) setDetailPaperId(null)
      setBatchResult(null)
      invalidateAll()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const selectEvent = (id: string) => {
    setSelectedEventId(id)
    setBatchResult(null)
  }

  const paperColumns: ColumnsType<PaperLibraryPaper> = [
    {
      title: '论文（归属赛事）',
      key: 'title',
      width: 260,
      render: (_: unknown, row) => (
        <Space direction="vertical" size={0}>
          <Typography.Text strong>{row.title}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {row.original_name} · {formatTime(row.created_at)}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: '解析状态',
      dataIndex: 'parse_status',
      width: 170,
      render: (v: string, row) => {
        const tag = parseStatusTag(v)
        return (
          <Tooltip title={row.parse_reason ?? undefined}>
            <Space direction="vertical" size={0}>
              <Tag color={tag.color}>{tag.label}</Tag>
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                正文 {row.parsed_chars} 字
              </Typography.Text>
            </Space>
          </Tooltip>
        )
      },
    },
    {
      title: '评级状态',
      key: 'status',
      width: 150,
      render: (_: unknown, row) => {
        const a = row.latest_assessment
        if (!a) return <Tag>未评级</Tag>
        return (
          <Space size={4} wrap>
            <Tag color={a.status === 'SUCCEEDED' ? 'success' : 'error'}>
              {AI_REVIEW_STATUS_LABEL[a.status] ?? a.status}
            </Tag>
            <Tag color={a.evaluation_level === 'L2' ? 'purple' : 'blue'}>
              {EVALUATION_LEVEL_LABEL[a.evaluation_level] ?? a.evaluation_level}
            </Tag>
          </Space>
        )
      },
    },
    {
      title: '综合总分',
      key: 'score',
      width: 100,
      render: (_: unknown, row) => {
        const a = row.latest_assessment
        return a?.total_score == null ? (
          '—'
        ) : (
          <Typography.Text strong>{a.total_score.toFixed(2)}</Typography.Text>
        )
      },
    },
    {
      title: '质量等级',
      key: 'grade',
      width: 90,
      render: (_: unknown, row) => {
        const g = row.latest_assessment?.grade
        return g ? <Tag color={gradeColor(g)}>{g}</Tag> : '—'
      },
    },
    {
      title: '一级指标（4 项）',
      key: 'groups',
      width: 230,
      render: (_: unknown, row) => {
        const groups = row.latest_assessment?.groups ?? []
        if (!groups.length) return '—'
        return (
          <Space direction="vertical" size={1}>
            {groups.map((g) => (
              <Typography.Text key={g.key} style={{ fontSize: 12 }}>
                {g.label}：{g.score.toFixed(1)}
              </Typography.Text>
            ))}
          </Space>
        )
      },
    },
    {
      title: '模型 / 置信度',
      key: 'model',
      width: 170,
      render: (_: unknown, row) => {
        const a = row.latest_assessment
        if (!a) return '—'
        return (
          <Space direction="vertical" size={0}>
            <Typography.Text code style={{ fontSize: 11 }}>
              {a.model_id}
            </Typography.Text>
            <Typography.Text type="secondary" style={{ fontSize: 11 }}>
              {a.confidence == null ? '—' : `${(a.confidence * 100).toFixed(0)}%`}
            </Typography.Text>
          </Space>
        )
      },
    },
    {
      title: '操作',
      key: 'actions',
      width: 150,
      fixed: 'right',
      render: (_: unknown, row) => (
        <Space size={0}>
          <Button type="link" size="small" onClick={() => setDetailPaperId(row.id)}>
            查看结果
          </Button>
          <Popconfirm
            title="删除这篇论文？"
            description="论文文件与全部评级留档会一起删除，不可恢复。"
            okText="删除"
            cancelText="取消"
            okButtonProps={{ danger: true }}
            onConfirm={() => remove.mutate(row.id)}
          >
            <Button type="link" size="small" danger icon={<DeleteOutlined />}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ]

  if (!isAdmin) {
    return (
      <Card>
        <Typography.Text type="secondary">论文库仅管理员可用。</Typography.Text>
      </Card>
    )
  }

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div>
        <Typography.Title level={4} style={{ marginBottom: 4 }}>
          论文库 · 赛事论文分类收集与批量评级
        </Typography.Title>
        <Typography.Text type="secondary">
          自 2027 年起按 5 类赛事（校预赛6月 / 校决赛6月 / 数模国赛9月 / 数模国赛决赛10月 / 数模美赛1月）分类收录论文；
          论文上传到对应赛事后，可一键对同一赛事的全部论文一起评级，并查看每篇论文的结果。
        </Typography.Text>
      </div>

      <Alert
        type="info"
        showIcon
        message="评级标准与结果说明"
        description="按 4 个一级指标 / 11 个二级指标标准（逻辑严密性 22% · 方法合理性 24% · 模型创新性 22% · 结果有效性 32%）逐篇评级；正文不可提取的扫描件/旧版 .doc 也会按 L1 规则兜底给分。所有分数仅供分流参考（authority=ADVISORY），永不进入最终成绩。"
      />

      <Card size="small" title="赛事分类（按年份 / 赛事类型管理）" loading={events.isLoading}>
        <Tabs
          activeKey={String(activeYear)}
          onChange={(yearKey) => {
            const target = (events.data ?? []).find((e) => e.year === Number(yearKey))
            if (target) selectEvent(target.id)
          }}
          items={years.map((year) => {
            const yearEvents = (events.data ?? []).filter((e) => e.year === year)
            return {
              key: String(year),
              label: `${year} 年`,
              children: (
                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))',
                    gap: 12,
                  }}
                >
                  {yearEvents.map((event: PaperLibraryEvent) => {
                    const active = event.id === selectedEventId
                    return (
                      <Card
                        key={event.id}
                        size="small"
                        hoverable
                        onClick={() => selectEvent(event.id)}
                        style={{
                          borderColor: active ? '#2563eb' : undefined,
                          borderWidth: 2,
                          background: active ? 'rgba(37,99,235,0.04)' : undefined,
                        }}
                      >
                        <Space direction="vertical" size={4} style={{ width: '100%' }}>
                          <Space size={6} wrap>
                            <FileTextOutlined style={{ color: active ? '#2563eb' : undefined }} />
                            <Typography.Text strong>{event.name}</Typography.Text>
                            {active && <Tag color="blue">当前赛事</Tag>}
                          </Space>
                          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                            {event.year} 年 · {event.month} 月
                          </Typography.Text>
                          <Space size={12}>
                            <Typography.Text>
                              论文 <strong>{event.paper_count}</strong> 篇
                            </Typography.Text>
                            <Typography.Text type="secondary">
                              已评级 <strong>{event.assessed_count}</strong> 篇
                            </Typography.Text>
                          </Space>
                        </Space>
                      </Card>
                    )
                  })}
                </div>
              ),
            }
          })}
        />
      </Card>

      {selectedEvent && (
        <Card
          size="small"
          title={
            <Space wrap>
              <span>{selectedEvent.title}</span>
              <Tag color="blue">{selectedEvent.paper_count} 篇论文</Tag>
              <Tag color="success">{selectedEvent.assessed_count} 篇已评级</Tag>
            </Space>
          }
          extra={
            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={batch.isPending}
              disabled={!papers.data?.length}
              onClick={() => batch.mutate()}
            >
              本赛事全部论文一起评级
            </Button>
          }
        >
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            <Space wrap style={{ width: '100%' }}>
              <Input
                style={{ width: 280 }}
                value={uploadTitle}
                onChange={(e) => setUploadTitle(e.target.value)}
                placeholder="论文标题（可选，默认使用文件名）"
                disabled={upload.isPending}
              />
              <Typography.Text type="secondary">
                先上传到当前赛事，再点右上角「本赛事全部论文一起评级」
              </Typography.Text>
            </Space>
            <Dragger
              accept=".md,.markdown,.txt,.pdf,.docx,.doc"
              multiple
              showUploadList={false}
              disabled={upload.isPending}
              beforeUpload={(file) => {
                upload.mutate({ file, title: uploadTitle })
                return false
              }}
            >
              <p className="ant-upload-drag-icon">
                <InboxOutlined />
              </p>
              <p className="ant-upload-text">
                点击或拖拽论文文件上传到「{selectedEvent.title}」
              </p>
              <p className="ant-upload-hint">
                支持 PDF / DOCX / DOC / MD / TXT，可一次拖入多篇；同一赛事重复文件会自动拦截，不同赛事可分别收录
              </p>
            </Dragger>

            {batch.isPending && (
              <Alert
                type="info"
                showIcon
                message="正在对当前赛事全部论文逐篇评级，请稍候…"
                description="同一赛事所有论文一起评级；模型冷启动或论文较多时可能需要几十秒到数分钟。"
              />
            )}
            {batchResult && (
              <Alert
                type={batchResult.failed > 0 ? 'warning' : 'success'}
                showIcon
                message={`${batchResult.event_title} 批量评级完成`}
                description={`共 ${batchResult.total} 篇：本次新评级 ${batchResult.newly_assessed} 篇，复用已有结果 ${batchResult.reused} 篇，失败 ${batchResult.failed} 篇；每篇结果见下表，点击「查看结果」查看 11 个二级指标得分与原文证据。`}
              />
            )}

            <Table
              rowKey="id"
              size="small"
              loading={papers.isLoading || batch.isPending}
              columns={paperColumns}
              dataSource={papers.data ?? []}
              scroll={{ x: 1260 }}
              pagination={{ pageSize: 10, showSizeChanger: false }}
              locale={{
                emptyText: (
                  <Empty
                    description={
                      <Space direction="vertical" size={4}>
                        <Typography.Text>该赛事暂无论文</Typography.Text>
                        <Typography.Text type="secondary">
                          请先在上方上传论文，再点击「本赛事全部论文一起评级」
                        </Typography.Text>
                      </Space>
                    }
                  />
                ),
              }}
            />
          </Space>
        </Card>
      )}

      <Drawer
        title={detail.data ? `论文评级结果 · ${detail.data.title}` : '论文评级结果'}
        open={!!detailPaperId}
        onClose={() => setDetailPaperId(null)}
        width={840}
      >
        {detail.isLoading && (
          <div style={{ textAlign: 'center', padding: 32 }}>
            <Spin tip="正在加载评级结果…" />
          </div>
        )}
        {detail.isError && (
          <Alert type="error" showIcon message={(detail.error as Error).message} />
        )}
        {detail.data && <PaperDetailContent paper={detail.data} />}
      </Drawer>
    </Space>
  )
}

/** 单篇论文完整评级结果：总分/等级 + 4 个一级指标 + 11 个二级指标证据 + 辅助检测。 */
function PaperDetailContent({ paper }: { paper: PaperLibraryPaperDetail }) {
  const assessment: PaperLibraryAssessmentDetail | null = paper.assessment
  const indicatorColumns: ColumnsType<AIIndicatorScore> = [
    { title: '一级指标', dataIndex: 'group_label', width: 110 },
    { title: '二级指标', dataIndex: 'label', width: 150 },
    { title: '权重', dataIndex: 'weight', width: 70, render: (v: number) => `${v}%` },
    {
      title: '得分',
      dataIndex: 'score',
      width: 80,
      render: (v: number) => (
        <Typography.Text
          strong
          style={{ color: v >= 80 ? '#389e0d' : v < 60 ? '#cf1322' : undefined }}
        >
          {v.toFixed(1)}
        </Typography.Text>
      ),
    },
    {
      title: '证据（原文片段）',
      dataIndex: 'evidence',
      render: (items: AIEvidence[]) =>
        items.length ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            「
            {items[0].quote.length > 110
              ? `${items[0].quote.slice(0, 110)}…`
              : items[0].quote}
            」
          </Typography.Text>
        ) : (
          '—'
        ),
    },
  ]

  const parseTag = parseStatusTag(paper.parse_status)

  return (
    <Space direction="vertical" size={14} style={{ width: '100%' }}>
      <Descriptions size="small" column={2} bordered>
        <Descriptions.Item label="所属赛事" span={2}>
          {paper.event_title}
        </Descriptions.Item>
        <Descriptions.Item label="文件名">{paper.original_name}</Descriptions.Item>
        <Descriptions.Item label="上传时间">{formatTime(paper.created_at)}</Descriptions.Item>
        <Descriptions.Item label="解析状态">
          <Tooltip title={paper.parse_reason ?? undefined}>
            <Tag color={parseTag.color}>{parseTag.label}</Tag>
          </Tooltip>
          <Typography.Text type="secondary"> 正文 {paper.parsed_chars} 字</Typography.Text>
        </Descriptions.Item>
        <Descriptions.Item label="文件大小">
          {(paper.size_bytes / 1024).toFixed(1)} KB
        </Descriptions.Item>
      </Descriptions>

      {!assessment && (
        <Alert
          type="info"
          showIcon
          message="这篇论文尚未评级"
          description="请关闭抽屉后在当前赛事点击「本赛事全部论文一起评级」，同一赛事的全部论文会一起评级并生成每篇结果。"
        />
      )}

      {assessment && (
        <>
          <Space wrap size={8}>
            <Tag color={assessment.status === 'SUCCEEDED' ? 'success' : 'error'}>
              {AI_REVIEW_STATUS_LABEL[assessment.status] ?? assessment.status}
            </Tag>
            <Tag color={assessment.evaluation_level === 'L2' ? 'purple' : 'blue'}>
              {EVALUATION_LEVEL_LABEL[assessment.evaluation_level] ?? assessment.evaluation_level}
            </Tag>
            {assessment.grade && <Tag color={gradeColor(assessment.grade)}>{assessment.grade}</Tag>}
            <Tag>{assessment.model_id}</Tag>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              提示词版本 {assessment.prompt_version} · 评估时间 {formatTime(assessment.assessed_at)}
            </Typography.Text>
          </Space>

          <Space wrap size="large" align="end">
            <Statistic
              title="综合总分"
              value={assessment.total_score ?? 0}
              precision={2}
              suffix="分"
            />
            <Statistic
              title="置信度"
              value={(assessment.confidence ?? 0) * 100}
              precision={0}
              suffix="%"
            />
            <div>
              <Typography.Text type="secondary" style={{ display: 'block', fontSize: 12 }}>
                风险标记
              </Typography.Text>
              {riskFlagTags(assessment.risk_flags)}
            </div>
          </Space>

          <Row gutter={[12, 12]}>
            {assessment.groups.map((g) => (
              <Col span={6} key={g.key}>
                <Card size="small">
                  <Statistic
                    title={`${g.label} · 占比 ${g.weight}%`}
                    value={g.score}
                    precision={1}
                    suffix="分"
                  />
                </Card>
              </Col>
            ))}
          </Row>

          <Table
            rowKey="key"
            size="small"
            pagination={false}
            columns={indicatorColumns}
            dataSource={assessment.indicators}
          />

          <Descriptions size="small" bordered column={2} title="辅助检测（题三.py 口径）">
            <Descriptions.Item label="AI 辅助痕迹等级">
              {String(assessment.ai_trace['AI辅助程度等级'] ?? '—')}
            </Descriptions.Item>
            <Descriptions.Item label="AI 辅助痕迹指数 A">
              {String(assessment.ai_trace['AI辅助痕迹指数A'] ?? '—')}
            </Descriptions.Item>
            <Descriptions.Item label="逻辑断层等级">
              {String(assessment.logic_fault['逻辑断层等级'] ?? '—')}
            </Descriptions.Item>
            <Descriptions.Item label="逻辑断层指数 D">
              {String(assessment.logic_fault['逻辑断层指数D'] ?? '—')}
            </Descriptions.Item>
          </Descriptions>

          {assessment.level_reason && (
            <Alert type="info" showIcon message={assessment.level_reason} />
          )}
          {assessment.error_message && (
            <Alert type="warning" showIcon message={assessment.error_message} />
          )}
          {paper.parse_reason && (
            <Alert type="warning" showIcon message={`文档解析说明：${paper.parse_reason}`} />
          )}
        </>
      )}
    </Space>
  )
}
