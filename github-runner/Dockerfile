# Pinned so Renovate can track it, and so the baked-in runner matches what
# GitHub expects - the self-update can never persist here (see .env comment).
FROM myoung34/github-runner:2.339.1

# websockets is for scripts/truenas-app.py (the deploy workflow). From 2.339.0
# the base is Ubuntu 26.04, whose Python refuses a system-wide pip install
# (PEP 668), so take Ubuntu's package instead.
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3-websockets \
    && rm -rf /var/lib/apt/lists/*
