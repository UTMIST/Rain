# Managed compute login keys

Rain stores verified public keys in /var/lib/rain/keys/<login>.pub. OpenSSH reads
that file as the login user. The file must be root-owned and readable (0644).
Use 0755 for the key directory and keep every parent root-owned, traversable and
protected against member writes. The sync and web services never need to edit
members' SSH files. Each registration preserves previously registered devices.

## Set up managed SSH keys

1. Keep an administrator SSH session and a working console available. Ensure
   `/var/lib/rain/keys` is root-owned with mode 0755 and every key file is
   root-owned with mode 0644. If ownership or permissions are unsafe, set the
   store aside and rebuild from owner-confirmed keys. Changing permissions
   alone cannot establish who added a key. For a custom store, set `RAIN_KEYS_DIR` in
   `sync.env` before deploying. Use an absolute path with only letters, digits,
   `/`, `.`, `_`, `+`, and `-`. Deployment mounts that store at
   `/var/lib/rain/keys` inside the portable services; redeploy after changing it.
2. Add the Rain `Match User msty-*` block from [rain.conf](rain.conf) to
   `/etc/ssh/sshd_config`, using the configured key directory if it differs
   from the default.
3. Run `sudo sshd -t` and
   `sudo sshd -T -C user=MEMBER,host=localhost,addr=127.0.0.1` with a managed
   username. Compare the member's effective settings with [rain.conf](rain.conf)
   and repeat for your administrator. Earlier matching rules may win. Reload
   the distribution's SSH service after validation.
4. Run `sudo ./deploy/deploy.sh`. Confirm `sudo portablectl list` shows the
   `rain` image attached, and start the services with
   `sudo systemctl start rain rain-web rain-offboard.timer rain-registration.socket`.
   Enable automatic update checks with `sudo systemctl enable --now rain-deploy.timer`.
   Test a newly registered key in a fresh SSH session and confirm the
   administrator can open a second connection before closing the first.

## Offboard a member

1. Disable the member in Misty. Rain checks existing Linux accounts by their
   Misty UUID every five minutes using the configured gateway. One inactive
   account needs two observations at least five minutes apart. A gateway
   failure suspends changes. Multiple newly inactive accounts require individual
   review. Check `journalctl -u rain-offboard.service`.
2. Rain expires the Linux login, removes its registered keys and removes all its
   ordinary account associations on the configured Slurm cluster. It retains the home and job
   history. For a reviewed bulk change, run the following as root for each UUID.

   ```sh
   sudo /usr/local/bin/rain-offboard --apply --confirm-person UUID
   ```

3. In Tailscale, open **Machines → utmist → Share** and revoke the recipient's
   share. Check `squeue -u LOGIN` and `loginctl user-status LOGIN`. For
   immediate offboarding, cancel that user's jobs and terminate their sessions
   after confirming the login. Record the share, job and session decisions.
4. To readmit a reviewed, active identity, remove only that UUID's files in
   `/var/lib/rain/revoked/` and `/var/lib/rain/offboarding/UUID.done`, then run
   `chage -E -1 LOGIN`. Reinvite the member and have them register a fresh key.

## Look up, ban or remove a member

Run these as root on the compute host. Each one accepts a login, a Misty UUID
or the member's email. Deployment installs `/usr/local/bin/rain`, which runs
the command from the deployed image.

```sh
rain members                      # every managed login, its owner and state
rain members msty-LOGIN           # one member
rain usage --since now-7days      # jobs and CPU, GPU and Tenstorrent hours
rain kick LOGIN --reason "..."    # cancel jobs and end sessions
rain ban LOGIN --reason "..."     # also expire the login, remove keys and the Slurm association
rain ban LOGIN --reason "..." --for 7d
rain unban LOGIN
```

A ban does not change the member's Misty account. It blocks registration until
`rain unban`, after which the member registers a key again. A ban with `--for`
is lifted by the offboarding timer within five minutes of its end. A ban
removes the member's keys and expires the login, then cancels their jobs and
ends their sessions, then removes the Slurm association. If a step fails, the
command exits with an error and registration stays blocked; run it again.

Lifting a ban never undoes an offboarding. If Misty offboarded the member
before or during the ban, they stay locked out when the ban ends and
`rain members` shows `offboarded`. That holds from the moment the offboarding
starts, even if one of its steps failed and the timer is still retrying it.
`rain unban` readmits such a member only with `--force`, after they are
active in Misty again. Revoke the
Tailscale share by hand. `/var/lib/rain/audit.log` records the ban attempt and
its outcome, as well as unbans and kicks. Check the invoking command's stderr
or the offboarding journal if audit storage is unavailable.

Misty admins can also ban from Discord with `/compute-access ban`, `unban` and
`status`. To apply those bans here, give the gateway key the `compute:read`
scope and set `MISTY_COMPUTE_BANS=1` in `/etc/misty-slurm-sync/sync.env`. The
offboarding timer then applies a Misty ban within five minutes, the same way
`rain ban` does, and the portal refuses a banned person's registration. Only
Misty lifts a Misty ban. `rain unban` on one is undone at the next sync. Misty
never lifts a ban made with `rain ban`. If a `rain ban` failed part-way and
Misty reports a ban for the same member, the timer finishes the host ban, and
it stays the host admin's to lift. Run `rain-offboard` without `--apply`
to list the Misty bans it would apply or lift.

Rain records each member's email and name in `/var/lib/rain/members/` when
they register a key. Existing logins without a record are populated when their
owner registers a key again; `rain members` has no import option. To check for
missing metadata, run `rain members` and coordinate a fresh key registration
with the affected member through the portal.
