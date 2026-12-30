import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { Layout } from "./components/Layout";
import { MasterRoute } from "./components/MasterRoute";
import { useAuth } from "./hooks/useAuth";
import { ArticleEditorPage } from "./pages/ArticleEditorPage";
import { ArticlesPage } from "./pages/ArticlesPage";
import { CertificateEditorPage } from "./pages/CertificateEditorPage";
import { CertificatesPage } from "./pages/CertificatesPage";
import { DashboardPage } from "./pages/DashboardPage";
import { FilesPage } from "./pages/FilesPage";
import { LibreOfficePage } from "./pages/LibreOfficePage";
import { LoginPage } from "./pages/LoginPage";
import { AcceptInvitePage } from "./pages/AcceptInvitePage";
import { MeetingRsvpPage } from "./pages/MeetingRsvpPage";
import { PublishPage } from "./pages/PublishPage";
import { AuditLogPage } from "./pages/AuditLogPage";
import { WorkflowPage } from "./pages/WorkflowPage";
import { M365AdminPage } from "./pages/M365AdminPage";
import { MailServerPage } from "./pages/MailServerPage";
import { ImapMailPage } from "./pages/ImapMailPage";
import { DeviceManagementPage } from "./pages/DeviceManagementPage";
import { UsersAdminPage } from "./pages/UsersAdminPage";
import { SearchPage } from "./pages/SearchPage";
import { PublishCalendarPage } from "./pages/PublishCalendarPage";
import { SignalPage } from "./pages/SignalPage";
import { MailboxOrgPage } from "./pages/MailboxOrgPage";
import { MeetingsPage } from "./pages/MeetingsPage";
import { AnalyticsPage } from "./pages/AnalyticsPage";
import { ProductsPage } from "./pages/ProductsPage";
import { ProductEditorPage } from "./pages/ProductEditorPage";
import { DiscountCodesPage } from "./pages/DiscountCodesPage";
import { OrdersPage } from "./pages/OrdersPage";
import { ShopApp } from "./pages/ShopApp";
import { ShopCustomersPage } from "./pages/ShopCustomersPage";
import { ShopMonitoringPage } from "./pages/ShopMonitoringPage";
import { ShopReturnsPage } from "./pages/ShopReturnsPage";
import { ReputationPage } from "./pages/ReputationPage";
import { WordPressPage } from "./pages/WordPressPage";
import { WordPressSiteDetailPage } from "./pages/WordPressSiteDetailPage";
import { WebsiteMonitoringPage } from "./pages/WebsiteMonitoringPage";
import { MarketingHomePage } from "./pages/MarketingHomePage";
import { LegalPage } from "./pages/LegalPage";
import { usePermissions } from "./hooks/usePermissions";

function ShopManageRoute({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation();
  const { user, loading } = useAuth();
  const { canManageShop } = usePermissions();

  if (loading) {
    return (
      <div className="center-screen" style={{ fontSize: "1.1rem", color: "#334155" }}>
        {t("common.loading")}
      </div>
    );
  }
  if (!user) return <Navigate to="/login" replace />;
  if (!canManageShop) return <Navigate to="/" replace />;
  return <Layout>{children}</Layout>;
}

function PermissionRoute({
  allowed,
  children,
}: {
  allowed: boolean;
  children: React.ReactNode;
}) {
  const { t } = useTranslation();
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="center-screen" style={{ fontSize: "1.1rem", color: "#334155" }}>
        {t("common.loading")}
      </div>
    );
  }
  if (!user) return <Navigate to="/login" replace />;
  if (!allowed) return <Navigate to="/" replace />;
  return <Layout>{children}</Layout>;
}

function WordPressRoute({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation();
  const { user, loading } = useAuth();
  const { canManageWordpress } = usePermissions();

  if (loading) {
    return (
      <div className="center-screen" style={{ fontSize: "1.1rem", color: "#334155" }}>
        {t("common.loading")}
      </div>
    );
  }
  if (!user) return <Navigate to="/login" replace />;
  if (!canManageWordpress) return <Navigate to="/" replace />;
  return <Layout>{children}</Layout>;
}

function RetiredOutlookMailRedirect() {
  const location = useLocation();
  const outlook = new URLSearchParams(location.search).get("outlook");
  if (outlook) {
    return <Navigate to={`/calendar${location.search}`} replace />;
  }
  return <Navigate to={`/imap-mail${location.search}`} replace />;
}

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation();
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="center-screen" style={{ fontSize: "1.1rem", color: "#334155" }}>
        {t("common.loading")}
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  return <Layout>{children}</Layout>;
}

// Public elphen marketing homepage for anonymous visitors; signed-in users still
// land on the dashboard at the same "/" path, same as before this route existed.
// Gated behind marketingSiteEnabled (off by default, see config.py) - its copy
// is still draft/unreviewed content per the PR that introduced it.
function RootRoute() {
  const { t } = useTranslation();
  const { user, loading, marketingSiteEnabled } = useAuth();

  if (loading) {
    return (
      <div className="center-screen" style={{ fontSize: "1.1rem", color: "#334155" }}>
        {t("common.loading")}
      </div>
    );
  }

  if (!user) {
    return marketingSiteEnabled ? <MarketingHomePage /> : <Navigate to="/login" replace />;
  }

  return (
    <Layout>
      <DashboardPage />
    </Layout>
  );
}

