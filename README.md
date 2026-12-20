# bcn-ticket-watcher

> **WYŁĄCZONY.** Workflowy są w folderze `disabled/`. Żeby włączyć ponownie, przenieś je z powrotem
> do `.github/workflows/` i uruchom „Watch tickets” → Run workflow.

Co 15 sekund sprawdza strony z dorsalami na Hyundai Mitja Marató Barcelona 2027
(oficjalny transfer na rpmsports.es oraz relaybib.com – lista `SITES` w `watcher.py`)
i wysyła powiadomienie przez [ntfy](https://ntfy.sh), gdy treść strony się zmieni
(np. pojawi się numer do odkupienia).

- Pierwsze uruchomienie wysyła powiadomienie „uruchomiony” z aktualnym tekstem strony – sprawdź, czy wygląda sensownie.
- Alarm (priorytet **urgent**) tylko gdy na liście pojawi się nowy dorsal (wiersz `REF…`).
  Zniknięcie dorsala i inne zmiany strony są tylko logowane (ze zrzutem), bez powiadomienia.
- Strony błędów (np. Cloudflare 520) liczą się jako błąd sprawdzenia, nie jako zmiana.
- Każde uruchomienie na koniec samo odpala następne (GitHub uruchamia harmonogram nieregularnie).
- Przy każdej zmianie (i przy starcie) robi zrzut całej strony (nie jest wysyłany w powiadomieniach)
  i zapisuje go w folderze [`screenshots/`](screenshots/) w tym repo (`..._BILETY.png` = pojawiła się nowa treść).
- Każde sprawdzenie jest zapisywane w dziennym logu [`logs/RRRR-MM-DD.log`](logs/) (czas polski), np.
  `2026-12-08 14:03:01 | bez zmian`. Log i status trafiają do repo co minutę oraz od razu przy każdej zmianie.
- 10 błędów z rzędu → jedno powiadomienie o błędzie.

## Uruchomienie na GitHub Actions (za darmo)

1. Repo musi być **publiczne** (prywatne ma limit 2000 min/mies., a to zużywa ~43 000).
2. Settings → Secrets and variables → Actions → New repository secret:
   `NTFY_TOPIC` = nazwa Twojego tematu ntfy (temat jest w sekrecie, więc nie widać go w publicznym repo).
3. Zakładka Actions → „Watch tickets” → **Run workflow** (pierwsze uruchomienie ręcznie).
   Każdy przebieg sprawdza co 15 s przez ~5h50m i sam uruchamia następny.
   Żeby od razu uruchomić nową wersję kodu: anuluj trwające uruchomienie, a potem Run workflow.

## Lokalnie

```bash
pip install -r requirements.txt && playwright install chromium
NTFY_TOPIC=twoj-temat python watcher.py
```

## Strona statusu na Vercelu (dla agenta, np. Instinct)

Obserwator zapisuje `status.json` (commit od razu przy zmianie). Folder [`status-page/`](status-page/)
to mała strona na Vercela, która go czyta:

- `/` – HTML: „BILETY DOSTĘPNE: TAK/NIE”, linia `STATUS: TICKETS_AVAILABLE` lub `STATUS: NO_TICKETS`,
  lista nowych pozycji i link do oficjalnej strony (`id="official"`).
- `/api/status` – to samo jako JSON.

Wdrożenie: Vercel → Add New Project → import tego repo → **Root Directory: `status-page`** → Deploy.
W Environment Variables dodaj `GITHUB_TOKEN` (fine-grained token, tylko odczyt „Contents” tego repo) –
bez niego API GitHuba pozwala na 60 zapytań/h i strona może pokazywać status z opóźnieniem do 5 min.
