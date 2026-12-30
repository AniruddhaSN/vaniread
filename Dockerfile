FROM python:3.12-slim

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy app source
COPY app.py languages.py pdf_utils.py translator.py tts_engine.py ./
COPY static ./static

# Runtime data directory
RUN mkdir -p data/audio data/docs data/jobs

EXPOSE 8000

# Respect hosting platform PORT env var (Render, Railway, HF Spaces, etc.)
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
