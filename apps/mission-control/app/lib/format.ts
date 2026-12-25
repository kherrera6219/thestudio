export function normalizeState(state: string | null | undefined): string {
  return (state ?? "UNKNOWN").toUpperCase();
}

export function humanizeState(state: string | null | undefined): string {
  return normalizeState(state)
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/(^\w|\s\w)/g, (match) => match.toUpperCase());
}

export function formatDateTime(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return "Unknown";
  }
  return parsed.toLocaleString();
}

/** A file size in the largest unit that keeps it readable, e.g. `1.4 GB`. */
export function formatFileSize(bytes: number): string {
  const units = ["bytes", "KB", "MB", "GB", "TB"];
  let value = Math.max(0, bytes);
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit += 1;
  }
  return `${unit === 0 || value >= 100 ? Math.round(value) : value.toFixed(1)} ${units[unit]}`;
}
