import { queryOptions, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api, take } from "../../api/client";
import { messageOf } from "../../api/errors";
import { money } from "../../data/money";
import { Fold } from "../../ui/Fold";
import { Note } from "../../ui/Note";
import { useChange } from "../../data/change";
import { Button } from "../../ui/Button";
import { TextField } from "../../ui/Field";
import { NotSavedNote } from "../../ui/NotSavedNote";
import { ownPricesQuery } from "../../data/ownPrices";

// Fork (docs/Prices.md): how sure the price of a printing is, beside upstream's prices.
const certaintyQuery = (item: string) =>
  queryOptions({
    queryKey: ["app", "price-certainty", item],
    queryFn: ({ signal }) => take(api.GET("/api/v1/prices/certainty", { params: { query: { item } }, signal })),
  });

const SURE: Record<string, { label: string; text: string }> = {
  verified: { label: "Verified", text: "The European price of a product that is certainly this printing." },
  manual: { label: "Recorded by hand", text: "A price or product that you recorded." },
  inferred: { label: "Inferred", text: "The product was concluded, not stated: see how below." },
  estimated: { label: "Estimate", text: "Several products are possible, or the price is converted from dollars." },
  unknown: { label: "No price", text: "No market price is known for this printing." },
};
const METHODS: Record<string, string> = {
  exact: "Cardmarket lists exactly one product of this card in this set.",
  "cross reference": "CardTrader links this printing's TCGplayer product to the Cardmarket product, and Cardmarket lists that product for this card and set.",
  elimination: "The other versions of this card in the set are known; this is the one that is left.",
  "price order": "Concluded from the order of the prices of the versions (about 1 in 80 such links is wrong).",
  recorded: "The product was stated by hand.",
  unconfirmed: "Several Cardmarket products are possible. The lowest counts until one is confirmed.",
};
const FIGURES = [["trend", "Trend"], ["low", "Lowest offer"], ["avg", "Average sale"], ["avg1", "1-day average"], ["avg7", "7-day average"], ["avg30", "30-day average"]] as const;

export function HowSure({ item, settled = true }: { item: string; settled?: boolean }) {
  const { data, error } = useQuery(certaintyQuery(item));
  if (!data) return error ? <Note kind="bad">{messageOf(error)}</Note> : null;
  const sure = SURE[data.certainty] ?? SURE.unknown!;
  const products = Object.entries(data.cardmarket);
  return (
    <section className="card-part" aria-label="How sure the price is">
      <h2>How sure</h2>
      <p><b>{sure.label}</b>. {sure.text}{!data.counted && data.certainty !== "unknown" && " The sums leave it out in the pricing mode (Settings → Prices)."}</p>
      {data.method && <p className="small">{METHODS[data.method] ?? data.method}{data.other_language ? " Same product as the printing with this number in other languages: Cardmarket has one for all." : ""}</p>}
      {data.blocked && <Note kind="warn">You marked the found product as wrong; there is no value until a product is stated.</Note>}
      {data.conflicts.length > 0 && <Note kind="warn">CardTrader names product {data.conflicts.join(", ")} for this printing, which Cardmarket's list does not show for this card in this set. Check it before choosing it.</Note>}
      {(products.length > 0 || Object.keys(data.tcgplayer).length > 0) && (
        <Fold title="Every figure of the sources">
          {products.map(([product, figures]) => (
            <dl key={product} className="card-details" aria-label={`Cardmarket product ${product}`}>
              <div><dt>Cardmarket product</dt><dd>{product}</dd></div>
              {FIGURES.map(([key, label]) => figures[key] !== null && figures[key] !== undefined && <div key={key}><dt>{label}</dt><dd>{money(figures[key]!)}</dd></div>)}
            </dl>
          ))}
          {data.cardmarket_date && <p className="small">Price guide of {data.cardmarket_date}. It is per product: languages, conditions and editions are not told apart.</p>}
          {Object.entries(data.tcgplayer).map(([edition, prices]) => (
            <dl key={edition} className="card-details" aria-label={`TCGplayer ${edition}`}>
              <div><dt>TCGplayer, {edition}</dt><dd>{Object.entries(prices).filter(([, value]) => value !== null && value !== undefined).map(([name, value]) => `${name} ${money(value!, "USD")}`).join(", ")}</dd></div>
            </dl>
          ))}
          {data.rate && data.tcgplayer_date && <p className="small">TCGplayer of {data.tcgplayer_date}; 1 EUR = {data.rate.toFixed(4)} USD (ECB, {data.rate_date}).</p>}
        </Fold>
      )}
      {settled && <OwnPrice item={item} />}
    </section>
  );
}

/** Multi-user (fork): this account's own price of the printing, before the market's value in its sums only. */
function OwnPrice({ item }: { item: string }) {
  const key = item.replace(/^card:/, "card/").replace(/^sealed:/, "sealed/");
  const { data } = useQuery(ownPricesQuery);
  const mine = data?.prices.find((one) => one.key === key);
  const [typed, setTyped] = useState<string>();
  const save = useChange({
    send: (price: number, once) => take(api.PUT("/api/v1/prices/own/{key}", { params: { path: { key } }, body: { price, note: "" }, headers: once })),
    refreshes: ["app"],
    onSaved: () => setTyped(undefined),
  });
  const remove = useChange({
    send: (_: undefined, once) => take(api.DELETE("/api/v1/prices/own/{key}", { params: { path: { key } }, headers: once })),
    refreshes: ["app"],
  });
  const text = typed ?? (mine ? String(mine.price) : "");
  const number = Number(text);
  const valid = text.trim() !== "" && Number.isFinite(number) && number > 0 && number <= 1_000_000;
  return (
    <div className="card-own-price">
      <TextField label="Your own price (EUR)" type="number" inputMode="decimal" min={0.01} step={0.01} value={text}
        hint={mine ? "Your sums count it instead of the market's value." : "Counts in your sums instead of the market's value; nobody else's."}
        error={text === "" || valid ? undefined : "Enter more than 0"} onChange={({ target }) => setTyped(target.value)} />
      <Button small disabled={!valid || typed === undefined} busy={save.busy} onClick={() => save.run(number)}>Save your price</Button>
      {mine && <Button small busy={remove.busy} onClick={() => remove.run(undefined)}>Remove your price</Button>}
      <NotSavedNote change={save} />
    </div>
  );
}
