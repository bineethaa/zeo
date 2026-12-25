# Dependencies and Plugins

## Frontend (`package.json`)
- **React (`react`, `react-dom`)**: Core UI library.
- **React Router DOM (`react-router-dom`)**: Client-side routing.
- **Tailwind CSS (`tailwindcss`)**: Utility-first styling framework.
- **Shadcn UI (Radix UI)**: Unstyled, accessible UI primitives (Accordion, Dialog, Popover, Select, etc.).
- **Axios (`axios`)**: HTTP client for API requests.
- **Sonner (`sonner`)**: Toast notifications.
- **Lucide React (`lucide-react`)**: SVG icons.
- **Recharts (`recharts`)**: Data visualization/charts for dashboards.

## Backend (`requirements.txt`)
- **FastAPI (`fastapi`)**: Modern, fast web framework for APIs.
- **Uvicorn (`uvicorn`)**: ASGI server.
- **Motor (`motor`)**: Async Python driver for MongoDB.
- **Pydantic (`pydantic`)**: Data validation and settings management.
- **Passlib & Bcrypt (`passlib`, `bcrypt`)**: Password hashing.
- **PyJWT (`pyjwt`)**: JWT generation and validation.
- **Cryptography (`cryptography`)**: Used for Fernet symmetric encryption of integration credentials.
- **Stripe SDK / external SDKs**: Handled dynamically or via standard `requests` depending on the `integration_engine` logic.
- **Emergent Integrations (`emergentintegrations`)**: Emergent specific library for LLM orchestration.