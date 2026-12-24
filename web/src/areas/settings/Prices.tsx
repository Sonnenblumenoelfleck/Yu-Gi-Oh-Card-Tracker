import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api, take } from "../../api/client";
import { messageOf } from "../../api/errors";
import { useChange } from "../../data/change";
import { Button } from "../../ui/Button";
import { Select, Switch, TextField } from "../../ui/Field";
import { Loading } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { NotSavedNote } from "../../ui/NotSavedNote";
import { money } from "../../data/money";
import { useSession } from "../../data/session";
import { List, Row } from "../../ui/Row";
import { ownPricesQuery, ownRuleQuery, type PricingChange, pricingQuery } from "./data";

const MODES = [
  { value: "strict", label: "Strict: only verified prices and those you recorded" },
  { value: "balanced", label: "Balanced: also inferred products (default)" },
  { value: "estimated", label: "Estimated: also estimates (several possible products, converted dollars)" },
] as const;

/** Which values the sums count (docs/Prices.md). The values themselves do not change; the rest is shown beside each sum.
 * Multi-user (fork): each account chooses for its own sums; administrators also set what accounts without a choice follow. */
export function Prices() {
  const isAdmin = useSession().data?.role !== "user";
  return (
    <>
      <PricingRule own />
      <OwnPrices />
      {isAdmin && (
        <>
          <h3 className="settings-sub">For accounts without a choice of their own</h3>
          <PricingRule own={false} />
        </>
      )}
    </>
  );
}

function PricingRule({ own }: { own: boolean }) {
  const query = own ? ownRuleQuery : pricingQuery;
  const { data, error, refetch } = useQuery<{ mode: string; fallback_enabled: boolean; fallback_price: number; counted: string[]; own?: string[] }>(query as never);
  const [typed, setTyped] = useState<string>();
  const change = useChange({
    send: (body: PricingChange, once) => take(own ? api.PATCH("/api/v1/prices/rule", { body, headers: once }) : api.PATCH("/api/v1/settings/pricing", { body, headers: once })),
    refreshes: ["settings", "app"],
    onSaved: () => setTyped(undefined),
  });
  const follow = useChange({
    send: (_: undefined, once) => take(api.DELETE("/api/v1/prices/rule", { headers: once })),
    refreshes: ["settings", "app"],
  });
  if (!data) return error ? <Note kind="bad" action={<Button small onClick={() => void refetch()}>Try again</Button>}>{messageOf(error)}</Note> : <Loading lines={3} label="Loading the price settings" />;
  const price = typed ?? String(data.fallback_price);
  const number = Number(price);
  const valid = price.trim() !== "" && Number.isFinite(number) && number >= 0 && number <= 1000;
  const who = own ? "your" : "the server's";
  return (
    <>
      {own && (
        <p className="settings-text">
          Every price says how sure its Cardmarket product is: verified, recorded by you, inferred (concluded from the prices or as
          the one version left) or estimated. The pricing mode decides which of them your sums count. What is left out is
          shown beside each sum, never counted as 0. Your choices change your sums only.
        </p>
      )}
      <Select label={own ? "Pricing mode" : "Pricing mode of the server"} value={data.mode} disabled={change.busy} onChange={({ target }) => change.run({ mode: target.value as PricingChange["mode"] })}>
        {MODES.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
      </Select>
      <Switch label={`Count copies without any price at ${who} fallback price`} checked={data.fallback_enabled} disabled={change.busy}
        onChange={({ target }) => change.run({ fallback_enabled: target.checked })} />
      <div className="settings-engine-actions">
        <TextField label={own ? "Fallback price per copy (EUR)" : "Fallback price of the server (EUR)"} type="number" inputMode="decimal" min={0} max={1000} step={0.01} value={price}
          error={valid ? undefined : "Enter 0 to 1000"} onChange={({ target }) => setTyped(target.value)} />
        <Button disabled={!valid || typed === undefined || change.busy} onClick={() => change.run({ fallback_price: number })}>Save the price</Button>
      </div>
      <NotSavedNote change={change} />
      {own && data.own && data.own.length > 0 && (
        <div><Button small busy={follow.busy} onClick={() => follow.run(undefined)}>Follow the server's settings again</Button></div>
      )}
      {own && <p className="settings-text">Your sums count: {data.counted.join(", ")}. Pages take a change over when they load the prices again.</p>}
    </>
  );
}

function OwnPrices() {
  const { data } = useQuery(ownPricesQuery);
  const remove = useChange({
    send: (key: string, once) => take(api.DELETE("/api/v1/prices/own/{key}", { params: { path: { key } }, headers: once })),
    refreshes: ["app", "settings"],
  });
  if (!data || data.prices.length === 0) return <p className="settings-text">You have no own prices. Set one on the page of a card, under How sure.</p>;
  return (
    <List label="Your own prices">
      {data.prices.map((one) => (
        <Row key={one.key} title={`${money(one.price)} · ${one.key.replace(/^card\//, "card ").replace(/^sealed\//, "sealed ")}`}
          detail={[one.note, one.at.slice(0, 10)].filter(Boolean).join(" · ")}
          actions={<Button small busy={remove.busy} onClick={() => remove.run(one.key)}>Remove</Button>} />
      ))}
    </List>
  );
}