// Same gate as RootRoute - these pages are only part of the (currently
// disabled) marketing site, not the internal platform's own legal pages.
function MarketingLegalRoute({ variant }: { variant: "impressum" | "datenschutz" }) {
  const { loading, marketingSiteEnabled } = useAuth();

  if (loading) {
    return null;
  }

  if (!marketingSiteEnabled) {
    return <Navigate to="/login" replace />;
  }

  return <LegalPage variant={variant} />;
}

export default function App() {
  const {
    canManageEmployees,
    canManageM365,
    canManageMailServer,
    canManageDevices,
    canViewAuditLog,
  } = usePermissions();

  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/invite/:token" element={<AcceptInvitePage />} />
      <Route path="/meetings/rsvp/:token" element={<MeetingRsvpPage />} />
      <Route path="/impressum" element={<MarketingLegalRoute variant="impressum" />} />
      <Route path="/datenschutz" element={<MarketingLegalRoute variant="datenschutz" />} />
      <Route path="/" element={<RootRoute />} />
      <Route
        path="/search"
        element={
          <ProtectedRoute>
            <SearchPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/articles/new"
        element={
          <ProtectedRoute>
            <ArticleEditorPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/articles/:id/edit"
        element={
          <ProtectedRoute>
            <ArticleEditorPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/articles"
        element={
          <ProtectedRoute>
            <ArticlesPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/files"
        element={
          <ProtectedRoute>
            <FilesPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/libreoffice"
        element={
          <ProtectedRoute>
            <LibreOfficePage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/mail"
        element={
          <ProtectedRoute>
            <RetiredOutlookMailRedirect />
          </ProtectedRoute>
        }
      />
      <Route
        path="/signal"
        element={
          <ProtectedRoute>
            <SignalPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/mailbox-org"
        element={
          <ProtectedRoute>
            <MailboxOrgPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/meetings"
        element={
          <ProtectedRoute>
            <MeetingsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/certificates/new"
        element={
          <ProtectedRoute>
            <CertificateEditorPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/certificates/:id/edit"
        element={
          <ProtectedRoute>
            <CertificateEditorPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/certificates"
        element={
          <ProtectedRoute>
            <CertificatesPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/products/new"
        element={
          <ShopManageRoute>
            <ProductEditorPage />
          </ShopManageRoute>
        }
      />
      <Route
        path="/products/:id/edit"
        element={
          <ShopManageRoute>
            <ProductEditorPage />
          </ShopManageRoute>
        }
      />
      <Route
        path="/products"
        element={
          <ShopManageRoute>
            <ProductsPage />
          </ShopManageRoute>
        }
      />
      <Route
        path="/orders"
        element={
          <ShopManageRoute>
            <OrdersPage />
          </ShopManageRoute>
        }
      />
      <Route
        path="/discount-codes"
        element={
          <ShopManageRoute>
            <DiscountCodesPage />
          </ShopManageRoute>
        }
      />
      <Route
        path="/shop-returns"
        element={
          <ShopManageRoute>
            <ShopReturnsPage />
          </ShopManageRoute>
        }
      />
      <Route
        path="/shop-customers"
        element={
          <ShopManageRoute>
            <ShopCustomersPage />
          </ShopManageRoute>
        }
      />
      <Route
        path="/shop-monitoring"
        element={
          <MasterRoute>
            <ShopMonitoringPage />
          </MasterRoute>
        }
      />
      <Route path="/shop/*" element={<ShopApp />} />
      <Route
        path="/m365"
        element={
          <PermissionRoute allowed={canManageM365}>
            <M365AdminPage />
          </PermissionRoute>
        }
      />
      <Route
        path="/mail-server"
        element={
          <PermissionRoute allowed={canManageMailServer}>
            <MailServerPage />
          </PermissionRoute>
        }
      />
      <Route
        path="/imap-mail"
        element={
          <ProtectedRoute>
            <ImapMailPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/device-management"
        element={
          <PermissionRoute allowed={canManageDevices}>
            <DeviceManagementPage />
          </PermissionRoute>
        }
      />
      <Route
        path="/wordpress"
        element={
          <WordPressRoute>
            <WordPressPage />
          </WordPressRoute>
        }
      />
      <Route
        path="/wordpress/sites/:id"
        element={
          <WordPressRoute>
            <WordPressSiteDetailPage />
          </WordPressRoute>
        }
      />
      <Route
        path="/users"
        element={
          <PermissionRoute allowed={canManageEmployees}>
            <UsersAdminPage />
          </PermissionRoute>
        }
      />
      <Route
        path="/calendar"
        element={
          <ProtectedRoute>
            <PublishCalendarPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/analytics"
        element={
          <ProtectedRoute>
            <AnalyticsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/website-monitoring"
        element={
          <ProtectedRoute>
            <WebsiteMonitoringPage />
          </ProtectedRoute>
        }
      />
      <Route path="/publish/calendar" element={<Navigate to="/calendar" replace />} />
      <Route
        path="/publish"
        element={
          <ProtectedRoute>
            <PublishPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/workflow"
        element={
          <ProtectedRoute>
            <WorkflowPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/reputation"
        element={
          <ProtectedRoute>
            <ReputationPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/audit"
        element={
          <PermissionRoute allowed={canViewAuditLog}>
            <AuditLogPage />
          </PermissionRoute>
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
