/**
 * Coque applicative Faya — Fusion « Braise sur Sable » (A + B).
 * En-tête charbon #181411 + barre basse / rail desktop charbon + fond sable chaud #F2EDE6.
 */

import {
  IconBell,
  IconBuildingStore,
  IconClock,
  IconMapPin,
  IconUser,
} from "@tabler/icons-react";
import { useTranslation } from "react-i18next";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";

import { FayaWordmark } from "../design/FayaLogo";
import { OfflineBanner } from "../design/ui";
import { useAuth } from "../features/auth/AuthContext";
import { useUnreadNotificationCount } from "../features/notifications/useNotifications";
import { getActiveLanguage, setAppLanguage } from "../i18n";
import { useNetworkStatus } from "./NetworkContext";

interface NavEntry {
  to: string;
  label: string;
  icon: typeof IconMapPin;
  matchPrefix?: string;
}

export function Layout() {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const { isOnline, justRestored, lastSyncIso } = useNetworkStatus();
  const location = useLocation();
  const activeLang = getActiveLanguage();

  const unreadNotificationsQuery = useUnreadNotificationCount({ enabled: Boolean(user) });
  const bellCount = unreadNotificationsQuery.data?.unread_count ?? 0;
  const bellTarget = "/notifications";
  const isNotificationsActive = location.pathname.startsWith("/notifications");

  const navItems: NavEntry[] = [
    {
      to: "/",
      label: t("nav.depots"),
      icon: IconMapPin,
      matchPrefix: "/depots",
    },
    {
      to: "/orders",
      label: t("nav.orders"),
      icon: IconClock,
    },
    ...(user?.role === "DEPOT_MANAGER"
      ? [
          {
            to: "/depot",
            label: t("nav.depotPortal"),
            icon: IconBuildingStore,
            matchPrefix: "/depot",
          },
        ]
      : []),
    {
      to: user ? "/profile" : "/login",
      label: user ? t("nav.profile") : t("nav.login"),
      icon: IconUser,
      matchPrefix: user ? "/profile" : "/register",
    },
  ];

  const isActiveEntry = (item: NavEntry): boolean => {
    if (item.to === "/") {
      return location.pathname === "/" || location.pathname.startsWith("/depots");
    }
    if (location.pathname === item.to) return true;
    if (item.matchPrefix && location.pathname.startsWith(item.matchPrefix)) return true;
    return false;
  };

  const toggleLanguage = () => {
    setAppLanguage(activeLang === "fr" ? "en" : "fr");
  };

  return (
    <div className="flex min-h-dvh flex-col bg-bg text-text lg:pl-[4.5rem]">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-action focus:px-3 focus:py-2 focus:text-sm focus:font-bold focus:text-on-action"
      >
        {t("app.skipToContent")}
      </a>

      {/* Rail latéral desktop (30 % nuance sable, 72 px, ≥ 64 rem) */}
      <aside
        aria-label="Navigation principale"
        className="fixed top-0 bottom-0 left-0 z-40 hidden w-[4.5rem] flex-col items-center border-r border-header-border bg-header-bg py-3 lg:flex"
      >
        <nav className="mt-14 flex w-full flex-col gap-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = isActiveEntry(item);
            return (
              <NavLink
                key={item.to}
                to={item.to}
                className={`relative flex min-h-16 w-full flex-col items-center justify-center gap-1 px-1 text-center text-xs transition-colors duration-150 ${
                  active
                    ? "font-bold text-action"
                    : "font-medium text-text-secondary hover:text-text"
                }`}
              >
                {active && (
                  <span
                    aria-hidden="true"
                    className="absolute top-2 bottom-2 left-0 w-[3px] rounded-r-full bg-action"
                  />
                )}
                <Icon size={24} stroke={active ? 2 : 1.75} aria-hidden="true" />
                <span className="leading-tight">{item.label}</span>
              </NavLink>
            );
          })}
        </nav>
      </aside>

      {/* En-tête compact (56 px, surface 30 % sable chaud) */}
      <header className="sticky top-0 z-30 border-b border-header-border bg-header-bg text-text">
        <div className="flex h-14 items-center justify-between gap-3 px-4 lg:px-6">
          <Link to="/" className="inline-flex min-h-12 items-center" aria-label={t("app.name")}>
            <FayaWordmark variant="color" size={30} />
          </Link>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleLanguage}
              aria-label={`${t("language.label")}: ${activeLang === "fr" ? t("language.en") : t("language.fr")}`}
              className="touch-target inline-flex h-10 items-center justify-center rounded-sm bg-header-surface px-3 font-mono text-xs font-medium uppercase text-text hover:bg-border"
            >
              {i18n.language.startsWith("en") ? t("language.shortEn") : t("language.shortFr")}
            </button>

            {user && (
              <Link
                to={bellTarget}
                aria-label={`${t("notifications.navLabel")} (${bellCount})`}
                className={`touch-target inline-flex h-10 items-center gap-1 rounded-sm px-2.5 transition-colors duration-150 ${
                  bellCount > 0
                    ? "bg-action text-on-action hover:bg-action-pressed"
                    : isNotificationsActive
                      ? "bg-border text-text"
                      : "bg-header-surface text-text hover:bg-border"
                }`}
              >
                <IconBell size={20} stroke={1.75} aria-hidden="true" />
                <span className="font-mono text-xs font-medium tabular">{bellCount}</span>
              </Link>
            )}
          </div>
        </div>

        <OfflineBanner
          isOnline={isOnline}
          justRestored={justRestored}
          lastSyncIso={lastSyncIso}
        />
      </header>

      {/* Contenu principal (60 % blanc pur) */}
      <main id="main-content" className="flex flex-1 flex-col pb-[calc(3.5rem+var(--safe-bottom))] lg:pb-0">
        <Outlet />
      </main>

      {/* Barre d'onglets mobile (30 % nuance sable, 56 px + marge iPhone plafonnée à 12 px) */}
      <nav
        aria-label="Navigation principale"
        className="fixed right-0 bottom-0 left-0 z-40 border-t border-header-border bg-header-bg pb-[var(--safe-bottom)] lg:hidden"
      >
        <div
          className="grid h-14"
          style={{ gridTemplateColumns: `repeat(${navItems.length}, minmax(0, 1fr))` }}
        >
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = isActiveEntry(item);
            return (
              <NavLink
                key={item.to}
                to={item.to}
                className={`relative flex flex-col items-center justify-center gap-0.5 text-xs transition-colors duration-150 ${
                  active ? "font-bold text-action" : "font-medium text-text-secondary"
                }`}
              >
                {active && (
                  <span
                    aria-hidden="true"
                    className="absolute top-0 right-5 left-5 h-[3px] rounded-b-full bg-action"
                  />
                )}
                <Icon size={24} stroke={active ? 2 : 1.75} aria-hidden="true" />
                <span className="leading-none">{item.label}</span>
              </NavLink>
            );
          })}
        </div>
      </nav>
    </div>
  );
}
