# VaniRead — PDF to MP3 Audio Converter & Translator

Convert any PDF into natural **MP3 audio** with **live word-by-word highlighting** and instant translation across **all 22 scheduled Indian languages** plus global languages — with **Login ID + Password accounts**, **Fast2SMS OTP** mobile verification / password reset, and **private per-user history** (view, edit title, delete, and download MP3).

## One-Click Free Phone / Web Link

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/AniruddhaSN/vaniread)

## Turn On Fast2SMS OTP (Render Environment Variable)

Login ID + Password works right away with **no extra setup**. To enable real SMS OTP verification & Forgot Password SMS reset for Indian (`+91`) mobile numbers:

1. Create a free/paid API key at [Fast2SMS](https://www.fast2sms.com/) → **Dev API**.
2. Open your **Render dashboard → vaniread → Environment**.
3. Add `FAST2SMS_API_KEY` with your Fast2SMS API key and save.

*(Optional: for testing Fast2SMS OTP flow without spending SMS credits, set `ALLOW_DEMO_OTP=true` temporarily, then switch it back to `false` before public sharing.)*

## Local Run

```bash
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```
