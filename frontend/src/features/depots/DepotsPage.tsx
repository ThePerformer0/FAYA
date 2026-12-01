/**
 * Écran Dépôts — Liste rapide et légère (sans chargement OpenStreetMap à l'accueil).
 * Bloc supérieur charbon (recherche + géolocalisation + filtres) + liste éditoriale sur fond sable.
 */

import {
  IconCurrentLocation,
  IconMapPin,
  IconSearch,
  IconX,
} from "@tabler/icons-react";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { formatCapacityKg } from "../../design/formatters";
import {
  EmptyState,
  ErrorBanner,
  FilterChip,
} from "../../design/ui";
import { useNetworkStatus } from "../../shared/NetworkContext";
import { usePublicSettings } from "../settings/usePublicSettings";
import { SuspensionBanner } from "../auth/SuspensionBanner";
import { DepotCard, DepotCardSkeleton } from "./DepotCard";
import {
  useBrands,
  useDepotsSearch,
  useGeocodeAddress,
  type DepotSearchFilters,
  type GeocodeResult,
  type OperationType,
} from "./useDepots";

const COMMON_CAPACITIES = ["6.00", "12.50", "35.00"] as const;
const OPERATIONS: OperationType[] = ["REFILL", "EXCHANGE", "FIRST_ACQUISITION"];

