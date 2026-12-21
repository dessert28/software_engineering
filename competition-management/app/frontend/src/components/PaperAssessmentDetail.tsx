import type { ReactNode } from 'react'
import { Alert, Card, Col, Descriptions, Row, Space, Statistic, Table, Tag, Tooltip, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'

import {
  type AIEvidence,
  type AIIndicatorScore,
  type PaperLibraryAssessmentDetail,
  type PaperLibraryPaperDetail,
  type RiskFlag,
} from '../api/client'
import { AI_REVIEW_STATUS_LABEL, EVALUATION_LEVEL_LABEL, RISK_FLAG_CODE_LABEL } from '../lib/labels'

export function formatTime(v: string | null): string {
  return v ? new Date(v).toLocaleString('zh-CN') : '—'
}

export function gradeColor(grade: string | null | undefined): string {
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

export function parseStatusTag(status: string): { label: string; color: string } {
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

export function riskFlagTags(flags: RiskFlag[]): ReactNode {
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

/** 单篇论文完整评级结果：总分/等级 + 4 个一级指标 + 11 个二级指标证据 + 辅助检测。 */
export function PaperDetailContent({ paper }: { paper: PaperLibraryPaperDetail }) {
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
