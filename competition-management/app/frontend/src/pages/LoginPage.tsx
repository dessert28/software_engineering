import { useState, type CSSProperties } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import {
  CheckCircleOutlined,
  ClockCircleOutlined,
  LockOutlined,
  MailOutlined,
  SafetyCertificateOutlined,
  TrophyOutlined,
} from '@ant-design/icons'
import { App, Button, Card, Form, Input, Space, Tag, Typography } from 'antd'

import { useAuth } from '../components/AuthContext'

const DEMO_ACCOUNTS = [
  { email: 'admin@example.edu', label: '赛事管理员', tag: '全流程控制' },
  { email: 'teacher@example.edu', label: '指导教师', tag: '学校审核' },
  { email: 'judge@example.edu', label: '评审专家', tag: '双盲打分' },
  { email: 'captain@example.edu', label: '学生队长', tag: '建队交稿' },
  { email: 'member@example.edu', label: '学生队员', tag: '协作参赛' },
]

export default function LoginPage() {
  const { user, login } = useAuth()
  const { message } = App.useApp()
  const navigate = useNavigate()
  const [submitting, setSubmitting] = useState(false)
  const [form] = Form.useForm<{ email: string; password: string }>()

  if (user) return <Navigate to="/competitions" replace />

  async function onFinish(values: { email: string; password: string }) {
    setSubmitting(true)
    try {
      const u = await login(values.email, values.password)
      message.success(`欢迎回来，${u.name}`)
      navigate('/competitions', { replace: true })
    } catch (err) {
      message.error(err instanceof Error ? err.message : '登录失败')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="mmcm-auth-shell">
      <section className="mmcm-auth-showcase mmcm-grid-bg">
        <div className="mmcm-symbols" aria-hidden>
          <span style={{ top: '12%', left: '68%', fontSize: 56, '--dur': '11s' } as CSSProperties}>∑</span>
          <span style={{ top: '30%', left: '86%', fontSize: 40, '--dur': '9s', '--delay': '1.2s' } as CSSProperties}>∫</span>
          <span style={{ top: '58%', left: '78%', fontSize: 34, '--dur': '13s', '--delay': '0.6s' } as CSSProperties}>π</span>
          <span style={{ top: '76%', left: '58%', fontSize: 46, '--dur': '10s', '--delay': '2s' } as CSSProperties}>√</span>
          <span style={{ top: '44%', left: '90%', fontSize: 30, '--dur': '12s', '--delay': '0.3s' } as CSSProperties}>∂</span>
          <span style={{ top: '86%', left: '84%', fontSize: 38, '--dur': '8.5s', '--delay': '1.6s' } as CSSProperties}>Δ</span>
        </div>
        <div>
          <Space size={10} align="center">
            <div
              style={{
                width: 40,
                height: 40,
                borderRadius: 12,
                background: 'linear-gradient(135deg, #2563eb 0%, #0d9488 100%)',
                display: 'grid',
                placeItems: 'center',
              }}
            >
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
                <path
                  d="M17 5H7l5 7-5 7h10"
                  stroke="#fff"
                  strokeWidth="2.2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </div>
            <div>
              <div style={{ fontWeight: 700, fontSize: 16 }}>数学建模比赛管理系统</div>
              <div style={{ fontSize: 12, color: '#94a3b8' }}>
                浙江树人学院 · 软件工程课程项目
              </div>
            </div>
          </Space>
        </div>

        <div style={{ maxWidth: 520 }}>
          <span className="mmcm-hero-chip" style={{ marginBottom: 16 }}>
            MMCM · 面向高校数学建模竞赛的评阅驱动平台
          </span>
          <Typography.Title level={2} style={{ color: '#fff', margin: '0 0 12px', lineHeight: 1.35 }}>
            普通竞赛重在「判」，
            <br />
            数学建模核心在「评」。
          </Typography.Title>
          <Typography.Paragraph style={{ color: '#cbd5e1', fontSize: 14, marginBottom: 24 }}>
            论文没有唯一标准答案。系统围绕 72 小时集中赛期与多专家双盲评阅设计，将「校审脱敏—匿名分发—比例划线—边界复审」做成可追溯的线上闭环。
          </Typography.Paragraph>

          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            <div className="mmcm-pillar-item" style={{ '--stagger': 0 } as CSSProperties}>
              <ClockCircleOutlined style={{ color: '#38bdf8', fontSize: 18, marginTop: 2 }} />
              <div>
                <div style={{ fontWeight: 600 }}>72h 一次性提交锁窗</div>
                <div style={{ fontSize: 12, color: '#cbd5e1' }}>
                  赛期内支持多版本迭代与 MD5 秒传指纹校验，截止时间一到由服务端自动锁窗。
                </div>
              </div>
            </div>
            <div className="mmcm-pillar-item" style={{ '--stagger': 1 } as CSSProperties}>
              <CheckCircleOutlined style={{ color: '#2dd4bf', fontSize: 18, marginTop: 2 }} />
              <div>
                <div style={{ fontWeight: 600 }}>提交前学校审核与防篡改</div>
                <div style={{ fontSize: 12, color: '#cbd5e1' }}>
                  参赛论文正式提交前须经本校教师核验格式与脱敏；重传新版后旧校审自动失效。
                </div>
              </div>
            </div>
            <div className="mmcm-pillar-item" style={{ '--stagger': 2 } as CSSProperties}>
              <SafetyCertificateOutlined style={{ color: '#a78bfa', fontSize: 18, marginTop: 2 }} />
              <div>
                <div style={{ fontWeight: 600 }}>MaterialRef 双盲隔离与 AI 防锚定</div>
                <div style={{ fontSize: 12, color: '#cbd5e1' }}>
                  评审专家仅见匿名编号与风险提示清单，AI 预评级恒为 ADVISORY，永不进最终加权。
                </div>
              </div>
            </div>
            <div className="mmcm-pillar-item" style={{ '--stagger': 3 } as CSSProperties}>
              <TrophyOutlined style={{ color: '#fbbf24', fontSize: 18, marginTop: 2 }} />
              <div>
                <div style={{ fontWeight: 600 }}>名额比例划线与边界复审</div>
                <div style={{ fontSize: 12, color: '#cbd5e1' }}>
                  按一/二/三等奖名额比例划线，结合专家分差与奖项临界值触发确定性复审队列。
                </div>
              </div>
            </div>
          </Space>
        </div>

        <div style={{ fontSize: 12, color: '#94a3b8' }}>
          支撑国赛 / 美赛 / 校际选拔赛 · 全链条审计留痕
        </div>
      </section>

      <section className="mmcm-auth-form-pane">
        <Card className="mmcm-card mmcm-auth-card" style={{ width: '100%', maxWidth: 440 }} styles={{ body: { padding: 32 } }}>
          <Space direction="vertical" size={4} style={{ marginBottom: 24 }}>
            <Typography.Title level={3} style={{ marginBottom: 0 }}>
              账号登录
            </Typography.Title>
            <Typography.Text type="secondary">
              选择角色或输入校园账号进入工作台
            </Typography.Text>
          </Space>

          <Form form={form} layout="vertical" onFinish={onFinish} requiredMark={false}>
            <Form.Item
              name="email"
              label="邮箱"
              rules={[{ required: true, message: '请输入邮箱' }]}
            >
              <Input prefix={<MailOutlined />} placeholder="admin@example.edu" size="large" />
            </Form.Item>
            <Form.Item
              name="password"
              label="密码"
              rules={[{ required: true, message: '请输入密码' }]}
            >
              <Input.Password prefix={<LockOutlined />} placeholder="Passw0rd!" size="large" />
            </Form.Item>
            <Button type="primary" htmlType="submit" size="large" block loading={submitting} className="mmcm-btn-shine">
              登录平台
            </Button>
          </Form>

          <div style={{ marginTop: 22, paddingTop: 18, borderTop: '1px solid #edf1f7' }}>
            <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 10 }}>
              快速体验演示账号（统一密码 <span className="mmcm-mono">Passw0rd!</span>）
            </Typography.Text>
            <Space wrap size={[8, 8]}>
              {DEMO_ACCOUNTS.map((a) => (
                <Button
                  key={a.email}
                  size="small"
                  onClick={() => form.setFieldsValue({ email: a.email, password: 'Passw0rd!' })}
                >
                  <span>{a.label}</span>
                  <Tag color="blue" style={{ marginInlineStart: 6, marginInlineEnd: 0, fontSize: 11 }}>
                    {a.tag}
                  </Tag>
                </Button>
              ))}
            </Space>
          </div>

          <div style={{ marginTop: 18, textAlign: 'center' }}>
            <Typography.Text type="secondary">还没有学生账号？</Typography.Text>
            <Link to="/register" style={{ marginLeft: 6, fontWeight: 500 }}>
              立即注册参赛
            </Link>
          </div>
        </Card>
      </section>
    </div>
  )
}
