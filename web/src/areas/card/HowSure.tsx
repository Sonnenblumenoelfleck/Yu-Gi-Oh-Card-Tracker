import { queryOptions, useQuery } from "@tanstack/react-query";

import { api, take } from "../../api/client";
import { messageOf } from "../../api/errors";
import { money } from "../../data/money";
import { Fold } from "../../ui/Fold";
import { Note } from "../../ui/Note";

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

export function HowSure({ item }: { item: string }) {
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
    </section>
  );
}
