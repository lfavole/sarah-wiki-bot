import http from 'node:http';

const PORT = Number(process.env.PORT) || 3000;
const HOST = '0.0.0.0';
const WIKI_URL = 'https://sarah-wiki.lfavole.fr/wiki/Accueil';

const server = http.createServer((req, res) => {
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    res.writeHead(405, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end('Method Not Allowed');
    return;
  }

  res.writeHead(302, {
    Location: WIKI_URL,
    'Cache-Control': 'no-cache, no-store, must-revalidate',
  });

  if (req.method === 'HEAD') {
    res.end();
  } else {
    res.end(
      `<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=${WIKI_URL}"><title>Redirection vers Wiki Sara'h</title></head><body><p>Redirection vers <a href="${WIKI_URL}">${WIKI_URL}</a>...</p></body></html>`
    );
  }
});

server.listen(PORT, HOST, () => {
  console.log(`Server running at http://${HOST}:${PORT}/ -> ${WIKI_URL}`);
});
