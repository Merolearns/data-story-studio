"""End-to-end smoke test for a deployed data-story-studio.

Usage: python3 deploy/smoke-test.py [base_url]   (default http://127.0.0.1:5008)
Checks health, signup, demo login, and that loading a bundled sample
shows the engine's profile and recommendations.
"""

import http.cookiejar
import re
import sys
import time
import urllib.parse
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5008").rstrip("/")
opener = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def get(path):
    with opener.open(BASE + path, timeout=10) as resp:
        return resp.status, resp.read().decode()


def csrf(html):
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def post(path, data):
    body = urllib.parse.urlencode(data).encode()
    with opener.open(BASE + path, data=body, timeout=10) as resp:
        return resp.status, resp.read().decode()


status, body = get("/healthz")
assert status == 200 and '"ok"' in body, body
print("healthz ok")

email = f"smoke-{int(time.time())}@example.com"
status, body = get("/signup")
_, dashboard = post("/signup", {
    "email": email, "password": "smoke-pass-123", "csrf_token": csrf(body)})
assert "datasets" in dashboard
print("signup ok")

status, body = get("/datasets/new")
_, detail = post("/datasets/new", {"sample": "sales", "csrf_token": csrf(body)})
assert "Column profile" in detail, detail[:400]
assert "Recommended charts" in detail
assert "revenue" in detail
print("sample load + profile ok")

opener2 = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
with opener2.open(BASE + "/login", timeout=10) as resp:
    login_page = resp.read().decode()
data = urllib.parse.urlencode({
    "email": "demo@datastory.local", "password": "demo1234",
    "csrf_token": csrf(login_page)}).encode()
with opener2.open(BASE + "/login", data=data, timeout=10) as resp:
    dashboard = resp.read().decode()
assert "Monthly sales" in dashboard
print("demo login ok")
print("SMOKE OK")
