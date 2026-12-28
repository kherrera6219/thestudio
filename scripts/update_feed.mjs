/**
 * Writes and signs `update.json`, the notice by which installed apps find a new version, and
 * makes the key for it. apps/mission-control/electron/update-feed.ts reads the notice.
 *
 *   node scripts/update_feed.mjs new-key KEYFILE
 *       makes a key pair: the secret half goes into the new file KEYFILE, the public half into
 *       apps/mission-control/electron/update-keys.json. Run once, by the owner, on the own PC.
 *   node scripts/update_feed.mjs notice VERSION INSTALLER OUTPUT
 *       writes the notice for this installer. Signs it with the key in UPDATE_SIGNING_KEY;
 *       without one the notice is unsigned, and apps only tell about the update.
 */
import { createHash, createPrivateKey, createPublicKey, generateKeyPairSync, sign, verify } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// The same as in update-feed.ts; tests/scripts/test_release_workflow.py checks that they fit.
export const PRODUCT = 'com.thestudio.console';
export const CHANNEL = 'stable';
export const SIGNED_AS = 'theStudio update notice v1\n';
const KEYS = path.join(import.meta.dirname, '..', 'apps', 'mission-control', 'electron', 'update-keys.json');

const rawPublic = (key) => Buffer.from(createPublicKey(key).export({ format: 'jwk' }).x, 'base64url');
const keyId = (raw) => createHash('sha256').update(raw).digest('hex').slice(0, 16);

export function notice({ version, installer, secret, keys, now = new Date() }) {
    if (!/^\d+\.\d+\.\d+$/.test(version)) throw new Error(`${version} is not a finished version: it gets no update notice`);
    const file = path.basename(installer);
    if (file !== `theStudio-Console-Setup-${version}.exe`) throw new Error(`${file} is not the installer of ${version}`);
    const bytes = fs.readFileSync(installer);
    const payload = Buffer.from(JSON.stringify({
        product: PRODUCT, channel: CHANNEL, version, file, size: bytes.length,
        sha256: createHash('sha256').update(bytes).digest('hex'), published_at: now.toISOString(),
    })).toString('base64');
    if (!secret) {
        if (keys.length > 0) {
            throw new Error('The apps expect a signed notice, and UPDATE_SIGNING_KEY is not set. See docs/ELECTRON_INSTALLER.md.');
        }
        return { format: 1, payload, signatures: [] };
    }
    const key = createPrivateKey(secret);
    const raw = rawPublic(key);
    // A signature that no app knows would silently end all updates.
    if (key.asymmetricKeyType !== 'ed25519' || !keys.includes(raw.toString('base64'))) {
        throw new Error('UPDATE_SIGNING_KEY does not belong to a public key in update-keys.json.');
    }
    const text = Buffer.from(SIGNED_AS + payload);
    const signature = sign(null, text, key);
    if (!verify(null, text, createPublicKey(key), signature)) throw new Error('The signature does not check out.');
    return { format: 1, payload, signatures: [{ key: keyId(raw), signature: signature.toString('base64') }] };
}

function newKey(file) {
    const { privateKey } = generateKeyPairSync('ed25519');
    // Never over another key: that one may still be in use.
    fs.writeFileSync(file, privateKey.export({ format: 'pem', type: 'pkcs8' }), { flag: 'wx', mode: 0o600 });
    const known = JSON.parse(fs.readFileSync(KEYS, 'utf-8'));
    known.keys.push(rawPublic(privateKey).toString('base64'));
    fs.writeFileSync(KEYS, `${JSON.stringify(known, null, 2)}\n`);
    console.log(`The secret key is in ${file}. Keep a copy somewhere safe and offline, and never commit it.`);
    console.log(`The public key was added to ${path.relative(process.cwd(), KEYS)}. Commit that file.`);
}

function main([command, ...args]) {
    if (command === 'new-key' && args.length === 1) return newKey(args[0]);
    if (command === 'notice' && args.length === 3) {
        const [version, installer, output] = args;
        const { keys } = JSON.parse(fs.readFileSync(KEYS, 'utf-8'));
        const made = notice({ version, installer, secret: process.env.UPDATE_SIGNING_KEY?.trim(), keys });
        fs.writeFileSync(output, `${JSON.stringify(made, null, 2)}\n`);
        console.log(made.signatures.length > 0
            ? `Signed the update notice for ${version}`
            : '::warning::No update key: installed apps tell about this version but do not install it by themselves.');
        return undefined;
    }
    throw new Error('usage: update_feed.mjs new-key KEYFILE | notice VERSION INSTALLER OUTPUT');
}

if (process.argv[1] && fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
    try {
        main(process.argv.slice(2));
    } catch (error) {
        console.error(`::error::${error.message}`);
        process.exit(1);
    }
}
