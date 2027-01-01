# Specification 0007: Hosting

- **Status:** Approved (part 1)
- **Plan:** [0007-hosting.plan.md](../plans/0007-hosting.plan.md)

Source of each rule: **User** = decided by the user. **Proposal** = suggested by Claude and approved by the user with this specification.

This is part 1, the server. Backup, updates and the icon follow as parts 2 to 4, each with its own approval.

"My address" is the domain name of the app, such as `fitness.example.com`.

# Part 1: Server

## Reach the app

### HOST-1: HTTPS (User)

- **When** I open my address in the browser
- **Then** I see the app over HTTPS, without a warning
- **When** I open it with `http://`
- **Then** I get to the HTTPS address by itself, and the browser uses only HTTPS from then on (Proposal)
- The certificate renews itself. (User)

### HOST-2: Only one way in (User)

- **When** somebody opens the server with its IP address or with another name
- **Then** they do not see the app (Proposal)
- The app itself cannot be reached from the internet, only through the proxy.
- The server accepts connections only for the website and for SSH. (Proposal)

### HOST-3: Login over HTTPS (Proposal)

- **When** I log in at my address
- **Then** the cookie is sent only over HTTPS
- All rules of 0005 and 0010 are also true on the server.
- **Given** no password has been set yet
- **Then** nobody can log in or see data (LOGIN-9)

## Limits

### HOST-4: Large requests (User)

- **When** somebody sends a request with more than 1 MB
- **Then** it is refused before it reaches the app, and the app keeps working for me
- The largest workout that the app allows is far below this limit.

### HOST-5: Many requests (User)

- **When** one address sends many more requests than a person can cause
- **Then** the additional requests are refused, and the app keeps working for other addresses
- Normal use never reaches the limit, also when I open the app several times in a row. (Proposal)
- **When** my own request is refused because of this limit
- **Then** I see "Zu viele Anfragen. Bitte kurz warten." and my input stays (Proposal)

### HOST-6: Slow connections (Proposal)

- **When** somebody opens connections and sends nothing, or sends very slowly
- **Then** the server closes them after a limited time
- A phone with a bad connection at the gym can still save a workout.

## Operation

### HOST-7: Restart (Proposal)

- **When** the server was restarted or the app has crashed
- **Then** the app starts again by itself, all data is still there, and I am still logged in

### HOST-8: Set up the server (User)

- **Given** a new server with Ubuntu LTS, and an SSH key for it
- **When** I follow the instructions in the README
- **Then** the app runs at my address, and nothing else is needed by hand
- One script does the work on the server. **When** I run it a second time, **then** nothing breaks and no data is lost. (Proposal)
- After that, SSH works only with a key and not with a password. The script stops before it changes this if there is no key, so that I do not lock myself out. (Proposal)
- The server installs security updates of Ubuntu by itself. If one needs a restart, this happens at night. (Proposal)

### HOST-9: Update by hand (Proposal)

- **When** I run the command for an update
- **Then** the newest version of `main` runs, and all data is still there
- This is for the time until part 3 is ready.

### HOST-10: Logs and files (Proposal)

- The logs cannot fill the disk.
- They contain no password, no cookie and no content of a workout.
- Other users of the server cannot read the database file.

### HOST-11: Not in search engines (Proposal)

- The app tells search engines not to list my address.

### HOST-12: The own computer (Proposal)

- The app on the own computer works as before, without proxy, domain and HTTPS, and only for this computer.

## Checks

### HOST-13: Tested in the pipeline (Proposal)

- The pipeline starts proxy and app together, as on the server but with a test certificate, and checks HOST-1 to HOST-7, except for the real certificate.
- Only the user can check the real server. The README has a short list for this.
