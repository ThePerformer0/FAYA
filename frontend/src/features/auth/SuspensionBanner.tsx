/**
 * Bandeau clair de suspension temporaire client (CDC §7.9).
 * Indique la fin de suspension et confirme que la recherche et la consultation des dépôts restent accessibles.
 */

import { IconAlertTriangle } from "@tabler/icons-react";
import { useTranslation } from "react-i18next";

import { formatIsoTimeInPlatformTz, formatShortDate } from "../../design/formatters";
import { useAuth } from "./AuthContext";

export function SuspensionBanner({ className = "" }: { className?: string }) {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();

  if (!user || user.role !== "CUSTOMER" || !user.active_suspension) {
    return null;
  }

  const suspension = user.active_suspension;
  const endDate = formatShortDate(suspension.ends_at, i18n.language);
  const endTime = formatIsoTimeInPlatformTz(suspension.ends_at);

  return (
    <div
      role="alert"
      className={`border-l-4 border-danger bg-danger-bg px-4 py-3 text-danger ${className}`}
    >
      <div className="flex items-start gap-2.5">
        <IconAlertTriangle size={20} stroke={2.1} className="mt-0.5 shrink-0" aria-hidden="true" />
        <div className="space-y-1 text-sm">
          <p className="font-display text-base font-bold uppercase tracking-[0.4px]">
            {t("suspension.title")}
          </p>
          <p className="font-medium">
            {suspension.reason === "NO_SHOW_THRESHOLD"
              ? t("suspension.noShowBody", { date: endDate, time: endTime })
              : t("suspension.manualBody", { date: endDate, time: endTime })}
          </p>
          <p className="text-xs opacity-90">{t("suspension.browsingAllowed")}</p>
        </div>
      </div>
    </div>
  );
}
