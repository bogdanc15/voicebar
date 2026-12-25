# VoiceBar

A floating voice bar at the top of your Windows screen. Click the mic, say what you want ("open Spotify and play my liked songs", "close Discord", "search YouTube for lo-fi"), and it does it on your PC. It runs on **your own Claude subscription** through Claude Code. No API key needed.

> Unofficial project. Not made by, affiliated with or endorsed by Anthropic.

Speak **English, Spanish, Romanian or French**. It works out which one you're speaking, shows what it hears live on the bar (e.g. `RO · deschide Spotify`), and if it realises halfway through that you switched language, it re-hears everything you said in the new one. Replies come back in the language you spoke.

How it works: your mic → Whisper on your PC, offline (VoiceBar's own trained models: turbo on an NVIDIA card, small on the processor, each with a bigger one for when it isn't sure) → an instant command, a learned shortcut, or Claude Code with VoiceBar's own tools clicking and typing for you.

## Install

1. Download **VoiceBar.exe** from the [latest release](../../releases/latest) and run it.
   Windows SmartScreen may warn about an unknown app: click **More info → Run anyway**.
2. Click **Install**. It gets the app, a small speech model and Claude Code at the same time, about 400 MB (630 MB if you don't have Claude Code yet). If the connection drops, it carries on where it stopped.

That's it, no account needed to install: the bar appears at the top of your screen, and starts with Windows. The full speech model for your PC then downloads **while you already use VoiceBar** and takes over by itself; the settings panel shows how far it is. Nothing else on your PC is changed: VoiceBar has its own private Python in its folder.

Open VoiceBar from the Desktop any time to start, stop, repair or uninstall it. Repairing keeps your settings.

**Requirements:** Windows 10 or 11, a microphone, and internet for setup. An NVIDIA graphics card (about 1 GB of free video memory, or 3 GB on cards with 8 GB or more, where a second model double-checks) makes speech recognition much faster and more accurate, especially in Romanian, but isn't required.

### Connect Claude

Instant commands (opening apps, music, volume, windows...) work right away. For everything else VoiceBar asks Claude, on your own plan (Pro or Max, or a Claude Console account):

- **Connect:** hover over the bar, click the cog, click **Connect Claude** and approve it in your browser. VoiceBar never sees your password.
- **Sign out:** the same place, **Sign out**. One click, and the sign-in is removed from that PC. Handy on a shared or school computer.

VoiceBar keeps its own sign-in (in `.voicebar` in your user folder), separate from Claude Code's. If Claude Code is already signed in on the PC, the panel offers to use that instead. Copies from before 1.3 already do, so there **Sign out** asks whether you mean only VoiceBar or Claude Code on the whole PC.

### Updates

VoiceBar updates itself. It checks GitHub for a new release a minute after it starts and then every 4 hours, waits until it isn't doing anything, installs the update and restarts. Your settings, corrections, learned shortcuts and recordings are kept. Tray icon → **Check for updates** checks right away. Set `"auto_update": false` in `config.json` to turn it off.

### Uninstall

Open VoiceBar from the Desktop and click **Uninstall**. It removes the shortcuts and VoiceBar's folder, including your recordings. It also signs VoiceBar out of Claude. Claude Code, and its own sign-in if it has one, are left alone.

## Use

- **Talk, hands-free:** click the mic or **tap Ctrl+Space** once, then speak. It sends by itself as soon as you stop talking (after a 0.8 s pause, set with `auto_send_after_silence`; sooner for commands it knows and for people who talk without long pauses, later when you stop at a word like "and"). Click or tap again to send early.
- **Talk, hold to send:** hold **Ctrl+Space** while you speak and let go to send.
- **Type:** click the bar, type, press **Enter**.
- **Ctrl+Alt+C** stops the current task. **Ctrl+Alt+B** shows or hides the bar. **Ctrl+Alt+Q** quits.
- **Tray icon** (by the clock): show/hide the bar, correct what it heard, stop, Open at login, open the folder or the log, check for updates, quit.
- **Settings:** hover over the bar and a cog appears next to the mic; click it for the settings panel: your Claude account, language, look, sounds, thinking (Fast/Auto/Smart), hands-free pause, live transcript, instant commands, show VoiceBar in the tray, the taskbar or both, open at login, version and updates. Also in the right-click and tray menus.
- **Drag** the bar by its left icon. **Right-click** for the menu.

## How it gets fast

1. **Instant commands** run on your PC in under a second, with no Claude call, in all four languages ("skip this song", "pasa la canción", "dă skip", "passe cette chanson"):
   - open, close or switch to an app or website
   - search YouTube or Google
   - pause, play, next or previous song, mute, volume (also "volume to 50%")
   - show the desktop
   - press a key ("press enter", "press control s")
   - click a button by its name in the window in front ("click Send")
   - put windows left, right, full screen or minimized ("put Discord on the left and Spotify on the right", "pune Discord în stânga")
   - play a YouTube video ("play lofi beats on YouTube"), open a folder or a file by name ("open my downloads", "open the file budget 2026")
   - several of these in one sentence ("open Discord and play some Drake"), when every part is clear
   - play a song, artist or mood on Spotify ("play some Kanye West", "pune ceva de la Smiley"), and check that it really started
2. **Learned shortcuts** (idea from WINDOLIVE): when Claude does a request with steps that can simply be repeated, they're saved in `learned.json`. Next time they replay instantly. Say **"no, that's wrong"** right after a shortcut or instant command, and it's forgotten and handed to Claude.
3. **Early transcription** (idea from Opensky): it transcribes while you're still holding the key, so when you let go the text is usually ready at once.
4. **Lean Claude:** VoiceBar starts Claude Code without its coding tools, default instructions or your own Claude Code settings, so each step reads ~13k tokens instead of ~79k, and it sends a list of the open windows with each request so Claude rarely needs a screenshot first.
5. **Quick, checked tools for Claude** (`fast_tools.py`, `desktop.py`): apps, buttons and fields by name (Windows UI Automation, no mouse or screenshots), music and videos, exact volume, window layout, files. Several steps go in one `do` call, so "put Discord on the left and Spotify on the right" is one round trip. Each tool says what really happened, and key presses can be tied to a window so they never land in the wrong one.
6. **Fast and thorough** (idea from WINDOLIVE): both are Claude Sonnet 5.6. Everyday requests, also several in a row, get quick answers. Requests to think about (conditions, exceptions, comparisons, plans, sums, longer writing; in any of the four languages) go to one that plans first and checks its result, as does anything the quick one gets stuck on. Questions about the weather, news, prices or scores are looked up on the web and answered in the bar.
7. **One listen, four languages:** the sound is analysed once, in a window as long as your command instead of Whisper's usual 30 seconds. Then it's written out in all four languages and the version that makes the most sense wins.
8. **No needless waiting:** commands it knows by heart are sent 0.35-0.5 s after you stop talking instead of 0.8 s.
9. **A head start:** Claude begins on your request in the pause after your last word, about half a second earlier. Its actions wait behind a gate (`gate.py`) until it's certain that you've finished; if you go on talking, that start is dropped and nothing of it happens. At most three per recording.
10. **Sounds-like matching:** "Dumă pe Discord" or "Con la canción anterior" still does what you meant.

Ideas adapted from [winsight-mcp](https://github.com/hegdeadithyak/winsight-mcp), [mcp-windows](https://github.com/sbroenne/mcp-windows), [Microsoft UFO](https://github.com/microsoft/UFO), [Opensky](https://github.com/saadkamal/opensky), [WINDOLIVE](https://github.com/mustafabushra/WINDOLIVE) and [Skywin](https://github.com/Aditya-eng/Skywin), all MIT-licensed.

## Skills

The `skills` folder has a short text file per app (Spotify, Discord, YouTube, your browser, Steam, files, documents, Windows) with the quickest way to do things there. Claude gets the ones that fit your request. Add your own `.md` file for any app:

```
---
words: capcut, edit, montage
apps: capcut
---
- New project: click "New project".
```

`words` are what you'd say, `apps` the program's name (Task Manager > Details, without `.exe`).

## Teaching it your words

- **Right-click → Correct what it heard...** Fix the wrong words. It remembers them in `corrections.json`, and new words go into `vocabulary.txt`.
- **`vocabulary.txt`** lists names and words to recognise, one per line. Your installed apps and Steam games are already known to Claude.
- **`history/`** keeps the last 200 recordings with what they were heard as (or what you corrected them to).

## Your own font and sounds

- **Font:** VoiceBar is drawn in [Outfit](https://github.com/Outfitio/Outfit-Fonts). For another one, put a `.ttf` or `.otf` file in a folder called `fonts` in VoiceBar's folder and restart it. Remove it to go back.
- **Sounds:** put `my_start.wav` and/or `my_stop.wav` in the `sounds` folder.

Updates leave both alone, and they stay on your PC.

## Settings (`config.json`)

| Setting | What it does |
|---|---|
| `talk_hotkey`, `cancel_hotkey`, `quit_hotkey`, `toggle_bar_hotkey` | Key combos |
| `speech_model`, `whisper_device`, `whisper_cpu_model` | Speech model. The default names mean VoiceBar's own trained versions (NVIDIA card: turbo; without one: small, then turbo if the PC is quick enough) |
| `look` | `auto` (Christmas from 1 December to 7 January), `christmas` or `classic` |
| `sounds` | A short sound when it starts and stops listening (`true`) |
| `head_start` | Let Claude begin in the pause after your last word (`true`; `false` uses a little less of your plan) |
| `second_opinion` | On NVIDIA cards with 8 GB or more, the large model also hears what turbo isn't sure about, about 1 command in 10 (`true`; needs about 1.7 GB more video memory) |
| `cpu_helper` | A small speech model on the processor (about 300 MB of RAM) that answers when a game keeps the graphics card busy, and goes first on PCs without one (`true`) |
| `languages` | Languages you speak: `["en", "es", "ro", "fr"]`. Fewer = slightly faster and never confused |
| `live_transcript` | Show what it hears while you talk (GPU only) |
| `claude_model`, `claude_effort` | Quick Claude (`claude-sonnet-5-6`, `low`) |
| `smart_model`, `smart_effort` | Claude for hard requests (`claude-sonnet-5-6`, `medium`). Set to `null` to use only the quick one |
| `instant_commands`, `learn_shortcuts`, `early_transcription` | Turn each speed feature on or off |
| `auto_send_after_silence` | Seconds of quiet before a hands-free command is sent (`0.8`) |
| `voice_threshold`, `tap_to_talk` | Loudness that counts as speech; whether a quick Ctrl+Space tap starts hands-free mode |
| `auto_update`, `update_check_hours` | Automatic updates from GitHub releases |
| `speak_replies` | Read answers aloud (off) |
| `remember_minutes` | How long follow-ups keep context |

## Safety

Claude acts without asking for confirmation, so it's told never to type passwords or payment details and never to complete a purchase. It has no tools to run commands, edit the registry or kill processes, won't press buttons like "Buy now" or "Pay", won't type into password fields, and won't start programs or scripts found by file search.

## For developers: releasing an update

1. Change the code, bump `"version"` in `app.json` (e.g. `1.1.0`), commit and push.
2. Build the installer: `powershell -File installer\build.ps1`.
3. Publish a release tagged with that version, with VoiceBar.exe attached:
   `gh release create v1.1.0 installer\VoiceBar.exe --title "VoiceBar 1.1.0" --notes "What changed"`

Everyone's VoiceBar picks up the release within a few hours.

## License

MIT. See [LICENSE](LICENSE).

VoiceBar's own small speech model is [Whisper small](https://github.com/openai/whisper) (MIT, OpenAI) with extra training on computer-made voice commands and on [FLEURS](https://huggingface.co/datasets/google/fleurs) (Google, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). No recordings from VoiceBar users were used.

The font Outfit in the `outfit` folder is © 2021 The Outfit Project Authors, under the SIL Open Font License 1.1 (`outfit/OFL.txt`).
