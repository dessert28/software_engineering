import { useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { BankOutlined, LockOutlined, MailOutlined, SafetyCertificateOutlined, UserOutlined } from '@ant-design/icons'
import { App, Button, Card, Form, Input, Radio, Space, Typography } from 'antd'

import { api } from '../api/client'
import { useAuth } from '../components/AuthContext'

type RegisterValues = {
  name: string
  email: string
  school?: string
  role: 'CAPTAIN' | 'MEMBER'
  password: string
  confirm: string
}

export default function RegisterPage() {
  const { user, login } = useAuth()
  const { message } = App.useApp()
  const navigate = useNavigate()
  const [submitting, setSubmitting] = useState(false)
  const [form] = Form.useForm<RegisterValues>()

  if (user) return <Navigate to="/competitions" replace />

  async function onFinish(values: RegisterValues) {
    setSubmitting(true)
    try {
      await api.register({
        name: values.name,
        email: values.email,
        school: values.school,
        role: values.role,
        password: values.password,
      })
      const u = await login(values.email, values.password)
      message.success(`注册成功，欢迎 ${u.name}`)
      navigate('/competitions', { replace: true })
    } catch (err) {
      message.error(err instanceof Error ? err.message : '注册失败')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="mmcm-auth-shell">
      <section className="mmcm-auth-showcase mmcm-grid-bg">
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
              <SafetyCertificateOutlined style={{ color: '#fff', fontSize: 20 }} />
            </div>
            <div>
              <div style={{ fontWeight: 700, fontSize: 16 }}>数学建模比赛管理系统</div>
              <div style={{ fontSize: 12, color: '#94a3b8' }}>学生参赛注册通道</div>
            </div>
          </Space>
        </div>

        <div style={{ maxWidth: 480 }}>
          <Typography.Title level={2} style={{ color: '#fff', margin: '0 0 12px', lineHeight: 1.35 }}>
            组队、校审、匿名评阅，
            <br />
            一站式完成数模竞赛全流程。
          </Typography.Title>
          <Typography.Paragraph style={{ color: '#cbd5e1', fontSize: 14 }}>
            填写所在学校后，系统将自动用于「提交前学校审核」归属匹配与「评审同校专家回避」，保障比赛公平性。
          </Typography.Paragraph>
        </div>

        <div style={{ fontSize: 12, color: '#94a3b8' }}>
          管理员、指导教师、评审专家账号由平台统一创建与分发
        </div>
      </section>

      <section className="mmcm-auth-form-pane">
        <Card className="mmcm-card" style={{ width: '100%', maxWidth: 460 }} styles={{ body: { padding: 28 } }}>
          <Space direction="vertical" size={4} style={{ marginBottom: 18 }}>
            <Typography.Title level={3} style={{ marginBottom: 0 }}>
              学生注册
            </Typography.Title>
            <Typography.Text type="secondary">
              注册后即可创建队伍、提交学校审核与正式作品
            </Typography.Text>
          </Space>

          <Form
            form={form}
            layout="vertical"
            onFinish={onFinish}
            requiredMark={false}
            initialValues={{ role: 'CAPTAIN' }}
          >
            <Form.Item
              name="name"
              label="姓名"
              rules={[{ required: true, message: '请输入姓名' }, { min: 2, message: '姓名至少 2 个字' }]}
            >
              <Input prefix={<UserOutlined />} placeholder="请输入真实姓名" size="large" />
            </Form.Item>

            <Form.Item
              name="email"
              label="邮箱"
              rules={[
                { required: true, message: '请输入邮箱' },
                { type: 'email', message: '邮箱格式不正确' },
              ]}
            >
              <Input prefix={<MailOutlined />} placeholder="you@example.edu" size="large" />
            </Form.Item>

            <Form.Item name="school" label="所在学校（用于同校回避与校审归属）">
              <Input prefix={<BankOutlined />} placeholder="例如：浙江树人学院" size="large" />
            </Form.Item>

            <Form.Item name="role" label="注册身份" required>
              <Radio.Group
                optionType="button"
                buttonStyle="solid"
                options={[
                  { label: '队长（可建队/送校审）', value: 'CAPTAIN' },
                  { label: '队员（加入队伍）', value: 'MEMBER' },
                ]}
              />
            </Form.Item>

            <Form.Item
              name="password"
              label="密码"
              rules={[
                { required: true, message: '请输入密码' },
                { min: 8, message: '密码至少 8 位' },
              ]}
            >
              <Input.Password prefix={<LockOutlined />} placeholder="至少 8 位" size="large" />
            </Form.Item>

            <Form.Item
              name="confirm"
              label="确认密码"
              dependencies={['password']}
              rules={[
                { required: true, message: '请再次输入密码' },
                ({ getFieldValue }) => ({
                  validator(_, value: string) {
                    if (!value || getFieldValue('password') === value) return Promise.resolve()
                    return Promise.reject(new Error('两次输入的密码不一致'))
                  },
                }),
              ]}
            >
              <Input.Password prefix={<LockOutlined />} placeholder="再次输入密码" size="large" />
            </Form.Item>

            <Button type="primary" htmlType="submit" size="large" block loading={submitting}>
              注册并登录
            </Button>
          </Form>

          <div style={{ marginTop: 16, textAlign: 'center' }}>
            <Typography.Text type="secondary">已有账号？</Typography.Text>
            <Link to="/login" style={{ marginLeft: 6, fontWeight: 500 }}>
              返回登录
            </Link>
          </div>
        </Card>
      </section>
    </div>
  )
}
