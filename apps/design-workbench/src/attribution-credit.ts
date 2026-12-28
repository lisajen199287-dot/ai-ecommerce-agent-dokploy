// Both inputs provide clicks in chronological order. If timestamps tie at the
// chosen endpoint, share the credit. Resolve leftover cents by a stable key.
export function clickCredits<T extends {key: string}>(
  ordered: T[], amountMinor: number, method: 'first' | 'last' | 'linear' | 'any_channel',
  position: (click: T) => number | null,
) {
  if (!ordered.length) return [];
  let selected = ordered;
  if (method === 'first' || method === 'last') {
    const endpoint = position(method === 'first' ? ordered[0] : ordered[ordered.length - 1]);
    selected = ordered.filter(click => position(click) === endpoint);
  }
  const divisor = method === 'any_channel' ? 1 : selected.length;
  const credits = selected.map(click => ({
    click, weight: 1 / divisor, amountMinor: Math.floor(amountMinor / divisor),
  }));
  const remainder = amountMinor % divisor;
  if (remainder) {
    const byKey = [...credits].sort((a, b) => a.click.key < b.click.key ? -1 : a.click.key > b.click.key ? 1 : 0);
    for (let i = 0; i < remainder; i++) byKey[i].amountMinor++;
  }
  return credits;
}
