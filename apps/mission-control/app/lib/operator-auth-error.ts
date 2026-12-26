import { splitReference, withReference } from "./reference";

/**
 * Shared operator-authentication error detection. Previously this heuristic
 * only existed in chat/page.tsx, so every other page that can hit the same
 * gateway-proxied operator-session failure showed a raw/generic error with
 * no recovery action instead of pointing the operator at Settings.
 */
const RECOVERY_MESSAGE =
  "Mission Control is unlocked for local operation, but the local runtime rejected the request. " +
  "Restart the app stack and confirm the gateway and orchestrator services are healthy.";

/** Also true for the message `operatorRecoveryMessage` shows instead, so its page still offers Settings. */
export function isOperatorAuthError(message: string): boolean {
  const [words] = splitReference(message);
  const normalized = words.toLowerCase();
  return (
    words === RECOVERY_MESSAGE ||
    normalized.includes("operator authentication required") ||
    normalized.includes("operator session") ||
    normalized.includes("operator api key not found")
  );
}

export function operatorRecoveryMessage(message: string): string {
  return isOperatorAuthError(message) ? withReference(RECOVERY_MESSAGE, splitReference(message)[1]) : message;
}
