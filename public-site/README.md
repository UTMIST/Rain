# Public compute access guide

Deploy the guide in the existing **UTMIST Infrastructure / compute** Vercel
project. Its production domain is compute.utmist.ca. The previous deployment
was built from Mist and carries the older mist-compute deployment name.

## Switch the existing project to Rain

1. In **Deployments**, record the current production deployment URL for rollback.
   Under **Settings → Build and Deployment**, set **Root Directory** to
   `public-site` and **Framework Preset** to **Other**. Clear the old Mist
   overrides (`npm ci`, the TypeScript/Vite build command and `dist`). The
   checked-in vercel.json skips install and build and serves `site`.
2. Under **Settings → Git → Connected Git Repository**, choose **GitHub** and
   connect **UTMIST/Rain**. If the GitHub App asks for repository access, select
   Rain. Use `main` for Production and the public guide PR branch for Preview.
   Connecting the repository can trigger a build. The `public-site` directory
   must exist on the revision being deployed.
3. In the Rain preview, confirm Misty and the wordmark load, both help sections
   expand and the portal link opens https://compute.utmist.ca/. Confirm that
   /verify-code and /api/request-code return 404. The public page needs no
   environment variables or credentials.
4. Deploy the reviewed Rain commit to Production when ready. Use the existing
   domain assignment and public Vercel DNS. The private address belongs in the
   Tailscale restricted resolver. Verify the public instructions off Tailscale
   and the private registration and SSH flow from a connected member device.

To roll back the public page, use the saved deployment in this same project's
Deployments list and select Instant Rollback when available. The private
resolver can be rolled back independently.

## Brand assets

The blue-and-white Misty logo was supplied by UTMIST for the compute guide.
The wordmark comes from the UTMIST homepage. The typeface is
Instrument Sans, distributed locally with its SIL Open Font License. The page
uses the homepage's ink and indigo plus Misty's neutral interface colors.
[UTMIST wordmark](https://github.com/UTMIST/UTMIST/tree/c7fe8cab6dab90e12b94e7cab63cfdfc605b8332/client/public/home-redesign)
· [Misty colors](https://github.com/UTMIST/Misty/blob/aa83c5f1ac145083787da6ed7afd9569dee8618b/discord-bot/src/web/public/style.css)
· [Font license](site/fonts/OFL.txt)

The public and private sites share a browser origin. Keep scripts, cookies,
credential fields and service workers off the public guide. Treat production
publishers to either site as trusted operators and check for any prior service
worker on the domain before cutover.
