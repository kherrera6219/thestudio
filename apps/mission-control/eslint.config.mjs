// ESLint flat config for Mission Control.
//
// eslint-config-next brings the Next.js, React, React Hooks, jsx-a11y and
// import rules plus typescript-eslint. Run it with `npm run lint:eslint`
// (scripts/eslint.mjs points typescript-eslint at the TypeScript 6 JS API,
// since TypeScript 7 no longer ships one).
import nextCoreWebVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";

const config = [
  ...nextCoreWebVitals,
  ...nextTypescript,
  // A function with more ways through it than this is split. No file has an exception.
  { rules: { complexity: ["error", 15] } },
  {
    ignores: [
      ".next/**",
      "dist/**",
      "out/**",
      "coverage/**",
      "playwright-report/**",
      "test-results/**",
      "next-env.d.ts",
      "app/lib/types/api.gen.ts",
    ],
  },
];

export default config;
