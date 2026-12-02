# Connect to **UTMIST compute**

Join UTMIST’s network, register your laptop, then log in with SSH.

## Get access

Keep [this guide on GitHub](https://github.com/UTMIST/Rain/blob/main/public-site/ACCESS.md) open while you register.

### 1. Join Tailscale

[Install Tailscale](https://tailscale.com/download). Ask the compute team on [UTMIST Discord](https://discord.com/invite/88mSPw8) for an invite. Accept it and connect to UTMIST.

### 2. Register your SSH key

On Windows, open **PowerShell** from Start. On macOS or Linux, open **Terminal**. If you need a key, run `ssh-keygen -t ed25519`. Press Enter for the default filename. If asked to overwrite an existing key, answer **no**.

If you chose a different filename, use its `.pub` file below.

**Windows PowerShell** — Copy the public key to your clipboard.

```powershell
Get-Content "$HOME\.ssh\id_ed25519.pub" | Set-Clipboard
```

**macOS or Linux** — Print the public key, then copy the entire line.

```sh
cat ~/.ssh/id_ed25519.pub
```

Open [compute.utmist.ca](https://compute.utmist.ca/), verify your Misty email, and paste the key. Save the username Rain shows you.

### 3. Log in

Keep Tailscale connected. Replace `YOUR_LOGIN` with your Rain username.

```sh
ssh YOUR_LOGIN@compute.utmist.ca
```

On first connection, confirm the server fingerprint with the compute team. Run `whoami` to check your login. Use [Slurm](https://slurm.schedmd.com/quickstart.html) to submit jobs and `exit` to disconnect.

## Access help

### Windows says `ssh` or `ssh-keygen` is not recognized

Search **Start** for **Optional features** and add **OpenSSH Client**. Reopen PowerShell and run `ssh -V`. Once it prints a version, continue with step 2. [Microsoft’s OpenSSH installation guide](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse)

### SSH asks for a password or refuses my key

In PowerShell or Terminal, use `-i` to select your **private key**. Adjust the filename if needed. The `.pub` file goes in the portal.

```text
ssh -o IdentitiesOnly=yes -i "$HOME/.ssh/id_ed25519" YOUR_LOGIN@compute.utmist.ca
```

A **key passphrase** unlocks your local key. For a **server password** prompt, press Ctrl+C and check the username and key.

### Can I type a shorter command?

On Windows, run `notepad "$HOME\.ssh\config"` in PowerShell. If creating the file, choose **Save as type → All files** and name it `config` without an extension. On macOS or Linux, open `~/.ssh/config`.

Add this entry. Replace `YOUR_LOGIN` and adjust the key path if needed.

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
