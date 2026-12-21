# Public compute guide

**Edit [ACCESS.md](ACCESS.md)** to change the public guide. The two `####` subsections in step two supply the SSH key instructions and compute terms in private registration.

## Edit and preview

```sh
cd public-site
npm ci
npm run build:all
python3 -m http.server 8000 --bind 127.0.0.1 --directory site
```

On Windows with the Python launcher, use `py` in place of `python3` for the last command.
Open <http://localhost:8000>. After an edit, rebuild and refresh. In the Markdown, a `###` heading makes a step under **Get access** or a question under **Access help**.

Commit the regenerated `ssh_key_help.html` and `terms.html` in `src/rain/templates/` with guide edits. The build stamps `terms.html` with a digest of the terms, so a registration form opened before an edit asks for agreement again. `main` publishes to members, so have the UTMIST executive approve a change to the terms before it merges. Vercel builds the public page from Markdown. The Rain package includes the private copy so it can serve the help directly.

### Review a pull request

Once **Rain tests** pass on a same-repository PR to `main`, **Compute preview** sends that commit to Vercel. Open the Vercel link on the PR. Forks and Dependabot PRs can use the downloadable build.

To review the build locally, open the **Rain** workflow run for the `pull_request` event. Download **public-compute-guide** from **Artifacts**, extract it, and run the following command in the directory containing `index.html`.

```sh
python3 -m http.server 8000 --bind 127.0.0.1
```

Visit <http://localhost:8000> to review the built guide. The local server serves the files directly. Use a hosted preview to verify the headers in `vercel.json`.

Vercel deploys `main` automatically. The preview workflow uses the `VERCEL_TOKEN` environment secret in **Rain → Settings → Environments → Preview**. Limit that environment to the `main` branch. To rotate the key, replace the environment secret with a token that can deploy to **UTMIST Infrastructure / compute**.

## Deploy in Vercel

Use **UTMIST Infrastructure / compute**, the existing project that served the Mist site.

1. Save the current production deployment URL for rollback.
2. Under **Build and Deployment**, set root to `public-site` and preset to **Other**. Clear the old Mist overrides, then connect **UTMIST/Rain** under **Settings → Git**. [vercel.json](vercel.json) installs, builds, and publishes `site`.
3. Preview the PR branch. Check the guide, SSH examples and FAQ. Public registration paths (`/verify-code` and `/api/request-code`) should return 404. Check for an old service worker on this shared origin.
4. From a device that accepted the machine share, [verify private registration](../deploy/edge/sharing.md) and the SSH config in ACCESS.md. Once the guide reaches `main`, deploy `main`. Open the public page off Tailscale, then connect and follow **Log in with Misty** from that same page.
5. Keep public DNS on Vercel. Recipients stay on their own tailnets.

**Rollback:** Restore the saved deployment from **Deployments** using Instant Rollback when available.

[Layout](layout.html) · [Styles](site/styles.css) · [UTMIST design source](https://github.com/UTMIST/UTMIST/blob/c7fe8cab6dab90e12b94e7cab63cfdfc605b8332/client/src/features/public-site/pages/home-redesign.tsx) · [Font license](site/fonts/OFL.txt)
