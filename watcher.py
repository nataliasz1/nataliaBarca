"""Sprawdza co kilkanaście sekund strony z dorsalami i wysyła powiadomienie ntfy, gdy pojawi się nowy dorsal."""
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

# Obserwowane strony.
#   ticket_re – wzorzec linii, która oznacza jeden dorsal na liście (klucz = dopasowany tekst)
#   markers   – przynajmniej jeden musi być w tekście; inaczej to strona błędu (np. Cloudflare), a nie lista
SITES = [
    {
        "name": "rpmsports",
        "url": "https://inscripciones.rpmsports.es/es/evento/hyundai-mitja-marato-barcelona-by-brooks-2027/transfer-registration",
        "ticket_re": r"\bREF\d+\b",
        "key": "match",  # dorsal identyfikowany numerem REF…
        "markers": ["MarketPlace", "Dorsales disponibles"],
    },
    {
        "name": "relaybib",
        "url": "https://www.relaybib.com/en/races/mitja-marato-barcelona-2027",
        # Nagłówek listy: "AVAILABLE ENTRIES (0)" – alarm, gdy liczba wzrośnie.
        "count_re": r"AVAILABLE ENTRIES \((\d+)\)",
        # fragment strony z ogłoszeniami (do treści powiadomienia)
        "section": [r"AVAILABLE ENTRIES", r"TRANSFER QUESTIONS|TRANSFER RULES"],
        "markers": ["AVAILABLE ENTRIES"],
    },
]
if os.environ.get("WATCH_URL"):  # do testów lokalnych: jedna strona o strukturze jak rpmsports
    SITES = [dict(SITES[0], url=os.environ["WATCH_URL"])]
if os.environ.get("SITES_JSON"):  # do testów: pełna lista stron
    SITES = json.loads(os.environ["SITES_JSON"])

MAIN_URL = SITES[0]["url"]
NTFY_TOPIC = os.environ["NTFY_TOPIC"]
NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
INTERVAL = int(os.environ.get("INTERVAL_SECONDS", "60"))
RUN_MINUTES = float(os.environ.get("RUN_MINUTES", "0"))  # 0 = bez końca
STATE_FILE = Path(os.environ.get("STATE_FILE", "state/state.json"))
SCREENSHOT_DIR = Path(os.environ.get("SCREENSHOT_DIR", "screenshots"))
SAVE_TO_GIT = os.environ.get("SAVE_TO_GIT") == "1"  # na GitHub Actions: commituj zrzuty do repo
LOG_DIR = Path(os.environ.get("LOG_DIR", "logs"))
LOG_PUSH_EVERY = int(os.environ.get("LOG_PUSH_EVERY", "60"))  # co ile rund wypchnąć log do repo
STATUS_FILE = Path(os.environ.get("STATUS_FILE", "status.json"))  # czytany przez stronę na Vercelu
ERROR_ALERT_AFTER = 10  # tyle nieudanych prób z rzędu (dla jednej strony) = powiadomienie o błędzie


def notify(title: str, message: str, priority: str = "default", tags: str = "", click: str = MAIN_URL) -> None:
    """Powiadomienie przez ntfy (tytuł i tagi w parametrach URL – omija problem z UTF-8 w nagłówkach)."""
    from urllib.parse import urlencode

    qs = urlencode({"title": title, "priority": priority, "tags": tags, "click": click})
    urllib.request.urlopen(
        urllib.request.Request(f"{NTFY_SERVER}/{NTFY_TOPIC}?{qs}", data=message[:3500].encode("utf-8"), method="POST"),
        timeout=30,
    ).read()


def take_screenshot(page, label: str) -> Path | None:
    try:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_{label}.png"
        page.bring_to_front()  # zrzut karty w tle potrafi się zawiesić
        page.screenshot(path=str(path), full_page=True, timeout=10_000)
        print("Zrzut ekranu:", path)
        return path
    except Exception as e:  # noqa: BLE001
        print("Nie udało się zrobić zrzutu:", e, file=sys.stderr)
        return None


def save_to_git(paths: list[Path], msg: str) -> None:
    if not SAVE_TO_GIT:
        return
    try:
        run = lambda *a: subprocess.run(["git", *a], check=True, capture_output=True, timeout=120)  # noqa: E731
        run("add", *[str(p) for p in paths if p and p.exists()])
        if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode == 0:
            return  # nic nowego
        run("commit", "-m", msg)
        for _ in range(3):
            try:
                run("pull", "--rebase", "-q")
                run("push", "-q")
                break
            except subprocess.CalledProcessError:
                time.sleep(5)
    except Exception as e:  # noqa: BLE001
        print("Nie udało się zapisać w repo:", e, file=sys.stderr)


