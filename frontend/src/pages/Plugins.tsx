import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy } from "lucide-react";
import { apiErrorMessage as errorMessage } from "@/api/http";
import {
  getPlugin,
  listPlugins,
  putPluginCredentials,
  registerPlugin,
  startPlugin,
  stopPlugin,
  unregisterPlugin,
  type Plugin,
  type PluginDetail,
  type PluginStatus,
} from "@/api/plugins";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useConfirm } from "@/components/confirm-dialog";
import { toast } from "@/hooks/use-toast";
import {
  KIND_LABELS,
  PLUGIN_STATUS_LABELS,
  PLUGIN_STATUS_STYLES,
  TIER_HINTS,
  TIER_LABELS,
  claudeAddCommand,
  connectionUrl,
  isLoopback,
  mcpJsonSnippet,
  pluginDescription,
} from "@/lib/plugin-display";
import { cn } from "@/lib/utils";

const POLL_MS = 5000;
/** Statuses with a live process behind them: Stop applies, and new credentials need a restart. */
const LIVE_STATUSES = new Set<PluginStatus>(["running", "starting", "unhealthy"]);

/** MCP/Plugins page (ADR-0033, ADR-0039): every plugin with its support
 * tier and status, start/stop for the ones Knotlore runs, credentials, the
 * connection details an AI assistant needs, and external registration. */
