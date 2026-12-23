import "./playtest.css";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { createBrowserRouter, useNavigate, useParams } from "react-router";
import { RouterProvider } from "react-router/dom";

import { messageOf } from "../../api/errors";
import { Logo } from "../../ui/Logo";
import { LoadingRows } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { Pictures } from "./CardFace";
import { guestRoom, licensesQuery } from "./engine";
import { EngineRoom } from "./EngineRoom";

/** Pages for people without an account: the guest of a duel room, and the duel engine's licences. No menu, no other data. */
export function GuestApp() {
  return <RouterProvider router={guestRouter()} />;
}

let router: ReturnType<typeof createBrowserRouter> | undefined;

function guestRouter() {
  router ??= createBrowserRouter([
    { path: "/duel/join/:code", Component: Join },
    { path: "/duel/licenses", Component: Licenses },
    { path: "*", Component: Gone },
  ]);
  return router;
}

function Frame({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="playtest-guest">
      <header className="playtest-guest-head"><Logo kind="animal" className="playtest-guest-mark" /><h1>{title}</h1></header>
      {children}
      <p className="playtest-engine-small"><a href="/duel/licenses">Duel engine: source code and licences (AGPL-3.0)</a></p>
    </main>
  );
}

const keptToken = (code: string) => localStorage.getItem(`openyugi.duel-guest.${code}`) ?? undefined;

function Join() {
  const { code = "" } = useParams();
  const navigate = useNavigate();
  const [given] = useState(() => new URLSearchParams(window.location.search).get("t") ?? undefined); // only on arrival
  const [token, setToken] = useState(() => given ?? keptToken(code));
  const [left, setLeft] = useState(false);
  useEffect(() => {
    if (!given) return;
    // The token stays on this device; the address bar (and what is shared from it) no longer shows it.
    localStorage.setItem(`openyugi.duel-guest.${code}`, given);
    void navigate(`/duel/join/${code}`, { replace: true });
  }, [code, given, navigate]);
  if (!token || left) return <Frame title="Duel"><Note kind="bad">This invitation is not valid on this device. Ask for a new link.</Note></Frame>;
  const pictures = (id: number) => `/api/v1/duel-public/rooms/${encodeURIComponent(code)}/cards/${id}?token=${encodeURIComponent(token)}`;
  return (
    <Frame title={`Duel in room ${code}`}>
      <Pictures value={pictures}>
        <EngineRoom link={guestRoom(code, token)} decks={[]} closed={() => {
          localStorage.removeItem(`openyugi.duel-guest.${code}`);
          setToken(undefined);
          setLeft(true);
        }} />
      </Pictures>
    </Frame>
  );
}

function Licenses() {
  const { data, error } = useQuery(licensesQuery);
  return (
    <Frame title="Duel engine: source code and licences">
      <p>Automated duels in OpenYuGi run in a separate duel service with the Project Ignis engine. These parts are free software under the GNU Affero General Public License v3.0 or later, and you are entitled to their complete source code.</p>
      {!data ? (error ? <Note kind="bad">{messageOf(error)}</Note> : <LoadingRows label="Loading" count={3} />) : (
        <ul className="playtest-engine-facts">
          <li>This OpenYuGi with its duel service (<code>duel_service/</code> AGPL-3.0-or-later; the rest MIT), version {data.version}: <a href={data.source}>{data.source}</a></li>
          <li>The original OpenYuGi (MIT): <a href={data.upstream}>{data.upstream}</a></li>
          {data.parts.map((part) => <li key={part.label}>{part.label}: {part.url ? <a href={part.url}>{part.url}</a> : "not installed"}{part.license ? ` (${part.license})` : ""}</li>)}
        </ul>
      )}
      <p className="playtest-engine-small">Yu-Gi-Oh! is a trademark of Konami. Card names and texts are used for identification only.</p>
    </Frame>
  );
}

function Gone() {
  return <Frame title="Duel"><Note kind="bad">This page does not exist.</Note></Frame>;
}
