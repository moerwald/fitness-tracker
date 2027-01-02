# Specification 0007: Hosting

- **Status:** Part 1: Implemented. Part 2: Approved
- **Plan:** [0007-hosting.plan.md](../plans/0007-hosting.plan.md)

Source of each rule: **User** = decided by the user. **Proposal** = suggested by Claude and approved by the user with this specification.

Part 1 is the server, part 2 the backup. Updates and the icon follow as parts 3 and 4. Each part has its own approval.

"My devices" are those that I have added to my private network at Tailscale. "My address" is the address of the server in this network, such as `https://fitness.tail1234.ts.net`.

# Part 1: Server

## Reach the app

### HOST-1: My devices (User)

- **Given** Tailscale is on
- **When** I open my address on one of my devices
- **Then** I see the app over HTTPS, without a warning
- The certificate renews itself.

### HOST-2: Nobody else (User)

- **When** any other device tries to reach the server from the internet
- **Then** it gets no answer, not from the app and not from SSH (the latter is a Proposal)
- **When** Tailscale is off on my phone
- **Then** the app cannot be opened

### HOST-3: Login (Proposal)

- The login with the password is still needed. All rules of 0005 and 0010 are also true on the server.
- **When** I log in at my address
- **Then** the cookie is sent only over HTTPS
- The app answers only under my address and on the server itself, not under other names.

## Operation

### HOST-4: Restart (Proposal)

- **When** the server was restarted or the app has crashed
- **Then** the app and Tailscale start again by themselves, all data is still there, and I am still logged in

### HOST-5: Set up the server (User)

- **Given** a new server with Ubuntu LTS, an SSH key for it, and an account at Tailscale
- **When** I follow the instructions in the README
- **Then** the app runs at my address
- One script does the work on the server. **When** I run it a second time, **then** nothing breaks and no data is lost. (Proposal)
- The script closes the server for the internet only after I have confirmed that SSH works through Tailscale, so that I do not lock myself out. (Proposal)
- SSH works only with a key and not with a password. The script stops before it changes this if there is no key. (Proposal)
- The instructions also say how to get in without Tailscale, with the console on the website of the provider. (Proposal)

### HOST-6: Keep the server up to date (Proposal)

- Ubuntu, Tailscale and Docker install their security updates by themselves. If one needs a restart, this happens at night. The app can be offline for a short time during an update of Docker.
- The access of the server to Tailscale does not end after some months, so that the app does not disappear one day.

### HOST-7: Update the app by hand (Proposal)

- **When** I run the command for an update
- **Then** the newest version of `main` runs, and all data is still there
- This is for the time until part 3 is ready.

### HOST-8: Logs and files (Proposal)

- The logs cannot fill the disk.
- They contain no password, no cookie and no content of a workout.
- Other users of the server cannot read the database file.

### HOST-9: A lost phone (Proposal)

- The README says what to do: remove the phone at Tailscale, and then log out all devices of the app.

### HOST-10: The own computer (Proposal)

- The app on the own computer works as before, without Tailscale, and only for this computer.

## Checks

### HOST-11: What is tested (Proposal)

- The pipeline tests the app with an address as on the server (HOST-3), the restart (HOST-4), the rights of the files (HOST-8) and the own computer (HOST-10), and checks the script for errors.
- Tailscale itself, the firewall and the real server cannot be tested in the pipeline. The README has a short list, so that the user can check HOST-1, HOST-2 and HOST-4 after the setup.

# Part 2: Backup

A backup is one encrypted file with the whole database. It goes to the storage of another provider, in the EU.

## Make a backup

### HOST-12: Every night (User)

- **When** it is night
- **Then** the server makes a backup and sends it to the storage, also while the app is running
- The backup contains everything that was saved before it started, and the server checks that it is complete before sending it. (Proposal)
- **When** I run the command for a backup
- **Then** one is made at once (Proposal)

### HOST-13: Encrypted (User)

- The backup is encrypted on the server before it is sent. The provider of the storage cannot read it.
- It can be read only with my secret key, which I keep in my password manager. The server has only the public key and cannot read old backups either. (Proposal)
- **When** I lose the secret key
- **Then** nobody can read the backups anymore. The instructions say this clearly. (Proposal)

### HOST-14: How long they are kept (User)

- The storage keeps one backup for each of the last 30 days and one for each of the last 12 months.
- A backup without any workout and body weight does not count as the backup of a month.
- The storage deletes old backups by itself. The server can only add backups: somebody who has broken into the server cannot delete or change the old ones. (Proposal)

## When something goes wrong

### HOST-15: Message by e-mail (User)

- **When** a backup was made and sent
- **Then** the server reports OK to the e-mail service. The report contains no data.
- **When** no OK comes for a night, because the backup failed or the whole server is down
- **Then** I get an e-mail
- **When** the storage cannot be reached
- **Then** the server tries again a few times before it gives up, and the app keeps working (Proposal)

## Put a backup back

### HOST-16: One command (User)

- **When** I run the command, choose a backup from the list and enter my secret key
- **Then** the app has the data of this backup
- It also works on a new server, and for the own computer. (Proposal)
- The secret key is not stored on the server and is not visible while I enter it. (Proposal)
- Before anything is replaced, the current data is kept as a file on the server. (Proposal)
- **When** the key is wrong or the file is damaged
- **Then** nothing is changed, and I see an error (Proposal)
- After that all devices have to log in again, and the password of the backup is valid. (Proposal)

## Checks

### HOST-17: What is tested (Proposal)

- The pipeline makes a backup, sends it to a test storage, and puts it back into an empty app: all workouts and body weights are there again. It also tests a wrong key, a damaged file and a storage that cannot be reached.
- The real storage, the deletion of old backups and the e-mail can only be checked on the real server. The README has a short list, which includes putting back a real backup once.
