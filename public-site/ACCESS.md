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

**Keep your login personal.** Use your own Misty account and register only keys you control. Keep your verification code and private key to yourself. Adding a key leaves your other registered keys in place.

**Share the machine.** Use the SSH shell to prepare and submit jobs. Run compute work through Slurm and stay within your allocation. Don’t bypass limits, interfere with other members’ jobs or access their files without permission.

**Know what gets recorded.** Rain links your Misty identity and verified email to your compute login. It stores your public keys and the name you enter. Job telemetry includes your username and job name. Admins can review resource use and can access anything stored on the machine. Keep passwords and API tokens out of job names.

**Plan for access to end.** Admins can cancel jobs, end sessions or suspend access. If your Misty account becomes inactive, Rain can disable your login and remove your keys and Slurm access. Offboarding keeps your home directory and job history. Keep your own copy of important work.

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
