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
2. Inventory existing logins with their owners. Older Rain releases stored only
   the most recent key centrally. Have owners confirm the fingerprints of any
   additional devices they want to keep. An administrator can add the confirmed
   public keys to the corresponding central file before switching SSH settings.
   Do not bulk-import files from home directories or temporary directories.
3. Build the wheel with `uv build`. Stop rain-web and rain during the switch.
   From a trusted checkout, run `sudo env NO_RESTART=1 ./deploy/deploy.sh`.
   For a custom store, set KEYS_DIR for the installer, RAIN_KEYS_DIR in sync.env
   and the matching absolute AuthorizedKeysFile path in rain.conf.
4. Append the Match block in rain.conf at the end of /etc/ssh/sshd_config, once.
   Run `sudo sshd -t` and `sudo sshd -T -C user=MEMBER,host=localhost,addr=127.0.0.1`
   with a real managed username. Check authorizedkeysfile, authorizedkeyscommand,
   trustedusercakeys and authenticationmethods against the block. Repeat for
   your administrator to confirm their existing configuration. Earlier matching
   rules may win. Reload the distribution's SSH service after validation.
5. Run `sudo systemctl daemon-reload` and `sudo systemctl start rain rain-web`.
   Test an existing member key and a newly registered key in new SSH sessions,
   and confirm the administrator can open a second connection before closing the first.

If a member loses access, use the console or existing administrator session to
repair their central keys. To roll back the SSH policy, restore the saved SSH
configuration, run sshd -t and reload sshd. Keep the privileged home-file writer
disabled while investigating.

## Offboard a member

Disable Misty eligibility to stop registration, remove the member's tailnet
access, and remove their managed public-key file. Roster sync only provisions
active people. It does not revoke existing keys, sessions or Slurm jobs. Handle
active sessions and jobs according to the team's offboarding policy.
