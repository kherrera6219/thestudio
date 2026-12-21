// Runs ESLint with the TypeScript 6 JS API.
//
// TypeScript 7 (the project compiler) is the native Go port and no longer
// ships the `typescript` JS API that typescript-eslint uses to parse source.
// Microsoft publishes that API as @typescript/typescript6, so this wrapper
// redirects every `typescript` import or require in the ESLint process to it
// (see scripts/gen-api.mjs for the same approach with openapi-typescript),
// then hands off to the regular ESLint CLI with the same arguments.
import { createRequire, registerHooks } from "node:module";
import { dirname, join } from "node:path";
import { pathToFileURL } from "node:url";

registerHooks({
  resolve(specifier, context, next) {
    if (specifier === "typescript") {
      return next("@typescript/typescript6", context);
    }
    return next(specifier, context);
  },
});

// The package's exports map doesn't expose its bin, so load it by path.
const require = createRequire(import.meta.url);
const pkgDir = dirname(require.resolve("eslint/package.json"));
await import(pathToFileURL(join(pkgDir, "bin", "eslint.js")).href);
