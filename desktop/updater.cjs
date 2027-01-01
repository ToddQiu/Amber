"use strict";

const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { isDesktopInstallerUrl } = require("./window-policy.cjs");

const MAX_INSTALLER_BYTES = 500 * 1024 * 1024;

function parseVersion(value) {
  const clean = String(value || "").trim().replace(/^v/i, "").split("-", 1)[0];
  if (!/^\d+(?:\.\d+){0,3}$/.test(clean)) return null;
  const parts = clean.split(".").map(Number);
  while (parts.length < 3) parts.push(0);
  return parts.slice(0, 3);
}

function compareVersions(a, b) {
  const left = parseVersion(a);
  const right = parseVersion(b);
  if (!left || !right) throw new Error("版本号格式无效");
  for (let i = 0; i < 3; i += 1) {
    if (left[i] !== right[i]) return left[i] > right[i] ? 1 : -1;
  }
  return 0;
}

async function checkForUpdate(serverOrigin, currentVersion, { fetchImpl = fetch } = {}) {
  const origin = new URL(serverOrigin).origin;
  const response = await fetchImpl(`${origin}/api/desktop/release`, {
    headers: { Accept: "application/json" },
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(`版本检查失败（HTTP ${response.status}）`);
  }
  const release = await response.json();
  if (!release || typeof release.version !== "string") {
    throw new Error("云端版本信息格式无效");
  }
  const updateAvailable = compareVersions(release.version, currentVersion) > 0;
  return {
    currentVersion,
    latestVersion: release.version,
    updateAvailable,
    signed: Boolean(release.signed),
    release,
  };
}

function hashFileSha256(filePath) {
  return new Promise((resolve, reject) => {
    const hash = crypto.createHash("sha256");
    const stream = fs.createReadStream(filePath);
    stream.on("data", chunk => hash.update(chunk));
    stream.on("error", reject);
    stream.on("end", () => resolve(hash.digest("hex").toLowerCase()));
  });
}

async function downloadAndVerifyUpdate(
  release,
  { serverOrigin, downloadDir, fetchImpl = fetch, maxBytes = MAX_INSTALLER_BYTES, onProgress } = {},
) {
  if (!release || typeof release !== "object") throw new Error("缺少发布信息");
  const expectedSha = String(release.sha256 || "").trim().toLowerCase();
  if (!/^[a-f0-9]{64}$/.test(expectedSha)) {
    throw new Error("云端版本缺少有效 SHA-256 校验值，已取消下载");
  }
  const origin = new URL(serverOrigin).origin;
  const rawUrl = release.download_url || `${origin}${release.download_path || ""}`;
  if (!isDesktopInstallerUrl(rawUrl, origin)) {
    throw new Error("拒绝下载非同源或非官方安装路径的更新包");
  }
  const filename = path.basename(new URL(rawUrl).pathname);
  fs.mkdirSync(downloadDir, { recursive: true });
  const finalPath = path.join(downloadDir, filename);
  const partPath = `${finalPath}.part`;
  if (fs.existsSync(finalPath)) {
    const existingSha = await hashFileSha256(finalPath);
    if (existingSha === expectedSha) {
      return { installerPath: finalPath, sha256: existingSha, bytes: fs.statSync(finalPath).size, cached: true };
    }
    fs.unlinkSync(finalPath);
  }
  fs.rmSync(partPath, { force: true });

  const response = await fetchImpl(rawUrl, { redirect: "error" });
  if (!response.ok || !response.body) {
    throw new Error(`安装包下载失败（HTTP ${response.status}）`);
  }
  const contentLength = Number(response.headers?.get?.("content-length") || 0);
  if (contentLength > maxBytes) {
    throw new Error("安装包大小超出安全限制");
  }

  const hash = crypto.createHash("sha256");
  let downloaded = 0;
  const handle = await fs.promises.open(partPath, "w");
  async function consumeChunk(chunk) {
    const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
    downloaded += buf.length;
    if (downloaded > maxBytes) {
      throw new Error("安装包体积超出允许上限，已中止下载");
    }
    hash.update(buf);
    await handle.write(buf);
    if (onProgress) onProgress({ downloaded, total: contentLength || downloaded });
  }
  try {
    if (typeof response.body[Symbol.asyncIterator] === "function") {
      for await (const chunk of response.body) {
        await consumeChunk(chunk);
      }
    } else if (typeof response.body.getReader === "function") {
      const reader = response.body.getReader();
      try {
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          await consumeChunk(value);
        }
      } finally {
        if (typeof reader.releaseLock === "function") reader.releaseLock();
      }
    } else {
      throw new Error("不支持的下载流格式");
    }
  } catch (error) {
    await handle.close().catch(() => {});
    fs.rmSync(partPath, { force: true });
    throw error;
  }
  await handle.close();

  const actualSha = hash.digest("hex").toLowerCase();
  if (actualSha !== expectedSha) {
    fs.rmSync(partPath, { force: true });
    throw new Error("安装包 SHA-256 校验失败，已自动删除损坏文件");
  }
  fs.renameSync(partPath, finalPath);
  return { installerPath: finalPath, sha256: actualSha, bytes: downloaded, cached: false };
}

async function launchVerifiedInstaller(installerPath, expectedSha256, { allowedDir = null, spawnImpl = spawn } = {}) {
  const expected = String(expectedSha256 || "").trim().toLowerCase();
  if (!/^[a-f0-9]{64}$/.test(expected)) {
    throw new Error("缺少有效 SHA-256 校验值");
  }
  const resolved = path.resolve(installerPath);
  if (allowedDir) {
    const allowedRoot = path.resolve(allowedDir);
    if (path.dirname(resolved) !== allowedRoot || !/^Amber-Setup-[0-9A-Za-z._-]+\.exe$/.test(path.basename(resolved))) {
      throw new Error("拒绝启动受限目录之外的安装包");
    }
  }
  if (!fs.existsSync(resolved)) {
    throw new Error("安装包文件不存在，请重新下载");
  }
  const actual = await hashFileSha256(resolved);
  if (actual !== expected) {
    throw new Error("安装包完整性校验失败，禁止启动");
  }
  const child = spawnImpl(resolved, [], {
    detached: true,
    stdio: "ignore",
  });
  if (child && typeof child.unref === "function") child.unref();
  return { launched: true, installerPath: resolved, sha256: actual };
}

module.exports = {
  MAX_INSTALLER_BYTES,
  compareVersions,
  checkForUpdate,
  downloadAndVerifyUpdate,
  launchVerifiedInstaller,
  hashFileSha256,
};
