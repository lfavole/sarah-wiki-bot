import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const PORT = Number(process.env.PORT) || 3000;
const HOST = '0.0.0.0';
const WIKI_URL = 'https://sarah-wiki.lfavole.fr/wiki/Accueil';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const INDEX_PATH = path.join(__dirname, 'index.html');

const FALLBACK_HTML = `<!doctype html>
<html lang="fr">
  <head>
    <meta charset="utf-8" />
    <meta http-equiv="refresh" content="0; url=${WIKI_URL}" />
    <title>Redirection vers Wiki Sara'h</title>
    <script>window.location.replace(${JSON.stringify(WIKI_URL)});</script>
  </head>
  <body>
    <p>Redirection vers <a href="${WIKI_URL}">${WIKI_URL}</a>...</p>
  </body>
</html>`;

let indexHtml = FALLBACK_HTML;
try {
  indexHtml = fs.readFileSync(INDEX_PATH, 'utf-8');
} catch {
  // Fallback HTML used if index.html is absent
}

const server = http.createServer((req, res) => {
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    res.writeHead(405, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end('Method Not Allowed');
    return;
  }

  if (req.url === '/health' || req.url === '/healthz') {
    res.writeHead(200, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end(req.method === 'HEAD' ? undefined : 'ok');
    return;
  }

  res.writeHead(200, {
    'Content-Type': 'text/html; charset=utf-8',
    'Cache-Control': 'no-cache, no-store, must-revalidate',
  });

  if (req.method === 'HEAD') {
    res.end();
  } else {
    res.end(indexHtml);
  }
});

server.listen(PORT, HOST, () => {
  console.log(`Server running at http://${HOST}:${PORT}/ -> ${WIKI_URL}`);
});
