# Connect to **UTMIST compute**

Use UTMIST’s shared computers from your laptop. Set up access once per device. After that, connect to Tailscale and sign in with SSH.

## Set up your first login

Open this [guide on GitHub](https://github.com/UTMIST/Rain/blob/main/public-site/ACCESS.md) in a separate tab. Once you connect to UTMIST’s private network, the compute website shows the registration form.

### 1. Join UTMIST’s private network

Ask the compute team in the [UTMIST Discord](https://discord.com/invite/88mSPw8) for a Tailscale invite. If you’re new, ask them to confirm which email is on your active Misty member account. You’ll need it for registration.

Accept the invite, [install Tailscale](https://tailscale.com/download) on your laptop, and connect to the UTMIST network. Leave **Use Tailscale DNS** enabled. Open [compute.utmist.ca](https://compute.utmist.ca/). You should see **Request access to UTMIST Compute** and a **Misty email** field.

### 2. Register your laptop

Open **Terminal** on macOS or Linux, or **PowerShell** on Windows. An SSH key has two files. Your laptop keeps the private file. You give Rain the public file ending in `.pub`.

Look for a public key with this command. On Windows, `ls` and `cat` below work in PowerShell.

```sh
ls ~/.ssh/*.pub
```

If you already have an Ed25519 key you want to use, skip key creation. Otherwise, run the following command, press Enter to accept the suggested file location, and choose a passphrase. If asked to overwrite an existing key, answer **no** and use the existing key or choose a new filename.

```sh
ssh-keygen -t ed25519
```

Display the public key. Substitute the filename you chose if yours differs.

```sh
cat ~/.ssh/id_ed25519.pub
```

In the [registration portal](https://compute.utmist.ca/), enter your Misty email and select **Send verification code**. Enter the six-digit code from your inbox. Paste the whole public key line starting with `ssh-ed25519` and select **Verify and register key**. Save the username in the SSH command on the confirmation page.

### 3. Log in for the first time

Keep Tailscale connected. In the same terminal, replace `msty-example` with the username Rain gave you. The file after `-i` is the **private key** that matches the public key you registered. Use your own filename if you chose a different one.

```sh
ssh -o IdentitiesOnly=yes -i "$HOME/.ssh/id_ed25519" msty-example@compute.utmist.ca
```

On your first connection, SSH shows the server’s fingerprint. Ask the compute team to confirm it before you type `yes`. If SSH asks for the key’s passphrase, enter the one you chose when creating the key. The terminal hides your typing.

Run `whoami`. When it prints your assigned username, you’re on the compute machine. Slurm schedules work on the shared hardware. Ask the compute team which partition to use for your job. See the [Slurm user guide](https://slurm.schedmd.com/quickstart.html) for job commands. Type `exit` to return to your laptop.

## Access help

### Can I log in with a shorter command?

On **your laptop**, open the file named `config` in your `.ssh` folder. On macOS or Linux, use `nano ~/.ssh/config`. On Windows, use `notepad "$HOME/.ssh/config"` and save the file as `config` with no extension. Add this entry on its own lines. Replace `msty-example` and the key filename with yours. Keep any existing entries. In nano, press Ctrl+O, Enter, then Ctrl+X to save and exit after pasting.

```sshconfig
Host utmist-compute
    HostName compute.utmist.ca
    User msty-example
    IdentityFile ~/.ssh/id_ed25519
    IdentitiesOnly yes
```

With Tailscale connected, run `ssh utmist-compute` to log in.

### Why am I still seeing the public guide?

Check that Tailscale says **Connected** and shows the UTMIST network. Turn on **Use Tailscale DNS** and let your browser use your device’s DNS settings. Reopen [the portal](https://compute.utmist.ca/) in a new window. If you still see the guide, ask the [compute team on Discord](https://discord.com/invite/88mSPw8) to check your access.

### SSH asks for a password or says “Permission denied (publickey)”

A prompt for a **key passphrase** unlocks your private key on your laptop. If the prompt asks for the **server account password**, cancel with Ctrl+C. Try the command in step 3 again with your assigned username and the matching private key. If you registered another device’s public key, repeat registration for this laptop.

If you need help, share the error message with the compute team. Keep your private key, passphrase and Misty email code to yourself.
