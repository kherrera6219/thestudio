/** The rows of a long list that are in view, and the empty space above and below them. */
export function visibleRows<T>(
  items: T[],
  scrollTop: number,
  { height, rowHeight, overscan = 8 }: { height: number; rowHeight: number; overscan?: number },
): { rows: T[]; topSpacerHeight: number; bottomSpacerHeight: number } {
  if (items.length === 0) {
    return { rows: [], topSpacerHeight: 0, bottomSpacerHeight: 0 };
  }
  const inView = Math.ceil(height / rowHeight);
  const start = Math.min(items.length - 1, Math.max(0, Math.floor(scrollTop / rowHeight) - overscan));
  const end = Math.min(items.length, start + inView + overscan * 2);
  return {
    rows: items.slice(start, end),
    topSpacerHeight: start * rowHeight,
    bottomSpacerHeight: Math.max(0, (items.length - end) * rowHeight),
  };
}
