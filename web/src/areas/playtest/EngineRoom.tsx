import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { api, take } from "../../api/client";
import { messageOf } from "../../api/errors";
import { friendsQuery } from "../../data/social";
import { Button } from "../../ui/Button";
import { Select, TextArea, TextField } from "../../ui/Field";
import { LoadingRows } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { say } from "../../ui/say";
import { type DeckCheck, inviteOf, type RoomLink, roomQuery, type RoomState } from "./engine";
import { EngineDuel } from "./EngineDuel";

const FIRST = { host: "the host goes first", guest: "the guest goes first", random: "who goes first is drawn" } as const;

/** A room for both sides: the lobby (deck, ready), then the duel; after it the lobby again, for a rematch. */
export function EngineRoom({ link, decks, onClose, closed }: {
  link: RoomLink; decks: readonly { id: string; label: string }[]; onClose?: () => void; closed: () => void;
}) {
  const { data: room, error } = useQuery(roomQuery(link));
  const client = useQueryClient();
  const [watching, setWatching] = useState<string>();
  // The duel left with "Back to the room": until the room's state says it is over, it still names it, and following
  // it again would bring the finished duel back (seen in WebKit, whose answer came later). Only a new duel is followed.
  const [left, setLeft] = useState<string>();
  if (room?.duel && room.duel !== watching && room.duel !== left) setWatching(room.duel);
  if (!room) {
    if (!error) return <LoadingRows label="Loading the room" count={4} />;
    return <Note kind="bad" action={<Button small onClick={closed}>{link.role === "host" ? "Open a new room" : "Leave"}</Button>}>{messageOf(error)}</Note>;
  }
  if (watching) {
    const leave = () => {
      setLeft(watching);
      setWatching(undefined);
      void client.invalidateQueries({ queryKey: link.key });
    };
    return <EngineDuel link={link.seat(watching)} again="Back to the room" onLeave={leave} />;
  }
  return <Lobby link={link} room={room} decks={link.role === "host" ? decks : room.shared_decks ?? []} onClose={onClose} />;
}

function Lobby({ link, room, decks, onClose }: { link: RoomLink; room: RoomState; decks: readonly { id: string; label: string }[]; onClose?: (() => void) | undefined }) {
  const client = useQueryClient();
  const [deck, setDeck] = useState("");
  const [ydk, setYdk] = useState("");
  const [name, setName] = useState(link.role === "host" ? room.host_name : room.guest_name);
  const [report, setReport] = useState<DeckCheck>();
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const host = link.role === "host";
  const refresh = () => client.invalidateQueries({ queryKey: link.key });
  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setProblem(undefined);
    try {
      await work();
      await refresh();
    } catch (failed) {
      setProblem(messageOf(failed));
    } finally {
      setBusy(false);
    }
  };
  const field = useRef<HTMLInputElement>(null);
  const invite = room.guest_token ? inviteOf(room.code, room.guest_token) : "";
  const copy = async () => {
    field.current?.select();
    try {
      // Browsers have the clipboard only with https or on this computer; the old way works everywhere.
      if (navigator.clipboard) await navigator.clipboard.writeText(invite);
      else if (!document.execCommand("copy")) throw new Error("refused");
      say("Copied", { brief: true });
    } catch {
      say("Copy the marked text yourself", { bad: true });
    }
  };
  const other = host ? (room.joined ? room.guest_name : "Nobody has joined yet") : room.host_name;
  return (
    <section aria-label="Room" className="playtest-engine-setup">
      <h2 className="playtest-engine-title">Room {room.code}</h2>
      <p className="playtest-engine-small">{room.format.toUpperCase()} · {room.time_bank ? `${room.time_bank / 60} min per turn` : "no turn timer"} · {FIRST[room.first as keyof typeof FIRST] ?? room.first}</p>
      {host && (
        <div className="playtest-engine-invite">
          <TextField ref={field} label="Invitation" hint="Anyone with this link plays against you until the room closes. Send it privately." readOnly value={invite} onFocus={({ target }) => target.select()} />
          <Button onClick={() => void copy()}>Copy</Button>
        </div>
      )}
      {host && <InviteFriend code={room.code} />}
      <div className="playtest-engine-grid">
        <TextField label="Your name" maxLength={40} value={name} onChange={({ target }) => setName(target.value)} onBlur={() => void run(() => link.rename(name))} />
        {decks.length > 0 && (
          <Select label={host ? "Your deck" : "Deck shared by the host"} value={deck} onChange={({ target }) => setDeck(target.value)}>
            <option value="">Choose a deck</option>
            {decks.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
          </Select>
        )}
        {!host && <TextArea label={decks.length > 0 ? "Or paste your deck (YDK)" : "Your deck (YDK)"} rows={4} value={ydk} onChange={({ target }) => setYdk(target.value)} />}
      </div>
      <div className="playtest-engine-actions">
        <Button busy={busy} disabled={!deck && !ydk.trim()} onClick={() => void run(async () => setReport(await link.deck(deck ? { deck } : { ydk })))}>Use this deck</Button>
        <Button look={room.ready ? undefined : "main"} disabled={busy || !room.my_deck} onClick={() => void run(() => link.ready(!room.ready))}>{room.ready ? "Not ready" : "Ready"}</Button>
        {onClose && <Button look="danger" onClick={onClose}>Close the room</Button>}
      </div>
      {report && <Note kind={report.ok ? "good" : "bad"}>{report.ok ? `${report.name}: ready` : `${report.name} cannot be used: ${report.errors.slice(0, 3).join("; ")}`}</Note>}
      {problem && <Note kind="bad">{problem}</Note>}
      <ul className="playtest-engine-facts" aria-label="Who is ready">
        <li>You: {room.my_deck ?? "no deck yet"}{room.ready ? ", ready" : ""}</li>
        <li>{other}: {room.other_has_deck ? "deck chosen" : "no deck yet"}{room.other_ready ? ", ready" : ""}</li>
      </ul>
      {room.last && <p>Last duel: {room.last.winner ? `${room.last.winner} won` : "draw"}{room.last.reason ? ` (${room.last.reason})` : ""}. Ready again for a rematch.</p>}
    </section>
  );
}

/** Multi-user (fork, docs/Social.md): the room's link straight to a friend, as a notification. */
function InviteFriend({ code }: { code: string }) {
  const { data } = useQuery(friendsQuery);
  const [friend, setFriend] = useState("");
  const [sending, setSending] = useState(false);
  if (!data || data.friends.length === 0) return null;
  const send = async () => {
    setSending(true);
    try {
      await take(api.POST("/api/v1/social/duel-invitations", { body: { friend, room: code } }));
      say("Invited");
    } catch (failed) {
      say(messageOf(failed), { bad: true });
    } finally {
      setSending(false);
    }
  };
  return (
    <div className="playtest-engine-invite">
      <Select label="Invite a friend" value={friend} onChange={({ target }) => setFriend(target.value)}>
        <option value="">Choose a friend</option>
        {data.friends.map((one) => <option key={one.id} value={one.id}>{one.display_name || one.username}</option>)}
      </Select>
      <Button disabled={!friend || sending} busy={sending} onClick={() => void send()}>Invite</Button>
    </div>
  );
}
