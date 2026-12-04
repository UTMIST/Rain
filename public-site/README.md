# Public compute guide

**Edit [ACCESS.md](ACCESS.md)** to change the public guide. The `####` subsection in step two also supplies the key instructions in private registration.

## Edit and preview

```sh
cd public-site
npm ci
npm run build:all
python3 -m http.server 8000 --bind 127.0.0.1 --directory site
```

On Windows with the Python launcher, use `py` in place of `python3` for the last command.
Open <http://localhost:8000>. After an edit, rebuild and refresh. In the Markdown, a `###` heading makes a step under **Get access** or a question under **Access help**.

Commit the regenerated `src/rain/templates/ssh_key_help.html` with guide edits. Vercel builds the public page from Markdown. The Rain package includes the private copy so it can serve the help directly.

### Review a pull request

Open the Vercel preview linked from the PR when available. If Vercel reports a preview permission error, open the **Rain** workflow run for the `pull_request` event. Download **public-compute-guide** from **Artifacts**, extract it, and run the following command in the directory containing `index.html`:

```sh
python3 -m http.server 8000 --bind 127.0.0.1
```

Visit <http://localhost:8000> to review the built guide. The local server serves the files directly. Use a hosted preview to verify the headers in `vercel.json`.

A Vercel Pro Viewer can inspect deployments. Creating a hosted preview requires deploy access to **UTMIST Infrastructure / compute**. A team owner can grant that access to a regular contributor or create a preview of the reviewed PR commit from the project's **Deployments** page. [Vercel access roles](https://vercel.com/docs/rbac/access-roles)

## Deploy in Vercel

Use **UTMIST Infrastructure / compute**, the existing project that served the Mist site.

1. Save the current production deployment URL for rollback.
2. Under **Build and Deployment**, set root to `public-site` and preset to **Other**. Clear the old Mist overrides, then connect **UTMIST/Rain** under **Settings → Git**. [vercel.json](vercel.json) installs, builds, and publishes `site`.
3. Preview the PR branch. Check the guide, SSH examples and FAQ. Public registration paths (`/verify-code` and `/api/request-code`) should return 404. Check for an old service worker on this shared origin.
4. From a device that accepted the machine share, [verify private registration](../deploy/edge/sharing.md) and the SSH config in ACCESS.md. Once the guide reaches `main`, deploy `main`. Open the public page off Tailscale, then connect and follow **Log in with Misty** from that same page.
5. Keep public DNS on Vercel. Recipients stay on their own tailnets.

**Rollback:** Restore the saved deployment from **Deployments** using Instant Rollback when available.

[Layout](layout.html) · [Styles](site/styles.css) · [UTMIST design source](https://github.com/UTMIST/UTMIST/blob/c7fe8cab6dab90e12b94e7cab63cfdfc605b8332/client/src/features/public-site/pages/home-redesign.tsx) · [Font license](site/fonts/OFL.txt)
