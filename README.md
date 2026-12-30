# VaniRead — PDF to MP3 Audio Converter & Translator

Convert any PDF into natural **MP3 audio** with **live word-by-word highlighting** and instant translation across **all 22 scheduled Indian languages** plus global languages — now with **Email / Mobile OTP login** and **private per-user history** (view, edit title, delete, and download MP3).

## One-Click Free Phone / Web Link

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/AniruddhaSN/vaniread)

## Turn On Real OTP Verification Codes (Render Environment Variables)

In your Render dashboard → **vaniread** → **Environment**, add **one Email option** and/or **one SMS option**:

### Email OTP (pick one)
- **Resend (recommended, free tier):**
  - `RESEND_API_KEY` — your Resend API key
  - `EMAIL_FROM` — verified sender email (e.g. `VaniRead <onboarding@resend.dev>`)
- **SMTP (Gmail App Password, Brevo, Zoho, etc.):**
  - `SMTP_HOST` — e.g. `smtp.gmail.com`
  - `SMTP_PORT` — `587` (or `465`)
  - `SMTP_USER` — your email address
  - `SMTP_PASSWORD` — your SMTP/App Password
  - `EMAIL_FROM` — sender email address

### Mobile SMS OTP (pick one)
- **Fast2SMS (popular for Indian `+91` numbers):**
  - `FAST2SMS_API_KEY` — your Fast2SMS API key
- **Twilio (India & global numbers):**
  - `TWILIO_ACCOUNT_SID`
  - `TWILIO_AUTH_TOKEN`
  - `TWILIO_FROM_NUMBER`

### Optional Preview / Test Mode (NOT for public sharing)
- Set `ALLOW_DEMO_OTP=true` **only** while testing before you connect real Email/SMS keys. It shows the 6-digit code on screen instead of sending a real email/SMS. Set it back to `false` before sharing publicly.

## Local Run

```bash
pip install -r requirements.txt
ALLOW_DEMO_OTP=true uvicorn app:app --host 0.0.0.0 --port 8000
```
