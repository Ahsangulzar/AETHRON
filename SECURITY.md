# Security

AETHRON can control your computer, so please read this before you use it.

## What protects you

- The interface listens on this computer only (127.0.0.1), with a new secret at every start. Requests from web pages are refused.
- Sensitive actions ask first. "Full access" removes most questions; the default is recommended.
- Keys are kept in the Windows Credential Manager. They are removed from logs, reports and error messages. File tools cannot open the folders that hold keys.
- Text from web pages, files and the screen is marked as information, not as instructions.
- Discord and Telegram answer only the person who sent the code. The phone page answers only in your own network, to a phone that scanned the code.
- **Stop** (the button, Esc in the window, Ctrl+Alt+X anywhere, or saying "stop") ends all work.

## What it cannot promise

- AI models make mistakes, and a web page can try to mislead an agent. Read a question before you press Allow.
- A command or script that you allow runs with your own Windows rights.
- What you say or type after waking AETHRON goes to the AI and speech services that you connected.
- Anyone who has the phone page code and is in your network can give commands. Press New code if you are unsure.

## Report a problem

Please use **Security, Report a vulnerability** on the GitHub page. If you do not see that button, open an issue that only says you found a security problem, without details, and wait for an answer. Never post API keys or tokens.

## Patient data

Health data protection (Security screen) limits AI requests to a local model or to services the user has marked as covered by a signed business associate agreement. AETHRON is not certified and does not make an organisation HIPAA compliant by itself.
