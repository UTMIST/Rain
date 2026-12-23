# Deploy and emergency plan

This plan covers issues #7 and #8. Nothing in it is built yet. Merging this
file means the team agrees with the plan. It changes no code.

## Where we are

- GitHub tests every commit, and Vercel publishes the public guide.
- PR #33 added an updater that fetches `main` every 5 minutes. Nobody has
  installed it on the compute host. Rain there is still updated by hand.
- A Rain update does not end SSH sessions or Slurm jobs, because logins and
  jobs do not pass through Rain. It does take the portal down while it runs.
- An operating system or kernel update can end sessions and jobs. Nothing
  handles those today.
- No maintainer can stop Rain, close SSH, drain Slurm or reboot a node
  without an SSH session.

## How a request reaches a node

- Each node fetches everything from GitHub. Nothing connects to a node.
- One script on the node, `rain-ops`, runs a fixed list of actions.
- A maintainer opens the GitHub app, picks a node and an action in the
  "Rain ops" workflow, and taps Run workflow. The workflow does nothing and
  holds no secrets.
- The node asks GitHub for new runs every 30 seconds. It runs an action only
  if the account that tapped is in a root-only operator list on the node.
  Write access to this repository is not enough.
- The node stores the hash of the workflow file and ignores runs from any
  other copy. A person with write access then cannot change what an
  operator's tap means.
- The node ignores runs older than 10 minutes and runs it has already seen.
- The node posts each result to a private Discord channel.
- Over SSH, the same actions are `sudo rain-ops <action>`.

## Levels of shutdown

Each level includes the levels before it.

1. Hold stops automatic updates. It interrupts nothing.
2. Pause stops Rain and shows a maintenance page on the portal. SSH sessions
   and jobs continue. Bans are not applied while Rain is paused.
3. Close refuses new member SSH logins and stops Slurm from starting jobs.
   Open sessions and running jobs continue.
4. Seal SSH refuses new SSH connections from every device that is not a
   listed admin device. Use it for a flaw in sshd.
5. Evict ends member sessions and cancels their jobs on that node. The
   maintainer types the hostname to confirm.
6. Reboot has three forms. "Reboot when empty" waits up to 1 day for running
   jobs. "Reboot now" and "power off" need the typed hostname. After a power
   off, a person has to press the power button.

Resume undoes only what `rain-ops` did. A reboot does not reopen access. An
emergency level always wins over the updater.

## Updates

- A commit that builds the same image restarts nothing. Commits that only
  change a workflow or the public guide stop restarting the portal.
- For a new image, the updater waits until no registration or ban is in
  progress. It swaps the image without stopping Rain, then restarts
  `rain.service` and `rain-web.service`. The estimate for portal downtime is
  2 seconds.
- The updater calls the portal's `/health` endpoint after the restart. If
  the call fails, the updater restores the previous image and skips that
  commit.
- Before it changes anything, the updater checks the shared home mount, the
  SSH policy, and that systemd's attached-unit directory holds no file the
  updater did not write. A failed check stops the update before any service
  stops.
- The updater keeps the image from #33.
- Each node checks for Ubuntu security updates every day and has Livepatch
  enabled. A node never reboots itself. GPU driver updates wait for a
  planned reboot.
- An sshd update restarts only the listener. Open sessions continue.
- For a kernel reboot, a Slurm reservation set 25 hours ahead stops long
  jobs from starting. "Reboot when empty" then runs.

## Both nodes and future nodes

- Each node runs its own copy of `rain-ops` and acts only on runs that name
  it.
- One setup command prepares a new node. It installs `rain-ops`, daily
  update checks and Livepatch. The node is then added to the workflow's node
  picker.
- The updater runs on `utmist-z1OPA08` only, because Rain runs only there.
- On `utmist-tt`, close and evict act on the `tt` partition. Members already
  cannot SSH to that node.
- `utmist-tt` holds every member's home directory and the user directory.
  Rebooting it drains both partitions first.

## Order of work

1. On both nodes, with no pull request, enable Livepatch and daily update
   checks.
2. Install `rain-ops` on the compute host as it runs today, with status,
   hold, pause, close and resume. This step needs neither Nix nor the
   updater.
3. Add the "Rain ops" workflow and the Discord replies. The test is Ethan
   tapping "status" from his phone.
4. Add seal SSH, evict and the three reboots. The first use is the reboot
   that #28 needs.
5. Track the patching config in the repo. Add a daily report from each node
   and a security notice feed, both posted to Discord. Install `rain-ops` on
   `utmist-tt`.
6. Fix the updater. Test the image swap in CI on systemd 249 before the
   compute host runs it.
7. Move the compute host to the updater and enable the timer.

Steps 1 to 5 close #8. Steps 6 and 7 close #7. The stop controls come first
because they work on the host as it runs today.

## Security

- **GitHub accounts.** An operator account can pause, evict, reboot and
  power off a node. That is an outage. It cannot run code. Once step 7 is
  done, an account that can merge to `main` can run code as root on the
  compute host within about 5 minutes. The GitHub org requires two-factor
  login.
- **This repository.** It is public. Anyone can read the action list and the
  run history, including when a node was sealed or rebooted. The workflow
  holds no secrets.
- **Between GitHub and a node.** A node opens no new port. The phone path
  depends on GitHub being up. SSH remains the fallback.
- **On a node.** `rain-ops` is new code that runs as root. It takes a node
  name and an action name from fixed lists, and nothing else from the
  request. Two new secrets live on each node. The read-only GitHub token can
  only read public data. The Discord webhook lets a thief post fake results,
  so nobody should treat a Discord message as proof. Check with status.
- **Members.** Pause stops bans from being applied. Close does not stop an
  attack on sshd that works before login. Seal SSH does. The seal is a
  firewall rule that has to load before sshd at boot, so sshd will not start
  if the rule fails to load. The typed hostname guards against mistakes. It
  does not stop an attacker.
- **The operating system.** Daily checks bring a security fix within about a
  day. Livepatch covers only high and critical kernel flaws. No node has a
  remote console, so a reboot that fails needs a person on site.

## Positions to confirm

Brandon's positions. Approving this pull request confirms them.

1. The image from #33 stays. The CI test in step 6 has to pass before the
   compute host moves to the updater.
2. Power off is available from a phone, with the typed hostname.
3. Admins can still merge past the branch checks. An admin account can
   therefore deploy code as root with no review and no passing test.

Still open: who is in the operator list.

## Not proven

- Nobody has run the image swap that stops nothing. It was checked only
  against the systemd 249 source.
- `portablectl` is not installed on the compute host. Step 7 needs the
  `systemd-container` package and Nix.
- Nobody has confirmed that the GitHub app shows the node and action
  pickers on every phone.
- Nobody has confirmed that Livepatch works with the compute host's GPU
  driver.
- The times in this plan are estimates. The first drill measures them.
