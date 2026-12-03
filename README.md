# GrowLoop Engine (24/7, free)

Ye repo GrowLoop app ka cloud engine hai. GitHub Actions har ~10 minute me `engine/publish.py` chalata hai
aur `queue/` me jo posts due hain unhe official Instagram Graph API se publish karta hai.

- `queue/*.json` — app ki scheduled posts (status: QUEUED → PUBLISHED / FAILED)
- `media/` — upload ki gayi photos/videos (publish hote hi delete ho jaati hain)
- `state/heartbeat.json` — roz ek baar update, taaki GitHub schedule band na kare

Secrets (Settings → Secrets and variables → Actions): `IG_ACCESS_TOKEN`, `IG_USER_ID`.
GitHub Pages: Settings → Pages → Deploy from branch → `main` / root.
