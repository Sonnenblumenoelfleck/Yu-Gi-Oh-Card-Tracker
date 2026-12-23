/** The addresses of the pages for people without an account (GuestPage.tsx); everything else needs signing in. */
export const isGuestAddress = (path: string): boolean => /^\/duel\/(join\/[^/]+|licenses)\/?$/.test(path);
