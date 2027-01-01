import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ChatAssistant } from "@/components/ChatAssistant";
import { AppShell } from "@/layouts/AppShell";
import { apiFetch } from "@/lib/api";
import { AdminPage } from "@/pages/AdminPage";
import { LoginPage, RegisterPage } from "@/pages/AuthPages";
import { CreatePage } from "@/pages/CreatePage";
import { DashboardHome } from "@/pages/DashboardHome";
import { DemoPage } from "@/pages/DemoPage";
import { LandingPage } from "@/pages/LandingPage";
import { ContactSalesPage, PrivacyPage, TermsPage } from "@/pages/LegalPages";
import { LibraryPage } from "@/pages/LibraryPage";
import { OnboardingPage } from "@/pages/OnboardingPage";
import { PricingPage } from "@/pages/PricingPage";
import { SchedulePage } from "@/pages/SchedulePage";
import { SettingsPage } from "@/pages/SettingsPage";

function ProtectedRoutes() {
  const qc = useQueryClient();
  const { data, isLoading, isError } = useQuery({
    queryKey: ["me"],
    queryFn: () => apiFetch<any>("/api/auth/me"),
    retry: false,
  });

  if (isLoading) {
    return <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">Loading...</div>;
  }
  if (isError || !data) {
    return <Navigate to="/login" replace />;
  }

  return (
    <Routes>
      <Route path="/onboarding" element={<OnboardingPage />} />
      <Route path="/admin" element={data.user.role === "super_admin" ? <AdminPage /> : <Navigate to="/app" replace />} />
      <Route
        path="/app"
        element={
          <AppShell
            userRole={data.user.role}
            workspaceName={data.workspace.name}
            onSignedOut={() => qc.removeQueries({ queryKey: ["me"] })}
          />
        }
      >
        <Route index element={<DashboardHome />} />
        <Route path="create" element={<CreatePage />} />
        <Route path="library" element={<LibraryPage />} />
        <Route path="schedule" element={<SchedulePage />} />
        <Route path="settings" element={<SettingsPage onSignedOut={() => qc.removeQueries({ queryKey: ["me"] })} />} />
      </Route>
      <Route path="*" element={<Navigate to="/app" replace />} />
    </Routes>
  );
}

export default function App() {
  const qc = useQueryClient();
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/pricing" element={<PricingPage />} />
        <Route path="/demo" element={<DemoPage />} />
        <Route path="/contact" element={<ContactSalesPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/terms" element={<TermsPage />} />
        <Route path="/login" element={<LoginPage onAuthenticated={() => qc.invalidateQueries({ queryKey: ["me"] })} />} />
        <Route path="/register" element={<RegisterPage onAuthenticated={() => qc.invalidateQueries({ queryKey: ["me"] })} />} />
        <Route path="/*" element={<ProtectedRoutes />} />
      </Routes>
      <ChatAssistant />
    </BrowserRouter>
  );
}
