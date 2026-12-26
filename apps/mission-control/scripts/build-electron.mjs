import { spawnSync } from 'child_process';
import { createHash } from 'crypto';
import fs from 'fs';
import path from 'path';

// Electron used to build via static export, which required physically hiding
// app/api before the build (Next's static export cannot contain dynamic App
// Router routes) and restoring it after. That meant none of this app's 14
// app/api/* routes (vault, session, gateway proxy, repo import, etc.) worked
// in the packaged app -- see docs/FULL_APP_REMEDIATION_PLAN_2026-07-05.md §7.1.
// Electron now builds with `output: "standalone"` (set in next.config.mjs
// when NEXT_BUILD_TARGET=electron) instead, producing a self-contained
// server.js that electron/main.ts spawns as a child process. No API-route
// hiding needed -- the standalone server supports all of them.
const nextDir = path.join(process.cwd(), '.next');
const standaloneDir = path.join(nextDir, 'standalone');
const electronOnly = process.argv.includes('--electron-only');

function run(cmd, args, env = {}) {
    console.log(`Running: ${cmd} ${args.join(' ')}`);
    // A shell is needed so Windows finds npm.cmd/npx.cmd. Node 24 deprecates
    // passing an args array together with shell: true (DEP0190), so join the
    // command line here; every argument is a fixed literal without spaces.
    const res = spawnSync([cmd, ...args].join(' '), {
        env: { ...process.env, ...env },
        stdio: 'inherit',
        shell: true,
    });
    if (res.status !== 0) {
        process.exit(res.status || 1);
    }
}

try {
    // 1. Sync tokens
    run('npm', ['run', 'tokens:sync']);

    if (!electronOnly) {
        // 2. Clean previous build artifacts
        if (fs.existsSync(nextDir)) {
            console.log('Cleaning .next directory...');
            fs.rmSync(nextDir, { recursive: true, force: true });
        }

        // 3. Next build (standalone output via NEXT_BUILD_TARGET=electron)
        run('npx', ['next', 'build'], { NEXT_BUILD_TARGET: 'electron' });

        if (!fs.existsSync(standaloneDir)) {
            console.error(
                `CRITICAL: expected standalone output at ${standaloneDir} -- ` +
                'check next.config.mjs sets output:"standalone" for NEXT_BUILD_TARGET=electron.',
            );
            process.exit(1);
        }

        // 4. Next's standalone output intentionally excludes static assets and
        // public/ -- copy them in so the embedded server can serve them (this is
        // Next.js's own documented standalone-deployment step, not specific to
        // Electron).
        console.log('Assembling standalone server bundle...');
        fs.cpSync(path.join(process.cwd(), 'public'), path.join(standaloneDir, 'public'), {
            recursive: true,
        });
        fs.cpSync(path.join(nextDir, 'static'), path.join(standaloneDir, '.next', 'static'), {
            recursive: true,
        });
    }

    // 5. Compile Electron TS. Call TypeScript 7 by path: the TypeScript 6
    // package that scripts/gen-api.mjs needs also ships a `tsc` bin, and npm
    // links that one into node_modules/.bin.
    run('node', ['node_modules/typescript/bin/tsc', '--project', 'electron/tsconfig.json']);

    // 6. tsc only compiles .ts -- copy the first-run wizard's static HTML
    // pages alongside the compiled preload scripts that reference them.
    const electronOutDir = path.join(process.cwd(), 'dist', 'electron', 'electron');
    for (const htmlFile of ['setup-wizard.html', 'starting.html']) {
        fs.copyFileSync(
            path.join(process.cwd(), 'electron', htmlFile),
            path.join(electronOutDir, htmlFile),
        );
    }

    // 6a. The commit this app is built from. The app compares it with its services and
    // images, to find ones left over from another build of the same version.
    const git = spawnSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf-8' });
    const commit = process.env.APP_COMMIT?.trim() || (git.status === 0 ? git.stdout.trim() : 'unknown');
    // A release has the fingerprints of its images (scripts/image_manifest.py). Its own sha256
    // goes into the app, so that a changed or missing list is noticed. Without the file this is
    // a build from source, which uses images of the same version and commit.
    const manifestFile = path.join(process.cwd(), '..', '..', 'deploy', 'image-manifest.json');
    let manifest = '';
    if (fs.existsSync(manifestFile)) {
        const bytes = fs.readFileSync(manifestFile);
        const { version } = JSON.parse(fs.readFileSync('package.json', 'utf-8'));
        const listed = JSON.parse(bytes.toString('utf-8'));
        if (listed.version !== version || listed.commit !== commit) {
            console.error(
                `CRITICAL: ${manifestFile} belongs to ${listed.version} (${listed.commit}), not to ` +
                `${version} (${commit}). To build from source, delete it.`,
            );
            process.exit(1);
        }
        manifest = createHash('sha256').update(bytes).digest('hex');
    }
    fs.writeFileSync(path.join(electronOutDir, 'build-info.json'), `${JSON.stringify({ commit, manifest })}\n`);
    console.log(`Building from commit ${commit}: ${manifest ? 'a release, with image fingerprints' : 'from source'}`);

    // 6b. Preload scripts run with sandbox: true, where require() can load
    // ONLY "electron" -- never a local file. tsc emits
    // require("../app/lib/electron-bridge") / require("./wizard-ipc-channels"),
    // which threw on load, so window.electronAPI never existed: no titlebar
    // controls, no file dialogs, and a first-run wizard that could not submit.
    // Bundle each preload into one self-contained file, then prove it.
    const { buildSync } = await import('esbuild');
    for (const name of ['preload', 'setup-preload', 'starting-preload']) {
        const outfile = path.join(electronOutDir, `${name}.js`);
        buildSync({
            entryPoints: [path.join(process.cwd(), 'electron', `${name}.ts`)],
            outfile,
            bundle: true,
            platform: 'node',
            format: 'cjs',
            target: 'node20',
            external: ['electron'],
            logLevel: 'warning',
        });
        const requires = [...fs.readFileSync(outfile, 'utf-8').matchAll(/require\(["']([^"']+)["']\)/g)]
            .map((match) => match[1]);
        const forbidden = requires.filter((request) => request !== 'electron');
        if (forbidden.length) {
            console.error(`CRITICAL: sandboxed preload ${name}.js still requires ${forbidden.join(', ')}`);
            process.exit(1);
        }
    }

    // 6c. Bundle tls-certs.ts (native node:crypto X.509 generator) for main process.
    // Zero external certificate dependencies are shipped in the installer.
    buildSync({
        entryPoints: [path.join(process.cwd(), 'electron', 'tls-certs.ts')],
        outfile: path.join(electronOutDir, 'tls-certs.js'),
        bundle: true,
        platform: 'node',
        format: 'cjs',
        target: 'node20',
        logLevel: 'warning',
    });

    // 7. The uninstaller runs the maintenance helper under plain Node
    // (ELECTRON_RUN_AS_NODE=1) from resources\maintenance -- outside app.asar,
    // so it needs no asar support. These are all the files it imports.
    const maintenanceDir = path.join(process.cwd(), 'dist', 'maintenance');
    fs.rmSync(maintenanceDir, { recursive: true, force: true });
    fs.mkdirSync(maintenanceDir, { recursive: true });
    for (const jsFile of ['maintenance.js', 'factory-stack.js', 'image-manifest.js']) {
        fs.copyFileSync(path.join(electronOutDir, jsFile), path.join(maintenanceDir, jsFile));
    }

    console.log('\nElectron build complete.');
} catch (err) {
    console.error('Build failed:', err);
    process.exit(1);
}
