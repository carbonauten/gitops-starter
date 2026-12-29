import { useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { fetchDashboardStats } from "../api/client";
import { LanguageSwitch } from "./LanguageSwitch";
import { SearchBar } from "./SearchBar";
import { BrandLogo } from "./BrandLogo";
import { ThemeToggle } from "./ThemeToggle";
import { PwaInstallBanner } from "./PwaInstallBanner";
import { RolePreviewBanner, RolePreviewSwitcher } from "./RolePreviewSwitcher";
import { useAuth } from "../hooks/useAuth";
import { usePermissions } from "../hooks/usePermissions";

type NavItem = {
  to: string;
  label: string;
  icon: string;
  end?: boolean;
  badge?: number;
  badgeUrgent?: boolean;
};

function NavItems({ items, onNavigate }: { items: NavItem[]; onNavigate: () => void }) {
  return (
    <>
      {items.map((item) => (
        <NavLink
          key={item.to}
          to={item.to}
          end={item.end}
          onClick={onNavigate}
          className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
        >
          <span className="nav-link-icon" aria-hidden="true">
            {item.icon}
          </span>
          {item.label}
          {item.badge ? (
            <span className={item.badgeUrgent ? "nav-badge nav-badge-urgent" : "nav-badge"}>{item.badge}</span>
          ) : null}
        </NavLink>
      ))}
    </>
  );
}

export function TopBar({ onMenuToggle }: { onMenuToggle: () => void }) {
  const { t } = useTranslation();
  const { user, signOut } = useAuth();

  return (
    <header className="topbar">
      <div className="topbar-start">
        <button
          type="button"
          className="ghost-button mobile-nav-toggle"
          onClick={onMenuToggle}
          aria-label={t("nav.openMenu")}
        >
          ☰
        </button>
        <BrandLogo size="sm" />
      </div>
      <div className="topbar-search">
        <SearchBar />
      </div>
      <div className="topbar-actions">
        <ThemeToggle />
        <LanguageSwitch />
        {user ? (
          <div className="user-chip">
            <span className="user-chip-text">
              <strong>{user.name}</strong>
              <span className="role-chip"> · {t(`users.roles.${user.role}`)}</span>
              {user.department_name ? (
                <span className="role-chip"> · {user.department_name}</span>
              ) : null}
            </span>
            <button type="button" className="ghost-button" onClick={() => void signOut()}>
              {t("auth.signOut")}
            </button>
          </div>
        ) : null}
      </div>
    </header>
  );
}

export function Sidebar({ open, onNavigate }: { open: boolean; onNavigate: () => void }) {
  const { t } = useTranslation();
  const {
    canEdit,
    canManageUsers,
    canManageShop,
    canManageWordpress,
    canApprove,
    canApproveCertificates,
    canManageEmployees,
    canManageM365,
    canManageMailServer,
    canManageImap,
    canManageDevices,
    canViewAuditLog,
  } = usePermissions();
  const [pendingApprovals, setPendingApprovals] = useState(0);
  const [expiringSoon, setExpiringSoon] = useState(0);

  useEffect(() => {
    void (async () => {
      try {
        const stats = await fetchDashboardStats();
        setPendingApprovals(stats.in_review + stats.renewals_pending);
        setExpiringSoon(stats.expiring_30);
      } catch {
        // Nav badges are a convenience, not critical — a failed fetch just leaves them empty.
      }
    })();
  }, []);

  const overview: NavItem[] = [
    { to: "/", label: t("nav.dashboard"), end: true, icon: "◆" },
    { to: "/search", label: t("nav.search"), icon: "⌕" },
  ];

  const content: NavItem[] = [
    { to: "/articles", label: t("nav.articles"), icon: "✎" },
    { to: "/files", label: t("nav.files"), icon: "▣" },
    { to: "/libreoffice", label: t("nav.libreoffice"), icon: "▦" },
    // Strato is the main mail server, so its mailbox page sits where the
    // Outlook one used to. Users who can manage IMAP see Strato here;
    // everyone else keeps Outlook in this spot. For IMAP managers Outlook
    // moves down to the administration section, next to the other mail pages.
    canManageImap
      ? { to: "/imap-mail", label: t("nav.imapMail"), icon: "✉" }
      : { to: "/mail", label: t("nav.mail"), icon: "✉" },
    { to: "/signal", label: t("nav.signal"), icon: "◐" },
    { to: "/mailbox-org", label: t("nav.mailboxOrg"), icon: "@" },
    { to: "/meetings", label: t("nav.meetings"), icon: "◉" },
    { to: "/certificates", label: t("nav.certificates"), icon: "◎", badge: expiringSoon, badgeUrgent: true },
  ];

  const shop: NavItem[] = canManageShop
    ? [
        { to: "/products", label: t("nav.products"), icon: "◈" },
        { to: "/discount-codes", label: t("nav.discountCodes"), icon: "%" },
        { to: "/orders", label: t("nav.orders"), icon: "☰" },
        { to: "/shop-returns", label: t("nav.shopReturns"), icon: "↩" },
        { to: "/shop-customers", label: t("nav.shopCustomers"), icon: "☺" },
      ]
    : [];

  const publishing: NavItem[] = [
    { to: "/publish", label: t("nav.publish"), end: true, icon: "↗" },
    { to: "/calendar", label: t("nav.calendar"), icon: "▦" },
  ];

  if (canApprove || canApproveCertificates) {
    publishing.push({ to: "/workflow", label: t("nav.workflow"), icon: "✓", badge: pendingApprovals });
  }

  const monitoring: NavItem[] = [
    { to: "/analytics", label: t("nav.analytics"), icon: "▥" },
    { to: "/website-monitoring", label: t("nav.websiteMonitoring"), icon: "▥" },
  ];
  if (canEdit) {
    monitoring.push({ to: "/reputation", label: t("nav.reputation"), icon: "⚑" });
  }
  if (canManageShop && canManageUsers) {
    monitoring.push({ to: "/shop-monitoring", label: t("nav.shopMonitoring"), icon: "▥" });
  }

  const admin: NavItem[] = [];
  if (canManageEmployees) {
    admin.push({ to: "/users", label: t("nav.users"), icon: "☰" });
  }
  if (canManageM365) {
    admin.push({ to: "/m365", label: t("nav.m365"), icon: "☁" });
  }
  if (canManageMailServer) {
    admin.push({ to: "/mail-server", label: t("nav.mailServer"), icon: "✉" });
  }
  if (canManageImap) {
    admin.push({ to: "/mail", label: t("nav.mail"), icon: "▧" });
  }
  if (canManageDevices) {
    admin.push({ to: "/device-management", label: t("nav.deviceManagement"), icon: "▥" });
  }
  if (canViewAuditLog) {
    admin.push({ to: "/audit", label: t("nav.audit"), icon: "≡" });
  }
  // WordPress management is independent of the other admin flags - it stays
  // IT-Master only (STRATO automation touches live sites), not delegable.
  if (canManageWordpress) {
    admin.push({ to: "/wordpress", label: t("nav.wordpress"), icon: "❖" });
  }

  return (
    <aside className={`sidebar${open ? " sidebar-open" : ""}`}>
      <nav>
        <RolePreviewSwitcher />
        <div className="nav-section-label">{t("nav.overviewSection")}</div>
        <NavItems items={overview} onNavigate={onNavigate} />

        <div className="nav-section-label">{t("nav.contentSection")}</div>
        <NavItems items={content} onNavigate={onNavigate} />

        {shop.length > 0 ? (
          <>
            <div className="nav-section-label">{t("nav.shopSection")}</div>
            <NavItems items={shop} onNavigate={onNavigate} />
          </>
        ) : null}

        <div className="nav-section-label">{t("nav.publishSection")}</div>
        <NavItems items={publishing} onNavigate={onNavigate} />

        <div className="nav-section-label">{t("nav.monitoringSection")}</div>
        <NavItems items={monitoring} onNavigate={onNavigate} />

        {admin.length > 0 ? (
          <>
            <div className="nav-section-label">{t("nav.adminSection")}</div>
            <NavItems items={admin} onNavigate={onNavigate} />
          </>
        ) : null}
      </nav>
    </aside>
  );
}

export function Layout({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation();
  const [navOpen, setNavOpen] = useState(false);

  return (
    <div className="app-shell">
      <TopBar onMenuToggle={() => setNavOpen((current) => !current)} />
      <RolePreviewBanner />
      <PwaInstallBanner />
      <div className="app-body">
        {navOpen ? (
          <button
            type="button"
            className="sidebar-backdrop"
            aria-label={t("nav.closeMenu")}
            onClick={() => setNavOpen(false)}
          />
        ) : null}
        <Sidebar open={navOpen} onNavigate={() => setNavOpen(false)} />
        <main className="content">{children}</main>
      </div>
    </div>
  );
}
