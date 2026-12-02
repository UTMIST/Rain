# Publish the public compute guide

**Editing the member instructions?** Open [ACCESS.md](ACCESS.md). GitHub renders the same instructions members read on the site. After they join Tailscale, the private registration portal links back to that file.

## Edit and preview

1. Edit `ACCESS.md`. The page title and opening paragraph appear next to Misty. The two `##` headings introduce setup and help. Each `###` in setup becomes a step card. Each `###` in help becomes an expandable question. Use ordinary Markdown for links, paragraphs and code blocks.
2. From the repository root, run the commands below with Node.js and npm installed.
3. Open <http://localhost:8000>. After editing Markdown, run `npm run build` again in `public-site/` and refresh. The build writes `site/index.html`. Commit the Markdown. To change the design, edit [the layout](layout.html) or [the stylesheet](site/styles.css).

```sh
cd public-site
npm ci
npm run build
python3 -m http.server 8000 --bind 127.0.0.1 --directory site
```

## Deploy in Vercel

The existing **UTMIST Infrastructure / compute** project owns the public `compute.utmist.ca` domain. Its previous production deployment came from Mist. After cutover Vercel serves this static guide to public visitors. Tailscale routes connected members to the [private compute host](../deploy/edge/README.md).

1. In **Deployments**, save the current production deployment URL for rollback.
2. Under **Settings → Build and Deployment**, set the root directory to `public-site` and the framework to **Other**. Clear the old Mist project overrides. The [checked-in configuration](vercel.json) runs `npm ci`, builds with `npm run build`, and publishes `site`. No credentials are needed to build the guide.
3. Under **Settings → Git**, connect **UTMIST/Rain**. Use the guide PR branch for Preview and `main` for Production. Connecting Git can start a build. Select a revision that contains `public-site/`.
4. Open the preview. Check the logo, all three steps, the SSH examples, and the expandable questions. Confirm that `/verify-code` and `/api/request-code` return 404. Both sites share a browser origin. Keep the public page script-free and check the old deployment for a service worker before switching.
5. After the private endpoint passes its live checks and the guide reaches `main`, deploy the reviewed Rain revision in the same project. Off Tailscale, check the joining guide. On Tailscale, check registration and SSH. Public DNS stays pointed at Vercel.
6. To show the guide link on the private registration and confirmation screens, update Rain on the compute host to this release using the [host install procedure](../deploy/edge/install.md). Verify the link opens the guide on GitHub after merge.

**Roll back** from the project’s Deployments list using the saved deployment and Instant Rollback when available.

## Design sources

This static guide uses the homepage redesign from UTMIST/UTMIST at
`c7fe8cab`. Its solid indigo section, selection highlight, Instrument Sans
type scale, pill link with the original arrow, bordered step cards and native FAQ
rows are adapted to the compute onboarding steps. The UTMIST wordmark and
arrow are served locally alongside the blue-and-white Misty logo supplied
for this guide.

[Homepage layout and FAQ](https://github.com/UTMIST/UTMIST/blob/c7fe8cab6dab90e12b94e7cab63cfdfc605b8332/client/src/features/public-site/pages/home-redesign.tsx)
· [Mission palette and selection styles](https://github.com/UTMIST/UTMIST/blob/c7fe8cab6dab90e12b94e7cab63cfdfc605b8332/client/src/features/public-site/styles/home-redesign.css)
· [Shared components](https://github.com/UTMIST/UTMIST/tree/c7fe8cab6dab90e12b94e7cab63cfdfc605b8332/client/src/shared/ui)
· [Font license](site/fonts/OFL.txt)