export function Plugins() {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  // Polls while the tab is visible (TanStack Query pauses in the background).
  const pluginsQuery = useQuery({ queryKey: ["plugins"], queryFn: listPlugins, refetchInterval: POLL_MS });

  const [credentialsFor, setCredentialsFor] = React.useState<Plugin | null>(null);
  const [connectFor, setConnectFor] = React.useState<Plugin | null>(null);
  const [registering, setRegistering] = React.useState(false);
  const [expanded, setExpanded] = React.useState<string | null>(null);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["plugins"] });

  const lifecycle = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "start" | "stop" }) =>
      action === "start" ? startPlugin(id) : stopPlugin(id),
    onSuccess: refresh,
    onError: (error, { action }) =>
      toast({ variant: "destructive", title: `Couldn't ${action} the plugin`, description: errorMessage(error) }),
  });

  const remove = useMutation({
    mutationFn: unregisterPlugin,
    onSuccess: () => {
      toast({ title: "Server removed" });
      refresh();
    },
    onError: (error) => toast({ variant: "destructive", title: "Couldn't remove it", description: errorMessage(error) }),
  });

  const plugins = pluginsQuery.data?.plugins ?? [];
  const errors = pluginsQuery.data?.errors ?? [];
  const bind = pluginsQuery.data?.bind;
  const unreachableForTeammates =
    bind != null && isLoopback(bind) && !isLoopback(window.location.hostname) && plugins.some((p) => p.kind === "local");

  return (
    <div className="pb-10">
      <div className="mb-3 flex items-center justify-between">
        <h1 className="text-lg font-semibold text-[var(--ink)]">MCP / Plugins</h1>
        <Button size="sm" variant="outline" onClick={() => setRegistering(true)}>
          Register external server
        </Button>
      </div>

      {unreachableForTeammates && (
        <Banner tone="warn">
          Plugins run by Knotlore listen on {bind} only, so teammates can't reach them from other machines. Set{" "}
          <code>KNOTLORE_BIND</code> on the server to expose them on a trusted network.
        </Banner>
      )}

      {errors.length > 0 && (
        <Banner tone="fail">
          <p className="font-semibold">
            {errors.length} plugin manifest{errors.length === 1 ? " was" : "s were"} rejected and isn't listed:
          </p>
          <ul className="mt-1 list-disc pl-5">
            {errors.map((e) => (
              <li key={e.path + e.message}>
                <code className="break-all">{e.path}</code>: {e.message}
              </li>
            ))}
          </ul>
        </Banner>
      )}

      <div className="flex flex-col gap-2.5">
        {pluginsQuery.isPending && <p className="text-sm text-[var(--ink-faint)]">Loading plugins…</p>}
        {pluginsQuery.isError && (
          <p className="text-sm text-[var(--fail)]">
            Couldn't load plugins.{" "}
            <button type="button" className="cursor-pointer underline" onClick={() => pluginsQuery.refetch()}>
              Retry
            </button>
          </p>
        )}
        {pluginsQuery.isSuccess && plugins.length === 0 && (
          <p className="text-sm text-[var(--ink-faint)]">No plugins found.</p>
        )}

        {plugins.map((plugin) => {
          const busy = lifecycle.isPending && lifecycle.variables?.id === plugin.id;
          const isRunning = LIVE_STATUSES.has(plugin.status);
          const hasLog = plugin.log_tail.length > 0;
          const missing = plugin.missing_credentials;
          return (
            <div key={plugin.id} className="rounded-lg border border-[var(--border)] bg-[var(--surface)]">
              <div className="grid grid-cols-[1.6fr_0.6fr_0.8fr_0.8fr_19rem] items-center gap-3.5 px-4.5 py-3.5">
                <div>
                  <div className="text-sm font-bold">{plugin.label}</div>
                  {plugin.description && <Description text={plugin.description} />}
                </div>
                <div>
                  <TierBadge tier={plugin.tier ?? "third-party"} />
                </div>
                <div className="text-xs text-[var(--ink-muted)]">
                  {KIND_LABELS[plugin.kind]}
                  {plugin.kind === "local" && plugin.enabled && (
                    <span className="block text-[var(--ink-faint)]">starts with Knotlore</span>
                  )}
                </div>
                <div>
                  <span
                    className={cn("rounded-full px-2 py-0.5 text-[11px] font-semibold", PLUGIN_STATUS_STYLES[plugin.status])}
                  >
                    {PLUGIN_STATUS_LABELS[plugin.status]}
                    {plugin.status === "crashed" && plugin.exit_code != null && ` (exit ${plugin.exit_code})`}
                  </span>
                  {hasLog && (
                    <button
                      type="button"
                      className="ml-2 cursor-pointer text-[11px] text-[var(--ink-muted)] underline"
                      onClick={() => setExpanded(expanded === plugin.id ? null : plugin.id)}
                    >
                      {expanded === plugin.id ? "hide output" : "show output"}
                    </button>
                  )}
                </div>
                <div className="flex justify-end gap-1.5">
                  {plugin.kind === "local" &&
                    (isRunning ? (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        onClick={() => lifecycle.mutate({ id: plugin.id, action: "stop" })}
                      >
                        Stop
                      </Button>
                    ) : (
                      // A disabled button takes no pointer events, so the tooltip sits on a wrapper.
                      <span title={missing.length > 0 ? `Disabled until ${missing.join(", ")} is set` : undefined}>
                        <Button
                          size="sm"
                          disabled={busy || missing.length > 0}
                          aria-describedby={missing.length > 0 ? `required-${plugin.id}` : undefined}
                          onClick={() => lifecycle.mutate({ id: plugin.id, action: "start" })}
                        >
                          Start
                        </Button>
                      </span>
                    ))}
                  {plugin.kind === "local" && (
                    <Button size="sm" variant="outline" onClick={() => setCredentialsFor(plugin)}>
                      Credentials
                    </Button>
                  )}
                  <Button size="sm" variant="outline" onClick={() => setConnectFor(plugin)}>
                    Connect
                  </Button>
                  {plugin.kind === "external" && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={async () => {
                        const ok = await confirm({
                          title: `Remove ${plugin.label}?`,
                          description: "This removes the registration only; the server itself is untouched.",
                          confirmLabel: "Remove",
                        });
                        if (ok) remove.mutate(plugin.id);
                      }}
                    >
                      Remove
                    </Button>
                  )}
                </div>
              </div>
              {missing.length > 0 && plugin.kind === "local" && (
                <div
                  id={`required-${plugin.id}`}
                  className="border-t border-[var(--border)] px-4.5 py-2 text-xs text-[var(--ink-muted)]"
                >
                  <p>Required settings before it can start (add them under Credentials):</p>
                  <ul className="mt-1 flex flex-wrap gap-1.5">
                    {missing.map((key) => (
                      <li key={key} className="rounded bg-[var(--surface-2)] px-1.5 py-0.5 font-mono text-[11px]">
                        {key}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {expanded === plugin.id && hasLog && (
                <pre className="max-h-64 overflow-auto border-t border-[var(--border)] bg-[var(--surface-2)] px-4.5 py-3 text-[11px] leading-relaxed">
                  {plugin.log_tail.join("\n")}
                </pre>
              )}
            </div>
          );
        })}
      </div>

      {credentialsFor && (
        <CredentialsDialog plugin={credentialsFor} onClose={() => setCredentialsFor(null)} onSaved={refresh} />
      )}
      {connectFor && <ConnectDialog plugin={connectFor} onClose={() => setConnectFor(null)} />}
      {registering && <RegisterDialog onClose={() => setRegistering(false)} onSaved={refresh} />}
    </div>
  );
}

function Description({ text }: { text: string }) {
  const [open, setOpen] = React.useState(false);
  const { summary, details } = pluginDescription(text);
  return (
    <div className="mt-0.5 text-xs text-[var(--ink-muted)]">
      {summary}
      {open && ` ${details}`}
      {details && (
        <button
          type="button"
          aria-expanded={open}
          className="ml-1.5 cursor-pointer underline"
          onClick={() => setOpen((o) => !o)}
        >
          {open ? "Less" : "More"}
        </button>
      )}
    </div>
  );
}

function Banner({ tone, children }: { tone: "warn" | "fail"; children: React.ReactNode }) {
  return (
    <div
      role="status"
      className={cn(
        "mb-3 rounded-lg px-4 py-3 text-xs",
        tone === "warn" ? "bg-[var(--warn-soft)] text-[var(--warn)]" : "bg-[var(--fail-soft)] text-[var(--fail)]",
      )}
    >
      {children}
    </div>
  );
}

function TierBadge({ tier }: { tier: keyof typeof TIER_LABELS }) {
  return (
    <span
      title={TIER_HINTS[tier]}
      className={cn(
        "rounded-full border px-2 py-0.5 text-[11px] font-semibold",
        tier === "core" && "border-[var(--accent)] text-[var(--accent-ink)]",
        tier === "maintained" && "border-[var(--ok)] text-[var(--ok)]",
        (tier === "example" || tier === "third-party") && "border-[var(--border)] text-[var(--ink-muted)]",
      )}
    >
      {TIER_LABELS[tier]}
    </span>
  );
}

function CredentialsDialog({
  plugin,
  onClose,
  onSaved,
}: {
  plugin: Plugin;
  onClose: () => void;
  onSaved: () => void;
}) {
  const detailQuery = useQuery({ queryKey: ["plugin", plugin.id], queryFn: () => getPlugin(plugin.id) });
  const [values, setValues] = React.useState<Record<string, string>>({});
  const [loadedFor, setLoadedFor] = React.useState<PluginDetail | null>(null);

  // Seed the form once from the stored non-secret values; secrets start empty.
  if (detailQuery.data && loadedFor !== detailQuery.data) {
    setLoadedFor(detailQuery.data);
    setValues(Object.fromEntries(detailQuery.data.credentials.map((c) => [c.key, c.secret ? "" : (c.value ?? "")])));
  }

  const save = useMutation({
    mutationFn: () => putPluginCredentials(plugin.id, values),
    onSuccess: () => {
      toast({
        title: "Credentials saved",
        description: LIVE_STATUSES.has(plugin.status) ? "Restart the plugin to apply them." : undefined,
      });
      onSaved();
      onClose();
    },
    onError: (error) => toast({ variant: "destructive", title: "Couldn't save", description: errorMessage(error) }),
  });

  const fields = detailQuery.data?.credentials ?? [];
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{plugin.label} credentials</DialogTitle>
          <DialogDescription>
            Stored in this plugin's own env file on the server, never in the repository. Secrets are never shown
            again; leave one empty to keep its current value.
          </DialogDescription>
        </DialogHeader>
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          {detailQuery.isPending && <p className="text-sm text-[var(--ink-faint)]">Loading…</p>}
          {detailQuery.isSuccess && fields.length === 0 && (
            <p className="text-sm text-[var(--ink-faint)]">This plugin takes no credentials.</p>
          )}
          {fields.map((field) => (
            <div key={field.key} className="flex flex-col gap-1">
              <Label htmlFor={`cred-${field.key}`}>
                {field.label}
                {field.required && <span className="text-[var(--fail)]"> *</span>}
                <span className="ml-2 font-mono text-[10px] font-normal text-[var(--ink-faint)]">{field.key}</span>
              </Label>
              <Input
                id={`cred-${field.key}`}
                type={field.secret ? "password" : "text"}
                autoComplete={field.secret ? "new-password" : "off"}
                placeholder={field.secret && field.is_set ? "•••••• (set — leave empty to keep)" : field.placeholder}
                value={values[field.key] ?? ""}
                onChange={(e) => setValues((v) => ({ ...v, [field.key]: e.target.value }))}
              />
            </div>
          ))}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={!detailQuery.isSuccess || save.isPending}>
              Save
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function CopyBlock({ label, text }: { label: string; text: string }) {
  const [copied, setCopied] = React.useState(false);
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold text-[var(--ink-muted)]">{label}</span>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={async () => {
            await navigator.clipboard.writeText(text);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          }}
        >
          {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
          {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <pre className="overflow-x-auto rounded-md bg-[var(--surface-2)] px-3 py-2 text-[11px]">{text}</pre>
    </div>
  );
}

function ConnectDialog({ plugin, onClose }: { plugin: Plugin; onClose: () => void }) {
  const url = connectionUrl(plugin);
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Connect an AI assistant to {plugin.label}</DialogTitle>
          <DialogDescription>
            Streamable HTTP, no authentication: use it only on a trusted network.
            {plugin.kind !== "external" && " The address uses the host name you opened Knotlore with."}
          </DialogDescription>
        </DialogHeader>
        {url ? (
          <div className="flex flex-col gap-3">
            <CopyBlock label="URL" text={url} />
            <CopyBlock label="Claude Code" text={claudeAddCommand(plugin.id, url)} />
            <CopyBlock label="MCP client config (JSON)" text={mcpJsonSnippet(plugin.id, url)} />
          </div>
        ) : (
          <p className="text-sm text-[var(--ink-faint)]">This plugin has no connection address.</p>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function RegisterDialog({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = React.useState({ id: "", label: "", url: "", description: "", health_url: "" });
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  const save = useMutation({
    mutationFn: () =>
      registerPlugin({
        id: form.id.trim(),
        label: form.label.trim(),
        url: form.url.trim(),
        description: form.description.trim(),
        health_url: form.health_url.trim() || null,
      }),
    onSuccess: () => {
      toast({ title: "Server registered" });
      onSaved();
      onClose();
    },
    onError: (error) => toast({ variant: "destructive", title: "Couldn't register", description: errorMessage(error) }),
  });

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Register an external MCP server</DialogTitle>
          <DialogDescription>
            A third-party server that runs elsewhere and speaks Streamable HTTP. Knotlore only checks that it answers
            and shows how to connect to it.
          </DialogDescription>
        </DialogHeader>
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field id="reg-id" label="ID" hint="lowercase letters, digits and dashes">
            <Input id="reg-id" required pattern="[a-z][a-z0-9\-]*" value={form.id} onChange={set("id")} />
          </Field>
          <Field id="reg-label" label="Name">
            <Input id="reg-label" required value={form.label} onChange={set("label")} />
          </Field>
          <Field id="reg-url" label="MCP URL">
            <Input
              id="reg-url"
              required
              type="url"
              placeholder="https://mcp.example.test/mcp"
              value={form.url}
              onChange={set("url")}
            />
          </Field>
          <Field id="reg-description" label="Description">
            <Input id="reg-description" value={form.description} onChange={set("description")} />
          </Field>
          <Field id="reg-health" label="Health URL" hint="optional; answers 2xx when healthy">
            <Input id="reg-health" type="url" value={form.health_url} onChange={set("health_url")} />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={save.isPending}>
              Register
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function Field({ id, label, hint, children }: { id: string; label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <Label htmlFor={id}>
        {label}
        {hint && <span className="ml-2 text-[10px] font-normal text-[var(--ink-faint)]">{hint}</span>}
      </Label>
      {children}
    </div>
  );
}
