# Connect to **UTMIST compute**

Accept a share of the compute machine, verify your Misty email, and log in with SSH.

## Get access

Use these steps the first time you connect from a computer.

### 1. Accept the machine share

[Install Tailscale](https://tailscale.com/download) and sign in with your own account. Ask the compute team on [UTMIST Discord](https://discord.com/invite/88mSPw8) to share the `utmist` machine with you. Accept the share link in your browser. Keep Tailscale connected to the account that accepted it.

### 2. Log in with Misty and register your key

Have this computer’s SSH **public** key (the `.pub` file) ready. With Tailscale connected, [log in with Misty](https://utmist.tail459b5e.ts.net/). Enter your email, then submit the emailed code and the public key together.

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

### How do I request a Tenstorrent allocation?

From your compute SSH session, run this command to request one Tenstorrent board and start an interactive shell:

```sh
srun -p tt --gres=tt:1 -c 2 --mem=4G --time=01:00:00 --pty bash
```

Note that you can request up to 4 boards with `--gres=tt:4`. Once the shell starts, activate the Tenstorrent software environment:

```sh
source /opt/rain-tt-runtime/ttnn-0.66.0/bin/activate
```

Run `exit` to leave the shell and release the allocation. Use `sinfo -p tt` to check the partition and `squeue -u "$USER"` to see your queued or running jobs. If Slurm reports that your account is not permitted to use the partition, ask the compute team for help on discord.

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
