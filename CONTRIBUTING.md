# Contributing to AETHRON

Thank you for helping. Small things count: a corrected Urdu sentence is as welcome as a new tool. Write in English, Urdu or Roman Urdu.

## Without code

- **Try it on your PC** and open an [issue](https://github.com/Ahsangulzar/AETHRON/issues/new/choose) when something is wrong. System check, Copy the report gives us what we need; it holds no keys, but look it over.
- **Suggest** a feature with the "Idea" form.
- **Improve the guide**: `README.md`, `docs/GUIDE.md`, `SHURU KAREIN.txt`.

## With code

1. Press **Fork** on GitHub, then get your copy:

   ```
   git clone https://github.com/YOUR-NAME/AETHRON.git
   cd AETHRON
   git checkout -b my-change
   ```
2. Install and start it:

   ```
   pip install -r requirements.txt pytest ruff
   python AETHRON.pyw
   ```
3. Make one change at a time and add a test for it.
4. These two must pass. They need no keys and no internet; stand-ins play the online services.

   ```
   python -m pytest -q tests
   ruff check --select F,E9 aethron tests
   ```
5. Push your branch and open a **pull request**. Say what changes for the user, and add a picture if it can be seen.

For something big, open an issue first, so that nobody works for nothing.

## Where things are

- **A new tool** for agents goes into `aethron/tools.py` or `extra.py` with `@tool` and a risk from 0 (reads only) to 3 (always asks the user).
- **A voice command** without AI goes into `aethron/commands.py` with `@rule`.
- **Instructions of an agent** are in `aethron/agents.py`, `crew.py` and `craft.py`.
- **A look** is a function in `aethron/ui/command.js`. Add its name to `LOOKS` in `ui/screens.js` and `commands.py` and to the rule for `#gl,#hud` in `ui/style.css`.
- Long work must end when Stop is pressed: use `stopper.check()` or `stopper.pause()` inside loops. `tests/test_stop.py` shows how that is tested.

## Not accepted

- Bulk messages, bought or fake followers, or ways around the rules of a website
- Anything that sends, deletes or pays without the user's yes
- API keys, personal data, or code and pictures you have no right to share
- Faces, voices or logos of film characters and brands

By sending a contribution you agree that it is published under the project's [MIT licence](LICENSE).

## Be kind

Judge the work, not the person. Insults, harassment and publishing somebody's private data are not tolerated; the maintainer removes them and may block the account.
