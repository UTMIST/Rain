# Connect to **UTMIST compute**

Join UTMIST’s network, register your laptop, then log in with SSH.

## Get access

Keep [this guide on GitHub](https://github.com/UTMIST/Rain/blob/main/public-site/ACCESS.md) open while you register.

### 1. Join Tailscale

[Install Tailscale](https://tailscale.com/download). Ask the compute team on [UTMIST Discord](https://discord.com/invite/88mSPw8) for an invite. Accept it and connect to UTMIST.

### 2. Register your SSH key

Open Terminal (macOS/Linux) or PowerShell (Windows). If you need a key, run `ssh-keygen -t ed25519`. If asked to overwrite an existing key, answer **no**.

Copy the public key with `cat ~/.ssh/id_ed25519.pub` (use your filename if different). Open [compute.utmist.ca](https://compute.utmist.ca/), verify your Misty email, and paste the key. Save the username Rain shows you.

### 3. Log in

Keep Tailscale connected. Replace `YOUR_LOGIN` with your Rain username.

```sh
ssh YOUR_LOGIN@compute.utmist.ca
```

On first connection, confirm the server fingerprint with the compute team. Run `whoami` to check your login. Use [Slurm](https://slurm.schedmd.com/quickstart.html) to submit jobs and `exit` to disconnect.

## Access help

### SSH asks for a password or refuses my key

Use `-i` to select the matching **private key** on your laptop. Use your own filename if it differs. The `.pub` file goes in the portal.

```sh
ssh -o IdentitiesOnly=yes -i "$HOME/.ssh/id_ed25519" YOUR_LOGIN@compute.utmist.ca
```

A **key passphrase** unlocks your local key. For a **server password** prompt, press Ctrl+C and check the username and key.

### Can I type a shorter command?

Add this to `~/.ssh/config` on your laptop. On Windows, the file is `%USERPROFILE%\.ssh\config`. Replace `YOUR_LOGIN` and adjust the key path if needed.

```sshconfig
Host utmist-compute
    HostName compute.utmist.ca
    User YOUR_LOGIN
    IdentityFile ~/.ssh/id_ed25519
    IdentitiesOnly yes
```

Now run `ssh utmist-compute`.

### I still see this guide instead of registration

Select the UTMIST network in Tailscale, enable **Use Tailscale DNS**, and reopen [the portal](https://compute.utmist.ca/). If your browser uses custom DNS, switch to your device’s resolver.
