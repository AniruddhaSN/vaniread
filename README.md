# VaniRead — PDF to MP3 Audio Converter & Translator

Convert any PDF into natural **MP3 audio** with **live word-by-word highlighting**, **Smart PDF Analysis** (automatically skips index/contents/instructions and splits into separate Topic or Q&A MP3s — or converts the full PDF in one go), and instant translation across **all 22 scheduled Indian languages** plus global languages — with **Login ID + Password accounts** and **private per-user history** (view, edit title, delete, download MP3, and ZIP pack).

## One-Click Free Phone / Web Link

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/AniruddhaSN/vaniread)

No API keys required! *(Optional: add `GEMINI_API_KEY` in Render → Environment to upgrade built-in Smart Auto-Analysis to Gemini AI semantic analysis.)*

## Local Run

```bash
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```
