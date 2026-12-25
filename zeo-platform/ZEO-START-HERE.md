# Zeo development copy

This directory is a separate copy of the supplied MediGenie source. The original extraction remains under `../medigenie-source`.

Start with `../output/medigenie-review/ZEO-FOUNDATION-REVIEW.md` and `../zeovision-introduction.md` for the product context and source-review limits.

The new root and `/zeo-preview` are a synthetic, in-memory design prototype. Booking, overlap rejection and session follow-up interactions work in the preview; refresh resets changes. It is not a connected Zeo backend. `/login` and other original routes retain the inherited application. `/medigenie-reference` retains the original landing page.

Frontend: `cd frontend`, `npm install --legacy-peer-deps`, `npm start`. Configure the API URL/proxy and backend environment separately for inherited API workflows. Do not seed production data with demo scripts. See inherited deployment docs for the backend; those docs describe the source system, not a verified Zeo deployment.

Zeo-specific code: `frontend/src/pages/zeo/ZeoWorkspace.jsx` and `zeo.css`. The API client now defaults to same-origin `/api` when `REACT_APP_BACKEND_URL` is absent.

Still needed: child/guardian relationships, therapist/educator capabilities, child-specific support-circle consent/sharing, connected session records, parent workspace and shared discussion. Retained source is not a claim these additions already exist.

After `npm run build` in `frontend`, run `python3 scripts/serve_preview.py` from this directory to view the compiled SPA at `http://127.0.0.1:3102`. It provides fallback for frontend routes, with no backend API emulation. The standalone preview can also be compiled with `node preview/build.cjs` from the frontend directory.
