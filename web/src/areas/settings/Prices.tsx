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
import { type PricingChange, pricingQuery } from "./data";

const MODES = [
  { value: "strict", label: "Strict: only verified prices and those you recorded" },
  { value: "balanced", label: "Balanced: also inferred products (default)" },
  { value: "estimated", label: "Estimated: also estimates (several possible products, converted dollars)" },
] as const;

/** Which values the sums count (docs/Prices.md). The values themselves do not change; the rest is shown beside each sum. */
export function Prices() {
  const { data, error, refetch } = useQuery(pricingQuery);
  const [typed, setTyped] = useState<string>();
  const change = useChange({
    send: (body: PricingChange, once) => take(api.PATCH("/api/v1/settings/pricing", { body, headers: once })),
    refreshes: ["settings", "app"],
    apply: (cache, saved) => cache.setQueryData(pricingQuery.queryKey, saved),
    onSaved: () => setTyped(undefined),
  });
  if (!data) return error ? <Note kind="bad" action={<Button small onClick={() => void refetch()}>Try again</Button>}>{messageOf(error)}</Note> : <Loading lines={3} label="Loading the price settings" />;
  const price = typed ?? String(data.fallback_price);
  const number = Number(price);
  const valid = price.trim() !== "" && Number.isFinite(number) && number >= 0 && number <= 1000;
  return (
    <>
      <p className="settings-text">
        Every price says how sure its Cardmarket product is: verified, recorded by you, inferred (concluded from the prices or as
        the one version left) or estimated. The pricing mode decides which of them the sums of the app count. What is left out is
        shown beside each sum, never counted as 0.
      </p>
      <Select label="Pricing mode" value={data.mode} disabled={change.busy} onChange={({ target }) => change.run({ mode: target.value as PricingChange["mode"] })}>
        {MODES.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
      </Select>
      <Switch label="Count copies without any price at a fallback price" checked={data.fallback_enabled} disabled={change.busy}
        onChange={({ target }) => change.run({ fallback_enabled: target.checked })} />
      <div className="settings-engine-actions">
        <TextField label="Fallback price per copy (EUR)" type="number" inputMode="decimal" min={0} max={1000} step={0.01} value={price}
          error={valid ? undefined : "Enter 0 to 1000"} onChange={({ target }) => setTyped(target.value)} />
        <Button disabled={!valid || typed === undefined || change.busy} onClick={() => change.run({ fallback_price: number })}>Save the price</Button>
      </div>
      <NotSavedNote change={change} />
      <p className="settings-text">The sums count: {data.counted.join(", ")}. Pages take a change over when they load the prices again.</p>
    </>
  );
}
