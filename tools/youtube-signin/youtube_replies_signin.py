"""One-time YouTube sign-in for the automatic comment replies. Uses only Python itself, nothing to install.
Opens Google's own sign-in in the browser, copies the result to the clipboard and opens GitHub to paste it.
Nothing is shown on screen, saved to a file or sent anywhere except Google."""
import base64, hashlib, json, os, secrets, subprocess, sys, urllib.error, urllib.parse, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

CHANNEL = "UC2BBCDfJzlJix9Xe1i3UYoQ"                 # Noggix Facts
SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
AUTH, TOKEN = "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token"
SECRET_PAGE = "https://github.com/noggixfacts/shorts-autopilot/settings/secrets/actions/new"


def stop(msg):
    print("\n" + msg)
    sys.exit(1)


def find_client():
    places = [Path.home() / "Downloads", Path(__file__).parent, Path.home() / "Desktop"]
    files = [f for p in places if p.exists() for f in p.glob("client_secret*.json")]
    for f in sorted(files, key=lambda f: -f.stat().st_mtime):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if d.get("installed", {}).get("client_secret"):
            return f, d["installed"]
    stop("No Google client file found. In Google Cloud: Clients > Create client > Desktop app > Download JSON,\n"
         "leave it in Downloads, then run this again.")


def call(url, data=None, token=None):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data else None,
                                 headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        if "accessNotConfigured" in body or "SERVICE_DISABLED" in body:
            stop("Turn on 'YouTube Data API v3' in this Google Cloud project, then run this again.")
        stop(f"Google refused (HTTP {e.code}). Run this again.")


def wait_for_code(server, state):
    got = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}
            ok = q.get("state") == state and ("code" in q or "error" in q)
            if ok:
                got.update(q)
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<h2>Done. Go back to the black window.</h2>" if ok else b"")

        def log_message(self, *a):
            pass

    server.RequestHandlerClass = H
    while not got:
        server.handle_request()
    return got


def main():
    path, c = find_client()
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    redirect = f"http://127.0.0.1:{server.server_port}"
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    url = AUTH + "?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": SCOPE, "state": state,
        "access_type": "offline", "prompt": "consent select_account", "code_challenge": challenge, "code_challenge_method": "S256"})
    print("Your browser is opening. Choose the NOGGIX FACTS channel.\n"
          "'Google hasn't verified this app' is normal, it is your own app: Advanced > Go to ... > Allow.")
    webbrowser.open(url)
    got = wait_for_code(server, state)
    if "code" not in got:
        stop("The sign-in was cancelled. Run this again when you are ready.")
    t = call(TOKEN, {"client_id": c["client_id"], "client_secret": c["client_secret"], "code": got["code"],
                     "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": redirect})
    if not t.get("refresh_token"):
        stop("Google gave no lasting sign-in. Run this again.")
    mine = call("https://www.googleapis.com/youtube/v3/channels?part=id&mine=true", token=t["access_token"])
    if CHANNEL not in [i["id"] for i in mine.get("items", [])]:
        stop("That was a different account or channel. Run this again and choose Noggix Facts.")
    value = json.dumps({"client_id": c["client_id"], "client_secret": c["client_secret"], "refresh_token": t["refresh_token"]})
    if os.name == "nt":
        subprocess.run("clip", input=value.encode("ascii"), check=True)
    webbrowser.open(SECRET_PAGE)
    print("\nThe sign-in worked. GitHub is opening:\n"
          "  1. Name:    YT_OAUTH\n  2. Secret:  press Ctrl+V\n  3. Click 'Add secret'")
    input("\nWhen it is added, press Enter here to clear the clipboard and delete the Google file. ")
    if os.name == "nt":
        subprocess.run("clip", input=b" ", check=False)
    path.unlink(missing_ok=True)
    print("All done. Tell Claude: added.")


if __name__ == "__main__":
    main()
