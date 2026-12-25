# Backend for the online demo: the Flask app in a free Hugging Face Docker Space.
# The Vercel site (vercel.json) serves the static files and forwards everything else here.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && python -c "import cv2"   # face blurring must work

# Spaces run the container as user 1000; it must own the app folder to write instance/.
RUN useradd -m -u 1000 user
USER user
RUN mkdir -p /home/user/app
WORKDIR /home/user/app
COPY --chown=user . .

# Online settings (README, "Put it online"): Vercel and the Space's own proxy sit in front.
ENV AQUAGUARD_PROXY_HOPS=2 AQUAGUARD_SECURE_COOKIES=1 AQUAGUARD_FRESH_SESSIONS=1

# Seed at start, not build: anyone can pull a public Space's image, so the session key and
# password hashes must never be baked into it. Each restart starts from a clean demo (~1 min).
# The shared demo password is a Space secret; without it the app refuses to start rather
# than print random passwords to the log.
EXPOSE 7860
CMD test -n "$AQUAGUARD_DEMO_PASSWORD" || { echo "Add the AQUAGUARD_DEMO_PASSWORD secret in the Space settings." >&2; exit 1; }; \
    python seed.py && exec gunicorn run:app --workers 1 --threads 8 --timeout 120 --bind 0.0.0.0:7860
