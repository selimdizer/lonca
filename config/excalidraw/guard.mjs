// Loaded with `node --import` into the pinned canvas server and its command line (bin/lonca_excalidraw.py). Upstream has no
// authentication and answers every origin, so any web page or local user could read and change the drawings.
// The key in LONCA_CANVAS_KEY_FILE never leaves this machine's files: clients send a pass derived from it, and the server
// proves with it who it is, so a program that took the port learns nothing and cannot pose as the canvas.
import { createHash, createHmac, randomBytes, timingSafeEqual } from 'node:crypto';
import { readFileSync } from 'node:fs';
import http from 'node:http';
import path from 'node:path';

const { LONCA_CANVAS_KEY_FILE, LONCA_CANVAS_PROJECT, LONCA_CANVAS_VERSION, EXPRESS_SERVER_URL, PORT } = process.env;
const KEY = readFileSync(LONCA_CANVAS_KEY_FILE, 'utf8').trim();
if (KEY.length < 32) throw new Error(`no key in ${LONCA_CANVAS_KEY_FILE}`);
const sign = text => createHmac('sha256', KEY).update(text).digest('hex');
// The server's own: a new pass at every start, so a cookie that leaked after a stop is worth nothing at the next one.
const SESSION = randomBytes(16).toString('hex');
const PASS = sign(`pass:${SESSION}`);
// What the canvas signs about itself: port, project, pid, version, session. lonca_excalidraw.py reads the same.
const STATE = /^([0-9]+):([0-9a-f]{16}):[0-9]+:[0-9a-f]{12}:([0-9a-f]{32})$/;
const REFUSED = 97;   // the exit status lonca_excalidraw.py turns into its message
const COOKIE =`lonca_canvas_${PORT}`;   // browsers share cookies between the ports of a host

const FONTS = new Map([['Excalifont', 'Excalifont-Regular'], ['Virgil', 'Virgil-Regular'],
  ['Cascadia', 'CascadiaCode-Regular'], ['Liberation', 'LiberationSans-Regular']]);
const SCRIPT = 'window.EXCALIDRAW_ASSET_PATH="/"';   // the page fetches fonts from here instead of esm.sh
const CSP = [
  "default-src 'self'", `script-src 'self' 'sha256-${createHash('sha256').update(SCRIPT).digest('base64')}' 'wasm-unsafe-eval'`,
  "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob:", "font-src 'self' data:", "connect-src 'self' data: blob:",
  "worker-src 'self' blob:", "object-src 'none'", "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'",
].join('; ');

const same = (a, b) => timingSafeEqual(Buffer.from(sign(a)), Buffer.from(sign(b)));

/** One request and its whole answer. */
function ask(agent, url, options, body) {
  return new Promise((resolve, reject) => {
    const req = http.request(url, { ...options, agent }, async res => {
      try {
        resolve({ status: res.statusCode, statusText: res.statusMessage, headers: res.headers, body: Buffer.concat(await res.toArray()) });
      } catch (error) { reject(error); }
    });
    req.on('error', reject);
    req.end(body);
  });
}

// The command line talks to this canvas only: an upload has no way out, whatever address it is given. Before each request
// the program on the port must sign a fresh number, and the request goes over that same connection or not at all: a check
// on a connection of its own would leave time for another program to take the port in between.
globalThis.fetch = async (input, init = {}) => {
  const url = new URL(input);
  if (url.origin !== new URL(EXPRESS_SERVER_URL).origin) throw new Error(`refused: ${url.origin} is not this project's canvas`);
  const agent = new http.Agent({ keepAlive: true, maxSockets: 1 });
  const connect = agent.createConnection;
  let socket;
  agent.createConnection = function (options, done) {
    if (socket) return void done(new Error('the canvas closed the connection'));
    return socket = connect.call(this, options);
  };
  try {
    const nonce = randomBytes(16).toString('hex');
    let proven = false, pass;
    try {
      const { headers } = await ask(agent, url.origin, { method: 'HEAD', headers: { 'X-Lonca-Nonce': nonce }, signal: AbortSignal.timeout(5000) });
      const state = headers['x-lonca-canvas'] ?? '';
      const [, port, project, session] = state.match(STATE) ?? [];
      proven = port === url.port && project === LONCA_CANVAS_PROJECT && same(headers['x-lonca-proof'] ?? '', sign(`proof:${nonce}:${state}`));
      pass = sign(`pass:${session}`);
    } catch (error) {
      if (error.code === 'ECONNREFUSED') throw error;   // nothing listens: the tool starts the canvas
    }
    // Not an error the tool could catch: it would go on, and some of its commands would report success.
    if (!proven) process.exit(REFUSED);
    const headers = { ...Object.fromEntries(new Headers(init.headers)), 'X-Lonca-Pass': pass };
    const answer = await ask(agent, url, { method: init.method, headers, signal: init.signal }, init.body);
    return new Response(answer.body.length ? answer.body : null, { status: answer.status, statusText: answer.statusText, headers: { 'Content-Type': answer.headers['content-type'] ?? '' } });
  } finally {
    agent.destroy();
  }
};

