import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, take } from "../../api/client";
import { messageOf } from "../../api/errors";
import { useChange } from "../../data/change";
import { Button } from "../../ui/Button";
import { Select } from "../../ui/Field";
import { Loading } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { NotSavedNote } from "../../ui/NotSavedNote";
import { duelEngineQuery, type DuelEngineAction, type EngineVersion } from "./data";

const DAYS = [
  { value: 0, label: "Off: updates only by hand" },
  { value: 7, label: "Every week" },
  { value: 30, label: "Every month" },
] as const;
const ACTIONS: { action: DuelEngineAction; label: string; main?: boolean }[] = [
  { action: "install", label: "Install the tested versions", main: true },
  { action: "update", label: "Update to the newest (checked first)" },
  { action: "verify", label: "Check" },
  { action: "rollback", label: "Go back to the previous version" },
];
const short = (version: EngineVersion) => (version.commit ? `${version.commit.slice(0, 10)}${version.date ? ` (${version.date.slice(0, 10)})` : ""}` : "-");
const DONE: Record<DuelEngineAction, string> = { install: "Installing", update: "Updating", verify: "Checking", rollback: "Going back" };

/** The rules engine for duels (docs/DuelEngine.md): what is installed, installing, updating, and going back. */
export function DuelEngine() {
  const client = useQueryClient();
  const { data, error, refetch } = useQuery(duelEngineQuery);
  const [problem, setProblem] = useState<string>();
  const change = useChange({
    send: (body: { auto_update_days: 0 | 7 | 30 }, once) => take(api.PATCH("/api/v1/settings/duel-engine", { body, headers: once })),
    refreshes: ["settings"],
    apply: (cache, saved) => cache.setQueryData(duelEngineQuery.queryKey, saved),
  });
  if (!data) return error ? <Note kind="bad" action={<Button small onClick={() => void refetch()}>Try again</Button>}>{messageOf(error)}</Note> : <Loading lines={4} label="Loading the duel engine" />;
  const start = (action: DuelEngineAction) => {
    setProblem(undefined);
    take(api.POST("/api/v1/settings/duel-engine/{action}", { params: { path: { action } } }))
      .then((saved) => client.setQueryData(duelEngineQuery.queryKey, saved), (failed: unknown) => setProblem(messageOf(failed)));
  };
  const last = data.last_action;
  return (
    <>
      <p className="settings-text">
        Engine duels use the Project Ignis engine (ygopro-core), its card scripts and card database in a separate duel service.
        Running duels keep the version they started with. An update is checked with a test duel before it is used, and the
        previous version stays for going back. Installing builds the engine and takes a few minutes; it needs git, meson,
        ninja and a C++ compiler on the server.
      </p>
      {!data.installed && <Note kind="warn">The duel engine is not installed.</Note>}
      <dl className="settings-facts" aria-label="What is installed">
        <dt>Engine</dt><dd>{short(data.engine)}{data.engine_api ? `, interface ${data.engine_api}` : ""}</dd>
        <dt>Card scripts</dt><dd>{short(data.scripts)}</dd>
        <dt>Card database</dt><dd>{short(data.database)}{data.database_files.length > 0 ? `: ${data.database_files.join(", ")}` : ""}</dd>
        <dt>Cards</dt><dd>{data.cards ?? "-"}{data.playable !== null && data.playable !== undefined ? `, ${data.playable} playable, ${data.missing_scripts ?? 0} without a script` : ""}</dd>
        <dt>Compatibility check</dt><dd>{data.installed ? (data.compatible ? "passed" : "failed") : "-"}</dd>
        <dt>Last update</dt><dd>{data.last_update ? new Date(data.last_update).toLocaleString("en-GB") : "-"}</dd>
        <dt>Versions to go back to</dt><dd>{data.previous}</dd>
        <dt>Duels running</dt><dd>{data.active_duels}</dd>
      </dl>
      {data.last_error && <Note kind="bad">Last error: {data.last_error}</Note>}
      {data.script_warnings.map((warning) => <Note key={warning} kind="warn">{warning}</Note>)}
      {data.running ? (
        <section aria-label="Running now" className="settings-engine-run">
          <p role="status">{DONE[data.running as DuelEngineAction] ?? data.running} …</p>
          <pre className="settings-engine-output">{data.output.join("\n")}</pre>
        </section>
      ) : last && (
        <Note kind={last.ok ? "good" : "bad"}>{DONE[last.action as DuelEngineAction] ?? last.action}: {last.ok ? "done" : `failed${last.error ? `: ${last.error}` : ""}`}</Note>
      )}
      {problem && <Note kind="bad">{problem}</Note>}
      <div className="settings-engine-actions">
        {ACTIONS.map(({ action, label, main }) => (
          <Button key={action} look={main && !data.installed ? "main" : undefined} disabled={Boolean(data.running) || (action !== "install" && !data.installed)} onClick={() => start(action)}>{label}</Button>
        ))}
      </div>
      <Select label="Automatic updates" value={String(data.auto_update_days)} onChange={({ target }) => change.run({ auto_update_days: Number(target.value) as 0 | 7 | 30 })}>
        {DAYS.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
      </Select>
      <NotSavedNote change={change} />
      <p className="settings-text">From a shell: <code>python -m duel_service.resources install</code>. Source code and licences: <a href="/duel/licenses">/duel/licenses</a>.</p>
    </>
  );
}
