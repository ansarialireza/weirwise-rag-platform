"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  RefreshCw,
  ShieldAlert,
  Wifi,
  WifiOff,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toast";
import { AlertDialog } from "@/components/ui/alert-dialog";
import { AdminControlSettings, TokenRouterStatus, api } from "@/lib/api";

export default function AdminOperationsPage() {
  const [routerStatus, setRouterStatus] = useState<TokenRouterStatus | null>(null);
  const [settings, setSettings] = useState<AdminControlSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [confirmEmergencyStop, setConfirmEmergencyStop] = useState(false);
  const { toast } = useToast();

  const loadStatus = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [statusRes, settingsRes] = await Promise.all([
        api.getTokenRouterStatus(),
        api.getAdminControlSettings(),
      ]);
      setRouterStatus(statusRes);
      setSettings(settingsRes);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not load Token Router status.";
      setLoadError(message);
      toast({ message, type: "error" });
    } finally {
      setLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  const updateEmergencyStop = async (nextValue: boolean) => {
    setSaving(true);
    try {
      const updated = await api.updateAdminControlSettings({ emergency_stop: nextValue });
      setSettings(updated);
      toast({
        message: nextValue ? "Emergency stop enabled." : "Emergency stop disabled.",
        type: "success",
      });
    } catch (error) {
      toast({
        message: error instanceof Error ? error.message : "Could not update emergency stop.",
        type: "error",
      });
    } finally {
      setSaving(false);
      setConfirmEmergencyStop(false);
    }
  };

  if (loading) {
    return (
      <div className="flex min-h-64 items-center justify-center text-xs text-muted-foreground" aria-live="polite">
        <span className="inline-block h-3.5 w-1.5 bg-accent animate-pulse mr-2" aria-hidden="true" /> Checking Token Router connection...
      </div>
    );
  }

  const isHealthy = Boolean(routerStatus?.configured && routerStatus?.healthy);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 pb-5 border-b border-border/70 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-xl font-semibold tracking-tight text-foreground">
              Token Router Connection
            </h1>
            <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-muted border border-border/70 text-muted-foreground uppercase font-semibold">
              Super Admin
            </span>
          </div>
          <p className="text-xs text-muted-foreground mt-1">
            All AI model routing, provider tokens, failover, and email delivery are managed centrally by Token Router.
          </p>
        </div>

        <Button
          variant="outline"
          size="sm"
          onClick={loadStatus}
          disabled={loading || saving}
          className="h-8 text-xs font-medium border-border/80 hover:bg-accent"
        >
          <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </Button>
      </div>

      {loadError && (
        <div role="alert" className="flex items-center gap-2 rounded-md border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{loadError}</span>
        </div>
      )}

      {/* Token Router Connection Card */}
      <div className="rounded-md border border-border/70 bg-card shadow-xs overflow-hidden">
        <div className="bg-muted/40 px-4 py-2.5 border-b border-border/70 flex items-center justify-between">
          <h2 className="text-xs font-semibold text-foreground">Gateway Status</h2>
          <span
            className={`inline-flex items-center gap-1.5 text-[11px] font-mono px-2 py-0.5 rounded-full border ${
              isHealthy
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-500"
                : "border-destructive/30 bg-destructive/10 text-destructive"
            }`}
          >
            {isHealthy ? <Wifi className="h-3 w-3" /> : <WifiOff className="h-3 w-3" />}
            {isHealthy ? "CONNECTED" : routerStatus?.configured ? "UNREACHABLE" : "NOT CONFIGURED"}
          </span>
        </div>

        <div className="p-4 grid gap-4 sm:grid-cols-3">
          <div className="rounded-md border border-border/60 bg-muted/20 p-3">
            <div className="text-[11px] text-muted-foreground uppercase tracking-wider">Endpoint</div>
            <div className="mt-1 text-xs font-mono text-foreground break-all">
              {routerStatus?.base_url || "—"}
            </div>
          </div>

          <div className="rounded-md border border-border/60 bg-muted/20 p-3">
            <div className="text-[11px] text-muted-foreground uppercase tracking-wider">Consumer Key</div>
            <div className="mt-1 flex items-center gap-1.5 text-xs font-medium text-foreground">
              {routerStatus?.configured ? (
                <>
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                  Configured
                </>
              ) : (
                <>
                  <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />
                  Missing TOKEN_ROUTER_CONSUMER_API_KEY
                </>
              )}
            </div>
          </div>

          <div className="rounded-md border border-border/60 bg-muted/20 p-3">
            <div className="text-[11px] text-muted-foreground uppercase tracking-wider">Health</div>
            <div className="mt-1 text-xs font-mono text-foreground">
              {routerStatus?.health_status || (routerStatus?.healthy ? "ok" : "unavailable")}
            </div>
            {routerStatus?.error && (
              <div className="mt-1 text-[11px] text-destructive break-words">{routerStatus.error}</div>
            )}
          </div>
        </div>
      </div>

      {/* Emergency Stop Control */}
      {settings && (
        <div className="rounded-md border border-border/70 bg-card shadow-xs overflow-hidden">
          <div className="bg-muted/40 px-4 py-2.5 border-b border-border/70">
            <h2 className="text-xs font-semibold text-foreground">Emergency Override</h2>
          </div>
          <div className="p-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-2.5">
              <ShieldAlert className={`h-4 w-4 mt-0.5 shrink-0 ${settings.emergency_stop ? "text-destructive" : "text-muted-foreground"}`} />
              <div>
                <div className="text-xs font-semibold text-foreground">Global Emergency Stop</div>
                <div className="text-xs text-muted-foreground">
                  Immediately halts AI execution across the panel when enabled.
                </div>
              </div>
            </div>

            <Button
              variant={settings.emergency_stop ? "outline" : "destructive"}
              size="sm"
              disabled={saving}
              onClick={() => {
                if (!settings.emergency_stop) {
                  setConfirmEmergencyStop(true);
                } else {
                  void updateEmergencyStop(false);
                }
              }}
              className="h-8 text-xs font-medium shrink-0"
            >
              {saving && <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />}
              {settings.emergency_stop ? "Disable Emergency Stop" : "Enable Emergency Stop"}
            </Button>
          </div>
        </div>
      )}

      <AlertDialog
        open={confirmEmergencyStop}
        onOpenChange={setConfirmEmergencyStop}
        title="Enable Global Emergency Stop?"
        description="This will immediately halt AI inference requests across the Weirwise platform until disabled."
        confirmLabel="Enable Emergency Stop"
        variant="destructive"
        onConfirm={() => void updateEmergencyStop(true)}
      />
    </div>
  );
}
