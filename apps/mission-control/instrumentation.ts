/** Next.js calls this once, before the server answers anything. */
export async function register(): Promise<void> {
  if (process.env.NEXT_RUNTIME === "nodejs") {
    const { stopWithBadSettings } = await import("./app/lib/server/config");
    stopWithBadSettings();
  }
}
