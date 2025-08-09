#!/data/data/com.termux/files/usr/bin/python3
"""
Termux-ready mass Instagram signup with proxy rotation + 1secmail OTP + Telegram alerts.

Requirements:
  pip install instagrapi requests
  (If instagrapi signup() missing: pip install --upgrade git+https://github.com/subzeroid/instagrapi.git)
"""

import time
import random
import string
import requests
import re
from instagrapi import Client
from instagrapi.exceptions import ChallengeRequired, TwoFactorRequired, ClientError

# ===== CONFIG =====
TELEGRAM_BOT_TOKEN = "8495318163:AAHDMZy-S6lw_XyDhl6E2bF1Wv4_xARczqM"
TELEGRAM_CHAT_ID = "5923090134"
CREDENTIALS_FILE = "BotAccountCredentials.txt"

# Password for all accounts (you specified earlier)
PASSWORD = "000999"

# Mass-create settings
ACCOUNTS_TO_CREATE_TOTAL = 12    # total accounts you want to create in this run; script will stop earlier if exhausted
ACCOUNTS_PER_PROXY = 6           # per-proxy limit (you requested 6)
DELAY_BETWEEN_ATTEMPTS = (6, 12) # random delay (seconds) between attempts

# OTP / temp-mail settings
OTP_POLL_ATTEMPTS = 40
OTP_POLL_INTERVAL = 5  # seconds

# Default proxy list (you gave one). You can add more here or provide proxies.txt file (see below).
PROXIES = [
    "4eba03e7e13f9aed761c:4ed8de34f304091c@gw.dataimpulse.com:824",
    # add more: "user:pass@host:port"
]

# Optional: filename with proxies (one per line). If exists, proxies from file will be used instead.
PROXIES_FILE = "proxies.txt"

# temp-mail domains used
TEMPMAIL_DOMAINS = ["1secmail.com", "1secmail.org", "1secmail.net"]

