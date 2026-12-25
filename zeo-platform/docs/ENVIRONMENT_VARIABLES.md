# Environment Variables

## Frontend Variables (`/app/frontend/.env`)
| Variable | Purpose | Required | Example |
|---|---|---|---|
| `REACT_APP_BACKEND_URL` | Instructs the React app where to make API calls. | Yes | `https://healthcare-cms-4.preview.emergentagent.com` |

## Backend Variables (`/app/backend/.env`)
| Variable | Purpose | Required | Example |
|---|---|---|---|
| `MONGO_URL` | MongoDB connection string. | Yes | `mongodb://root:password@mongo:27017` |
| `DB_NAME` | The specific MongoDB database to use. | Yes | `medigenie` |
| `JWT_SECRET` | Secret key for signing JSON Web Tokens. | Yes | `your-256-bit-secret` |
| `ENCRYPTION_KEY` | 32-byte url-safe base64-encoded key used by Fernet to encrypt 3rd party API keys in the database. | Yes | `_xXX_DUMMY_KEY_XXX_=` |
| `EMERGENT_UNIVERSAL_KEY` | Optional key for AI features using Emergent infrastructure. | No | `emg_...` |

## `.env.example`
A sample environment configuration file should look like this:

```env
# Frontend
REACT_APP_BACKEND_URL=http://localhost:8001

# Backend
MONGO_URL=mongodb://localhost:27017
DB_NAME=medigenie
JWT_SECRET=super_secret_jwt_string_replace_in_production
ENCRYPTION_KEY=super_secret_32_byte_fernet_key_replace_in_production
```