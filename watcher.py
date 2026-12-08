"""Sprawdza co minutę stronę transferu numerów startowych i wysyła powiadomienie ntfy, gdy coś się zmieni."""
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

URL = os.environ.get(
    "WATCH_URL",
    "https://inscripciones.rpmsports.es/es/evento/hyundai-mitja-marato-barcelona-by-brooks-2027/transfer-registration",
)
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
TELEGRAM_API = os.environ.get("TELEGRAM_API", "https://api.telegram.org")
# WhatsApp / Messenger przez CallMeBot (https://www.callmebot.com) – tylko tekst
WHATSAPP_PHONE = os.environ.get("WHATSAPP_PHONE", "")  # np. +48600123456
WHATSAPP_APIKEY = os.environ.get("WHATSAPP_APIKEY", "")
MESSENGER_APIKEY = os.environ.get("MESSENGER_APIKEY", "")
CALLMEBOT_API = os.environ.get("CALLMEBOT_API", "https://api.callmebot.com")
INTERVAL = int(os.environ.get("INTERVAL_SECONDS", "60"))
RUN_MINUTES = float(os.environ.get("RUN_MINUTES", "0"))  # 0 = bez końca
STATE_FILE = Path(os.environ.get("STATE_FILE", "state/state.json"))
SCREENSHOT_DIR = Path(os.environ.get("SCREENSHOT_DIR", "screenshots"))
SAVE_TO_GIT = os.environ.get("SAVE_TO_GIT") == "1"  # na GitHub Actions: commituj zrzuty do repo
LOG_DIR = Path(os.environ.get("LOG_DIR", "logs"))
LOG_PUSH_EVERY = int(os.environ.get("LOG_PUSH_EVERY", "60"))  # co ile sprawdzeń wypchnąć log do repo
STATUS_FILE = Path(os.environ.get("STATUS_FILE", "status.json"))  # czytany przez stronę na Vercelu
ERROR_ALERT_AFTER = 10  # tyle nieudanych prób z rzędu = powiadomienie o błędzie



def _ntfy(title: str, message: str, priority: str, tags: str, image: Path | None) -> None:
    from urllib.parse import urlencode

    base = f"{NTFY_SERVER}/{NTFY_TOPIC}"
    # 1) sam tekst – najszybszy i najpewniejszy w dostarczeniu
    qs = urlencode({"title": title, "priority": priority, "tags": tags, "click": URL})
    urllib.request.urlopen(
        urllib.request.Request(f"{base}?{qs}", data=message[:3500].encode("utf-8"), method="POST"), timeout=30
    ).read()
    # 2) zrzut ekranu osobno (błąd tutaj nie psuje alertu)
    if image:
        try:
            qs = urlencode({"title": "Zrzut ekranu: " + title, "filename": image.name, "click": URL, "priority": "default"})
            urllib.request.urlopen(
                urllib.request.Request(f"{base}?{qs}", data=image.read_bytes(), method="PUT"), timeout=60
            ).read()
        except Exception as e:  # noqa: BLE001
            print("ntfy: nie udało się wysłać zrzutu:", e, file=sys.stderr)


def _telegram(title: str, message: str, image: Path | None) -> None:
    import uuid

    api = f"{TELEGRAM_API}/bot{TELEGRAM_BOT_TOKEN}"
    text = f"{title}\n\n{message}\n\n{URL}"
    if image:
        try:
            boundary = uuid.uuid4().hex
            parts = []
            for name, value in (("chat_id", TELEGRAM_CHAT_ID), ("caption", text[:1000])):
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="{image.name}"\r\n'
                f"Content-Type: image/png\r\n\r\n".encode() + image.read_bytes() + b"\r\n"
            )
            parts.append(f"--{boundary}--\r\n".encode())
            req = urllib.request.Request(
                f"{api}/sendPhoto", data=b"".join(parts), method="POST",
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            )
            urllib.request.urlopen(req, timeout=60).read()
            return
        except Exception as e:  # noqa: BLE001
            print("Telegram: nie udało się wysłać zdjęcia, wysyłam sam tekst:", e, file=sys.stderr)
    req = urllib.request.Request(
        f"{api}/sendMessage", method="POST",
        data=json.dumps({"chat_id": TELEGRAM_CHAT_ID, "text": text[:4000]}).encode(),
        headers={"Content-Type": "application/json"},
    )
    urllib.request.urlopen(req, timeout=30).read()


def _callmebot(path: str, params: dict) -> None:
    from urllib.parse import urlencode

    with urllib.request.urlopen(f"{CALLMEBOT_API}/{path}?{urlencode(params)}", timeout=60) as r:
        body = r.read().decode("utf-8", "ignore")
    # CallMeBot zwraca 200 także przy części błędów – sprawdzamy treść
    if any(w in body.lower() for w in ("error", "invalid", "not valid", "apikey is not")):
        raise RuntimeError(body[:200])


def notify(title: str, message: str, priority: str = "default", tags: str = "", image: Path | None = None) -> None:
    """Wysyła powiadomienie wszystkimi skonfigurowanymi kanałami. Błąd tylko gdy żaden nie zadziałał."""
    channels = []
    if NTFY_TOPIC:
        channels.append(("ntfy", lambda: _ntfy(title, message, priority, tags, image)))
    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        channels.append(("telegram", lambda: _telegram(title, message, image)))
    text = f"{title}\n\n{message[:700]}\n\n{URL}"
    if WHATSAPP_PHONE and WHATSAPP_APIKEY:
        channels.append(("whatsapp", lambda: _callmebot(
            "whatsapp.php", {"phone": WHATSAPP_PHONE, "text": text, "apikey": WHATSAPP_APIKEY})))
    if MESSENGER_APIKEY:
        channels.append(("messenger", lambda: _callmebot(
            "facebook/send.php", {"apikey": MESSENGER_APIKEY, "text": text})))
    if not channels:
        raise RuntimeError("Brak skonfigurowanych powiadomień (NTFY_TOPIC / Telegram / WhatsApp / Messenger)")
    errors = []
    for name, send in channels:
        try:
            send()
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")
            print(f"Powiadomienie {name} nie wyszło: {e}", file=sys.stderr)
    if len(errors) == len(channels):
        raise RuntimeError("; ".join(errors))


