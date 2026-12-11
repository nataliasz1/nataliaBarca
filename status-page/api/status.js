// Strona statusu dla agenta (np. Instinct): czyta status.json z repo na GitHubie,
// który obserwator aktualizuje od razu po wykryciu zmiany.
//   GET /            -> prosta strona HTML (TAK/NIE)
//   GET /api/status  -> JSON
const OWNER = process.env.GITHUB_OWNER || "nataliasz1";
const REPO = process.env.GITHUB_REPO || "nataliaBarca";
const BRANCH = process.env.GITHUB_BRANCH || "main";

async function loadStatus() {
  const headers = { Accept: "application/vnd.github.raw+json", "User-Agent": "ticket-status-page" };
  if (process.env.GITHUB_TOKEN) headers.Authorization = `Bearer ${process.env.GITHUB_TOKEN}`;
  // API GitHuba jest aktualne od razu (raw.githubusercontent.com cache'uje do 5 min)
  let res = await fetch(
    `https://api.github.com/repos/${OWNER}/${REPO}/contents/status.json?ref=${BRANCH}`,
    { headers, cache: "no-store" }
  );
  if (!res.ok) {
    // np. limit zapytań bez tokenu – zapasowo raw (może być do 5 min opóźnione)
    res = await fetch(`https://raw.githubusercontent.com/${OWNER}/${REPO}/${BRANCH}/status.json`, { cache: "no-store" });
  }
  if (!res.ok) throw new Error(`GitHub HTTP ${res.status}`);
  return res.json();
}

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function hoursSince(ts) {
  // last_checked zapisywany jest w czasie polskim
  const now = new Date(new Date().toLocaleString("en-US", { timeZone: "Europe/Warsaw" }));
  return (now - new Date(String(ts).replace(" ", "T"))) / 36e5;
}

module.exports = async (req, res) => {
  let status;
  try {
    status = await loadStatus();
  } catch (e) {
    status = { error: String(e.message || e) };
  }
  const available = status.tickets_available === true;
  const stale = !status.last_checked || hoursSince(status.last_checked) > 2;
  const code = status.error ? "UNKNOWN" : available ? "TICKETS_AVAILABLE" : "NO_TICKETS";

  // Vercel CDN trzyma odpowiedź 5 s – bilety znikają w <1 min, więc liczy się każda sekunda.
  // Przy tak krótkim cache potrzebny jest GITHUB_TOKEN (bez niego limit 60 zapytań/h do API GitHuba).
  res.setHeader("Cache-Control", "public, s-maxage=5");

  if ((req.url || "").startsWith("/api/status")) {
    res.setHeader("Content-Type", "application/json; charset=utf-8");
    return res.end(JSON.stringify({ status: code, watcher_stale: stale, ...status }, null, 2));
  }

  const lines = (status.new_lines || []).map((l) => `<li>${esc(l)}</li>`).join("");
  res.setHeader("Content-Type", "text/html; charset=utf-8");
  res.end(`<!DOCTYPE html>
<html lang="pl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="10"><title>${available ? "BILETY DOSTĘPNE" : "Brak biletów"} – Mitja Marató BCN</title>
<style>
body{font-family:system-ui,sans-serif;max-width:640px;margin:40px auto;padding:0 16px;line-height:1.5}
.big{font-size:2.2rem;font-weight:700;padding:24px;border-radius:12px;text-align:center}
.yes{background:#d7f5dd;color:#0b6b23}.no{background:#eee;color:#444}.unk{background:#fff3cd;color:#7a5b00}
.warn{color:#a33;font-weight:600}
</style></head><body>
<div id="status" data-status="${code}" class="big ${status.error ? "unk" : available ? "yes" : "no"}">
${status.error ? "STATUS NIEZNANY" : available ? "BILETY DOSTĘPNE: TAK" : "BILETY DOSTĘPNE: NIE"}
</div>
<p><strong>STATUS: ${code}</strong></p>
${status.error ? `<p class="warn">Nie udało się odczytać statusu: ${esc(status.error)}</p>` : ""}
${stale && !status.error ? `<p class="warn">UWAGA: brak sprawdzeń od ponad 2 h – obserwator może nie działać.</p>` : ""}
<p>Ostatnia zmiana: ${esc(status.changed_at || "–")}<br>Ostatnie sprawdzenie zapisane: ${esc(status.last_checked || "–")}</p>
${lines ? `<p>Dostępne teraz:</p><ul>${lines}</ul>` : ""}
<p>${available ? "Dorsale są tutaj" : "Strona"}: <a id="official" href="${esc(status.url)}">${esc(status.url)}</a></p>
${status.sites ? `<p>Obserwowane strony:</p><ul>${Object.entries(status.sites).map(([n, u]) => `<li>${esc(n)}: <a href="${esc(u)}">${esc(u)}</a></li>`).join("")}</ul>` : ""}
<p><a href="https://github.com/${OWNER}/${REPO}/tree/${BRANCH}/screenshots">Zrzuty ekranu</a> · <a href="/api/status">JSON</a></p>
</body></html>`);
};