def log(status: str) -> Path:
    """Dopisuje linię do dziennego logu, np. logs/2026-12-08.log: '2026-12-08 14:03:01 | [rpmsports] bez zmian'."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"{time.strftime('%Y-%m-%d')}.log"
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {status}"
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)
    return path


def write_status(status: dict, site_states: dict) -> None:
    """Aktualizuje status.json – to, co pokazuje strona statusu na Vercelu (łącznie dla wszystkich stron)."""
    lines, url = [], MAIN_URL
    for site in SITES:
        tickets = site_states.get(site["name"], {}).get("tickets") or {}
        if tickets and url == MAIN_URL and not lines:
            url = site["url"]  # link prowadzi do strony, na której są dorsale
        lines += [f"[{site['name']}] {t}" for t in tickets.values()]
    available = bool(lines)
    if available != status.get("tickets_available") or lines != status.get("new_lines"):
        status["changed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    status.update(
        tickets_available=available,
        new_lines=lines[:20],
        url=url,
        sites={s["name"]: s["url"] for s in SITES},
        last_checked=time.strftime("%Y-%m-%d %H:%M:%S"),
    )
    STATUS_FILE.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_status() -> dict:
    try:
        return json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"tickets_available": False, "changed_at": None, "new_lines": []}


def normalize(text: str) -> str:
    lines = [re.sub(r"\s+", " ", l).strip() for l in text.splitlines()]
    return "\n".join(l for l in lines if l)


def fetch_text(page, url: str) -> str:
    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    try:
        # dociągnij treść ładowaną przez JavaScript; niektóre strony nigdy nie są "idle" – wtedy nie czekamy dłużej
        page.wait_for_load_state("networkidle", timeout=10_000)
    except Exception:
        pass
    # zamknij ewentualny baner cookies, żeby nie zaśmiecał tekstu
    # (count() nie czeka – sprawdza tylko, czy przycisk jest, więc nie spowalnia każdego sprawdzenia)
    for label in ("Aceptar", "Accept", "Acepto", "Accept all", "Aceptar todo"):
        try:
            button = page.get_by_role("button", name=label, exact=True)
            if button.count():
                button.first.click(timeout=1000)
                break
        except Exception:
            pass
    main = page.locator("main")
    text = main.first.inner_text() if main.count() else page.locator("body").inner_text()
    return normalize(text)


class BadPage(Exception):
    """Strona błędu (np. Cloudflare 520) zamiast listy dorsali – nie traktujemy tego jako zmiany."""


def parse_tickets(site: dict, text: str) -> dict:
    """Zwraca słownik {klucz: opis} – jeden wpis na dostępny dorsal/ogłoszenie."""
    if not any(m.lower() in text.lower() for m in site["markers"]):
        raise BadPage("strona bez listy dorsali: " + " ".join(text.splitlines()[:3])[:120])
    if "count_re" in site:
        m = re.search(site["count_re"], text, re.I)
        if not m:
            raise BadPage("brak licznika ogłoszeń na stronie")
        count = int(m.group(1))
        summary = ""
        if count:
            start, end = site["section"]
            sec = re.search(f"(?:{start})(.*?)(?:{end})", text, re.I | re.S)
            summary = " · ".join((sec.group(1) if sec else "").split("\n"))[:600]
        return {f"#{i + 1}": f"ogłoszeń: {count} – {summary}" for i in range(count)}
    pattern = re.compile(site["ticket_re"])
    tickets = {}
    for line in text.splitlines():
        m = pattern.search(line)
        if m:
            tickets[m.group(0) if site.get("key", "match") == "match" else line] = line
    return tickets


def load_state() -> dict:
    try:
        state = json.loads(STATE_FILE.read_text())
    except Exception:
        return {"sites": {}}
    if "sites" not in state:
        # stan z wersji obserwującej tylko rpmsports
        old = {k: state[k] for k in ("hash", "tickets") if k in state}
        state = {"sites": {"rpmsports": old} if old else {}}
    return state


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False))


def check_site(site: dict, page, st: dict, publish_status) -> None:
    """Jedno sprawdzenie jednej strony. st = zapisany stan tej strony (modyfikowany na miejscu).
    publish_status() zapisuje status.json i zwraca jego ścieżkę (do commita razem z alertem)."""
    name = site["name"]
    text = fetch_text(page, site["url"])
    tickets = parse_tickets(site, text)
    h = hashlib.sha256(text.encode()).hexdigest()
    first = "tickets" not in st

    if first:
        # pierwsze sprawdzenie tej strony – zapisz stan bazowy (i zrzut, żeby było widać, jak wygląda strona)
        shot = take_screenshot(page, f"{name}_start")
        save_to_git([shot, log(f"[{name}] START – ogłoszeń/dorsali teraz: {len(tickets)}")],
                    f"Zrzut ekranu: {name} – stan bazowy")
        if tickets:
            print("\n".join(tickets.values()))
            try:
                notify(f"Obserwator: {name} – na liście jest już {len(tickets)}",
                       "\n".join(dict.fromkeys(tickets.values()))[:1200], tags="eyes", click=site["url"])
            except Exception as e:  # noqa: BLE001
                log(f"[{name}] BŁĄD POWIADOMIENIA: {str(e)[:150]}")
        prev = tickets  # to, co już jest na starcie, nie jest nowe
    else:
        prev = st["tickets"]

    appeared = {k: v for k, v in tickets.items() if k not in prev}
    gone = {k: v for k, v in prev.items() if k not in tickets}

    if appeared:
        # najpierw alert (liczy się każda sekunda), potem zrzut i log
        try:
            notify(f"🎟️ Bilet dostępny – {name}!", "\n".join(dict.fromkeys(appeared.values()))[:1200],
                   priority="urgent", tags="rotating_light", click=site["url"])
        except Exception as e:  # noqa: BLE001
            log(f"[{name}] BŁĄD POWIADOMIENIA: {str(e)[:150]}")
    if appeared or gone:
        shot = take_screenshot(page, f"{name}_" + ("BILETY" if appeared else "zniknal"))
        parts = [f"NOWY BILET: {'; '.join(dict.fromkeys(appeared.values()))}" if appeared else "",
                 f"zniknął: {'; '.join(gone)}" if gone else ""]
        logfile = log(f"[{name}] ZMIANA – " + " | ".join(p for p in parts if p)[:250])
        st.update(tickets=tickets, hash=h)  # status ma już widzieć nowy stan
        save_to_git([shot, logfile, publish_status()], f"Zrzut ekranu: {name} – " + ("nowy bilet!" if appeared else "bilet zniknął"))
    elif not first and h != st.get("hash"):
        # inna zmiana na stronie (bez nowych dorsali) – tylko log i zrzut, bez alarmu
        shot = take_screenshot(page, f"{name}_inna-zmiana")
        save_to_git([shot, log(f"[{name}] zmiana strony bez nowych biletów")], f"Zrzut ekranu: {name} – inna zmiana")
    elif not first:
        log(f"[{name}] bez zmian")

    st.update(tickets=tickets, hash=h, errors=0, error_alert_sent=False)


def main() -> None:
    # GitHub przy anulowaniu wysyła SIGINT/SIGTERM – zamieniamy na wyjątek, żeby zapisać log przed wyjściem
    def _stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _stop)

    state = load_state()
    status = load_status()
    deadline = time.time() + RUN_MINUTES * 60 if RUN_MINUTES else None

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        ctx = browser.new_context(
            locale="es-ES",
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
            ),
        )
        pages = {s["name"]: ctx.new_page() for s in SITES}  # każda strona we własnej karcie
        rounds = 0

        try:
            while deadline is None or time.time() < deadline:
                started = time.time()
                for site in SITES:
                    name = site["name"]
                    st = state["sites"].setdefault(name, {})
                    try:
                        check_site(site, pages[name], st,
                                   lambda: (write_status(status, state["sites"]), STATUS_FILE)[1])
                    except Exception as e:  # noqa: BLE001
                        st["errors"] = st.get("errors", 0) + 1
                        log(f"[{name}] BŁĄD ({st['errors']} z rzędu): {str(e).splitlines()[0][:150]}")
                        if st["errors"] >= ERROR_ALERT_AFTER and not st.get("error_alert_sent"):
                            try:
                                notify(f"Obserwator biletów: błąd ({name})",
                                       f"{st['errors']} nieudanych prób z rzędu:\n{e}", tags="x", click=site["url"])
                                st["error_alert_sent"] = True
                            except Exception:
                                pass
                        try:
                            pages[name].close()
                        except Exception:
                            pass
                        pages[name] = ctx.new_page()
                    save_state(state)
                    write_status(status, state["sites"])

                rounds += 1
                # po pierwszej rundzie od razu wyślij status (strona na Vercelu), potem co LOG_PUSH_EVERY rund
                if rounds == 1 or rounds % LOG_PUSH_EVERY == 0:
                    save_to_git([STATUS_FILE, *sorted(LOG_DIR.glob("*.log"))[-2:]], "Log sprawdzeń")

                time.sleep(max(0, INTERVAL - (time.time() - started)))

        except KeyboardInterrupt:
            log("przerwano (zastąpione nowym uruchomieniem)")
        finally:
            save_to_git([STATUS_FILE, *sorted(LOG_DIR.glob("*.log"))[-2:]], "Log sprawdzeń")
            try:
                browser.close()
            except Exception:
                pass


if __name__ == "__main__":
    main()
