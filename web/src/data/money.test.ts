import { describe, expect, it } from "vitest";

import { ValueSum } from "./money";

describe("ValueSum with the pricing mode and the fallback price (fork)", () => {
  it("leaves out what the mode does not count and says so beside the sum", () => {
    const sum = new ValueSum();
    sum.add(1000, "normal", 2);
    sum.add(500, "normal", 1, false);
    expect(sum.value).toMatchObject({ amount: 20, notCounted: 5, copiesNotCounted: 1, fallback: 0 });
  });
  it("counts copies without a price at the fallback price, as uncertain", () => {
    const sum = new ValueSum(2);
    sum.add(-1, "none", 3);
    sum.add(100, "normal", 1);
    expect(sum.value).toMatchObject({ amount: 1.06, uncertain: 0.06, copiesWithoutPrice: 3, fallback: 0.06 });
  });
});