# ===== Helpers =====
def send_telegram_message(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        r = requests.post(url, data={"chat_id": TELEGRAM_CHAT_ID, "text": text}, timeout=20)
        return r.ok
    except Exception as e:
        print("Telegram send error:", e)
        return False

def gen_username(prefix="news"):
    return f"{prefix}{''.join(random.choices(string.ascii_lowercase, k=4))}{''.join(random.choices(string.digits, k=4))}"

def gen_temp_email():
    name = ''.join(random.choices(string.ascii_lowercase + string.digits, k=10))
    domain = random.choice(TEMPMAIL_DOMAINS)
    return f"{name}@{domain}", name, domain

def check_1secmail_messages(login, domain):
    api = "https://www.1secmail.com/api/v1/"
    try:
        r = requests.get(api, params={"action":"getMessages","login":login,"domain":domain}, timeout=15)
        if r.status_code != 200:
            return []
        return r.json()
    except Exception as e:
        print("1secmail error:", e)
        return []

def read_1secmail_message(login, domain, msg_id):
    api = "https://www.1secmail.com/api/v1/"
    try:
        r = requests.get(api, params={"action":"readMessage","login":login,"domain":domain,"id":msg_id}, timeout=15)
        if r.status_code != 200:
            return None
        return r.json()
    except Exception as e:
        print("1secmail read error:", e)
        return None

def wait_for_instagram_otp(login, domain, attempts=OTP_POLL_ATTEMPTS, interval=OTP_POLL_INTERVAL):
    """Poll 1secmail for Instagram OTP and return code (string) or None."""
    for i in range(attempts):
        msgs = check_1secmail_messages(login, domain)
        if msgs:
            for m in msgs:
                msg = read_1secmail_message(login, domain, m['id'])
                if not msg:
                    continue
                sender = (msg.get('from') or "").lower()
                subj = (msg.get('subject') or "").lower()
                body = (msg.get('body') or "") + " " + (msg.get('textBody') or "")
                if "instagram" in sender or "instagram" in subj or "instagram" in body.lower():
                    m_code = re.search(r'(\d{5,8})', body)
                    if m_code:
                        return m_code.group(1)
        time.sleep(interval)
    return None

def normalize_proxy(proxy_raw):
    """Convert user:pass@host:port to http://user:pass@host:port for use by instagrapi"""
    if proxy_raw.startswith("http://") or proxy_raw.startswith("https://"):
        return proxy_raw
    return "http://" + proxy_raw

# ===== Signup logic using instagrapi with proxy set =====
def attempt_signup_with_proxy(proxy, username=None, password=PASSWORD):
    """
    Attempt one signup using the given proxy.
    Returns tuple (ok:bool, detail:str)
    """
    email, login, domain = gen_temp_email()
    if username is None:
        username = gen_username()

    send_telegram_message(f"🔁 Attempting signup: {username} using proxy {proxy}\nEmail: {email}")

    cl = Client()
    # Configure proxy for instagrapi
    proxy_url = normalize_proxy(proxy)
    try:
        # Set proxy on the client (instagrapi exposes set_proxy)
        # If your instagrapi version uses a different API, update accordingly.
        cl.set_proxy(proxy_url)
    except Exception as e:
        # If set_proxy not available, try setting requests proxy directly (best-effort)
        print("Warning: cl.set_proxy failed:", e)

    # small random delay for stealthiness
    time.sleep(random.uniform(1.2, 2.8))

    # Ensure signup method exists
    if not hasattr(cl, "signup"):
        send_telegram_message("⚠️ instagrapi.signup() missing — update instagrapi to latest GitHub release.")
        return False, "signup_missing"

    # Attempt signup
    try:
        # instagrapi signup may throw exceptions or return result
        res = cl.signup(email=email, password=password, username=username, first_name="News")
        # If signup returned without exception, we may still need OTP confirmation
        time.sleep(1.5)
    except ChallengeRequired as ch:
        send_telegram_message(f"🚨 Challenge required for {username} on proxy {proxy}.\nDetails: {str(ch)}")
        return False, f"challenge:{ch}"
    except TwoFactorRequired as tfa:
        send_telegram_message(f"🚨 Two-factor required for {username}: {tfa}")
        return False, f"2fa:{tfa}"
    except Exception as e:
        send_telegram_message(f"❌ Signup exception for {username} on proxy {proxy}: {e}")
        return False, f"exception:{e}"

    # Poll temp mail for OTP
    send_telegram_message("⏳ Polling temp-mail for OTP...")
    otp = wait_for_instagram_otp(login, domain)
    if not otp:
        # Might have completed without OTP or required phone. Save state and notify.
        send_telegram_message(
            f"⚠️ OTP not found for {username} ({email}). "
            "Signup might have succeeded without OTP or requires phone verification."
        )
        # Save partial
        with open(CREDENTIALS_FILE, "a") as f:
            f.write(f"{username},{password},{email},OTP_NOT_FOUND\n")
        return True, "no_otp_but_saved"

    send_telegram_message(f"✅ OTP found for {username}: {otp}\nTrying to confirm/complete signup...")

    # Try to finalize using possible instagrapi flows
    try:
        # Some instagrapi versions accept verification during login
        try:
            cl.login(username, password, verification_code=otp)
            send_telegram_message(f"✅ Logged in after OTP for {username}. Account likely ready.")
            with open(CREDENTIALS_FILE, "a") as f:
                f.write(f"{username},{password},{email}\n")
            return True, "ok_logged_in"
        except Exception:
            pass

        # Try confirm_email if it exists (hypothetical)
        if hasattr(cl, "confirm_email"):
            try:
                cl.confirm_email(otp)
                send_telegram_message(f"✅ cl.confirm_email() succeeded for {username}.")
                with open(CREDENTIALS_FILE, "a") as f:
                    f.write(f"{username},{password},{email}\n")
                return True, "ok_confirmed"
            except Exception:
                pass

        # Last fallback: save and ask manual confirmation
        send_telegram_message(
            "⚠️ Could not programmatically finish confirmation. "
            "Please open Instagram and verify using the OTP below:\n\n"
            f"Username: {username}\nPassword: {password}\nEmail: {email}\nOTP: {otp}"
        )
        with open(CREDENTIALS_FILE, "a") as f:
            f.write(f"{username},{password},{email},OTP:{otp}\n")
        return True, "ok_saved_manual_confirm"

    except Exception as e:
        send_telegram_message(f"❌ Error confirming OTP for {username}: {e}")
        return False, f"confirm_err:{e}"

# ===== Orchestration =====
def load_proxies_from_file(fn):
    try:
        with open(fn, "r") as fh:
            lines = [ln.strip() for ln in fh if ln.strip()]
            return lines
    except Exception:
        return []

def main():
    # load proxies from file if present
    file_proxies = load_proxies_from_file(PROXIES_FILE)
    proxies = file_proxies if file_proxies else PROXIES.copy()
    if not proxies:
        send_telegram_message("❌ No proxies provided. Edit PROXIES or add proxies.txt and rerun.")
        print("No proxies available. Exiting.")
        return

    send_telegram_message(f"🚀 Mass signup starting. Total target: {ACCOUNTS_TO_CREATE_TOTAL}. Proxies: {len(proxies)}")
    created_count = 0
    proxy_index = 0

    # Iterate proxies, for each proxy try up to ACCOUNTS_PER_PROXY signups
    while created_count < ACCOUNTS_TO_CREATE_TOTAL and proxy_index < len(proxies):
        proxy = proxies[proxy_index]
        send_telegram_message(f"🔁 Using proxy #{proxy_index+1}/{len(proxies)}: {proxy}")

        attempts_for_this_proxy = 0
        while attempts_for_this_proxy < ACCOUNTS_PER_PROXY and created_count < ACCOUNTS_TO_CREATE_TOTAL:
            # randomize username each attempt
            username = gen_username()
            ok, detail = attempt_signup_with_proxy(proxy, username=username)
            attempts_for_this_proxy += 1

            if ok:
                created_count += 1
                send_telegram_message(f"✅ Created ({created_count}/{ACCOUNTS_TO_CREATE_TOTAL}): {username}  [proxy={proxy}]")
            else:
                send_telegram_message(f"⚠️ Failed attempt for {username} on proxy {proxy}. Reason: {detail}")

            # Delay between attempts (random)
            d = random.uniform(*DELAY_BETWEEN_ATTEMPTS)
            time.sleep(d)

        # finished with this proxy, move on
        proxy_index += 1

    send_telegram_message(f"🏁 Run complete. Accounts created: {created_count}/{ACCOUNTS_TO_CREATE_TOTAL}")

if __name__ == "__main__":
    main()
