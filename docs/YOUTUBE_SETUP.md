# Optional YouTube Data API v3 Setup

ShortsPilot AI uses **official Google OAuth 2.0 desktop authentication** only — never cookies, unofficial APIs, or stored passwords.

## Steps

1. Install optional libraries:
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements-optional.txt
   ```
2. In [Google Cloud Console](https://console.cloud.google.com/), create a project and enable **YouTube Data API v3**.
3. Configure the OAuth consent screen (External, add your Google account as a Test User while in testing mode).
4. Create an **OAuth Client ID** of type **Desktop app** and download the JSON file.
5. Save it locally to `secrets/client_secret.json` (gitignored automatically).
6. Open **Agent & YouTube → YouTube Studio (optional)** in the dashboard and click **Connect YouTube account (OAuth)**.

## Safety Defaults

- Default visibility is explicitly set to `private` on every upload.
- Only `APPROVED` videos whose quality status is not `FAIL` can be uploaded.
- Explicit user confirmation is required before uploading or scheduling.
- Synthetic/altered media disclosure flag defaults to enabled when using synthetic TTS or AI-assisted scripting.
- Scheduled `publishAt` timestamps convert IST (`Asia/Kolkata`) to UTC (`Z`) and must be in the future.
- **OAuth Testing-mode expiration (important):** While your Google Cloud OAuth consent screen is in **Testing** mode, Google expires refresh tokens roughly every **7 days**. ShortsPilot AI detects expired/missing tokens automatically and displays a **Reconnect YouTube** button on **Home** and **Settings → YouTube account**. For long-term authorization without weekly re-login, switch the consent screen to **In production** in Google Cloud Console (for personal single-channel use, no public launch is required; Google shows an "unverified app" warning only when authorizing yourself).
- **Verified connection:** Connected to `@redditemo` (`Reddit Emotions`, ID `UC2-87cWFZjyqykCMeJc-UOA`) via project `shortspilot-youtube-519412`. First private upload verified (`2gx8syW1mMg`, `processed` / `succeeded`).
