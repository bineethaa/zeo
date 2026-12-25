# Frontend Architecture

## Framework & Stack
- **Framework**: React.js (Create React App structure).
- **Routing**: React Router DOM v6/v7.
- **Styling**: Tailwind CSS + raw CSS (`index.css`, `App.css`).
- **UI Components**: Shadcn UI (Radix UI primitives wrapped with Tailwind).
- **State Management**: React state hooks (`useState`, `useReducer`, `useEffect`) and Context API (`AuthProvider`, `PermissionProvider`).
- **Data Fetching**: Axios via a centralized interceptor (`/lib/api.js`).

## Folder Structure
```text
/app/frontend/src/
 ├── components/       # Reusable UI elements (Common.jsx, DashboardLayout.jsx, ui/)
 ├── lib/              # Utilities (api.js, auth.jsx, permissions.jsx, utils.js)
 ├── pages/            # Page components grouped by domain/role
 │    ├── clinicadmin/ # Staff, Doctors, Settings
 │    ├── clinical/    # EncounterSummaryPage
 │    ├── doctor/      # Doctor dashboard
 │    ├── patient/     # Patient portal
 │    ├── patient360/  # Shared Patient history view
 │    ├── rbac/        # Roles & permissions
 │    ├── reception/   # Front desk queues & billing
 │    └── superadmin/  # Platform management
 ├── App.js            # Main router
 └── index.js          # Entry point
```

## Auth & Token Handling
- Tokens are stored in `sessionStorage` (migrated from `localStorage` to prevent XSS persistence risks).
- Axios interceptor automatically attaches the `Authorization: Bearer <token>` header.
- On 401 responses, the interceptor clears the session and triggers a window reload to force re-login.

## Known Frontend Issues
- There are ~93 non-critical React hook dependency warnings (`react-hooks/exhaustive-deps`) present in the console. These do not break functionality but are technical debt.
- The document upload feature inside Patient 360 is currently a UI placeholder ("under construction").

## Shared branding and scheduling UI

- `components/Mascot.jsx` is the only mascot source map. Use its `main`, `avatar`, and `empty` variants instead of direct image paths.
- `components/MediGenieLogo.jsx` accepts a `size` prop; public header/footer and login intentionally use different presentation sizes.
- `components/PublicSiteChrome.jsx` owns the shared public header/footer.
- `pages/Landing.jsx` owns the marketing hero, assistant conversation, pricing cards, CTA, and FAQ content.
- `pages/clinicadmin/DoctorModulePages.jsx::DoctorScheduleTab` uses weekday cards and schema-v2 working blocks. Do not reintroduce a single-break-only control; gaps between blocks represent any number of breaks.
- `index.css` contains scoped clinic-directory layout improvements selected through the directory view control.
