// Typed surface for the Mission Control API client.
//
// `api.gen.ts` is generated from docs/openapi/api-gateway.v1.json by
// `npm run gen:api` and must not be edited by hand. This module re-exports the
// generated component schemas and adds the older error shapes the spec does not describe.

import type { components } from "./api.gen";

export type { components, paths, operations } from "./api.gen";

/** Schemas generated directly from the OpenAPI spec. */
export type ApiSchemas = components["schemas"];

/**
 * Local-First standard error payload. The backend returns this either at the
 * top level or nested under `detail` on non-2xx responses.
 */
export type FactoryErrorPayload = {
  user_message?: string;
  recovery_action?: string;
  error_code?: string;
};

/** What went wrong and what to do about it: the same in every error answer. */
export type ErrorInfo = ApiSchemas["ErrorInfo"];

/** Body shape returned by an error response from the backend or gateway. */
export type ErrorResponseBody = {
  error?: ErrorInfo;
  detail?: string | FactoryErrorPayload | { message?: string } | unknown;
  user_message?: string;
};
