# Orca

A clean control panel for Docker. Python (FastAPI) backend, React + TypeScript frontend.

Containers (live logs, stats, terminal, file copy), images (pull, build, push), volumes, networks,
compose stacks, system cleanup, and multiple hosts (local socket, TCP/TLS, SSH).

## Run from source

    cd backend
    pip install -e .
    python -m orca.main            # prints a URL with your access token

    # frontend (only needed when you change the UI)
    cd ../frontend && npm install && npm run build    # writes into backend/orca/static

Development: run the backend with `ORCA_DEV=1`, then `npm run dev` in `frontend/` (http://localhost:5173).

## Run in Docker

    docker build -f docker/Dockerfile -t orca .
    docker run -d -p 127.0.0.1:8080:8080 -v /var/run/docker.sock:/var/run/docker.sock -v orca-data:/data orca
    docker logs <container>        # shows the access token URL

## Security

A Docker control panel is effectively root on the host. Orca binds to 127.0.0.1 by default, needs an
access token for every request, and rejects WebSocket connections from other origins. If you expose it
beyond localhost, put it behind HTTPS. Registry credentials are used per request and never stored.

## Settings (environment)

ORCA_HOST, ORCA_PORT (8080), ORCA_DATA_DIR (~/.orca), ORCA_TOKEN, ORCA_DEV, ORCA_ALLOWED_ORIGINS.

## Layout

backend/orca/runtime/ is the only code that talks to Docker; api/ and ws/ depend on it through
runtime/base.py. A future cloud provider is a new implementation next to runtime/docker/.
