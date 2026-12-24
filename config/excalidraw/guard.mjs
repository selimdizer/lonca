// Loaded into the pinned canvas server with `node --import` (bin/lonca_excalidraw.py). The server has no authentication and
// answers every origin (`Access-Control-Allow-Origin: *`), so any web page open in the browser could read and change the
// diagrams. This refuses other origins and rebound host names, names the project the canvas belongs to, keeps the page from
// loading or sending anything outside, and serves the package's own fonts, which the page would fetch from esm.sh.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import http from 'node:http';
import path from 'node:path';

const FONTS = { Excalifont: 'Excalifont-Regular', Virgil: 'Virgil-Regular', Cascadia: 'CascadiaCode-Regular', Liberation: 'LiberationSans-Regular' };
const SCRIPT = 'window.EXCALIDRAW_ASSET_PATH="/"';
const CSP = [
  "default-src 'self'", `script-src 'self' 'sha256-${createHash('sha256').update(SCRIPT).digest('base64')}' 'wasm-unsafe-eval'`,
  "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob:", "font-src 'self' data:", "connect-src 'self' data: blob:",
  "worker-src 'self' blob:", "object-src 'none'", "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'",
].join('; ');

function allowed({ host = '', origin }) {
  try {
    const { hostname } = new URL(`http://${host}`);
    // *.ts.net: the name `tailscale serve` forwards; nobody can point a name there at this machine's loopback address.
    if (!['127.0.0.1', 'localhost', '[::1]'].includes(hostname) && !hostname.endsWith('.ts.net')) return false;
    return origin === undefined || new URL(origin).host === host;
  } catch {
    return false;
  }
}

function send(res, status, type, body) {
  res.writeHead(status, { 'Content-Type': type });
  res.end(body);
}

const emit = http.Server.prototype.emit;
http.Server.prototype.emit = function (event, req, res, ...rest) {
  if (event === 'upgrade' && !allowed(req.headers)) return res.destroy();
  if (event !== 'request') return emit.call(this, event, req, res, ...rest);
  if (!allowed(req.headers)) return send(res, 403, 'text/plain', 'Refused: not this canvas\'s own page.\n');
  res.setHeader('X-Lonca-Canvas', process.env.LONCA_CANVAS ?? '');
  res.setHeader('Content-Security-Policy', CSP);
  const root = path.dirname(path.dirname(process.argv[1]));   // <package>/dist/server.js
  const { pathname } = new URL(req.url, 'http://localhost');
  if (req.method === 'GET' && (pathname === '/' || pathname === '/index.html')) {
    const page = readFileSync(path.join(root, 'dist/frontend/index.html'), 'utf8');
    return send(res, 200, 'text/html; charset=utf-8', page.replace('<head>', `<head><script>${SCRIPT}</script>`));
  }
  const font = FONTS[pathname.match(/^\/fonts\/(\w+)\//)?.[1]];
  if (font) return send(res, 200, 'font/ttf', readFileSync(path.join(root, 'assets/fonts', `${font}.ttf`)));
  return emit.call(this, event, req, res, ...rest);
};
