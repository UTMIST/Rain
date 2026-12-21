# Connect to **UTMIST compute**

Accept a share of the compute machine, verify your Misty email, and log in with SSH.

## Get access

Use these steps the first time you connect from a computer.

### 1. Accept the machine share

[Install Tailscale](https://tailscale.com/download) and sign in with your own account. Ask the compute team on [UTMIST Discord](https://discord.com/invite/88mSPw8) to share the `utmist` machine with you. Accept the share link in your browser. Keep Tailscale connected to the account that accepted it.

### 2. Log in with Misty and register your key

Have this computer’s SSH **public** key (the `.pub` file) ready. With Tailscale connected, [log in with Misty](https://utmist.tail459b5e.ts.net/). Enter your email, then review and accept the compute terms before submitting the emailed code and your public key.

#### Find or create an SSH key

Open **PowerShell** on Windows or **Terminal** on macOS or Linux. Run `ls ~/.ssh` to see your keys. Look for a pair such as `utmist_compute` (private) and `utmist_compute.pub` (public). If you already have a pair, use it. If the folder is missing, create your first pair below.

**Need a new pair?** Run the command below. Press Enter to accept the suggested location, or type a full path with your chosen filename. If asked to overwrite a key, answer **no**. Follow the passphrase prompts and remember where you saved the key.

```sh
ssh-keygen -t ed25519
```

**Register the public key.** Upload the file ending in `.pub`, or use the matching command below to copy it for pasting. Substitute the path where you saved your public key. Keep the private file on your computer.

**Windows PowerShell** — copy to the clipboard.

```powershell
Get-Content "$HOME\.ssh\id_ed25519.pub" | Set-Clipboard
```

**macOS or Linux** — Copy the entire line this prints.

```sh
cat "$HOME/.ssh/id_ed25519.pub"
```

#### UTMIST compute terms and conditions

**Account Security:** You agree to take steps to keep your account reasonably secure. Only you and your agents may use your account. You agree to not let anybody else use your account, as they could use the platform maliciously. You agree not to use other people's accounts as that has security and fairness implications.

**Responsible Compute Sharing:** You share the machine with other club members. You agree to use slurm for all CPU and GPU tasks beyond housekeeping chores. You agree to not attempt privilage escalation or other invasive acts, and not attempt to maliciously or otherwise interfere with other users and other user's jobs. You agree to use the compute platform for its intended purpose, which is approved research and engineering projects related to the UTMIST club. Mining cryptocurrency is not permitted.

**Monitoring and Privacy:** You agree your use of the compute platform will be monitored by the compute team. Compute team members might inspect your files and job and might interfere with your jobs if necessary for platform maintainance. Your jobs names and allocation use is logged and this information is publicly accessible. Compute team will attempt to maintain your privacy and keep your work uninterrupted, but you should not rely on this. You could be banned without warning if malicious activity is noticed. If this happens, you may appeal for the last state of your data and unban later.

**Security Assumptions**: While the compute team has done their best effort to secure the compute platform, the platform is a potentially insecure environment and information stored on it could be leaked in the event of a breach. You are to not keep any personal information, unencrypted keys, high value API tokens, or other information that is extremely sensitive on the compute platform.

### 3. Connect with SSH

**For your first login**, save the `msty-…` username on the confirmation page. Check the **private** key filename, then copy and run the SSH command in PowerShell or Terminal. On first connection, confirm the server fingerprint with the compute team.

**Already registered?** Connect Tailscale and run your saved SSH command. If you saved the shortcut, run the command below.

```sh
ssh compute.utmist.ca
```

#### Set up the compute.utmist.ca shortcut

Copy the config from the confirmation page, or fill in the example below. Add it near the top of `~/.ssh/config`. On Windows, run `notepad "$HOME\.ssh\config"` in PowerShell and save as `config` with no `.txt` extension.

```sshconfig
Host compute.utmist.ca
    HostName utmist.tail459b5e.ts.net
    User YOUR_LOGIN
    IdentityFile "~/.ssh/YOUR_PRIVATE_KEY"
    IdentitiesOnly yes
```

Use your `msty-…` username for `YOUR_LOGIN` and your private filename for `YOUR_PRIVATE_KEY`.

## Access help

### What can I do once I’m logged in?

Run `whoami` to check your compute username. Use [Slurm](https://slurm.schedmd.com/quickstart.html) to submit jobs and `exit` to disconnect.

### Where can I find my compute username again?

Look for the `User msty-…` line in your saved SSH config, or run `whoami` in an open compute session. If you have neither, open [private registration](https://utmist.tail459b5e.ts.net/) with Tailscale connected and verify the same Misty email with the same public key. The confirmation page shows your username again.

### The registration page won't open

Check that Tailscale is connected and lists the shared machine `utmist`. If it is missing, open the share invitation with the same account you use in the app. If it is listed, enable **Use Tailscale DNS** and open [private registration](https://utmist.tail459b5e.ts.net/) again.

### SSH asks for a password or uses the wrong key

You can connect directly to the shared machine without an SSH config. Set the filename below to your **private** key and use your Rain username. The `.pub` file goes in the registration portal.

```text
ssh -o IdentitiesOnly=yes -i "$HOME/.ssh/YOUR_PRIVATE_KEY" YOUR_LOGIN@utmist.tail459b5e.ts.net
```

A key passphrase unlocks your local key. At a server password prompt, press Ctrl+C and check the username and registered key.

### Windows says ssh or ssh-keygen is not recognized

Search **Start** for **Optional features** and add **OpenSSH Client**. Reopen PowerShell and run `ssh -V`. [Microsoft's OpenSSH installation guide](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse)
