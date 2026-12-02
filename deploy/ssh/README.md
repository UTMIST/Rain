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

Disable Misty eligibility to stop registration, remove the member's tailnet
access, and remove their managed public-key file. Roster sync only provisions
active people. It does not revoke existing keys, sessions or Slurm jobs. Handle
active sessions and jobs according to the team's offboarding policy.
