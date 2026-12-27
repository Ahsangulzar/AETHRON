# Security

AETHRON can control your computer, so please read this before you use it.

## What protects you

- The interface listens on this computer only (127.0.0.1), with a new secret at every start. Requests from web pages are refused.
- Sensitive actions ask first. "Full access" removes most questions; the default is recommended.
- Keys are kept in the Windows Credential Manager. They are removed from logs, reports and error messages. File tools cannot open the folders that hold keys.
- Text from web pages, files and the screen is marked as information, not as instructions.
- Discord and Telegram answer only the person who sent the code. The phone page answers only in your own network, to a phone that scanned the code.
- **Stop** (the button, Esc in the window, Ctrl+Alt+X anywhere, or saying "stop") ends all work.

## Connected apps

Claude and ChatGPT can give work to the agents when you switch this on (Connections). It uses the Model Context Protocol.

- Off by default. The server listens on 127.0.0.1 only, port 48556, and is separate from the interface.
- Every app has a key of its own. End removes it and stops its work. Keys of web apps are stored only as a hash.
- A connected app gets a fixed list of tools: research, customer lists, texts, sheets, designs, videos. Files, email, screen, mouse, programs, commands, browser, memory and accounts are closed to it and to the agents that work for it, whatever the permission mode. It can open only files that were made for it, and cannot save programs. Reminders and messages to your phone are asked every time.
- The address for claude.ai and chatgpt.com is opened only when you press the button. AETHRON uses cloudflared from Cloudflare for it, in a fixed version whose checksum is checked. A new app signs in with OAuth and PKCE within 15 minutes, only from the addresses of Claude and ChatGPT, and only after you compared a number and pressed Allow.
- Results go to the company of the app you use. Connections are off while Health data protection is on.
- While you use the public address, Cloudflare carries the traffic between the app and your computer. The desktop apps do not need it.

## What it cannot promise

- AI models make mistakes, and a web page can try to mislead an agent. Read a question before you press Allow.
- A command or script that you allow runs with your own Windows rights.
- What you say or type after waking AETHRON goes to the AI and speech services that you connected.
- Anyone who has the phone page code and is in your network can give commands. Press New code if you are unsure.

## Report a problem

Please use **Security, Report a vulnerability** on the GitHub page. If you do not see that button, open an issue that only says you found a security problem, without details, and wait for an answer. Never post API keys or tokens.

## Patient data

Health data protection (Security screen) limits AI requests to a local model or to services the user has marked as covered by a signed business associate agreement. AETHRON is not certified and does not make an organisation HIPAA compliant by itself.
