import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, take } from "../../api/client";
import { messageOf } from "../../api/errors";
import { friendsQuery, notificationsQuery } from "../../data/social";
import { Button } from "../../ui/Button";
import { Select, TextField } from "../../ui/Field";
import { LoadingRows } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { List, Row } from "../../ui/Row";
import { say } from "../../ui/say";
import { dayWords } from "./data";
import { Shares } from "./Shares";
import { Trading } from "./Trading";

type Someone = { id: string; username?: string | null; display_name?: string | null };
const nameOf = (one: Someone) => one.display_name || one.username || "an account";

/** Friends of this account (fork, docs/Social.md): requests by exact user name, blocking, who may ask, notifications. */
export function Friends() {
  const client = useQueryClient();
  const { data, error } = useQuery(friendsQuery);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const act = async (work: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      const answer = (await work()) as { message?: string } | undefined;
      say(answer?.message ?? done ?? "Done");
      await client.invalidateQueries({ queryKey: ["settings", "social"] });
    } catch (failed) {
      say(messageOf(failed), { bad: true });
    } finally {
      setBusy(false);
    }
  };
  if (!data) return error ? <Note kind="bad">{messageOf(error)}</Note> : <LoadingRows label="Loading your friends" count={3} />;
  return (
    <>
      <p className="settings-text">Friends see only what you share with them. Nobody can look accounts up; a request needs the exact user name.</p>
      <div className="settings-engine-actions">
        <TextField label="User name of a friend" autoComplete="off" value={name} onChange={({ target }) => setName(target.value)} />
        <Button look="main" disabled={busy || !name.trim()} onClick={() => void act(() => take(api.POST("/api/v1/social/friend-requests", { body: { username: name.trim() } }))).then(() => setName(""))}>Send a request</Button>
      </div>
      {data.incoming.length > 0 && (
        <List label="Requests to you">
          {data.incoming.map((one) => (
            <Row key={one.id} title={nameOf(one.from)} detail={`asked ${dayWords(one.at)}`}
              actions={<span className="settings-engine-actions">
                <Button small look="main" disabled={busy} onClick={() => void act(() => take(api.POST("/api/v1/social/friend-requests/{request_id}/accept", { params: { path: { request_id: one.id } } })), `${nameOf(one.from)} is your friend now`)}>Accept</Button>
                <Button small disabled={busy} onClick={() => void act(() => take(api.POST("/api/v1/social/friend-requests/{request_id}/decline", { params: { path: { request_id: one.id } } })), "Declined")}>Decline</Button>
              </span>} />
          ))}
        </List>
      )}
      <List label="Your friends">
        {data.friends.length === 0 && <Row title="No friends yet" />}
        {data.friends.map((one) => (
          <Row key={one.id} title={nameOf(one)} detail={[one.display_name ? one.username : "", `since ${dayWords(one.since)}`].filter(Boolean).join(" · ")}
            actions={<Button small disabled={busy} onClick={() => void act(() => take(api.DELETE("/api/v1/social/friends/{friend_id}", { params: { path: { friend_id: one.id } } })), "Removed")}>Remove</Button>} />
        ))}
      </List>
      {data.outgoing.length > 0 && (
        <List label="Your requests">
          {data.outgoing.map((one) => (
            <Row key={one.id} title={nameOf(one.to)} detail={`sent ${dayWords(one.at)}`}
              actions={<Button small disabled={busy} onClick={() => void act(() => take(api.DELETE("/api/v1/social/friend-requests/{request_id}", { params: { path: { request_id: one.id } } })), "Withdrawn")}>Withdraw</Button>} />
          ))}
        </List>
      )}
      <Select label="Friend requests from" value={data.privacy.requests} disabled={busy}
        onChange={({ target }) => void act(() => take(api.PUT("/api/v1/social/privacy", { body: { requests: target.value as "everybody" | "nobody" } })), "Saved")}>
        <option value="everybody">Everybody who knows your user name</option>
        <option value="nobody">Nobody</option>
      </Select>
      <Shares />
      <Trading />
      <Blocking busy={busy} blocked={data.blocked} act={act} />
      <Notifications />
    </>
  );
}

function Blocking({ busy, blocked, act }: { busy: boolean; blocked: (Someone & { since: string })[]; act: (work: () => Promise<unknown>, done?: string) => Promise<void> }) {
  const [name, setName] = useState("");
  return (
    <section aria-label="Blocked accounts" className="settings-users-new">
      <h3>Blocked accounts</h3>
      <p className="settings-text">A blocked account can send you nothing and sees nothing of yours; your friendship and shares end.</p>
      <div className="settings-engine-actions">
        <TextField label="User name to block" autoComplete="off" value={name} onChange={({ target }) => setName(target.value)} />
        <Button look="danger" disabled={busy || !name.trim()} onClick={() => void act(() => take(api.POST("/api/v1/social/blocks", { body: { username: name.trim() } })), "Blocked").then(() => setName(""))}>Block</Button>
      </div>
      {blocked.length > 0 && (
        <List label="Blocked">
          {blocked.map((one) => (
            <Row key={one.id} title={nameOf(one)} detail={`since ${dayWords(one.since)}`}
              actions={<Button small disabled={busy} onClick={() => void act(() => take(api.DELETE("/api/v1/social/blocks/{user_id}", { params: { path: { user_id: one.id } } })), "Unblocked")}>Unblock</Button>} />
          ))}
        </List>
      )}
    </section>
  );
}

const WORDS: Record<string, string> = {
  friend_request: "sent you a friend request",
  friend_accepted: "is your friend now",
  duel_invitation: "invites you to a duel",
  shared: "shared something with you",
  trade_proposal: "proposes a trade",
  trade_done: "traded with you",
  trade_failed: "could not trade with you",
  trade_declined: "declined your trade",
  trade_cancelled: "cancelled a trade",
};

function Notifications() {
  const client = useQueryClient();
  const { data } = useQuery(notificationsQuery);
  if (!data || data.length === 0) return null;
  const unread = data.filter((one) => !one.read).length;
  const read = async () => {
    await take(api.POST("/api/v1/social/notifications/read", { body: {} }));
    await client.invalidateQueries({ queryKey: notificationsQuery.queryKey });
  };
  return (
    <section aria-label="Notifications" className="settings-users-new">
      <h3>Notifications{unread > 0 ? ` (${unread} new)` : ""}</h3>
      <List label="Notifications">
        {data.map((one) => {
          const from = one.data.from as Someone | undefined;
          const room = one.kind === "duel_invitation" ? `/duel/join/${one.data.room as string}?t=${encodeURIComponent(one.data.token as string)}` : undefined;
          return (
            <Row key={one.id} title={`${from ? nameOf(from) : "Somebody"} ${WORDS[one.kind] ?? one.kind}`} detail={`${dayWords(one.at)}${one.read ? "" : " · new"}`}
              actions={room ? <a className="btn btn--small" href={room}>Join the duel</a> : undefined} />
          );
        })}
      </List>
      {unread > 0 && <div><Button small onClick={() => void read()}>Mark all as read</Button></div>}
    </section>
  );
}
