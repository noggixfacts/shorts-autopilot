# Shorts Autopilot

Makes and posts short videos to **TikTok, YouTube Shorts, Instagram Reels and Facebook Reels**
on a schedule. Everything runs on GitHub's free servers, so your laptop can stay off.

Each run (twice a day by default):

1. **From scratch:** Gemini writes a fact-checked-style script → a free Microsoft Edge voice reads it →
   Pexels stock footage is matched to each sentence → word-by-word captions are burned in.
2. **Clip:** finds trending **Creative Commons** long videos (talks, podcasts, explainers) on YouTube
   (falls back to the Internet Archive) → transcribes them → Gemini picks the most viral-worthy
   30–60 second moment → cuts it to 9:16 with captions and an on-screen credit.
3. **Posts** to TikTok, YouTube and Instagram through Buffer (free plan), and to your Facebook Page
   through Meta's API. In **review mode** (on by default) posts are saved as drafts for you to approve.
4. Optionally sends you a Telegram message with what was posted.

Cost: **$0**, using free tiers only (GitHub Actions on a public repo, Gemini, Pexels, YouTube Data API,
Buffer free plan, Meta Graph API).

## Running by itself

Nothing here needs Claude or a person. After every run `src/upkeep.py` collects the numbers, retries YouTube posts
refused by YouTube's daily upload limit, removes Buffer drafts that a newer version has replaced and writes
**[state/REPORT.md](state/REPORT.md)** (growth, what was posted or held and why, and a "Needs you" list).
The channel's own best and worst results are fed to the script writers automatically. With the two Telegram
secrets set, each run also sends a message.

---

## Setup (about 45 minutes, one time)

### Step 1: Create the social accounts
- **TikTok** account.
- **YouTube** channel (on a Google account).
- **Instagram** account → Settings → *Account type and tools* → switch to **Professional (Creator or Business)**.
- **Facebook Page** for the brand (from a personal Facebook profile), and link the Instagram account to it.

Use the same channel name and profile picture everywhere. Post 2–3 videos by hand on each account
in the first days, and like/comment like a normal user. Brand-new accounts that start posting by
automation on day one get less reach.

### Step 2: Put this project on GitHub
1. Sign up at **github.com** (free).
2. Click **New repository** → name it e.g. `shorts-autopilot` → choose **Public** → Create.
   *(Public is what makes the servers and the video links free. Your keys stay private because they
   go in Secrets, which are never shown to anyone.)*
3. On the new repo page click **uploading an existing file**, then drag **all the files and folders**
   from this project (including the `.github` folder) into the page → **Commit changes**.
   If the `.github` folder doesn't upload (hidden folders are skipped on some computers), create the file
   by hand: **Add file → Create new file**, name it `.github/workflows/autopilot.yml`, and paste the contents.
   Do the same for `check-setup.yml`.
4. Go to **Settings → Actions → General → Workflow permissions** → select **Read and write permissions** → Save.

### Step 3: Get the free keys
| Secret name | Where to get it |
|---|---|
| `GEMINI_API_KEY` | aistudio.google.com → **Get API key** → Create API key |
| `PEXELS_API_KEY` | pexels.com/api → sign up → copy your key |
| `YOUTUBE_API_KEY` | console.cloud.google.com → create a project → **APIs & Services → Library** → enable **YouTube Data API v3** → **Credentials → Create credentials → API key**. This key is only used to *search* for Creative Commons videos. |
| `BUFFER_API_KEY` | Sign up free at buffer.com → connect your **TikTok, YouTube and Instagram** (the free plan allows 3 channels) → go to publish.buffer.com/settings/api → create a key |
| `FB_PAGE_ID` and `FB_PAGE_TOKEN` | See "Facebook token" below |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Optional. In Telegram, message **@BotFather** → `/newbot` → copy the token. Message your new bot once, then get your chat id from **@userinfobot**. |
| `YT_COOKIES` | Optional, see "If YouTube blocks downloads" below |

**Facebook token (once, about 10 minutes)**
1. Go to developers.facebook.com → **My Apps → Create app**. Pick the use case for managing a Page
   (e.g. "Manage everything on your Page") and finish creating it.
