// Runs the openapi-typescript CLI with the TypeScript 6 JS API.
//
// TypeScript 7 (the project compiler) is the native Go port and no longer
// ships the `typescript` JS API that openapi-typescript imports to build
// its AST. Microsoft publishes that API as @typescript/typescript6, so this
// wrapper redirects openapi-typescript's `import "typescript"` to it and
// then hands off to the regular CLI with the same arguments.
//
// That package also links a TypeScript 6 `tsc` into node_modules/.bin, so
// the lint script and build-electron.mjs call TypeScript 7 by path.
import { createRequire, register } from "node:module";
import { dirname, join } from "node:path";
import { pathToFileURL } from "node:url";

register(
  "data:text/javascript," +
    encodeURIComponent(`
      export async function resolve(specifier, context, next) {
        if (specifier === "typescript" && context.parentURL?.includes("/openapi-typescript/")) {
          return next("@typescript/typescript6", context);
        }
        return next(specifier, context);
      }
    `),
  import.meta.url,
);

// The package's exports map doesn't expose its bin, so load it by path.
const require = createRequire(import.meta.url);
const pkgDir = dirname(require.resolve("openapi-typescript/package.json"));
await import(pathToFileURL(join(pkgDir, "bin", "cli.js")).href);
