# AETHRON

A personal AI assistant for Windows with a voice, a team of 16 agents and control of your computer. Written in Python, free, MIT licence.

![AETHRON's main screen with three agents at work](docs/home.jpg)

Say "Hey Aethron, find 20 dentists in Lahore and put them in Excel", and an agent searches, checks and saves the sheet while you do something else. AETHRON talks English, Urdu and Roman Urdu, runs on free API keys, and asks before it does anything sensitive.

[Install](#install) · [First ten minutes](#first-ten-minutes) · [What it can do](#what-it-can-do) · [Full guide](docs/GUIDE.md) · [Roman Urdu guide](SHURU%20KAREIN.txt) · [Contribute](#contribute) · [Support the project](#support-the-project)

> AETHRON can control your computer. Read [SECURITY.md](SECURITY.md) first and keep the standard permission mode.

## What it can do

| Area | Examples |
|---|---|
| **Voice** | "Hey Aethron", two claps or Ctrl+Alt+A. Live talk with Gemini, 24 accents, interrupt whenever you like |
| **Your computer** | Opens and closes programs, types, clicks with a pointer you can see, moves windows between monitors, tidies folders, Wi-Fi and other settings |
| **Agents** | 16 of them, several at once. Each writes down what you want, checks its work against that, and does it again when you send it back |
| **Email** | Gmail, Yahoo, iCloud, Zoho and other IMAP/SMTP mailboxes: summary of what matters, search, replies, files, rules, daily digest |
| **Social media** | Plans, writes and designs posts for six networks. A linked Facebook Page posts by itself after your approval; on the others you press the last button |
| **Website check** | Technical, on-page, local and off-page SEO, speed, risky tricks, a plan and an Excel sheet |
| **Leads** | Finds businesses, opens each one, collects contacts, saves an Excel sheet |
| **Video** | Makes a film from an idea with real footage, or edits your recording: pauses, captions, zoom, music |
| **Design** | Posts, carousels and stories in your brand, English and Urdu |
| **Excel** | Finished workbooks with formulas, choice lists, totals and charts |
| **Research and code** | Reads the web with sources, writes and runs Python |
| **Phone** | Commands, files and approvals through Discord, or a page in your Wi-Fi. WhatsApp and Telegram too |
| **Toolbox** | Work modes, timers, disk clean-up, network check, price watch, meeting notes, guard, smart home, Android, Git |
| **Security** | PIN lock, record of every access, Health data protection, one Stop for everything |

### The team

| Agent | Work | Agent | Work |
|---|---|---|---|
| Atlas | Research | Echo | Social media |
| Forge | Software | Pixel | Post design |
| Sentinel | Computer control | Reel | Video editing |
| Navigator | Browser | Bolt | Ads |
| Quill | Writing | Scout | Growth |
| Vector | Data and analysis | Hunter | Leads |
| Tempo | Planning | Courier | Email |
| Muse | Ideas and design | Beacon | SEO |

You can change them, switch them off and add your own.

### Pictures

| | |
|---|---|
| ![Team call](docs/team-call.jpg) Team call: ask one agent for its report, or all of them | ![Email](docs/email.jpg) Email: what matters comes first |
| ![Social media](docs/social.jpg) Social media: plan, approve, publish, learn | ![Teams](docs/teams.jpg) Teams and the latest designs |
| ![Toolbox](docs/toolbox.jpg) Toolbox | ![Video studio](docs/video.jpg) Video studio |

18 main screens to choose from:

![The 18 looks](docs/looks.jpg)

The pictures show sample data.

## Install

Windows 10 or 11, 64 bit. Download from the [Releases page](https://github.com/Ahsangulzar/AETHRON/releases/latest).

| You have | Take |
|---|---|
| Python 3.9 or newer | `AETHRON_INSTALL.py`, double-click. One file does everything |
| No Python | `AETHRON-Setup-….exe` |
| The source code | `SETUP.bat`, double-click |

The installer has no paid signature, so Windows may warn you: **More info**, then **Run anyway**. If you would rather not, use the source code. A new version goes over the old one; your data stays.

## First ten minutes

1. Start AETHRON from the desktop icon and give it your name.
2. Get a free key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey) and paste it under **Keys**. It runs the live voice, the agents and the looking at your screen.
3. Add a [Groq key](https://console.groq.com/keys) as well. When one service reaches its limit, AETHRON goes on with the next.
4. Open **Voice** and press **Test my voice**.
5. Say "Hey Aethron, what can you do?"
6. Try: "Lahore mein 20 gym dhoondo aur Excel sheet banao", "admissions ke liye post banao, 3 options", "coding mode", "computer saaf karo".

To stop everything at once: say **"stop"** or **"ruk jao"**, press **Esc** in the window, or **Ctrl+Alt+X** anywhere.

The [full guide](docs/GUIDE.md) explains every screen: email, social media, phone, video, training, security and what to do when something does not work.

## AI services

Connect one or several. Free tiers change often; the provider's own page is what counts.

| Service | Key |
|---|---|
| Groq (also voice recognition) | https://console.groq.com/keys |
| Google Gemini (also sees the screen) | https://aistudio.google.com/apikey |
| OpenRouter free models | https://openrouter.ai/settings/keys |
| NVIDIA NIM | https://build.nvidia.com/settings/api-keys |
| Cloudflare Workers AI | https://dash.cloudflare.com/profile/api-tokens |
| Cohere (trial key) | https://dashboard.cohere.com/api-keys |
| Z.ai GLM Flash | https://z.ai/manage-apikey/apikey-list |
| Ollama, on your own PC | https://ollama.com/download |

Cerebras, Mistral, OpenAI and any OpenAI-compatible address can be added too.

## Permissions

| Mode | What asks first |
|---|---|
| Ask before every action | Everything except reading and searching |
| Ask for sensitive actions (default) | Commands, deleting, closing apps, typing into other programs, sending or posting |
| Full access | Only erasing data, payments, security changes and shutting down |

If you do not answer within five seconds, everyday work goes on and you get a message. Deleting, passwords, payments, downloads and security settings always wait for you. Switch this off under Settings, Permissions, "Go on when I do not answer".

## Your data

| What | Where |
|---|---|
| API keys and passwords | Windows Credential Manager |
| Settings, chat, memory, log | `%APPDATA%\AETHRON` |
| Files made by agents | `Documents\AETHRON Workspace` |

There is no AETHRON server and no tracking. What you say or type after waking it, and the files you give it, go to the AI and speech services you connected. AETHRON is not certified and does not make an organisation HIPAA compliant by itself; [SECURITY.md](SECURITY.md) says what Health data protection does.

## What to expect

- AI makes mistakes. Read a question before you press Allow, and check results that matter.
- The project is young. The automated tests use stand-ins for online services, so real accounts and unusual computers will show new faults. Please [report them](https://github.com/Ahsangulzar/AETHRON/issues/new/choose).
- Windows only. The tests run on Linux, the app is not made for it.
- It does not send bulk messages, buy followers or get around the rules of websites.

## Contribute

Everybody is welcome, also without code: testing on your PC, reporting a fault, correcting Urdu, a new look, a new tool, better instructions for an agent. [CONTRIBUTING.md](CONTRIBUTING.md) shows the way from the first copy to a pull request.

```
git clone https://github.com/Ahsangulzar/AETHRON.git
cd AETHRON
pip install -r requirements.txt pytest ruff
python AETHRON.pyw
python -m pytest -q tests
```

| File | Job |
|---|---|
| `aethron/brain.py` | Conversation, delegation, tool loop |
| `aethron/tools.py` | What agents can do, and the risk of each action |
| `aethron/llm.py` | AI providers and fail-over |
| `aethron/agents.py` | Standard agents |
| `aethron/commands.py` | Voice commands that need no AI |
| `aethron/live.py` | Live conversation over one connection (Gemini Live) |
| `aethron/voice.py`, `voices.py`, `wake.py` | Microphone, wake word, clap, step-by-step speech |
| `aethron/missions.py`, `call.py` | Missions and team calls |
| `aethron/stopper.py` | One Stop for everything |
| `aethron/training.py`, `teams.py` | Rules, skills, lessons; teams |
| `aethron/tabs.py`, `hands.py`, `browser.py` | Tabs, monitors, mouse and keyboard, automation browser |
| `aethron/briefing.py` | Weather, currency, stock exchange, headlines |
| `aethron/phone.py`, `discord_link.py`, `remote.py`, `whatsapp.py` | Phone links |
| `aethron/doctor.py` | System check and report |
| `aethron/ui/` | Interface |
| `aethron/mail.py`, `social.py`, `seo.py`, `workbook.py` | Email, social media, website check, Excel |
| `aethron/privacy.py` | Health data protection, PIN, access record |

## Support the project

AETHRON is free and stays free. You help with a star, by telling others, or with a [contribution](CONTRIBUTING.md).

**Donations:** the donation page is being set up. Its link will appear here and under the Sponsor button of this repository. Until then, please do not send money to anybody who asks for it in the name of AETHRON.

## Licence

[MIT](LICENSE), © 2026 Ahsan Gulzar and contributors. Parts by others: [LICENSE-THIRD-PARTY.md](LICENSE-THIRD-PARTY.md). Changes: [CHANGELOG.md](CHANGELOG.md).
