# Managed compute login keys

Rain stores verified public keys in /var/lib/rain/keys/<login>.pub. OpenSSH reads
that file as the login user. The file must be root-owned and readable (0644).
Use 0755 for the key directory and keep every parent root-owned, traversable and
protected against member writes. The sync and web services never need to edit
members' SSH files. Each registration preserves previously registered devices.

## Migrate an existing host

1. Keep an administrator SSH session and a working console available. Check that
   the msty-* accounts are the Rain-managed users. Back up sshd_config, the
   managed store and the current effective SSH settings.
2. For logins that should keep access, inventory devices with their owners.
   Older Rain releases stored only the most recent key centrally. Have owners
   confirm the fingerprints of any additional devices they want to keep.
   An administrator can add the confirmed public keys to the corresponding central file before switching SSH settings.
   Do not bulk-import files from home directories or temporary directories.
   A fresh host with no saved member keys can skip the inventory.
   If the installer reports unsafe ownership or permissions, move the old
   store aside and populate a fresh store using only owner-confirmed keys.
   Changing permissions alone cannot establish who added a key.
3. Build the wheel with `uv build`. Stop rain-web and rain during the switch.
   If test members will register again, move their saved key files out of the
   active store into the administrator backup while both services are stopped.
   Keep their Linux accounts and home directories.
   For a custom store, set `RAIN_KEYS_DIR` in the services' `sync.env` before
   installing. The installer reads this setting when `KEYS_DIR` is unset.
   From a trusted checkout, run
   `sudo env NO_RESTART=1 NO_SSHD_RELOAD=1 ./deploy/deploy.sh`.
   The installer applies the managed-key migration and writes the Rain
   `Match User msty-*` block if needed. These flags leave Rain stopped and
   defer the SSH reload until you finish the checks below.
4. Inspect the installed block in `/etc/ssh/sshd_config`.
   Run `sudo sshd -t` and `sudo sshd -T -C user=MEMBER,host=localhost,addr=127.0.0.1`
   with a managed username (a representative `msty-*` name on a fresh host).
   Compare the member's effective settings with [rain.conf](rain.conf), using
   the configured key directory if it differs from the default. Repeat for your
   administrator and compare with their saved settings. Earlier matching
   rules may win. Reload the distribution's SSH service after validation.
5. Run `sudo systemctl daemon-reload` and `sudo systemctl enable --now rain rain-web`.
   Test a newly registered key in a fresh SSH session. If preserving existing
   devices, test a previously enrolled key too. Confirm the administrator can
   open a second connection before closing the first.

If a member loses access, use the console or existing administrator session to
repair their central keys. To roll back the SSH policy, restore the saved SSH
configuration, run sshd -t and reload sshd. Keep the privileged home-file writer
disabled while investigating.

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
   systemd-run --wait --pipe --collect -p EnvironmentFile=/etc/misty-slurm-sync/sync.env /usr/local/lib/misty-slurm-sync/venv/bin/rain-offboard --apply --confirm-person UUID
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
or the member's email.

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
is lifted by the offboarding timer within five minutes of its end. `rain unban`
refuses a member Misty offboarded unless you add `--force`. Revoke the
Tailscale share by hand. Bans, unbans and kicks are appended to
`/var/lib/rain/audit.log`.

Misty admins can also ban from Discord with `/compute-access ban`, `unban` and
`status`. To apply those bans here, give the gateway key the `compute:read`
scope and set `MISTY_COMPUTE_BANS=1` in `/etc/misty-slurm-sync/sync.env`. The
offboarding timer then applies a Misty ban within five minutes, the same way
`rain ban` does, and the portal refuses a banned person's registration. Only
Misty lifts a Misty ban. `rain unban` on one is undone at the next sync. Misty
never lifts a ban made with `rain ban`. Run `rain-offboard` without `--apply`
to list the Misty bans it would apply or lift.

Rain records each member's email and name in `/var/lib/rain/members/` when
they register a key. Existing logins without a record are populated when their
owner registers a key again; `rain members` has no import option. To check for
missing metadata, run `rain members` and coordinate a fresh key registration
with the affected member through the portal.