export function DepotsPage() {
  const { t, i18n } = useTranslation();
  const { isOnline } = useNetworkStatus();

  const [searchInput, setSearchInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [showAddressSuggestions, setShowAddressSuggestions] = useState(false);
  const [selectedPlace, setSelectedPlace] = useState<{
    label: string;
    lat: number;
    lng: number;
  } | null>(null);
  const [selectedBrandId, setSelectedBrandId] = useState<string | undefined>(undefined);
  const [selectedCapacity, setSelectedCapacity] = useState<string | undefined>(undefined);
  const [selectedOperation, setSelectedOperation] = useState<OperationType | undefined>(undefined);
  const [openNow, setOpenNow] = useState(false);

  const [userCoords, setUserCoords] = useState<{ lat: number; lng: number } | null>(null);
  const [geoStatus, setGeoStatus] = useState<
    "idle" | "prompt" | "locating" | "denied" | "unsupported"
  >("idle");

  useEffect(() => {
    const handle = window.setTimeout(() => {
      setDebouncedQuery(searchInput.trim());
    }, 280);
    return () => window.clearTimeout(handle);
  }, [searchInput]);

  const filters = useMemo<DepotSearchFilters>(() => {
    const coords = userCoords ?? (selectedPlace ? { lat: selectedPlace.lat, lng: selectedPlace.lng } : null);
    return {
      q: debouncedQuery || undefined,
      brand: selectedBrandId,
      capacityKg: selectedCapacity,
      operation: selectedOperation,
      openNow,
      lat: coords?.lat,
      lng: coords?.lng,
    };
  }, [debouncedQuery, selectedBrandId, selectedCapacity, selectedOperation, openNow, userCoords, selectedPlace]);

  const geocodeQuery = useGeocodeAddress(
    debouncedQuery,
    isOnline && showAddressSuggestions && debouncedQuery.length >= 3,
  );
  const addressSuggestions = geocodeQuery.data?.results ?? [];

  const handleSelectAddress = (place: GeocodeResult) => {
    setSelectedPlace({
      label: place.label,
      lat: place.latitude,
      lng: place.longitude,
    });
    setUserCoords(null);
    setGeoStatus("idle");
    setSearchInput("");
    setDebouncedQuery("");
    setShowAddressSuggestions(false);
  };

  const { data: settings } = usePublicSettings();
  const { data: brands = [] } = useBrands();
  const {
    data: depotsPage,
    isLoading,
    isFetching,
    error,
    refetch,
  } = useDepotsSearch(filters);

  const depots = useMemo(() => depotsPage?.results ?? [], [depotsPage]);
  const totalCount = depotsPage?.count ?? 0;

  const hasActiveFilters = Boolean(
    debouncedQuery ||
      selectedPlace ||
      selectedBrandId ||
      selectedCapacity ||
      selectedOperation ||
      openNow,
  );

  const resetFilters = () => {
    setSearchInput("");
    setDebouncedQuery("");
    setSelectedPlace(null);
    setShowAddressSuggestions(false);
    setSelectedBrandId(undefined);
    setSelectedCapacity(undefined);
    setSelectedOperation(undefined);
    setOpenNow(false);
  };

  const requestGeolocation = () => {
    if (!("geolocation" in navigator)) {
      setGeoStatus("unsupported");
      return;
    }
    setGeoStatus("locating");
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setUserCoords({
          lat: Number(position.coords.latitude.toFixed(6)),
          lng: Number(position.coords.longitude.toFixed(6)),
        });
        setGeoStatus("idle");
      },
      () => {
        setGeoStatus("denied");
      },
      { enableHighAccuracy: false, timeout: 8000, maximumAge: 60_000 },
    );
  };

  const handleGeoButtonClick = () => {
    if (userCoords) {
      setUserCoords(null);
      setGeoStatus("idle");
      return;
    }
    if (geoStatus === "prompt") {
      requestGeolocation();
    } else {
      setGeoStatus("prompt");
    }
  };

  return (
    <section aria-label={t("search.title")} className="flex flex-1 flex-col bg-bg">
      {/* Bandeau supérieur 30 % nuance sable : recherche + géolocalisation + filtres */}
      <div className="sticky top-14 z-10 border-b border-header-border bg-header-bg text-text">
        <div className="mx-auto w-full max-w-4xl px-4 pt-2.5 pb-3.5 lg:px-6">
          <div className="flex items-center gap-2">
            <div className="relative flex-1">
              <label htmlFor="depot-search-q" className="sr-only">
                {t("search.label")}
              </label>
              <IconSearch
                size={20}
                stroke={1.75}
                className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-text-secondary"
                aria-hidden="true"
              />
              <input
                id="depot-search-q"
                type="search"
                value={searchInput}
                onFocus={() => setShowAddressSuggestions(true)}
                onChange={(e) => {
                  setSearchInput(e.target.value);
                  setShowAddressSuggestions(true);
                }}
                placeholder={t("search.placeholder")}
                className="h-12 w-full rounded-sm bg-bg pr-10 pl-10 text-base text-text placeholder:text-text-muted border-b-2 border-header-border focus:border-action focus:outline-none"
              />
              {searchInput && (
                <button
                  type="button"
                  onClick={() => {
                    setSearchInput("");
                    setDebouncedQuery("");
                    setShowAddressSuggestions(false);
                  }}
                  aria-label={t("search.clearSearch")}
                  className="absolute top-1/2 right-1 inline-flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-sm text-text-secondary hover:bg-header-surface hover:text-text"
                >
                  <IconX size={18} stroke={1.75} aria-hidden="true" />
                </button>
              )}
            </div>

            <button
              type="button"
              onClick={() => {
                setSelectedPlace(null);
                handleGeoButtonClick();
              }}
              aria-label={userCoords ? t("geo.clearLocation") : t("geo.useMyLocation")}
              aria-pressed={Boolean(userCoords)}
              className={`touch-target inline-flex h-12 shrink-0 items-center justify-center gap-1.5 rounded-sm px-3 text-sm font-bold transition-colors duration-150 ${
                userCoords
                  ? "bg-action text-on-action"
                  : "bg-header-surface text-text hover:bg-border"
              }`}
            >
              <IconCurrentLocation size={20} stroke={1.75} aria-hidden="true" />
              <span className="hidden sm:inline">
                {geoStatus === "locating"
                  ? t("geo.locating")
                  : userCoords
                    ? t("geo.located")
                    : t("geo.useMyLocation")}
              </span>
            </button>
          </div>

          {selectedPlace && (
            <div className="mt-2 flex items-center justify-between gap-2 rounded-sm bg-action px-3 py-1.5 text-xs font-bold text-on-action">
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <IconMapPin size={15} stroke={2} className="shrink-0" aria-hidden="true" />
                <span className="truncate">
                  {t("geo.aroundPlace", { place: selectedPlace.label })}
                </span>
              </span>
              <button
                type="button"
                onClick={() => setSelectedPlace(null)}
                aria-label={t("geo.clearPlace")}
                className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-sm hover:bg-action-pressed"
              >
                <IconX size={15} stroke={2.2} aria-hidden="true" />
              </button>
            </div>
          )}

          {showAddressSuggestions &&
            isOnline &&
            debouncedQuery.length >= 3 &&
            (addressSuggestions.length > 0 || geocodeQuery.isError) && (
              <div className="mt-2 border-l-4 border-action bg-bg">
                <div className="flex items-center justify-between px-3 py-1.5">
                  <span className="text-[11px] font-bold uppercase tracking-[0.4px] text-text-secondary">
                    {t("geo.addressSuggestionsTitle")}
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowAddressSuggestions(false)}
                    className="text-xs font-bold text-text-secondary underline hover:text-text"
                  >
                    {t("errors.close")}
                  </button>
                </div>
                {geocodeQuery.isError ? (
                  <p className="px-3 pb-2.5 text-xs text-text-secondary">
                    {t("geo.geocodeUnavailable")}
                  </p>
                ) : (
                  <ul className="divide-y divide-divider">
                    {addressSuggestions.map((place) => (
                      <li key={`${place.latitude}-${place.longitude}-${place.label}`}>
                        <button
                          type="button"
                          onClick={() => handleSelectAddress(place)}
                          className="flex min-h-11 w-full items-center gap-2 px-3 py-2 text-left text-sm text-text hover:bg-card"
                        >
                          <IconMapPin
                            size={16}
                            stroke={1.9}
                            className="shrink-0 text-action"
                            aria-hidden="true"
                          />
                          <span className="min-w-0 flex-1 truncate">{place.label}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

          {geoStatus === "prompt" && (
            <div className="mt-2.5 border-l-4 border-action bg-bg p-3 text-sm text-text">
              <p className="text-text-secondary">{t("geo.rationale")}</p>
              <div className="mt-2.5 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={requestGeolocation}
                  className="inline-flex min-h-10 items-center rounded-sm bg-action px-3.5 text-sm font-bold text-on-action hover:bg-action-pressed"
                >
                  {t("geo.useMyLocation")}
                </button>
                <button
                  type="button"
                  onClick={() => setGeoStatus("idle")}
                  className="inline-flex min-h-10 items-center px-2 text-sm font-medium text-text-secondary underline hover:text-text"
                >
                  {t("errors.close")}
                </button>
              </div>
            </div>
          )}

          {geoStatus === "denied" && (
            <p role="status" className="mt-2 bg-header-surface px-3 py-2 text-xs text-text-secondary">
              {t("geo.denied")}
            </p>
          )}

          {geoStatus === "unsupported" && (
            <p role="status" className="mt-2 bg-header-surface px-3 py-2 text-xs text-text-secondary">
              {t("geo.unsupported")}
            </p>
          )}

          {/* Pastilles de filtres */}
          <div
            className="mt-2 flex items-center gap-2 overflow-x-auto pb-0.5"
            role="group"
            aria-label={t("search.title")}
          >
            <FilterChip
              tone="dark"
              label={t("search.openNow")}
              selected={openNow}
              onClick={() => setOpenNow((v) => !v)}
            />

            {OPERATIONS.map((op) => (
              <FilterChip
                key={op}
                tone="dark"
                label={t(`operation.${op}`)}
                selected={selectedOperation === op}
                onClick={() =>
                  setSelectedOperation((current) => (current === op ? undefined : op))
                }
              />
            ))}

            {COMMON_CAPACITIES.map((cap) => (
              <FilterChip
                key={cap}
                tone="dark"
                label={formatCapacityKg(cap, i18n.language)}
                selected={selectedCapacity === cap}
                onClick={() =>
                  setSelectedCapacity((current) => (current === cap ? undefined : cap))
                }
              />
            ))}

            {brands.map((brand) => (
              <FilterChip
                key={brand.id}
                tone="dark"
                label={brand.name}
                selected={selectedBrandId === brand.id}
                onClick={() =>
                  setSelectedBrandId((current) => (current === brand.id ? undefined : brand.id))
                }
              />
            ))}
          </div>
        </div>
      </div>

      {/* Corps sur fond sable chaud */}
      <div className="mx-auto w-full max-w-4xl flex-1 px-4 pt-3 pb-8 lg:px-6">
        <SuspensionBanner className="mb-3" />
        <div className="flex items-center justify-between pb-2.5 text-xs text-text-secondary">
          <span className="font-medium">
            {isLoading ? "…" : t("search.resultsCount", { count: totalCount })}
            {isFetching && !isLoading ? " · …" : ""}
          </span>
          {hasActiveFilters && (
            <button
              type="button"
              onClick={resetFilters}
              className="py-1 font-bold text-text-brand underline"
            >
              {t("search.resetFilters")}
            </button>
          )}
        </div>

        {error ? (
          <ErrorBanner
            title={t("errors.serverTitle")}
            message={error instanceof Error ? error.message : t("errors.serverBody")}
            onRetry={() => void refetch()}
          />
        ) : isLoading ? (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <DepotCardSkeleton />
            <DepotCardSkeleton />
            <DepotCardSkeleton />
            <DepotCardSkeleton />
          </div>
        ) : depots.length === 0 ? (
          <EmptyState
            title={t("search.emptyTitle")}
            body={t("search.emptyBody")}
            actionLabel={hasActiveFilters ? t("search.resetFilters") : undefined}
            onAction={hasActiveFilters ? resetFilters : undefined}
          />
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {depots.map((depot) => (
              <DepotCard
                key={depot.id}
                depot={depot}
                serverNow={settings?.server_now}
                activeBrandId={selectedBrandId}
                activeCapacityKg={selectedCapacity}
              />
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
