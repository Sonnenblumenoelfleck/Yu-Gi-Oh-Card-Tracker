import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, take } from "../../api/client";
import type { components } from "../../api/schema";
import { messageOf } from "../../api/errors";
import { money } from "../../data/money";
import { collectionsQuery } from "../../data/openCollection";
import { useSession } from "../../data/session";
import { friendsQuery, myOffersQuery, proposalsQuery } from "../../data/social";
import { Button } from "../../ui/Button";
import { Select, TextField } from "../../ui/Field";
import { List, Row } from "../../ui/Row";
import { say } from "../../ui/say";

type Item = components["schemas"]["TradeItem"];
type Offer = components["schemas"]["TradeOffer"];
const strip = (file: string) => file.replace(/\.json$/, "");
const label = (one: Pick<Item, "set_code" | "rarity" | "language" | "condition" | "first_edition">) =>
  `${one.set_code} · ${one.rarity} · ${one.language} · ${one.condition}${one.first_edition ? " · 1st Edition" : ""}`;

const keep = (all: Offer[]) => all.map(({ id: _id, ...item }) => item);
const picks = (chosen: Record<string, number>) => Object.entries(chosen).filter(([, n]) => n > 0).map(([offer, quantity]) => ({ offer, quantity }));
const words = (items: { quantity: number; card_id: number }[]) => items.map((one) => `${one.quantity}× card ${one.card_id}`).join(", ") || "nothing";

/** Trading cards with friends (fork, docs/Social.md): an inventory feature; both confirm before anything changes. */
export function Trading() {
  return (
    <section aria-label="Trading" className="settings-users-new">
      <h3>Trading</h3>
      <p className="settings-text">Mark copies for trade; friends see them and propose a trade. Nothing changes until both of you said yes; each side can be undone.</p>
      <MyOffers />
      <FriendsOffers />
      <Proposals />
    </section>
  );
}

function MyOffers() {
  const client = useQueryClient();
  const { data: offers } = useQuery(myOffersQuery);
  const { data: files } = useQuery(collectionsQuery);
  const [file, setFile] = useState("");
  const [stack, setStack] = useState("");
  const [count, setCount] = useState("1");
  const { data: collection } = useQuery({
    queryKey: ["collections", "trade", file],
    enabled: file !== "",
    queryFn: ({ signal }) => take(api.GET("/api/v1/collections/{filename}", { params: { path: { filename: file } }, signal })),
  });
  const stacks = (collection?.cards ?? []).flatMap((card) => card.variants.flatMap((variant) => variant.entries.map((entry) => ({
    collection: file, card_id: card.card_id, set_code: variant.set_code, rarity: variant.rarity, image_id: variant.image_id ?? null,
    variant_id: variant.variant_id ?? null, language: entry.language, condition: entry.condition, first_edition: entry.first_edition, quantity: entry.quantity,
  }))));
  const save = async (next: Item[]) => {
    try {
      await take(api.PUT("/api/v1/social/trades/offers", { body: { offers: next } }));
      say("Saved");
      await client.invalidateQueries({ queryKey: ["settings", "social"] });
    } catch (failed) {
      say(messageOf(failed), { bad: true });
    }
  };
  const chosen = stack === "" ? undefined : stacks[Number(stack)];
  return (
    <>
      <List label="Your copies for trade">
        {(offers ?? []).length === 0 && <Row title="Nothing for trade yet" />}
        {(offers ?? []).map((one) => (
          <Row key={one.id} title={`${one.quantity}× card ${one.card_id}`} detail={`${label(one)} · in ${strip(one.collection ?? "")}`}
            actions={<Button small onClick={() => void save(keep((offers ?? []).filter((other) => other.id !== one.id)))}>Not for trade</Button>} />
        ))}
      </List>
      <div className="settings-engine-actions">
        <Select label="From the collection" value={file} onChange={({ target }) => { setFile(target.value); setStack(""); }}>
          <option value="">Choose a collection</option>
          {(files ?? []).map((one) => <option key={one} value={one}>{strip(one)}</option>)}
        </Select>
        {file && (
          <Select label="Copies" value={stack} onChange={({ target }) => setStack(target.value)}>
            <option value="">Choose copies</option>
            {stacks.map((one, index) => <option key={index} value={index}>{`${one.quantity}× card ${one.card_id} · ${label(one)}`}</option>)}
          </Select>
        )}
        {chosen && <TextField label="How many for trade" type="number" min={1} max={chosen.quantity} value={count} onChange={({ target }) => setCount(target.value)} />}
        <Button disabled={!chosen || Number(count) < 1 || Number(count) > (chosen?.quantity ?? 0)}
          onClick={() => chosen && void save([...keep(offers ?? []), { ...chosen, quantity: Number(count) }]).then(() => setStack(""))}>Offer for trade</Button>
      </div>
    </>
  );
}