2. Open **Tools → Graph API Explorer**. Select your app at the top right, choose **Get User Access Token**,
   and tick `pages_show_list`, `pages_read_engagement` and `pages_manage_posts` → **Generate Access Token** → allow your Page.
3. Click the **ⓘ** next to the token → **Open in Access Token Tool** → **Extend Access Token** → copy the long-lived token.
4. Back in Graph API Explorer, paste the long-lived token, run the query `me/accounts`, and copy your Page's
   **`id`** (→ `FB_PAGE_ID`) and **`access_token`** (→ `FB_PAGE_TOKEN`). A Page token made this way normally doesn't expire.

**Automatic comment replies (optional, once, about 10 minutes, free)**
1. console.cloud.google.com → the project that has your YouTube key → **Google Auth Platform**. Fill in the app name and
   your email, choose **External**, then under **Audience** click **Publish app**. (Left in "Testing", the sign-in stops
   working after 7 days.)
2. **Clients → Create client → Web application**. Under *Authorised redirect URIs* add
   `https://developers.google.com/oauthplayground` → Create. Copy the client ID (→ `YT_OAUTH_CLIENT_ID`) and the
   client secret (→ `YT_OAUTH_CLIENT_SECRET`).
3. Open developers.google.com/oauthplayground → gear icon → tick **Use your own OAuth credentials** → paste both.
4. In the "Input your own scopes" box enter `https://www.googleapis.com/auth/youtube.force-ssl` → **Authorize APIs** →
   choose the **channel** (not your personal account). Google warns that the app isn't verified: it is your own app, so
   **Advanced → Go to (app name)** → allow.
5. **Exchange authorization code for tokens** → copy the **Refresh token** (→ `YT_OAUTH_REFRESH_TOKEN`).

Never paste these three into a chat or a file: only into GitHub Secrets. To stop the replies, set `comments.auto_reply: false`
in `config.yaml`. To take the access away, remove the app at myaccount.google.com/connections.

**Add each key as a secret:** in your repo → **Settings → Secrets and variables → Actions → New repository secret**.
Use exactly the names in the table.

### Step 4: Choose your niche
Open `config.yaml` on GitHub (click it → pencil icon) and change `niche`, `audience` and `content_pillars`.
Everything else can stay as it is. Commit the change.

### Step 5: Test, then switch it on
1. **Actions** tab → if asked, click **I understand my workflows, go ahead and enable them**.
2. Run **Check setup** (→ Run workflow). Fix anything marked ❌.
3. Run **Shorts Autopilot** → Run workflow → tick **dry_run**. When it finishes (10–30 minutes), open the run
   and download the videos under **Artifacts** to check them.
4. Run it again without dry_run. With `review_mode: true` the videos appear as **drafts** in Buffer
   (and on your Facebook Page) to approve from your phone.
5. When you're happy with the quality, set `review_mode: false` in `config.yaml`. From then on it posts by itself
   twice a day. Change the times in `.github/workflows/autopilot.yml` (they are in UTC).

---

## Good to know
- **Copyright:** clipping only uses Creative Commons (CC BY / CC BY-SA) or public domain sources, and credits the
  creator on screen and in the caption. Don't add other people's videos or music. For background music, put
  royalty-free `.mp3` files you're allowed to use into `assets/music/`.
- **YouTube income rules:** YouTube doesn't pay for repetitive, template-looking mass-produced content. Rotate
  pillars, keep scripts genuinely useful, and edit `config.yaml` prompts/settings over time.
- **Buffer free plan** holds 10 scheduled posts per channel at a time. In review mode, approve or delete drafts
  regularly so new ones can be added.
- **If YouTube blocks downloads** ("confirm you're not a bot" in the run log), the run falls back to the Internet
  Archive and extra scratch videos. You can add a `YT_COOKIES` secret (cookies.txt export from a spare Google
  account, never your main one), but YouTube may restrict that account.
- **Free tiers change.** If a run says Gemini rate limit or model not found, update `llm.model` in `config.yaml`
  to a current free model name from aistudio.google.com.
- **History:** `state/history.json` remembers used topics and sources so nothing repeats. Its daily update also
  keeps GitHub from pausing the schedule.
- Finished videos are also kept on the `media` branch for 14 days, because Buffer and Facebook download them from there.