def take_screenshot(page, label: str) -> Path | None:
    try:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_{label}.png"
        page.screenshot(path=str(path), full_page=True)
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
    """Dopisuje linię do dziennego logu, np. logs/2026-12-08.log: '2026-12-08 14:03:01 | bez zmian'."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"{time.strftime('%Y-%m-%d')}.log"
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {status}"
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)
    return path


def write_status(status: dict, **changes) -> None:
    """Aktualizuje status.json – to, co pokazuje strona statusu na Vercelu."""
    status.update(changes, last_checked=time.strftime("%Y-%m-%d %H:%M:%S"), url=URL)
    STATUS_FILE.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_status() -> dict:
    try:
        return json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"tickets_available": False, "changed_at": None, "new_lines": []}


def normalize(text: str) -> str:
    lines = [re.sub(r"\s+", " ", l).strip() for l in text.splitlines()]
    return "\n".join(l for l in lines if l)


def fetch_text(page) -> str:
    page.goto(URL, wait_until="networkidle", timeout=60_000)
    # zamknij ewentualny baner cookies, żeby nie zaśmiecał tekstu
    for label in ("Aceptar", "Accept", "Acepto"):
        try:
            page.get_by_role("button", name=label).first.click(timeout=1500)
            break
        except Exception:
            pass
    main = page.locator("main")
    text = main.inner_text() if main.count() else page.locator("body").inner_text()
    return normalize(text)


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text())
    except Exception:
        return {}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False))


def diff_lines(old: str, new: str) -> list[str]:
    old_set = set(old.splitlines())
    return [l for l in new.splitlines() if l not in old_set]


def main() -> None:
    # GitHub przy anulowaniu wysyła SIGINT/SIGTERM – zamieniamy na wyjątek, żeby zapisać log przed wyjściem
    def _stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _stop)

    state = load_state()
    status = load_status()
    deadline = time.time() + RUN_MINUTES * 60 if RUN_MINUTES else None
    errors = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        ctx = browser.new_context(
            locale="es-ES",
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
            ),
        )
        page = ctx.new_page()
        checks = 0

        try:
            while deadline is None or time.time() < deadline:
                started = time.time()
                try:
                    text = fetch_text(page)
                    h = hashlib.sha256(text.encode()).hexdigest()
                    errors = 0

                    if "hash" not in state:
                        shot = take_screenshot(page, "start")
                        notify(
                            "Obserwator biletów BCN uruchomiony",
                            "Tak teraz wygląda strona (to jest stan bazowy):\n\n" + text[:1200],
                            tags="eyes",
                            image=shot,
                        )
                        write_status(status, tickets_available=False, changed_at=time.strftime("%Y-%m-%d %H:%M:%S"), new_lines=[])
                        save_to_git([shot, STATUS_FILE, log("START – zapisano stan bazowy")], "Zrzut ekranu: stan bazowy")
                        print(text[:1500])
                    elif h != state["hash"]:
                        new = diff_lines(state.get("text", ""), text)
                        # pojawiła się JAKAKOLWIEK nowa treść (np. z pustej listy na coś) -> urgent;
                        # tylko usunięcie treści -> zwykły alert
                        hot = bool(new)
                        shot = take_screenshot(page, "BILETY" if hot else "zmiana")
                        notify(
                            "🎟️ Zmiana na stronie biletów BCN!" if hot else "Zmiana na stronie biletów BCN",
                            "Nowe linie:\n" + ("\n".join(new)[:1200] or "(tylko usunięto treść)"),
                            priority="urgent" if hot else "high",
                            tags="rotating_light" if hot else "warning",
                            image=shot,
                        )
                        summary = "; ".join(new)[:200] or "usunięto treść"
                        logfile = log(("ZMIANA – NOWA TREŚĆ: " if hot else "ZMIANA – ") + summary)
                        write_status(
                            status,
                            tickets_available=hot,
                            changed_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                            new_lines=new[:20],
                        )
                        save_to_git([shot, STATUS_FILE, logfile], "Zrzut ekranu: " + ("nowa treść na stronie!" if hot else "zmiana na stronie"))
                    else:
                        log("bez zmian")
                        write_status(status)

                    state.update(hash=h, text=text, error_alert_sent=False)
                    save_state(state)
                except Exception as e:  # noqa: BLE001
                    errors += 1
                    log(f"BŁĄD ({errors} z rzędu): {str(e).splitlines()[0][:150]}")
                    if errors >= ERROR_ALERT_AFTER and not state.get("error_alert_sent"):
                        try:
                            notify("Obserwator biletów BCN: błąd", f"{errors} nieudanych prób z rzędu:\n{e}", tags="x")
                            state["error_alert_sent"] = True
                            save_state(state)
                        except Exception:
                            pass
                    try:
                        page.close()
                    except Exception:
                        pass
                    page = ctx.new_page()

                checks += 1
                # po pierwszym sprawdzeniu od razu wyślij status (strona na Vercelu), potem co LOG_PUSH_EVERY sprawdzeń
                if checks == 1 or checks % LOG_PUSH_EVERY == 0:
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
