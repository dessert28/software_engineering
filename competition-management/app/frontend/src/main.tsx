import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { App as AntApp, ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import 'antd/dist/reset.css'
import './styles/theme.css'

import { AuthProvider } from './components/AuthContext'
import AppRoutes from './App'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 10_000,
    },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: '#2563eb',
          colorInfo: '#2563eb',
          colorLink: '#1e40af',
          colorSuccess: '#0d9488',
          colorWarning: '#d97706',
          colorError: '#dc2626',
          colorBgLayout: '#f4f6fa',
          colorBorder: '#e5eaf2',
          colorBorderSecondary: '#edf1f7',
          colorText: '#0f172a',
          colorTextSecondary: '#64748b',
          borderRadius: 10,
          fontFamily:
            "-apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', 'Segoe UI', Roboto, 'Helvetica Neue', sans-serif",
        },
        components: {
          Card: {
            borderRadiusLG: 14,
          },
          Table: {
            headerBg: '#f8fafc',
            headerColor: '#334155',
            borderColor: '#edf1f7',
          },
          Button: {
            borderRadius: 8,
            controlHeight: 36,
            primaryShadow: '0 6px 16px -8px rgba(37, 99, 235, 0.55)',
          },
          Menu: {
            darkItemBg: 'transparent',
            darkSubMenuItemBg: 'transparent',
            darkItemColor: '#b6c2d4',
            darkItemHoverBg: 'rgba(255, 255, 255, 0.06)',
            darkItemSelectedBg: '#1e40af',
            darkItemSelectedColor: '#ffffff',
            darkGroupTitleColor: 'rgba(148, 163, 184, 0.78)',
          },
          Tag: {
            borderRadiusSM: 6,
          },
        },
      }}
    >
      <AntApp>
        <QueryClientProvider client={queryClient}>
          <AuthProvider>
            <BrowserRouter>
              <AppRoutes />
            </BrowserRouter>
          </AuthProvider>
        </QueryClientProvider>
      </AntApp>
    </ConfigProvider>
  </StrictMode>,
)
