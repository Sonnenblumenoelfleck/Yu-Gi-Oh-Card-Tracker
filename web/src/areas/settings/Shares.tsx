import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, take } from "../../api/client";
import { messageOf } from "../../api/errors";
import { deckNamesQuery } from "../../data/deckNames";
import { collectionsQuery } from "../../data/openCollection";
import { myShares, sharedWithMe } from "../../data/social";
import { Button } from "../../ui/Button";
import { Select, Switch, TextField } from "../../ui/Field";
import { List, Row } from "../../ui/Row";
import { say } from "../../ui/say";
import { dayWords } from "./data";

const strip = (file: string) => file.replace(/\.(ydk|json)$/, "");
const load = (id: string) => take(api.GET("/api/v1/social/shared-with-me/{share_id}", { params: { path: { share_id: id } } }));

/** Sharing (fork, docs/Social.md): own decks and collections, read-only, with friends or named accounts; and what others share. */
export function Shares() {
  return (
    <>
      <NewShare />
      <MyShares />
      <WithMe />
    </>
  );
}

function NewShare() {
  const client = useQueryClient();
  const { data: decks } = useQuery(deckNamesQuery);
  const { data: collections } = useQuery(collectionsQuery);
  const [what, setWhat] = useState("");
  const [names, setNames] = useState("");
  const [friends, setFriends] = useState(true);
  const [prices, setPrices] = useState(false);
  const [storage, setStorage] = useState(false);
  const [busy, setBusy] = useState(false);
  const [kind, target] = what ? (what.split(":", 2) as ["deck" | "collection", string]) : [undefined, ""];
  const send = async () => {
    if (!kind) return;
    setBusy(true);
    try {
      const usernames = names.split(",").map((one) => one.trim()).filter(Boolean);
      const extras = kind === "collection" ? [...(prices ? ["prices" as const] : []), ...(storage ? ["storage" as const] : [])] : [];
      await take(api.POST("/api/v1/social/shares", { body: { kind, target, usernames, friends, extras } }));
      say("Shared");
      setWhat("");
      setNames("");
      await client.invalidateQueries({ queryKey: ["settings", "social"] });
    } catch (failed) {
      say(messageOf(failed), { bad: true });
    } finally {
      setBusy(false);
    }
  };
  return (
    <section aria-label="Share" className="settings-users-new">
      <h3>Share</h3>
      <p className="settings-text">Others see what you share, read-only, until you take it back. A collection shows cards and counts; prices paid and storage places only if you tick them.</p>
      <Select label="What to share" value={what} onChange={({ target: field }) => setWhat(field.value)}>
        <option value="">Choose a deck or a collection</option>
        {(decks ?? []).map((one) => <option key={one.id} value={`deck:${one.folder ?? "main"}/${one.id.split("/").pop()}`}>Deck {one.name}</option>)}
        {(collections ?? []).map((file) => <option key={file} value={`collection:${file}`}>Collection {strip(file)}</option>)}
      </Select>
      <Switch label="With all my friends" checked={friends} onChange={({ target: field }) => setFriends(field.checked)} />
      <TextField label="With these accounts (user names, separated by commas)" autoComplete="off" value={names} onChange={({ target: field }) => setNames(field.value)} />
      {kind === "collection" && (
        <>
          <Switch label="Also the prices I paid" checked={prices} onChange={({ target: field }) => setPrices(field.checked)} />
          <Switch label="Also where the cards are stored" checked={storage} onChange={({ target: field }) => setStorage(field.checked)} />
        </>
      )}
      <div><Button look="main" disabled={busy || !kind || (!friends && !names.trim())} busy={busy} onClick={() => void send()}>Share</Button></div>
    </section>
  );
}

function MyShares() {
  const client = useQueryClient();
  const { data } = useQuery(myShares);
  if (!data || data.length === 0) return null;
  const revoke = async (id: string) => {
    try {
      await take(api.DELETE("/api/v1/social/shares/{share_id}", { params: { path: { share_id: id } } }));
      say("Taken back");
      await client.invalidateQueries({ queryKey: ["settings", "social"] });
    } catch (failed) {
      say(messageOf(failed), { bad: true });
    }
  };
  return (
    <List label="What you share">
      {data.map((one) => (
        <Row key={one.id} title={`${one.kind === "deck" ? "Deck" : "Collection"} ${strip(one.target.split("/").pop() ?? one.target)}`}
          detail={[one.friends ? "all friends" : "", ...one.users.map((user) => user.display_name || user.username || ""), ...one.extras.map((e) => e === "prices" ? "with prices" : "with storage")].filter(Boolean).join(" · ")}
          actions={<Button small onClick={() => void revoke(one.id)}>Take back</Button>} />
      ))}
    </List>
  );
}

function WithMe() {
  const client = useQueryClient();
  const { data } = useQuery(sharedWithMe);
  const [open, setOpen] = useState<string>();
  const [view, setView] = useState<Awaited<ReturnType<typeof load>>>();
  const [summary, setSummary] = useState<string>();
  if (!data || data.length === 0) return null;
  const show = async (id: string) => {
    try {
      setOpen(id);
      setSummary(undefined);
      setView(await load(id));
    } catch (failed) {
      say(messageOf(failed), { bad: true });
    }
  };
  const compare = async () => {
    if (!view?.deck) return;
    // Counted in your collections and priced with your own pricing (Settings → Prices).
    const found = await take(api.POST("/api/v1/decks/summary", { body: { ...view.deck, collection: "*" } }));
    const copies = found.missing.reduce((sum, one) => sum + one.quantity, 0);
    const cost = found.missing_cost?.amount ? `, about ${found.missing_cost.general ? "from " : ""}€${found.missing_cost.amount}${found.missing_cost.unpriced ? ` and ${found.missing_cost.unpriced} without a price` : ""}` : "";
    setSummary(copies ? `You miss ${copies} copies of it${cost}.` : "You have every card of it.");
  };
  const copy = async () => {
    if (!view?.deck) return;
    try {
      await take(api.POST("/api/v1/decks", { body: { name: `${view.name} from ${view.owner.username ?? "a friend"}`, folder: "main", ...view.deck } }));
      say("Copied into your decks");
      await client.invalidateQueries({ queryKey: ["decks"] });
    } catch (failed) {
      say(messageOf(failed), { bad: true });
    }
  };
  return (
    <section aria-label="Shared with you" className="settings-users-new">
      <h3>Shared with you</h3>
      <List label="Shared with you">
        {data.map((one) => (
          <Row key={one.id} title={`${one.kind === "deck" ? "Deck" : "Collection"} ${one.name}`} detail={`from ${one.owner.display_name || one.owner.username} · ${dayWords(one.at)}`}
            actions={<Button small onClick={() => void show(one.id)}>{open === one.id ? "Shown below" : "Look at it"}</Button>} />
        ))}
      </List>
      {view && open === view.id && view.deck && (
        <div className="settings-engine-actions">
          <span className="settings-text">{view.deck.main.length} main, {view.deck.extra.length} extra, {view.deck.side.length} side</span>
          <Button small onClick={() => void compare()}>Compare with my collection</Button>
          <Button small onClick={() => void copy()}>Copy into my decks</Button>
          {summary && <span className="settings-text">{summary}</span>}
        </div>
      )}
      {view && open === view.id && view.collection && (
        <p className="settings-text">{view.collection.copies.toLocaleString("en-US")} copies in {view.collection.rows.length.toLocaleString("en-US")} stacks.</p>
      )}
    </section>
  );
}
