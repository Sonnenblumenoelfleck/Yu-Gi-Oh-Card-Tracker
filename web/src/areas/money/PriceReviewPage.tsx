import "./money.css";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, take } from "../../api/client";
import type { components } from "../../api/schema";
import { messageOf } from "../../api/errors";
import { cardAddress } from "../../data/addresses";
import { money } from "../../data/money";
import { Button } from "../../ui/Button";
import { CheckBox, SearchInput, Select } from "../../ui/Field";
import { Link } from "../../ui/Link";
import { LoadingRows } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { Empty, Page } from "../../ui/Page";
import { say } from "../../ui/say";

type Row = components["schemas"]["ReviewRowOut"];
type Kind = "estimated" | "inferred" | "unknown";
const KINDS: { kind: Kind; label: string }[] = [
  { kind: "estimated", label: "Estimates (several products possible)" },
  { kind: "inferred", label: "Inferred" },
  { kind: "unknown", label: "No price" },
];
const SURE: Record<string, string> = { estimated: "Estimate", inferred: "Inferred", unknown: "No price" };
const METHODS: Record<string, string> = {
  elimination: "The other versions of this card in the set are known; this is the one that is left.",
  "price order": "Concluded from the order of the prices of the versions (about 1 in 80 such links is wrong).",
  unconfirmed: "Several Cardmarket products are possible. The lowest counts until one is confirmed.",
};
const printingOf = ({ card_id, set_code, rarity, variant_id, image_id }: Row) => ({ card_id, set_code, rarity, variant_id, image_id: image_id ?? null });

/** Fork (docs/Prices.md): owned printings whose Cardmarket product is not verified, the most valuable first. */
export function Component() {
  const client = useQueryClient();
  const [kinds, setKinds] = useState<Kind[]>(["estimated", "inferred", "unknown"]);
  const [collection, setCollection] = useState("");
  const [text, setText] = useState("");
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<string>();
  const { data, error, refetch } = useQuery({
    queryKey: ["app", "price-review", kinds, collection],
    queryFn: ({ signal }) => take(api.GET("/api/v1/prices/review", { params: { query: { kinds, collection } }, signal })),
    enabled: kinds.length > 0,
  });
  const decide = async (key: string, work: () => Promise<{ done: number; skipped?: number }>, words: (done: number, skipped: number) => string) => {
    setBusy(key);
    try {
      const { done, skipped = 0 } = await work();
      say(words(done, skipped));
      setPicked(new Set());
      await client.invalidateQueries({ queryKey: ["app"] }); // the prices change with it
    } catch (failed) {
      say(messageOf(failed), { bad: true });
    } finally {
      setBusy(undefined);
    }
  };
  const folded = text.trim().toLowerCase();
  const rows = (data?.rows ?? []).filter((row) => !folded || `${row.name} ${row.set_code}`.toLowerCase().includes(folded));
  const chosen = rows.filter((row) => picked.has(row.item));
  return (
    <Page title="Price review" intro="Owned printings whose Cardmarket product is not verified. Confirm the product, choose another, or mark it wrong; the most valuable come first. Each decision is in the history and can be undone there.">
      <div className="money-review-filters">
        <fieldset className="money-review-kinds">
          <legend>Show</legend>
          {KINDS.map(({ kind, label }) => (
            <CheckBox key={kind} label={label} checked={kinds.includes(kind)} onChange={({ target }) => setKinds(target.checked ? [...kinds, kind] : kinds.filter((one) => one !== kind))} />
          ))}
        </fieldset>
        <Select label="Collection" value={collection} onChange={({ target }) => setCollection(target.value)}>
          <option value="">All collections</option>
          {(data?.collections ?? []).map((file) => <option key={file} value={file}>{file.replace(/\.json$/i, "")}</option>)}
        </Select>
        <SearchInput label="Find a card or set code" value={text} onChange={setText} />
        <Button disabled={chosen.length === 0 || busy !== undefined} busy={busy === "many"}
          onClick={() => void decide("many", () => take(api.POST("/api/v1/prices/review/confirm-many", { body: { printings: chosen.map(printingOf) } })),
            (done, skipped) => `Confirmed ${done}${skipped ? `; ${skipped} with several possible products need a choice` : ""}`)}>
          Confirm the chosen ({chosen.length})
        </Button>
      </div>
      {kinds.length === 0 ? <Note kind="plain">Choose what to show.</Note>
        : !data ? (error ? <Note kind="bad" action={<Button small onClick={() => void refetch()}>Try again</Button>}>{messageOf(error)}</Note> : <LoadingRows label="Loading the printings" count={5} />)
          : rows.length === 0 ? <Empty icon="check" title="Nothing to review">Every owned printing shown here has a verified product, or none matches.</Empty> : (
            <>
              <p className="small">{data.total.toLocaleString("en-US")} printings; up to {money(data.at_stake)} at stake in the {Math.min(data.total, data.rows.length)} shown.</p>
              <ul className="money-review-rows" aria-label="Printings to review">
                {rows.map((row) => (
                  <li key={row.item} className="money-review-row">
                    <div className="money-review-head">
                      <CheckBox label={`${row.name}, ${row.set_code} ${row.rarity}`} checked={picked.has(row.item)}
                        onChange={({ target }) => setPicked((before) => { const next = new Set(before); if (target.checked) next.add(row.item); else next.delete(row.item); return next; })} />
                      <span>{row.copies}×</span>
                      <span className="money-review-sure">{SURE[row.certainty] ?? row.certainty}</span>
                      {row.value !== null && row.value !== undefined && <span>{money(row.value)}{row.high && row.high > row.value * 1.01 ? ` (up to ${money(row.high)})` : ""}</span>}
                      <span className="small">{row.collections.map((file) => file.replace(/\.json$/i, "")).join(", ")}</span>
                    </div>
                    {row.method && METHODS[row.method] && <p className="small">{METHODS[row.method]}</p>}
                    <div className="money-review-actions">
                      {row.candidates.map(({ product, value }) => (
                        <Button key={product} small disabled={busy !== undefined} busy={busy === `${row.item}-${product}`}
                          onClick={() => void decide(`${row.item}-${product}`, () => take(api.POST("/api/v1/prices/review/confirm", { body: { ...printingOf(row), product, note: "" } })), () => `Product ${product} confirmed for ${row.set_code}`)}>
                          Product {product}: {value === null || value === undefined ? "no price" : money(value)}
                        </Button>
                      ))}
                      {row.conflicts.map((product) => (
                        <Button key={`c${product}`} small look="quiet" disabled={busy !== undefined}
                          onClick={() => void decide(`${row.item}-c${product}`, () => take(api.POST("/api/v1/prices/review/confirm", { body: { ...printingOf(row), product, note: "CardTrader's link, checked" } })), () => `Product ${product} confirmed for ${row.set_code}`)}>
                          CardTrader says {product}
                        </Button>
                      ))}
                      {row.candidates.length > 0 && (
                        <Button small look="danger" disabled={busy !== undefined}
                          onClick={() => void decide(`${row.item}-block`, () => take(api.POST("/api/v1/prices/review/block", { body: printingOf(row) })), () => `${row.set_code}: marked wrong`)}>
                          Mark wrong
                        </Button>
                      )}
                      <Link to={cardAddress(row.card_id)}>Open the card</Link>
                    </div>
                  </li>
                ))}
              </ul>
            </>
          )}
    </Page>
  );
}
