# Setup and Deployment

## Prerequisites
- Node.js (v18+)
- Python (3.11+)
- Yarn package manager
- MongoDB instance (local or Atlas)

## Local Setup

### 1. Database
Ensure MongoDB is running locally on port `27017` or obtain a remote connection URI.

### 2. Backend
```bash
cd /app/backend
# Create virtual environment (optional but recommended)
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure environment variables
# Copy .env.example to .env and fill in MONGO_URL, JWT_SECRET, ENCRYPTION_KEY

# Seed the database
python seed_plans.py
python seed_rbac.py
python seed_manual_testing_env.py

# Run the server
uvicorn server:app --host 0.0.0.0 --port 8001 --reload
```

### 3. Frontend
```bash
cd /app/frontend

# Install dependencies
yarn install

# Configure environment variables
# Ensure REACT_APP_BACKEND_URL points to the backend (e.g., http://localhost:8001)

# Start the dev server
yarn start
```

## Production Deployment (Emergent Platform / Containerized)
- In the Emergent environment, services are managed by `supervisor`.
- The database is managed automatically.
- Routing is handled via K8s Ingress, mapping `/api/*` to the backend on `8001`, and all other traffic to the frontend on `3000`.
- **Warning**: Never hardcode URLs. Always use `REACT_APP_BACKEND_URL` in the frontend, and relative `/api` paths inside the backend configuration.

## Docker Compose development

The frontend source is copied into the Docker image; it is not bind-mounted. Rebuild and recreate it after frontend edits:

```bash
docker compose build frontend
docker compose up -d --no-deps --force-recreate frontend
```

Backend route or test changes likewise require a backend rebuild. Wait for the backend health check before running API integration tests. `frontend/.dockerignore` must continue excluding `node_modules`, `.pnpm-store`, build output, coverage, and logs so Windows file locks do not break the Docker build context.
