import { createContext, type CSSProperties, useContext } from "react";

import { cardPicture } from "../../data/addresses";
import { type Card, nameOf } from "./duel";

/** The back of a card: the picture the owner may have, over one of our own. */
export const BACK = { "--card-back": "url(/media/card-back)" } as CSSProperties;

/** Where the pictures come from. The guest of an engine duel room has no session: its page names its own room's route. */
export const Pictures = createContext<(id: number, size: "normal" | "large") => string>(cardPicture);

export function CardBack() {
  return <span className="playtest-face playtest-face--back" />;
}

/** The front, with the name under it for as long as there is no picture. `peek`: also of a face-down card, if this view may. */
export function CardFace({ card, peek = false, large = false }: { card: Card; peek?: boolean; large?: boolean }) {
  const picture = useContext(Pictures);
  if (card.name === null || (card.face_down && !peek)) return <CardBack />;
  return (
    <span className="playtest-face">
      <span aria-hidden="true">{nameOf(card)}</span>
      {card.card_id !== null && (
        <img key={card.card_id} src={picture(card.card_id, large ? "large" : "normal")} alt="" decoding="async" draggable={false} onError={(event) => { event.currentTarget.hidden = true; }} />
      )}
    </span>
  );
}
