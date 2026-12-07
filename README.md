# bcn-ticket-watcher

Co minutę sprawdza stronę transferu numerów na Hyundai Mitja Marató Barcelona 2027
i wysyła powiadomienie przez [ntfy](https://ntfy.sh), gdy treść strony się zmieni
(np. pojawi się numer do odkupienia).

- Pierwsze uruchomienie wysyła powiadomienie „uruchomiony” z aktualnym tekstem strony – sprawdź, czy wygląda sensownie.
- Każda zmiana, w której pojawia się nowa treść (np. z pustej listy na cokolwiek) → priorytet **urgent**.
  Zmiana, w której treść tylko znika → zwykły alert (priorytet high).
- Przy każdej zmianie (i przy starcie) robi zrzut całej strony: przychodzi jako załącznik w powiadomieniu ntfy
  i jest zapisywany w folderze [`screenshots/`](screenshots/) w tym repo (`..._BILETY.png` = pojawiła się nowa treść).
- Każde sprawdzenie jest zapisywane w dziennym logu [`logs/RRRR-MM-DD.log`](logs/) (czas polski), np.
  `2026-12-08 14:03:01 | bez zmian`. Log trafia do repo co godzinę oraz od razu przy każdej zmianie.
- 10 błędów z rzędu → jedno powiadomienie o błędzie.

## Uruchomienie na GitHub Actions (za darmo)

1. Repo musi być **publiczne** (prywatne ma limit 2000 min/mies., a to zużywa ~43 000).
2. Settings → Secrets and variables → Actions → New repository secret:
   `NTFY_TOPIC` = nazwa Twojego tematu ntfy (temat jest w sekrecie, więc nie widać go w publicznym repo).
3. Zakładka Actions → „Watch tickets” → **Run workflow** (pierwsze uruchomienie ręcznie).
   Dalej odpala się samo co 5 h i każdy przebieg sprawdza co 60 s.

## Lokalnie

```bash
pip install -r requirements.txt && playwright install chromium
NTFY_TOPIC=twoj-temat python watcher.py
```
