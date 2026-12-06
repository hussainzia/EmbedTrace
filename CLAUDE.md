# Working rules for this repository

These rules apply to every change, whoever (or whatever) makes it, including AI coding assistants.
The idea: an assistant can write the code, but the owner is responsible for the system.

## Always

- **Secrets:** never commit passwords, WiFi credentials, API keys, tokens or private keys. Read them from environment variables or a git-ignored file (for example `.env` or `secrets.h`) and commit only an example file with placeholders.
- **Review first:** make changes on a branch and open a pull request. Never push straight to `main`.
- **Test:** run the existing tests (or compile the sketch) before saying a change is done, and add a test for any bug you fix.
- **Dependencies:** add only well-known packages, and keep them up to date (Dependabot is set up for this).
- **Inputs:** treat everything from users, the network, serial ports and sensors as untrusted; validate it.

## Checklist for this project (hardware / firmware)

| Area | What to check |
|---|---|
| Secrets | WiFi names and passwords, MQTT/Blynk tokens and API keys go in a git-ignored `secrets.h`; commit `secrets.example.h` only. |
| Authentication | Anything that controls motors, locks or relays over WiFi/Bluetooth needs a password or token. |
| Networking | Prefer your own access point with a strong WPA2 password; don't expose devices directly to the internet. |
| Safety | Motors, heaters and locks must fail safe: stop or stay locked on power loss, reset or lost connection. |
| Testing | The sketch must compile in CI; test logic on a simulator or bench before real hardware. |
| Monitoring | Print clear status over serial; handle sensor read failures instead of using garbage values. |
