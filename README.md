# bcn-ticket-watcher

Co 15 sekund sprawdza stronę transferu numerów na Hyundai Mitja Marató Barcelona 2027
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

## Pushover (najszybszy – polecany)

Dostarcza w ~1 s, a alert o nowym bilecie dzwoni co 30 s, aż go potwierdzisz (także w trybie cichym).
Aplikacja kosztuje jednorazowo ok. 5 USD (30 dni za darmo).

1. Zainstaluj **Pushover** (iOS/Android) i załóż konto – na ekranie głównym aplikacji/na pushover.net jest **User Key**.
2. Na https://pushover.net/apps/build utwórz aplikację (np. „BCN bilety”) – dostaniesz **API Token**.
3. Sekrety repo: `PUSHOVER_USER_KEY` i `PUSHOVER_APP_TOKEN`.
4. iPhone: w ustawieniach Pushover włącz **Critical Alerts**, żeby alarm dzwonił przy wyciszonym telefonie.

Wszystkie kanały wysyłane są równolegle.

## Telegram (drugi, bardziej niezawodny kanał)

1. W Telegramie napisz do **@BotFather** → `/newbot` → podaj nazwę → dostaniesz **token** (np. `123456:ABC...`).
2. Napisz cokolwiek do swojego nowego bota (inaczej bot nie może do Ciebie pisać).
3. Otwórz `https://api.telegram.org/bot<TOKEN>/getUpdates` – w odpowiedzi znajdź `"chat":{"id":...}` – to **chat id**.
4. Dodaj sekrety repo: `TELEGRAM_BOT_TOKEN` i `TELEGRAM_CHAT_ID`.
5. Actions → **Test notification** → Run workflow – powinno przyjść na ntfy i na Telegram.

Powiadomienia idą wszystkimi skonfigurowanymi kanałami naraz.

## WhatsApp / Messenger (przez CallMeBot, tylko tekst)

Darmowa usługa https://www.callmebot.com – aktualny numer bota i instrukcje są na ich stronie.

**WhatsApp:** dodaj numer bota CallMeBot do kontaktów, wyślij mu na WhatsAppie
`I allow callmebot to send me messages` – odpisze Twoim **apikey**.
Sekrety repo: `WHATSAPP_PHONE` (Twój numer z kierunkowym, np. `+48600123456`) i `WHATSAPP_APIKEY`.

**Messenger:** napisz do CallMeBot na Messengerze (link na ich stronie) `create apikey` – odpisze **apikey**.
Sekret repo: `MESSENGER_APIKEY`.

Sprawdź: Actions → **Test notification** → Run workflow.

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
