# Market Brain — AI Agent Version & Deployment Rules

**Every commit/push to `main` auto-deploys to Cloudflare Pages.**
To verify that the live site matches the codebase, **always bump the version before committing and pushing**.

## Required Workflow for Any Change

1. Make your UI/code edits in:
   - `web/templates/dashboard.html`
   - `web/static/dashboard.css`
   - `web/static/dashboard.js`
2. Bump the version with the helper script:
   ```bash
   python scripts/bump_version.py patch "Short summary of what changed"
   ```
   *(Use `minor` for new features or `major` for breaking redesigns.)*
   This automatically:
   - Updates `VERSION.json` and appends an entry to `history`
   - Updates `?v=<new_version>` cache-busting links in `web/templates/dashboard.html`
   - Copies the updated `index.html`, `static/dashboard.css`, `static/dashboard.js`, `guide.html`, and `VERSION.json` into `cloudflare_pages_dist/`
3. Commit and push to `main`:
   ```bash
   git add .
   git commit -m "vX.Y.Z: Short summary"
   git push origin main
   ```
4. **Verify deployment:** Open the live Cloudflare Pages URL and check the **version badge in the footer**. When it matches `VERSION.json`, the new deploy is live.

## Security Rules
- Never commit `.env`, Kotak Neo credentials, MPIN/TOTP, or GitHub PAT tokens (`github_pat_...`).
- Keep the honest `Simulator preview` banner whenever no live Kotak Neo backend is connected.