function FriendsOffers() {
  const client = useQueryClient();
  const { data: social } = useQuery(friendsQuery);
  const { data: mine } = useQuery(myOffersQuery);
  const { data: files } = useQuery(collectionsQuery);
  const [friend, setFriend] = useState("");
  const [take_, setTake] = useState<Record<string, number>>({});
  const [give, setGive] = useState<Record<string, number>>({});
  const [into, setInto] = useState("");
  const { data: theirs } = useQuery({
    queryKey: ["settings", "social", "trade-offers", friend],
    enabled: friend !== "",
    queryFn: ({ signal }) => take(api.GET("/api/v1/social/trades/friends/{friend_id}", { params: { path: { friend_id: friend } }, signal })),
  });
  if (!social || social.friends.length === 0) return null;
  const propose = async () => {
    try {
      await take(api.POST("/api/v1/social/trades/proposals", { body: { to: friend, give: picks(give), take: picks(take_), collection: into } }));
      say("Proposed");
      setTake({});
      setGive({});
      await client.invalidateQueries({ queryKey: ["settings", "social"] });
    } catch (failed) {
      say(messageOf(failed), { bad: true });
    }
  };
  return (
    <>
      <Select label="A friend's copies for trade" value={friend} onChange={({ target }) => setFriend(target.value)}>
        <option value="">Choose a friend</option>
        {social.friends.map((one) => <option key={one.id} value={one.id}>{one.display_name || one.username}</option>)}
      </Select>
      {friend && theirs && (
        <>
          <List label="They offer">
            {theirs.length === 0 && <Row title="Nothing for trade" />}
            {theirs.map((one) => (
              <Row key={one.id} title={`${one.quantity}× card ${one.card_id}${one.wanted ? " · your decks miss it" : ""}`}
                detail={`${label(one)}${one.value === null || one.value === undefined ? "" : ` · about ${money(one.value)} each`}`}
                actions={<TextField label={`Take of card ${one.card_id}`} type="number" min={0} max={one.quantity} value={String(take_[one.id] ?? 0)}
                  onChange={({ target }) => setTake({ ...take_, [one.id]: Number(target.value) })} />} />
            ))}
          </List>
          <List label="You give">
            {(mine ?? []).map((one) => (
              <Row key={one.id} title={`${one.quantity}× card ${one.card_id}`} detail={label(one)}
                actions={<TextField label={`Give of card ${one.card_id}`} type="number" min={0} max={one.quantity} value={String(give[one.id] ?? 0)}
                  onChange={({ target }) => setGive({ ...give, [one.id]: Number(target.value) })} />} />
            ))}
          </List>
          <div className="settings-engine-actions">
            <Select label="Received cards go to" value={into} onChange={({ target }) => setInto(target.value)}>
              <option value="">Choose a collection</option>
              {(files ?? []).map((one) => <option key={one} value={one}>{strip(one)}</option>)}
            </Select>
            <Button look="main" disabled={!into || (picks(give).length === 0 && picks(take_).length === 0)} onClick={() => void propose()}>Propose the trade</Button>
          </div>
        </>
      )}
    </>
  );
}

const STATES: Record<string, string> = { open: "waiting for an answer", executing: "running", done: "done", failed: "could not be done", declined: "declined", cancelled: "cancelled" };

function Proposals() {
  const client = useQueryClient();
  const { data } = useQuery(proposalsQuery);
  const { data: files } = useQuery(collectionsQuery);
  const me = useSession().data?.user_id;
  const [into, setInto] = useState("");
  if (!data || data.length === 0) return null;
  const act = async (work: () => Promise<unknown>, done: string) => {
    try {
      await work();
      say(done);
      await client.invalidateQueries({ queryKey: ["settings", "social"] });
      await client.invalidateQueries({ queryKey: ["collections"] });
    } catch (failed) {
      say(messageOf(failed), { bad: true });
    }
  };
  return (
    <>
      <List label="Trade proposals">
        {data.map((one) => {
          const incoming = one.to.id === me;
          return (
            <Row key={one.id} title={`${incoming ? `From ${one.from.display_name || one.from.username}` : `To ${one.to.display_name || one.to.username}`}: you give ${words(one.you_give)}, you get ${words(one.you_get)}`}
              detail={`${STATES[one.state] ?? one.state}${one.problem ? ` · ${one.problem}` : ""}`}
              actions={one.state === "open" ? (
                <span className="settings-engine-actions">
                  {incoming ? (
                    <>
                      <Select label="Received cards go to" value={into} onChange={({ target }) => setInto(target.value)}>
                        <option value="">Choose a collection</option>
                        {(files ?? []).map((file) => <option key={file} value={file}>{strip(file)}</option>)}
                      </Select>
                      <Button small look="main" disabled={!into} onClick={() => void act(() => take(api.POST("/api/v1/social/trades/proposals/{proposal_id}/accept", { params: { path: { proposal_id: one.id } }, body: { collection: into } })), "Traded")}>Accept</Button>
                      <Button small onClick={() => void act(() => take(api.POST("/api/v1/social/trades/proposals/{proposal_id}/decline", { params: { path: { proposal_id: one.id } } })), "Declined")}>Decline</Button>
                    </>
                  ) : <Button small onClick={() => void act(() => take(api.DELETE("/api/v1/social/trades/proposals/{proposal_id}", { params: { path: { proposal_id: one.id } } })), "Cancelled")}>Cancel</Button>}
                </span>
              ) : undefined} />
          );
        })}
      </List>
    </>
  );
}
