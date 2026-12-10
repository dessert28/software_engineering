import { useEffect, useState } from 'react'
import { ClockCircleOutlined, LockOutlined } from '@ant-design/icons'

interface CountdownBadgeProps {
  submissionClosesAt?: string | null
  state?: string
  variant?: 'pill' | 'banner'
}

function formatRemaining(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000))
  const days = Math.floor(totalSec / 86400)
  const hours = Math.floor((totalSec % 86400) / 3600)
  const mins = Math.floor((totalSec % 3600) / 60)
  const secs = totalSec % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return days > 0 ? `${days}天 ${pad(hours)}:${pad(mins)}:${pad(secs)}` : `${pad(hours)}:${pad(mins)}:${pad(secs)}`
}

export default function CountdownBadge({
  submissionClosesAt,
  state,
  variant = 'pill',
}: CountdownBadgeProps) {
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (!submissionClosesAt) return
    const target = new Date(submissionClosesAt).getTime()
    const stepMs = target - Date.now() < 24 * 3600 * 1000 ? 1000 : 30_000
    const timer = window.setInterval(() => setNow(Date.now()), stepMs)
    return () => window.clearInterval(timer)
  }, [submissionClosesAt])

  if (!submissionClosesAt) return null

  const target = new Date(submissionClosesAt).getTime()
  const diff = target - now
  const isClosedState =
    state &&
    state !== 'DRAFT' &&
    state !== 'REGISTRATION_OPEN' &&
    state !== 'REGISTRATION_CLOSED' &&
    state !== 'QUALIFICATION_REVIEW' &&
    state !== 'RUNNING' &&
    state !== 'SUBMISSION_OPEN'

  if (isClosedState || diff <= 0) {
    return (
      <span className="mmcm-countdown-pill mmcm-countdown-pill--danger mmcm-mono">
        <LockOutlined />
        <span>{variant === 'banner' ? '提交窗口已截止锁定（服务端拒绝新增提交）' : '已过提交锁窗'}</span>
      </span>
    )
  }

  const level =
    diff < 3600 * 1000 ? 'danger' : diff < 6 * 3600 * 1000 ? 'warn' : 'normal'

  return (
    <span className={`mmcm-countdown-pill mmcm-countdown-pill--${level} mmcm-mono`}>
      <ClockCircleOutlined />
      <span>
        {variant === 'banner' ? '距 72h 提交锁窗：' : '锁窗倒计时 '}
        {formatRemaining(diff)}
      </span>
    </span>
  )
}
