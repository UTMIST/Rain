# Public compute access guide

In the UTMIST Infrastructure Vercel team, import UTMIST/Rain as a new project.
Choose the Other framework preset and set Root Directory to `public-site`.
The checked-in Vercel config publishes only the `site` directory. The guide
needs no environment variables, API credentials, server functions or rewrites.

Preview at the project's generated Vercel URL. Confirm the homepage and CSS
load, registration endpoints such as /verify-code and /api/request-code return
404, and the portal button links to https://compute.utmist.ca/. Verify the
private registration path on a tailnet test device before switching the public
custom domain. Move the exact compute.utmist.ca production domain from
mist-compute to the reviewed public project. Record the old project and public
DNS values for rollback. If Vercel requests a project-specific CNAME, use its
current recommendation for the public site. The private IP belongs exclusively
in the Tailscale restricted resolver.

The public and private sites share a browser origin. Keep this page static,
without scripts, cookies, credential fields or a service worker. Everyone who
can publish to either origin is a trusted operator. Restrict production deploy
permissions accordingly. Verify that previous deployments did not register a
service worker for this origin before cutover.

To roll back the public page, reassign the exact domain to its previous Vercel
project and restore its public DNS target if it changed. The private resolver
can be rolled back independently.
