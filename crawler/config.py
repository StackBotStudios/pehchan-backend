import os

SWIGGY_BASE = "https://www.swiggy.com"
SWIGGY_ORDERS_PAGE = f"{SWIGGY_BASE}/my-account/orders"
SWIGGY_LOGIN_PAGE = f"{SWIGGY_BASE}/auth/login"
SWIGGY_ORDER_ALL = f"{SWIGGY_BASE}/dapi/order/all"

USER_AGENT_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
]

REQUEST_TIMEOUT_SECONDS = float(os.environ.get("REQUEST_TIMEOUT_SECONDS", "30"))
REQUEST_DELAY_MS = int(os.environ.get("REQUEST_DELAY_MS", "400"))
REQUEST_DELAY_JITTER_MS = int(os.environ.get("REQUEST_DELAY_JITTER_MS", "250"))
REQUEST_CONCURRENCY = int(os.environ.get("REQUEST_CONCURRENCY", "3"))
RETRY_MAX_ATTEMPTS = int(os.environ.get("RETRY_MAX_ATTEMPTS", "5"))
RETRY_BACKOFF_BASE = float(os.environ.get("RETRY_BACKOFF_BASE", "0.6"))
RETRY_BACKOFF_MAX = float(os.environ.get("RETRY_BACKOFF_MAX", "8"))

MAX_ORDERS = int(os.environ.get("MAX_ORDERS", "2000"))

SESSION_TTL_SECONDS = int(os.environ.get("SESSION_TTL_SECONDS", "3600"))
SESSION_SWEEP_INTERVAL_SECONDS = int(
    os.environ.get("SESSION_SWEEP_INTERVAL_SECONDS", "120")
)

PW_HEADED = os.environ.get("PW_HEADED", "0") == "1"
PW_LOGIN_NAV_TIMEOUT_MS = int(os.environ.get("PW_LOGIN_NAV_TIMEOUT_MS", "30000"))
PW_LOGIN_OTP_WAIT_MS = int(os.environ.get("PW_LOGIN_OTP_WAIT_MS", "20000"))

# Manual login mode: open a real browser window, let a human log in by hand,
# poll for auth cookies. Bypasses WAF fingerprint checks entirely.
SWIGGY_MANUAL_LOGIN = os.environ.get("SWIGGY_MANUAL_LOGIN", "0") == "1"
MANUAL_LOGIN_WAIT_SECONDS = int(os.environ.get("MANUAL_LOGIN_WAIT_SECONDS", "300"))

# Cookie names that indicate a successful Swiggy session.
SWIGGY_AUTH_COOKIE_NAMES = ("_session_tid", "_sid", "tid", "strId")

LOG_RAW_ORDER = os.environ.get("LOG_RAW_ORDER", "0") == "1"

DEFAULT_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Content-Type": "application/json",
    "Referer": f"{SWIGGY_BASE}/my-account/orders",
    "Origin": SWIGGY_BASE,
    "x-build-version": "2.64.0",
}
