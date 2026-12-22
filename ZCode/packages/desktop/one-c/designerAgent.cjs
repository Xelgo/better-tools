const { generateKeyPairSync } = require("node:crypto");
const { readFileSync, writeFileSync } = require("node:fs");
const { createInterface } = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");
const ssh2 = require("ssh2");

const SSH_READY_TIMEOUT = 20_000;
const STARTUP_RETRY_WINDOW = 20_000;

let client, stream, pending;
let buffer = "";
let depth = 0, quoted = false, escaped = false;
let closing = false;

function fail(error) {
  if (pending) {
    pending.reject(error);
    pending = undefined;
  }
}

function disconnect(error) {
  if (closing) return;
  closing = true;
  if (pending) {
    fail(error);
  } else {
    process.stdout.write(JSON.stringify({ error: error.message }) + "\n", () => process.exit(1));
  }
}

function deliver(frame) {
  if (!Array.isArray(frame) || !pending) return;
  pending.messages.push(...frame);
  if (frame.some(message => ["success", "error", "canceled", "cancel", "question"].includes(message.type))) {
    pending.resolve(pending.messages);
    pending = undefined;
  }
}

function receive(chunk) {
  for (const char of chunk) {
    if (!depth && char !== "[") continue;
    buffer += char;
    if (escaped) escaped = false;
    else if (quoted && char === "\\") escaped = true;
    else if (char === '"') quoted = !quoted;
    else if (!quoted && char === "[") depth++;
    else if (!quoted && char === "]" && --depth === 0) finishFrame();
  }
}

function finishFrame() {
  let frame;
  try {
    frame = JSON.parse(buffer);
  } catch {
    disconnect(new Error("Агент 1С вернул некорректный JSON"));
    return;
  } finally {
    buffer = "";
  }
  deliver(frame);
}

function connectOnce(connection, { port, user, password }, publicKey) {
  return new Promise((resolve, reject) => {
    connection.on("error", reject);
    connection.on("close", () => reject(Object.assign(new Error("Агент 1С закрыл SSH"), { code: "ECONNRESET" })));
    connection.on("ready", () => connection.shell(false, (error, channel) => error ? reject(error) : resolve(channel)));
    connection.on("keyboard-interactive", (_name, _instruction, _lang, prompts, reply) => {
      reply(prompts.length === 1 && !prompts[0].echo ? [password] : []);
    });
    connection.connect({ host: "127.0.0.1", port, username: user, password, tryKeyboard: true,
      // 大型文件库初始化和登录可能较慢，给每次 SSH 认证完整的等待时间。
      readyTimeout: SSH_READY_TIMEOUT,
      hostVerifier: key => key.equals(publicKey) });
  });
}

async function connect(body) {
  const publicKey = ssh2.utils.parseKey(readFileSync(body.key)).getPublicSSH();
  const deadline = performance.now() + STARTUP_RETRY_WINDOW;
  for (;;) {
    client = new ssh2.Client();
    try {
      stream = await connectOnce(client, body, publicKey);
      break;
    } catch (error) {
      client.end();
      if (performance.now() >= deadline || !["ECONNREFUSED", "ECONNRESET"].includes(error.code)) {
        throw error;
      }
      await delay(200);
    }
  }
  client.on("error", disconnect);
  stream.setEncoding("utf8").on("data", receive);
  stream.on("error", disconnect);
  stream.on("close", () => disconnect(new Error("Агент 1С закрыл SSH-канал")));
  stream.stderr.resume();
}

function probeFileRoot(name) {
  if (!/^bt-files-[a-f0-9]{32}$/.test(name)) throw new Error("Некорректное имя проверочной папки агента 1С");
  return new Promise((resolve, reject) => {
    client.sftp((error, sftp) => {
      if (error) return reject(error);
      sftp.mkdir("/" + name, mkdirError => {
        sftp.end();
        if (mkdirError) reject(mkdirError);
        else resolve();
      });
    });
  });
}

async function request(body) {
  if (body.key && !body.port) {
    const { privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048,
      privateKeyEncoding: { type: "pkcs1", format: "pem" },
      publicKeyEncoding: { type: "spki", format: "pem" } });
    writeFileSync(body.key, privateKey, { flag: "wx", mode: 0o600 });
  } else if (body.port) {
    await connect(body);
  } else if (body.probe) {
    await probeFileRoot(body.probe);
  } else {
    return await new Promise((resolve, reject) => {
      pending = { resolve, reject, messages: [] };
      stream.write(body.command + "\n", error => { if (error) fail(error); });
    });
  }
  return [];
}

async function main() {
  try {
    for await (const line of createInterface({ input: process.stdin })) {
      try {
        process.stdout.write(JSON.stringify({ messages: await request(JSON.parse(line)) }) + "\n");
      } catch (error) {
        process.stdout.write(JSON.stringify({ error: error.message }) + "\n");
        break;
      }
    }
  } finally {
    closing = true;
    client?.end();
  }
}

void main();
