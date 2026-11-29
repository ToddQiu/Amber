"use strict";

const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const zlib = require("node:zlib");
const { pipeline } = require("node:stream/promises");

function inside(root, name) {
  const target = path.resolve(root, name);
  if (!target.startsWith(path.resolve(root) + path.sep)) throw new Error("Invalid archive path");
  return target;
}

function profileState(profile) {
  const entry = fs.lstatSync(profile, { throwIfNoEntry: false, bigint: true });
  if (!entry) return { kind: "missing" };
  if (!entry.isDirectory() || fs.readdirSync(profile).length) return { kind: "existing" };
  return { kind: "empty", device: entry.dev, inode: entry.ino };
}

async function restore(bundle, profile, { preserveExisting = false } = {}) {
  const onExisting = () => {
    if (preserveExisting) return 0;
    throw new Error("Existing STock profile was preserved.");
  };
  const original = profileState(profile);
  if (original.kind === "existing") return onExisting();
  const manifest = JSON.parse(fs.readFileSync(path.join(bundle, "private-manifest.json"), "utf8"));
  if (!manifest.files.some(file => file.path === "config.json")) throw new Error("Missing private configuration");
  const staging = profile + ".import-" + crypto.randomUUID();
  fs.mkdirSync(staging, { recursive: true });
  try {
    for (const file of manifest.files) {
      const target = inside(staging, file.path);
      fs.mkdirSync(path.dirname(target), { recursive: true });
      const hash = crypto.createHash("sha256");
      let size = 0;
      const decoder = zlib.createGunzip();
      decoder.on("data", chunk => { hash.update(chunk); size += chunk.length; });
      await pipeline(fs.createReadStream(inside(bundle, file.archive)), decoder, fs.createWriteStream(target, { flags: "wx" }));
      if (hash.digest("hex") !== file.sha256 || size !== file.bytes) throw new Error("Private data integrity check failed");
    }
    // Publish the verified profile only if the destination is still untouched.
    const current = profileState(profile);
    if (current.kind !== original.kind) return onExisting();
    if (current.kind === "empty") {
      if (current.device !== original.device || current.inode !== original.inode) return onExisting();
      try {
        fs.rmdirSync(profile);
      } catch (error) {
        if (["ENOTEMPTY", "EEXIST", "ENOENT"].includes(error.code)) return onExisting();
        throw error;
      }
    }
    fs.renameSync(staging, profile);
  } finally {
    fs.rmSync(staging, { recursive: true, force: true });
  }
  return manifest.files.length;
}

module.exports = { restore };
if (require.main === module) {
  restore(path.resolve(process.argv[2]), path.resolve(process.argv[3]), {
    preserveExisting: process.argv[4] === "--preserve-existing",
  })
    .then(count => console.log(count ? `Restored ${count} verified files` : "Existing STock data preserved"))
    .catch(error => { console.error(error.message); process.exitCode = 1; });
}