function samePage(req) {
  const { host = '', origin } = req.headers;
  const { hostname } = new URL(`http://${host}`);
  // *.ts.net: the name `tailscale serve` forwards; nobody can point a name there at this machine's loopback address.
  if (!['127.0.0.1', 'localhost', '[::1]'].includes(hostname) && !hostname.endsWith('.ts.net')) return false;
  if (origin !== undefined && new URL(origin).host !== host) return false;
  // Images and scripts carry no Origin. A link to the page itself may come from anywhere.
  if (!['cross-site', 'same-site'].includes(req.headers['sec-fetch-site'])) return true;
  return req.method === 'GET' && /^\/(\?|$)/.test(req.url) && req.headers['sec-fetch-mode'] === 'navigate' && req.headers['sec-fetch-dest'] === 'document';
}

const isPass = value => typeof value === 'string' && same(value, PASS);

function hasPass({ headers }) {
  const cookie = (headers.cookie ?? '').split(';').map(c => c.trim()).find(c => c.startsWith(`${COOKIE}=`));
  return isPass(headers['x-lonca-pass']) || isPass(cookie?.slice(COOKIE.length + 1));
}

function send(res, status, type, body, headers = {}) {
  res.writeHead(status, { 'Content-Type': type, ...headers });
  res.end(body);
}

/** Answers what the guard itself decides; true means the request goes on to the canvas. */
function guard(req, res) {
  if (!samePage(req)) return send(res, 403, 'text/plain', 'Refused: not this canvas\'s own page.\n');
  const nonce = req.headers['x-lonca-nonce'];
  if (nonce !== undefined) {
    // No free text gets signed: a nonce with fields of its own could make this canvas's answer look like another port's.
    if (!/^[0-9a-f]{32}$/.test(nonce)) return send(res, 400, 'text/plain', 'Bad nonce.\n');
    const state = `${PORT}:${LONCA_CANVAS_PROJECT}:${process.pid}:${LONCA_CANVAS_VERSION}:${SESSION}`;
    // with a length, or Node's client closes the connection after the answer to a HEAD
    return send(res, 200, 'text/plain', '', { 'Content-Length': 0, 'X-Lonca-Canvas': state, 'X-Lonca-Proof': sign(`proof:${nonce}:${state}`) });
  }
  const url = new URL(req.url, 'http://localhost');
  if (req.method === 'GET' && url.pathname === '/' && isPass(url.searchParams.get('token'))) {
    url.searchParams.delete('token');
    return send(res, 303, 'text/plain', '', { Location: `/${url.search}`, 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
      'Set-Cookie': `${COOKIE}=${PASS}; HttpOnly; SameSite=Lax; Path=/` });
  }
  if (!hasPass(req)) return send(res, 401, 'text/plain', 'Run `lonca excalidraw open` and open the full address it prints; it is a new one after every start.\n');
  res.setHeader('Content-Security-Policy', CSP);
  const root = path.dirname(path.dirname(process.argv[1]));   // <package>/dist/server.js
  if (req.method === 'GET' && (url.pathname === '/' || url.pathname === '/index.html')) {
    const page = readFileSync(path.join(root, 'dist/frontend/index.html'), 'utf8');
    return send(res, 200, 'text/html; charset=utf-8', page.replace('<head>', `<head><script>${SCRIPT}</script>`));
  }
  const font = FONTS.get(url.pathname.match(/^\/fonts\/(\w+)\//)?.[1]);
  if (font) return send(res, 200, 'font/ttf', readFileSync(path.join(root, 'assets/fonts', `${font}.ttf`)));
  return true;
}

const emit = http.Server.prototype.emit;
http.Server.prototype.emit = function (event, req, res, ...rest) {
  if (event !== 'request' && event !== 'upgrade') return emit.call(this, event, req, res, ...rest);
  try {
    if (event === 'request') return guard(req, res) === true ? emit.call(this, event, req, res, ...rest) : true;
    res.on('error', () => res.destroy());
    return samePage(req) && hasPass(req) ? emit.call(this, event, req, res, ...rest) : res.destroy();
  } catch {   // a malformed request ends itself, never the server and the drawings in it
    if (event === 'request' && !res.headersSent) return send(res, 400, 'text/plain', 'Bad request.\n');
    return res.destroy();
  }
};
