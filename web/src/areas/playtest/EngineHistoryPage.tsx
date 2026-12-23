import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { messageOf } from "../../api/errors";
import { Button, ButtonLink } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { LoadingRows } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { Empty, Page } from "../../ui/Page";
import { checkReplay, duration, historyQuery } from "./engine";

/** Finished engine duels. Each is kept with its seed, both decks, every decision and the exact engine, so it can be run again. */
export function Component() {
  const { data: duels, error } = useQuery(historyQuery);
  const [checked, setChecked] = useState<Record<string, string>>({});
  const replay = (id: string) => {
    setChecked((before) => ({ ...before, [id]: "Running it again …" }));
    checkReplay(id).then((out) => setChecked((before) => ({
      ...before,
      [id]: !out.ok ? out.reason ?? "No replay." : `${out.matches ? "Ends the same" : "Does NOT end the same"}: ${out.applied} decisions, ${out.turns} turns, ${out.ending}.`,
    })), (problem: unknown) => setChecked((before) => ({ ...before, [id]: messageOf(problem) })));
  };
  return (
    <Page title="Duel history" actions={<ButtonLink to="/playtest/engine"><Icon name="back" />Engine duel</ButtonLink>}>
      {!duels ? (error ? <Note kind="bad">{messageOf(error)}</Note> : <LoadingRows label="Loading the duels" />)
        : duels.length === 0 ? <Empty icon="history" title="No duels yet">Finished engine duels are listed here.</Empty> : (
          <div className="playtest-engine-scroll">
            <table className="playtest-engine-table">
              <thead><tr><th scope="col">When</th><th scope="col">Mode</th><th scope="col">Format</th><th scope="col">Players and decks</th><th scope="col">Winner</th><th scope="col">Turns</th><th scope="col">Length</th><th scope="col">Engine / scripts / cards</th><th scope="col"><span className="sr">Replay</span></th></tr></thead>
              <tbody>
                {duels.map((duel) => (
                  <tr key={duel.id}>
                    <td>{new Date(((duel.ended ?? duel.started) ?? 0) * 1000).toLocaleString("en-GB")}</td>
                    <td>{duel.mode}</td><td>{duel.format}</td>
                    <td>{(duel.participants ?? []).map((one) => `${one.name} (${one.deck ?? "?"})`).join(" vs ")}</td>
                    <td>{duel.winner ?? "-"}{duel.reason ? `, ${duel.reason}` : ""}</td><td>{duel.turns ?? "-"}</td><td>{duration(duel.duration_s)}</td>
                    <td>{[duel.engine_version, duel.scripts_version, duel.database_version].map((one) => (one ?? "").slice(0, 8)).join(" / ")}</td>
                    <td>{checked[duel.id] ? <small>{checked[duel.id]}</small> : <Button small onClick={() => replay(duel.id)}>Run again</Button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      <p className="playtest-engine-small">Replays are kept on this server only.</p>
    </Page>
  );
}
