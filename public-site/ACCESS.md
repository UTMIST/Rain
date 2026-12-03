# Connect to **UTMIST compute**

Accept a share of the compute machine, verify your Misty email, and log in with SSH.

## Get access

Already registered on this laptop? Connect Tailscale and go to step 3.

### 1. Accept the machine share

[Install Tailscale](https://tailscale.com/download) and sign in with your own account. Ask the compute team on [UTMIST Discord](https://discord.com/invite/88mSPw8) to share the `utmist` machine with you. Accept the share link in your browser. Keep Tailscale connected to the account that accepted it.

### 2. Log in with Misty and register your key

[Log in with Misty](https://utmist.tail459b5e.ts.net/) to open private registration. Enter your Misty email and check your inbox for the verification code.

On Windows, open **PowerShell**. On macOS or Linux, open **Terminal**. If you need an SSH key, run `ssh-keygen -t ed25519`. Press Enter for the default filename. If asked to overwrite a key, answer **no**.

Copy your **public** key. Use your own filename if different.

**Windows PowerShell**

```powershell
Get-Content "$HOME\.ssh\id_ed25519.pub" | Set-Clipboard
```

**macOS or Linux** — Copy the entire line this prints.

```sh
cat ~/.ssh/id_ed25519.pub
```

Submit the code and public key in the portal. Save the `msty-…` username Rain gives you.

### 3. Connect with SSH

Once per laptop, add the following entry near the top of your SSH config. On macOS or Linux, edit `~/.ssh/config`. On Windows, run `notepad "$HOME\.ssh\config"` in PowerShell. Save the file as `config` with no `.txt` extension. Keep any existing entries for other machines.

```sshconfig
Host compute.utmist.ca
    HostName utmist.tail459b5e.ts.net
    IdentityFile ~/.ssh/id_ed25519
    IdentitiesOnly yes
```

If you registered a different key, change `IdentityFile` to the path of its **private** key. Keep Tailscale connected. Replace `YOUR_LOGIN` with your Rain username.

```sh
ssh YOUR_LOGIN@compute.utmist.ca
```

On first connection, confirm the server fingerprint with the compute team. Run `whoami` to check your login. Use [Slurm](https://slurm.schedmd.com/quickstart.html) to submit jobs and `exit` to disconnect.

## Access help

### The registration page won't open

Check that Tailscale is connected and lists the shared machine `utmist`. If it is missing, open the share invitation with the same account you use in the app. If it is listed, enable **Use Tailscale DNS** and open [private registration](https://utmist.tail459b5e.ts.net/) again.

### SSH asks for a password or uses the wrong key

You can connect directly to the shared machine without an SSH config. Set the filename below to your **private** key and use your Rain username. The `.pub` file goes in the registration portal.

```text
ssh -o IdentitiesOnly=yes -i "$HOME/.ssh/id_ed25519" YOUR_LOGIN@utmist.tail459b5e.ts.net
```

A key passphrase unlocks your local key. At a server password prompt, press Ctrl+C and check the username and registered key.

### Windows says ssh or ssh-keygen is not recognized

Search **Start** for **Optional features** and add **OpenSSH Client**. Reopen PowerShell and run `ssh -V`. [Microsoft's OpenSSH installation guide](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse)
