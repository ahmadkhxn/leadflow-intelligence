import { Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import { useAuth } from './lib/auth'
import { Spinner } from './components/ui'
import LoginPage from './pages/Login'
import RegisterPage from './pages/Register'
import DashboardPage from './pages/Dashboard'
import HowItWorksPage from './pages/HowItWorks'
import LeadsPage from './pages/Leads'
import LeadDetailPage from './pages/LeadDetail'
import ImportsPage from './pages/Imports'
import WorkflowsPage from './pages/Workflows'
import WorkflowDetailPage from './pages/WorkflowDetail'
import DraftsPage from './pages/Drafts'
import CampaignsPage from './pages/Campaigns'
import DeliveriesPage from './pages/Deliveries'
import ScoringPage from './pages/Scoring'
import IntegrationsPage from './pages/Integrations'
import AuditLogsPage from './pages/AuditLogs'
import SettingsPage from './pages/Settings'

function Protected() {
  const { user, loading } = useAuth()
  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas text-slate-500">
        <Spinner className="h-5 w-5" />
      </div>
    )
  }
  if (!user) return <Navigate to="/login" replace />
  return <Layout />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route element={<Protected />}>
        <Route index element={<DashboardPage />} />
        <Route path="/how-it-works" element={<HowItWorksPage />} />
        <Route path="/imports" element={<ImportsPage />} />
        <Route path="/leads" element={<LeadsPage />} />
        <Route path="/leads/:id" element={<LeadDetailPage />} />
        <Route path="/drafts" element={<DraftsPage />} />
        <Route path="/workflows" element={<WorkflowsPage />} />
        <Route path="/workflows/:id" element={<WorkflowDetailPage />} />
        <Route path="/campaigns" element={<CampaignsPage />} />
        <Route path="/deliveries" element={<DeliveriesPage />} />
        <Route path="/scoring" element={<ScoringPage />} />
        <Route path="/integrations" element={<IntegrationsPage />} />
        <Route path="/audit" element={<AuditLogsPage />} />
        <Route path="/settings" element={<SettingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
