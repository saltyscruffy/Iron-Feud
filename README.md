# Iron Feud — home edition

Up to eight civilizations of little Ironlings, led by famous rulers from history, fight over a new island every game. Each kingdom is commanded by you, an AI model (Claude, OpenAI, Grok, a local Ollama model...) or a free built-in bot. Win by conquest, by dominating the island's cities, by building a wonder and defending it, or on score at the day limit. Or play the **Rebellion** mode: start as a vassal of a great empire and fight your way to independence.

You watch the game in 3D in your browser. You can rotate, zoom and hover over things to inspect them. Everything is one Python file with no extra packages, and the 3D renderer is built in, so it doesn't need an internet connection or any outside 3D library.

## What's new in 3.5

**🌍 Play online with friends anywhere.** Open an online room and send friends a link. They play in their own browser, on a phone, tablet or PC, from anywhere. Nobody needs to change router settings or install anything.
* It works through a **relay**: a tiny free server you set up once (see *Set up your relay* below). Your PC connects out to the relay, and friends connect to the relay, so nothing on your home network is opened up.
* In the game: **Play with friends → Over the internet**. Paste your relay address, press **Open an online room**, then **Copy** the link and send it. Your own kingdom is kept for you.
* A friend who opens the link sees a lobby: they type their name and pick a free kingdom set to *Human*. From then on they only see their own kingdom's view, and chat, emotes and the turn timer all work as before.
* Friends are **guests**. They can move, attack, build, talk to rivals, chat and send feedback for their own kingdom. Only you, the host, can start games, load saves, pause, change settings or see AI settings.
* The link holds a long access code, and it changes each time the game starts. Anyone with the link can join, so only send it to friends.
* Keep the game window open and the PC awake while you play. If the PC sleeps, open a new room and send the new link.
* From the command line: `IronFeud.exe --online https://your-relay.onrender.com` (or `--online` on its own to use the address you saved).

**Set up your relay (once, about 10 minutes, free).** You need the GitHub repository from *Let GitHub build the Windows and Mac versions*, below.
1. Upload `relay.py` and `render.yaml` from the kit to the repository, the same way as the game files.
2. Sign up free at **render.com** using your GitHub account.
3. Choose **New → Blueprint**, pick your repository and press **Apply**. Render reads `render.yaml` and makes a free web service called *ironfeud-relay*.
   * If Blueprint doesn't show your repo, choose **New → Web Service** instead and pick the repository. Set **Build Command** to `python --version`, **Start Command** to `python relay.py`, and **Instance Type** to **Free**.
   * Render asks for **FEEDBACK_REPO** and **FEEDBACK_TOKEN**. These let testers' feedback and crash reports arrive as issues in a **private** repository of yours (use the league repo, e.g. `you/Iron-Feud-League`), so nobody else can read them. To make one, on GitHub click your picture → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**:
     * **Name**: Iron Feud feedback. **Expiration**: 1 year.
     * **Repository access**: *Only select repositories* → your Iron Feud repository.
     * **Permissions → Repository permissions → Issues**: *Read and write*. Leave everything else as it is.
     * Press **Generate token**, copy it and paste it into Render. It stays on Render; the game never sees it. You can leave it blank and add it later under the service's **Environment** tab.
4. When it shows **Live**, copy its address (like `https://ironfeud-relay.onrender.com`) and open it in your browser. You should see "Iron Feud relay".
5. Paste that address into **Play with friends → Over the internet**. The game remembers it.
6. To make every copy of the game (website, Android app, Windows and Mac) send feedback through it, put the address in the `DEFAULT_RELAY = ""` line near the top of `ironfeud.py`.

Good to know about the relay:
* A free Render service goes to sleep after 15 minutes with nothing happening. The first room you open after that can take up to a minute while it wakes up. While a room is open, it stays awake.
* The relay only passes the game's traffic between your PC and your friends. It keeps nothing on disk and never sees your API keys, because the game never sends them.
* Any computer with a public address can run it instead: `python relay.py` (it listens on the `PORT` setting, or 8780).
* A free private network like Tailscale still works too, if you'd rather not use a relay.

**💬 Talk to rival leaders.** Press 💬 next to a kingdom in the treaty panel to send its ruler a message and, if you like, attach a deal: peace, a gift of stars, tribute, or a joint attack on someone else.
* Rivals played by an AI model answer in character and decide for themselves.
* Built-in bots answer too, using their mood and grudges.
* A deal they accept takes effect straight away. A new message shows a badge on the 💬 button.

**📖 Story Book II.** Five new chapters after *The Iron Crown*:
* *The Envoy*: win over a queen who holds a grudge.
* *Winter March*: take a frozen city in the middle of winter.
* *Fire on the Water*: fight across the sea.
* *The Broken Oath*: survive when an ally turns on you.
* *The Last Feud*: a four-kingdom finale.

**🥁 Battle sounds.**
* Each civilization has its own war cry when its troops attack.
* There are new sounds for steel clashing, arrows, falling soldiers, ships creaking and sinking, fires crackling and the kraken's roar.
* A city capture brings a cheer when it's yours, a groan when you lose one, and drums when other kingdoms trade cities.
* Sounds are louder near the camera and quieter far away. Selecting an Ironling gets a short "hup!".

**⚡ Faster big maps.** Zoomed out, each Ironling far from the camera is drawn as one ready-made model instead of a dozen parts. That's less than half the drawing work at full zoom-out, and it looks the same.

**📱 Website and Android app.** GitHub now also builds:
* **IronFeud-Website**: the web version as a small website that works offline after the first visit. To put it online, drag the unzipped folder onto **app.netlify.com/drop**, then sign up free to keep it (otherwise it's deleted after an hour). If your repository is public, GitHub Pages publishes it automatically.
* **IronFeud-Android**: `IronFeud-Android.apk`, an Android app version of the web game. To install it, copy it to the phone, open it, and allow installs from that app when Android asks.
* **iPhone and iPad**: open the website in Safari, then **Share → Add to Home Screen**. It opens full screen like an app.

**🔨 Builders reworked** (after the first 3.5 release)
* A Builder must stand **on or next to** the tile it builds on (for walls and the wonder: on or next to the city). Walk it out to the site, then build. Select a Builder to see every job it can do where it stands; those tiles glow purple.
* Each morning every Builder on a site does a day of work, up to 3 on one job. Work needed: farm, harvest, fishing hut, road and clearing 1 day; tower, camp, bridge and fort 2; walls and harbour 3; the wonder much more.
* New jobs:
  * **Road** (1★): moving from road to road, or from a road into a city, costs half a move. Everyone can use roads, including enemies.
  * **Bridge** (3★, a road on a river): you can cross the river without stopping.
  * **Clear forest** (free, in your land): makes plains for a farm, plus 1 wood.
  * **Field fort** (3★, at most 3): your Ironling standing in it defends at x1.4. An enemy standing in it tears it down.
  * **Repair** (1★, instant): +6 to damaged walls or +4 to a damaged tower next to the Builder. It uses the Builder's action, and doesn't work with an enemy next to it.
* Building sites show scaffolding and a progress bar, and Builders hammer away while they work.
* Bots do all of this too, and they like catching Builders out in the open.

**📨 Feedback, crash reports and updates** (added after the first 3.5 release)
* **Send it** in *Send feedback* delivers the note straight to the game's GitHub repository as an issue, through your relay. You'll get GitHub's usual email for each one. Save, Copy and Email still work as before.
* If the game itself hits an error, it now pauses instead of freezing, says so, and offers **Send crash report** with the technical details. **Carry on** continues the game.
* Each GitHub build has a number. When a newer build is out, the game says so once, with **Reload to update** on the website or **Get it** for the app and desktop versions.
* There's one page with every download, for friends without a GitHub account: `https://<your-name>.github.io/<repository>/downloads.html`. It always has the newest Windows, Mac and Android versions.

**Fixes and changes**
* The relay address you type is now remembered after a restart.
* Next Ironling stays on your own Ironlings, the Ironling that attacks is the one that animates, and dragging the map on a phone moves it the right way.
* Phones on your Wi-Fi are guests too. They can no longer open Settings, load saves or pause the host's game.
* A friend who hasn't picked a kingdom sees the lobby, never someone else's map.
* On a phone, the Play with friends panel no longer runs off the side of the screen.

## What's new in 3.4 (the first tester release)

**✏ Map editor** (main menu → **Map editor**). Draw your own island and play it.
* Start from a random island, an empty sea or a field of grass. Paint sea, grass, forest, mountains and rivers with a 1, 3×3 or 5×5 brush.
* Place up to 8 capital spots, villages and resources (fish in the sea, fruit and ore on land). **Undo** with the button or Ctrl+Z.
* The panel warns you about problems, like cities too close together or too few capital spots. Missing capital spots are filled in automatically.
* **Save** keeps the map in the `maps` folder next to the game. **Download file** gives you a file to send to friends, and they open it with **Open a map file…**
* To play a map, choose **✏ My map** under World in Skirmish or Campaign, or press **Save & play** in the editor. If the capitals end up on different islands, every kingdom starts with Sailing.

**🌸 Seasons** (on by default; switch them off in the game setup). On every map except Frozen North, the year turns every 40 days: spring, summer, autumn and winter, 10 days each.
* **Summer:** the harvest is in, so every kingdom gets a quarter more food.
* **Autumn:** the land turns gold, leaves fall in the forests, and rain and fog come more often.
* **Winter:** snow covers the land. Food drops by a third, ships and warships move 1 less in the rough seas, and merchants stay in port.
* The season and how many days it has left show at the top of the screen. The AI commanders are told about it too.

**🎬 Replays.** Every finished game saves a replay in the `replays` folder.
* Watch one from **Load game → Replays**, or from **🎬 Watch the replay** on the end-of-game screen. You can also replay the game you're in so far.
* The player has play and pause, step a day back or forward, and 1× to 8× speed. Drag the timeline to jump anywhere.
* Big moments are marked on the timeline and listed under **★ Big moments**. Click one to jump to just before it happens.
* **⬇** saves the replay as a file to share. A friend opens it with **Open a replay file…**

**🤝 Smarter rival kingdoms.** The built-in bots now remember and react.
* **Grudges:** attacking a kingdom, taking its cities and above all breaking a treaty are remembered. Grudges fade slowly. A kingdom with a big grudge won't make peace with you and goes after your cities first. The treaties panel shows each kingdom's mood: 😊 friendly, 😐 neutral, 🤨 wary, 😠 holds a grudge, or 🤬 furious.
* **Coalitions:** when one kingdom gets close to winning, the others make peace with each other and turn on it. You'll see "🤝 X calls on Y to stand together against Z".
* **Threats:** a much stronger bot with an army at your door may demand tribute. For example: *"Pay us 12 stars within 3 days and we will swear a treaty. Refuse, and Roma burns."*
  * **Pay for peace** buys a treaty.
  * **Refuse**, or let the 3 days run out, and it marches on that city.
* **Messages:** bots tell you why they turned down your offer of peace, ask you to join them against a runaway leader, and warn you before they break a treaty.

**🔊 Nature sounds** (Options → Audio → **Nature sounds**). The sounds follow the camera:
* waves and gulls by the sea
* birdsong over fields and woods
* crickets and the odd owl at night
* rain and wind in bad weather
* the odd sheep when you zoom right in

**📱 Better on phones and tablets.**
* The menus open one panel at a time, with a **← Back to the menu** button.
* The top bar scrolls sideways instead of being cut off.
* **One finger moves the map**, pinch to zoom, and twist two fingers to turn the view. Prefer one finger to turn the view? Change it in Options → Controls.
* **Press and hold** on a tile to see what's there.
* In the web version, use your browser's **Add to Home Screen** to put Iron Feud on your phone like an app.

**💬 Send feedback** (main menu). Testers can write a note about a bug, an idea, the balance or the looks. The game adds the version, day, map, device and any recent errors.
* **Save it** puts the note in the `feedback` folder next to the game. In the web version it stays in that browser.
* **Copy**, **Email** or **Download** send the note on.

**🎬 A cinematic intro.** The first time the game starts, click to begin and watch how the feud began.
* It's a short story told over a live battle on the island, with letterbox bars and battle drums. It ends on the title.
* Press **Skip intro**, Esc, Space or Enter to skip it.
* Watch it again any time from **🎬 Watch the intro** in the main menu.

**🎵 A calmer main menu.** The menu now plays a battle theme (taiko drums, low strings and horns) at a moderate volume. The battle sounds and nature sounds from the island behind the menu are off. The menu buttons get a gilded, textured look with a shine when you point at them.

**▶ No "Continue" on a fresh install.** The game made at start-up doesn't count as yours. **Continue** only appears once you've started, loaded or played a game.

**⚡ Faster drawing.** Ironlings, cities, towers, animals and fish that are off screen aren't drawn. Every model now takes about half as many graphics calls, which helps most on laptops and phones.

**✨ What's new card.** The main menu shows a short list of what's new in 3.4, with buttons that go straight to each feature. Close it with ✕ and it stays closed until the next version.

**🖥 Automatic graphics quality.** If your device can't keep up (under about 26 frames a second), the game steps the quality down once and tells you. It won't touch the setting after you've chosen one yourself in Options → Graphics.

**🏅 Six new achievements.**
* Cartographer: save a map you drew.
* On my own terms: win on a map you made.
* Historian: watch a replay to the end.
* Winter wolf: capture a city in winter.
* Peacemaker: sign a peace treaty.
* Defiant: refuse a rival's demand for tribute.

**🍂 Richer autumn.** Autumn fields turn gold and some pines turn rust-orange, so the season is easy to spot at a glance.

**Fixed:** when an army marched through a forest, the trees it brushed past could be flung far out of place. Trees now lean aside a little and spring back.

**Fixed:** Ironlings standing in a city, or on a tile with a hut, camp, quarry, harbour or tower, could look as if they were standing on the roof. They now stand on the open side of the building, facing you.

**Fixed:** switching to a smaller map while a damage number was still floating could crash the 3D view.

**Fixed:** a lesson could quietly end the moment it started if the game's regular state check landed at the wrong moment.

**Fixed:** in King of the Hill, a saved game forgot how long the Holy City had been held.

## Moving over from Blob Wars

The game used to be called Blob Wars. To keep your settings, keys and saved games, copy these from your old `BlobWars_Game` folder into the new `IronFeud_Game` folder (or next to `ironfeud.py`): `blobwars_config.json`, `.env` and the `saves` folder. Iron Feud picks up your old settings file automatically the first time it starts, and your old saves load as normal.

## Play without installing anything

There are three ways to play that don't need Python:

**1. The web version: `IronFeud.html`** (any computer, tablet or phone).
* Double-click it, or open it in Safari, Chrome, Edge or Firefox. The whole game runs inside the page.
* The first start downloads the game engine (about 15 MB, 10–30 seconds), so you need to be online once. After that it starts quickly.
* Saves and settings are kept in that browser on that device.
* You get the full game, with these exceptions:
  * Kingdoms set to an AI model (Claude, GPT and so on) are played by the built-in bot. A web page can't call those services.
  * Hosting *Play with friends* on separate devices needs the desktop version. Hot-seat on one device works fine, and anyone can **join** an online room from any browser.
* To put it on a phone or tablet, send yourself the file, or put the **IronFeud-Website** download online and add it to your home screen. There's also an Android app (see *What's new in 3.5*).

**2. Windows: `IronFeud.exe`.** Built for you by GitHub (see below), or with `build_exe.bat` if you have Python.

**3. Mac: `Iron Feud.app`.** Built for you by GitHub (see below).
* Unzip it and drag it to Applications.
* The first time, macOS says it's from an unidentified developer. Go to **System Settings → Privacy & Security**, scroll down, and click **Open Anyway**. You only do this once.
  * That message only goes away for good with an Apple Developer ID ($99 a year).
* Your settings, `.env` keys, saves and log live in **Documents → Iron Feud**.
* The game runs in your browser. Use **Quit to desktop** in the game's menu to close it.

### Let GitHub build the Windows and Mac versions (free, no Python needed)
GitHub runs the build on its own Windows and Mac computers. You do this once, and again whenever you get a new `ironfeud.py`:
1. **Make a repository.** Sign up free at github.com. Click **+ → New repository**, name it `iron-feud`, and leave it **Private**.
2. **Upload the game files.** Click **uploading an existing file** and drag in `ironfeud.py`, `ironfeud.ico`, `ironfeud_config.json`, `.env.example`, `README.md`, `build_web.py`, `boot.js`, `icon-192.png`, `icon-512.png`, `relay.py`, `render.yaml` and (optional) `IronFeud.html`.
   * Never upload your real `.env`: it holds your API keys.
   * Click **Commit changes**.
3. **Add the build recipe.** Click **Add file → Create new file**.
   * Name it exactly `.github/workflows/build.yml`.
   * Paste in everything from the kit's `build.yml` file, then click **Commit changes**.
4. **Wait for the build.** Open the **Actions** tab. The *Build Iron Feud* run takes about 5 minutes and finishes with a green tick.
5. **Download.** Click the run and scroll to **Artifacts**:
   * **IronFeud-Windows:** unzip it and run `IronFeud.exe`.
   * **IronFeud-Mac-AppleSilicon:** for M1 and newer Macs (most Macs since 2021).
   * **IronFeud-Mac-Intel:** for older Macs.
   * **IronFeud-Website:** the web version as a website (see *What's new in 3.5*).
   * **IronFeud-Android:** the Android app. If this one is missing, the rest of the build still worked. Send me the error from the *android* step.
6. **Updating later.** Upload the new `ironfeud.py` the same way. GitHub builds again by itself. You can also press **Run workflow** on the Actions tab.

## On a Mac

The `.exe` and `.bat` files are for Windows only. On a Mac (Apple silicon or Intel) the game runs straight from `ironfeud.py`:
1. **Python 3.** It needs Python 3.8 or newer. Open Terminal and type `python3 --version`.
   * If it prints a version, you're set.
   * If macOS offers to install the "command line developer tools", accept; they include Python 3.
   * Or get the installer from python.org.
2. **Unzip the kit** somewhere, such as Documents.
3. **Double-click `run_ironfeud.command`.**
   * The first time, macOS may say it's from an unidentified developer. Right-click the file, choose **Open**, then **Open** again.
   * If it won't run, open Terminal in the folder and type `chmod +x run_ironfeud.command`, or just type `python3 ironfeud.py`.
4. **Play in your browser.** The game opens in your web browser (Safari, Chrome or Firefox all work).
   * Keep the Terminal window open while you play; closing it stops the game.
   * Saves go in the `saves` folder next to the game.
5. **AI kingdoms.** API keys work the same way: copy `.env.example` to `.env`.
   * Finder hides files whose names start with a dot. Press **Cmd+Shift+.** to show them.

## 1. Make IronFeud.exe (once, about 2 minutes)

1. Install **Python 3.9 or newer** from python.org. In the installer, tick **"Add python.exe to PATH"**.
2. Unzip this kit into a folder.
3. Double-click **`build_exe.bat`**. It installs PyInstaller, builds the game, and opens a new **`IronFeud_Game`** folder that contains `IronFeud.exe` and an `_internal` folder.

After that, `IronFeud.exe` runs on its own: it doesn't need Python, and you can copy the whole `IronFeud_Game` folder to another Windows PC. Keep `_internal` next to `IronFeud.exe`, because the game needs it.

> The game is built as a folder rather than a single packed .exe, because antivirus programs often wrongly flag single-file builds. If yours still complains, restore the file from quarantine and add an exception for the folder, or just use `run_ironfeud.bat`.

Don't want an .exe? Double-click **`run_ironfeud.bat`** to run the game straight from the Python file.

## 2. Play

Double-click **`IronFeud.exe`** in the `IronFeud_Game` folder. A small console window opens (keep it open; closing it quits the game) and your browser opens the 3D view at http://localhost:8765. Press **Play**.

* Camera: drag to rotate, right-drag (or Shift-drag) to pan, scroll to zoom, double-click to reset. Hover over a tile to see what's on it.
* **Pause / Step 1 day / New game** control the war, and the slider sets its speed.
* Everything runs on your PC. The page is only served to this computer (`127.0.0.1`), not your network.
* The 3D view needs WebGL, which Chrome, Edge and Firefox all support. If the page says WebGL is unavailable, turn on hardware acceleration in your browser settings.

Out of the box all four kingdoms are the free built-in bot, so the first game needs no API keys.

* **Minimap** (top-right corner): click or drag on it to jump the camera there.
* **Save / Load:** saves go in the `saves` folder next to the game. The game also **autosaves** every 5 days (you can change this in Settings) and when a game ends. When you start IronFeud again, it **picks up where you left off**. Press **New game** for a fresh one, or start it with `--new`.
* Saves carry a version number, so a campaign you start now will still load after future updates.

## The main menu

The game opens on the main menu. Behind it a **war plays itself out like a film**: a separate game of computer kingdoms on a random world (sometimes a Zombie Siege), shot with slow cinematic camera moves.
* The camera cuts between battles, cities, armies on the march and flyovers across the island.
* Shots are framed widescreen, with black bars, film grain and a vignette.
* Captions narrate the big moments: a capital falls, a kraken rises, a wave of the dead breaks.

This background war has nothing to do with your own game or your saves. It only runs while the menu is open, and a new one starts when it ends. You can turn it off under **Options → Graphics → Cinematic battle behind the main menu**.

Press **M** or the **☰ Menu** button to come back to the menu at any time. Your game pauses while the menu is open, and it's back exactly as you left it when you close the menu.

**Battle effects (3.0, in every game):** attackers lunge at their target, archers and warships loose arrows and shot that arc through the air, and hits throw sparks with the damage floating up. Fallen Ironlings vanish in a puff of smoke, ships go down in spray, monks' heals sparkle green, and a captured city flashes a ring in its new owner's colour.

* **Continue** goes back to the game in progress.
* **Skirmish**, **Campaign** and **Rebellion** start a new war. Pick the map size, the number of rivals, the difficulty, who commands the rivals (the free built-in bots, or the AI models you set up), how many people are playing on this PC (or **Watch only**), the ways to win, the day limit and, if you like, a map seed. Then press **⚔ Begin**. An unfinished game is kept as the save "last game".
* **✎ Change civilization** opens a side panel. Pick your civilization, then give it your own **civilization name**, **hero** and **capital name**, and choose a banner colour. Your choices are kept in this browser and used in every game you start.
* **Load game** lists your saves.
* **Options** has four tabs:
  * **Audio:** master, music and effects volume, mute, and a bell when it's your turn. All sound is made live by the game, so there are no sound files.
  * **Graphics:** render quality, city names, animated water, and health bars always or only when hurt.
  * **Gameplay:** how fast computer turns go, and whether to ask before ending a turn while Ironlings can still act.
  * **Controls:** every mouse, touch and keyboard control.
* **How to play** is a one-page summary of the rules.
* **AI & advanced rules** opens the full settings screen (AI models, keys and every rule).
* **Quit to desktop** saves and closes the game.

**Difficulty** only changes the computer players when someone human is playing. On Easy they earn a third less, and on Hard they earn about a quarter more, plus 1★ a day.

## 3. Play against the AIs yourself

Open **⚙ Settings**, click **You (human player)** on a kingdom, then click **Save & start new game**. Press **Play**. The AI kingdoms take their turns, and the game waits whenever it's yours.

You have exactly the same actions and rules as the AIs:

* **Click one of your Ironlings.** Green tiles show where it can move and red tiles show what it can attack: enemy Ironlings, towers, or the walls of an empty enemy city. An Ironling can move and then attack. If it's standing on a city it doesn't own, a **Capture** button appears (it must not have moved that turn).
* **Click one of your cities** to train Ironlings (warrior, archer, defender, knight) or build **walls**, or **Build tower** and then click a blue tile in the city area. If an Ironling is standing on your city, click it twice to reach the city.
* **Send messages** to other kingdoms from the box in your panel. Their replies (true or not) appear there on your next turn.
* **Next Ironling** (or the N / Space key) jumps to an Ironling that can still act. Ironlings that are done for the day turn darker.
* **The bar along the top** shows your kingdom at a glance: the day, your stars and income, cities, food, troops and troop limit, score, vassals and your secret mission's progress. It also shows whether it's your turn.
* **Under the minimap** are **◀ 🏠 / 🏠 ▶** to jump between your cities (or press C, and Shift+C to go back), **Next Ironling**, and a big **End turn ▶** button.
* **Turns:** all the AI kingdoms plan their day at the same time while you take yours, and the game waits for you. There's no time limit. When you press End turn, everyone's moves play out together and the next day begins.
* **End turn** (or Enter). Your towers fire, and the other kingdoms move.

You see the map with fog of war, just as the AIs do. Unexplored land is under cloud, and areas you've seen but can't currently see are dimmed. The other kingdoms' stars and armies are hidden. To watch the whole map, tick **Show whole map** (spectator mode, no orders).

**Two or more people on one device (hot-seat):** set several kingdoms to *You (human player)*. Between turns the screen covers itself and asks the next player to take over, so nobody sees anyone else's map.

## 4. Play on your phone or tablet

The game runs on your PC, and your phone joins it through the browser over your home Wi-Fi.

1. In **⚙ Settings**, tick **Let phones/tablets on my Wi-Fi play**, save, then close and restart IronFeud. (Or start it with `IronFeud.exe --lan`.)
2. The game window shows a link like `http://192.168.1.20:8765/?code=482913`. Open that on your phone. If Windows asks about the firewall, allow IronFeud on **Private networks**.
3. Touch controls: drag with one finger to rotate, pinch to zoom, drag with two fingers to pan, and tap to select or act. **⟲ View** resets the camera.
4. To get an app-style icon: in Chrome on Android use **⋮ → Add to Home screen**, and in Safari on iPhone use **Share → Add to Home Screen**. It then opens full-screen like an app, but the PC game must still be running.

The access code changes every time you start the game. Without it, other devices on your network get "forbidden". Phones and tablets join as guests: they play their own kingdom, but only the PC can change settings, load saves or pause. Anyone with the link can play, so only share it with people you trust.

For friends who aren't in the house, use an **online room** instead (see *What's new in 3.5*).

## 5. Game settings (the ⚙ Settings button)

**Presets:** **⚔ Quick skirmish** (16×16, 4 kingdoms, 150 days, 350★ wonder) or **🗺 Campaign** (48×48, 6 kingdoms, up to 500 days; domination needs 50% of cities for 20 days, and a wonder costs 1200★ and must stand for 40 days). Pick one, then change anything you like.

**Game:** map size (up to 64×64), number of villages, day limit, autosave interval, egg day, hatch time and speed.

**Game mode:** **Standard** (every kingdom for itself) or **Rebellion** (see below). For Rebellion you can pick which kingdom is the empire, how much tribute vassals pay, and how many days a rebel must out-hold the empire to win.

**AI cost limits:** maximum calls per kingdom, reply length and timeout.

**Kingdoms (2–8):** civilization, name, colour and brain for each. Picking a civilization fills in its leader's name and colour (you can still change them), and shows its capital and bonus. Each civilization can only be used once. Use the **Quick setup** buttons to fill in the details:

| Quick setup        | What it fills in                                                        |
|--------------------|-------------------------------------------------------------------------|
| You (human player) | You play this kingdom (see section 3)                                   |
| Built-in bot       | Free, no setup                                                          |
| Claude (Anthropic) | Anthropic API, `ANTHROPIC_API_KEY`                                      |
| OpenAI             | OpenAI API, `OPENAI_API_KEY`                                            |
| Grok (xAI)         | xAI API, `XAI_API_KEY`                                                  |
| OpenRouter         | One key for many labs, including Meta's Llama models                    |
| Ollama (local)     | A free model on your own PC (see section 5)                             |
| LM Studio (local)  | A free model on your own PC                                             |

Type the **Model ID** exactly as it appears in that provider's model list, and paste your **API key**. Click **Test connection** to check it works, then click **Save & start new game**.

* Settings are saved to `ironfeud_config.json` next to the game. You can edit that file by hand too.
* API keys are saved to a `.env` file next to the game, on your PC only. The settings page never shows a saved key again; it just says "key saved ✓". To change a key, paste a new one. Don't share the `.env` file.

Command-line options for `IronFeud.exe` or `ironfeud.py`:

```
IronFeud.exe --seed 42      # same map every time
IronFeud.exe --headless     # play in the console only, no 3D view
IronFeud.exe --port 9000    # if 8765 is busy (it also tries the next ports automatically)
IronFeud.exe --lan          # let phones on your Wi-Fi join (see section 4)
```

Each game's events are added to `ironfeud_log.txt`.

## 6. Limit what you spend

* There is **one model call per kingdom per day**, not one per Ironling. All AI kingdoms think **at the same time**, and while you take your own turn, so a day takes about as long as the slowest AI, not all of them added together. On big maps each AI is shown the part of the map around its own kingdom rather than the whole map, which keeps each call small. Walls and towers make sieges slower, so games often run to `max_days` (default 200). That means up to 200 calls per AI kingdom. Lower the day limit in Settings for shorter, cheaper games. Each prompt is roughly 1.5–3k tokens in and up to `max_output_tokens` out.
* The max AI calls per kingdom setting (default 250) is a hard cap. When a kingdom reaches it, the built-in bot takes over.
* If a model fails 5 turns in a row (wrong key, wrong model name, server down), the bot takes over for the rest of that game.
* The viewer shows calls and tokens for each kingdom as the game runs.
* **Also set a monthly spending limit in each provider's billing console.** That is the cap that really protects you.

## 7. Free local models with Ollama

1. Install Ollama from ollama.com and run `ollama pull llama3.1:8b` (or `qwen2.5:14b` if your GPU has 12 GB or more of VRAM).
2. In Settings, click **Ollama (local)** for a kingdom, set the model ID to the one you pulled, and click **Test connection**.
3. Small models often make invalid moves. The game skips those orders and tells the model which ones failed on its next turn. If a reply isn't valid JSON, the bot plays that turn instead.

If your local model is slow, raise the request timeout in Settings.

## Civilizations

Every kingdom is one of eight civilizations. Each has its own leader, its own capital with a different look, Ironlings dressed in its own style, and one bonus that works while it holds its home capital.

| Civilization | Leader | Capital | Bonus |
|---|---|---|---|
| Romans | Julius Caesar | Roma | Forum: +1★ every third day |
| Britons | Boudica | Camulodunum | Hillfort: Ironlings defending the capital get ×2, or ×2.2 behind walls (instead of ×1.5 / ×1.7) |
| Mongols | Genghis Khan | Karakorum | Great Stables: knights and horsemen trained in the capital cost 3★ (after you research Stables) |
| Egyptians | Cleopatra | Alexandria | Granary of the Nile: the capital gives +2 food |
| Franks | Charlemagne | Aachen | Cathedral: Ironlings in the capital heal 5 a day (instead of 3) |
| Norse | Harald Hardrada | Trondheim | Longhouse: warriors trained in the capital cost 1★ |
| Japanese | Oda Nobunaga | Kyoto | Castle: the capital starts with its walls built |
| Persians | Cyrus the Great | Pasargadae | Immortals: defenders and archers trained in the capital cost 1★ less |

Villages get names too (Ashford, Brackenridge, Moorcross...). Names float above every city; switch them off with **Show city names** in the side panel. In 1,200 bot-only test games each civilization won between 21% and 29% of the time (25% would be perfectly even).

## Maps

Every game makes a new island: one big island, two islands joined by a land bridge, a wide continent, or a land of lakes. Each has mountain ranges, forests, lakes and **rivers** that run from the hills to the sea. Ironlings can cross a river, but stepping into one ends their move, so rivers make natural defence lines. Start positions are random but fair: capitals are spread far apart on good land with room around them, each gets a similar share of the island, and each starts next to a fruit and an ore. Use `--seed` to replay a map you liked.

## Rebellion mode

Choose **Rebellion** in Settings. One kingdom (the **liege lord**, shown with 👑 Empire) starts with a big empire: a walled capital, a larger army, extra stars and the villages nearest to it. Every other kingdom starts as its **vassal**:

* Vassals are at peace with the empire and with each other. Kingdoms at peace can't attack each other, enter each other's cities or capture them. Neutral villages are fair game for everyone.
* Each day vassals pay **tribute** (25% of their income by default) to the empire.
* When you're ready, click **⚔ Declare independence** (you can't do it on the first two days). You're now at war with the empire. Each other vassal then picks a side by its loyalty: it joins the rebellion, stays neutral, or fights for the empire as a 🛡 loyalist. AI vassals grow disloyal as they grow strong, and may rebel on their own.
* **Rebels win** by capturing the empire's capital, or by holding more cities than the empire for 10 days in a row.
* If a rebel's own capital is captured, the rebellion is **crushed**: it becomes a vassal again with heavier tribute (40%) and has to wait 20 days before it can rebel again. If you're the human rebel and that happens, you lose.
* **The empire wins** if it lasts to the day limit. Domination and wonder wins are switched off in this mode.

In bot-only tests on the default map the empire won about half the games (22 of 48), and most games had two or three rebellions and several crushed rebels. On the big Campaign map the empire is much harder to beat: it won 5 of 6 test games, so pick your moment and win the other vassals over first.

## Lords and vassal kingdoms

These are on by default in Standard games. Switch them off with **Vassal kingdoms** in the menu's game setup or in Settings. They're off in Rebellion mode, which has its own vassal rules.

* **Lords:** an Ironling with 8 victories becomes a 👑 **Lord**. It gets +1 attack again and wears a little crown.
* **Granting a village:** move a Lord into one of your villages (not your capital; you need at least 3 cities), select it and press **👑 Grant this village to the Lord**. The village becomes the seat of a new kingdom, such as "Lord Tancred of Fernhill", run by a free built-in bot in a lighter shade of your colour. It starts with the Lord and a warrior.
* **What a vassal does for you:** it pays you 20% of its income every day, is at peace with you and your friends, and fights your enemies. Its cities count towards your domination, and at the day limit you get half its score. You can have up to 4 vassals, and a vassal can't create vassals of its own.
* **Loyalty:** each vassal has a loyalty bar, shown in the **👑 Your vassals** box.
  * Light tribute and cities taken together raise it.
  * Your losses, heavy tribute and a vassal growing as big as you lower it.
  * A vassal can give you one of its villages to raise its loyalty by 10.
* **Taking a village back:** when a vassal's loyalty is under 40, you can demand one of its villages back. There's a 20-day wait before you can do it again. The vassal may hand it over, or refuse and break away.
* **Breaking away:** a vassal can declare a **war of independence**. Your other vassals stand by you, stay out of it, or break away too, depending on their loyalty.
  * If the breakaway holds its seat for 20 days, it's free for good.
  * If you take its seat back, the rebellion is crushed. It gets its seat back, its other villages return to you, and it serves again at 35% tribute.
* **Surrender:** if you lose your capital, you can surrender to a kingdom you're at war with and become its vassal instead of being wiped out. A surrendered kingdom pays 35% tribute and can't break away for 30 days. Beaten computer kingdoms surrender too.
* **Your human vassal:** as a vassal you see buttons to give villages, answer a demand (Hand it over / Refuse), or declare independence. If you ignore a demand, you hand the village over the next day.

## How the Ironlings look

Every Ironling is a little soldier. Each one has:
* legs and boots;
* a tunic in its kingdom's colour (or plate armour for knights and paladins), with a belt;
* arms that hold its weapons in a pose that suits it: archers drawing the string, samurai holding the katana up, berserkers with both axes raised;
* a head with a face, under its civilization's helmet, hair or headdress.

Horsemen, horse archers and paladins sit in the saddle, and chariot archers stand in their chariot. When you zoom far out, the tiny details (eyes, belts, armour bands, arrow feathers) are skipped, so big battles stay smooth.

## Names and named Heroes 👑

Every Ironling has a name from its own people: Marcus and Livia for Rome, Bjorn and Astrid for the Norse, Hiroshi and Tomoe for Japan, and so on. If a name comes round again it gets a number (Marcus II). You see the name when you hover over an Ironling or select it.

Each civilization also starts the game with its **named Hero**:

| Civilization | Hero |
|---|---|
| Romans | Scipio |
| Britons | Caratacus |
| Mongols | Subutai |
| Egyptians | Thutmose |
| Franks | Roland |
| Norse | Ragnar |
| Japanese | Yoshitsune |
| Persians | Rostam |

A Hero is big, bareheaded under a gold crown, with a cape, a long sword and a round shield. At full power it has 20 health, attack 3.5, defence 3 and moves 2 tiles. **Until your kingdom completes its first secret mission, the Hero fights at half strength.** Its crown icon is grey while it's weak. Complete a mission and it turns gold, a ring of light appears at the Hero's feet, and it fights at full power from then on. If your Hero falls, it recovers and comes back to your capital **15 days** later. If quests are switched off in Settings, Heroes start at full power.

## Builders, resources and research 🔨

**Builders** (2★, 8 health) don't fight and can't capture cities. Instead, **every** build needs one: walls, towers, harvests, farms, camps and the wonder.

* Stand a Builder in a city's 3×3 area (or next to the spot), then pick the city and choose what to build. You pay when the work starts.
* The work moves on one day each morning, **while a Builder is still there with no enemy next to it**. Harvests, farms, walls and towers take 1 day, camps 2 days, and the wonder 3 days. Scaffolding and a gold progress bar show the work.
* A city works on one project at a time. If the city is captured, the work is lost.
* You start with one Builder. Bigger kingdoms want several, so they can build in more than one city at once.

**Resource sites** are spread around the island:

| Site | Where | Gives |
|---|---|---|
| 🪵 Lumber | forests | wood |
| 🪨 Quarry | next to mountains | stone |
| ⛓ Iron mine | rare, out in the wild between the kingdoms (about one for every two kingdoms) | iron |

* Put a Builder on or next to a site and build a **camp** there: 2★ for lumber or a quarry, 4★ for a mine. A camp gives **1 of its resource every day**. Every capital starts with a lumber site and a quarry site in or right next to its area.
* A camp inside a city's area belongs to that city, so it changes hands with the city. A camp out in the wild is taken by standing one of your Ironlings on it. Barbarians standing on one leave it abandoned.
* There are two other small sources of iron: a kingdom with harvested ore gets 1 iron every 3 days, and burning a barbarian camp gives 2 iron.
* Your wood 🪵, stone 🪨 and iron ⛓ are shown in the top bar.

**Research** happens at your capital, **one a day**. Open the 🔬 Research box in the play panel.

| Branch | Tiers | Cost of each step | Gives |
|---|---|---|---|
| Weapons | Wooden → Stone → Iron → Steel | 5★ + 3 stone, 8★ + 3 iron, 12★ + 4 iron + 3 wood | +0.5 attack for **every** Ironling per tier |
| Armour | Cloth → Leather → Chain mail → Plate | 5★ + 3 wood, 8★ + 3 iron, 12★ + 5 iron | +0.5 defence for every Ironling per tier |
| Masonry | Timber walls → Stone walls | 6★ + 4 stone | walls hold 24 instead of 15 (standing walls are strengthened at once) |
| Farming | Fields → Irrigation | 5★ + 3 wood | every farm gives 2 food |
| Stables | none → Stables | 4★ + 3 wood | unlocks horsemen and knights. Each knight also costs 1 iron |

Two rules stop the biggest kingdom running away with it:
* each research step costs **+3★ for every city you own beyond your third**;
* **ideas spread**: a tier that another kingdom already knows costs half the stars and 1 less of each resource.

You can see what a kingdom has researched by looking at its army:
* swords and spear tips are **wooden** (brown), then **stone** (grey), **iron** (dark) and finally gleaming **steel**;
* tunics get a **leather** jerkin, then **chain mail**, then shining **plate** with shoulder guards;
* walls are a wooden **palisade** until Masonry, then grey **stone**.

The side panel also lists each kingdom's tiers.

## Legendary relics ✨

Eight legendary relics lie hidden in the wild. Smaller maps hold three to five of them, but Excalibur is always one. They **sleep until mid-game**: day 40 in a normal game, or day 120 in a long campaign. When they wake, everyone is told where they are, and a beam of light rises from each one.

Only a **Hero** (5 victories), a **Lord**, or your **named Hero** can claim a relic. Start a turn on the relic and spend that turn claiming it with the ✨ Claim button. The carrier has a glowing gem floating above its head. **If the carrier dies, the relic drops on that tile** for anyone worthy to pick up.

| Relic | Where it waits | What it gives |
|---|---|---|
| Excalibur | a sword stuck in a stone | +2 attack |
| Aegis Shield | a ruined temple | +2 defence |
| Golden Fleece | a sacred grove | fully healed every day |
| Winged Sandals | a mountain shrine | +1 move |
| Bow of Odysseus | a sunken ship on the shore | +1 range, and shoots after moving |
| Horn of Roland | an old battlefield | Ironlings next to the carrier get +1 attack |
| Iron Crown | a forgotten throne | the kingdom earns +1★ per city each day (at most +6) |
| Kusanagi | a shrine by the sea | +1 attack, and every blow also hits the enemies next to the target for half damage |

## The island, towns and forests (2.3)

* The island is one smooth landscape now, not a grid of blocks. It has curving coastlines, sandy beaches, turquoise shallows with foam along the shore, rocks on the coast, rivers cut into their banks, and meadows with grass tufts, flowers and bushes.
* **Forests** are little groves of layered pine trees. They sway gently in the wind. When an Ironling walks through, the trees lean out of its way and then spring back with a wobble once it has passed.
* **Villages** have a small plaza, dirt paths running out into the city area, a main house with a chimney and smoke, smaller cottages, and a flag. The main house's roof and the flag are in the **owner's colour**. Neutral villages have the blue roof and blue flag, like the classic look. The houses are built in the owner's culture, and a captured village is rebuilt in the captor's style:
  * Roman tiled houses
  * Celtic roundhouses
  * Mongol yurts
  * flat-roofed Egyptian homes with a palm
  * Frankish timber-framed houses
  * Norse longhouses
  * Japanese houses with a torii gate
  * Persian domed houses
* **Capitals** keep their civilization's great landmark. Its roofs, domes and banners are in the owner's colour:
  * a Roman temple with a domed shrine
  * a Celtic great roundhouse behind a palisade
  * a great Mongol ordo with horse-tail banners
  * an Egyptian pyramid and pylon gate
  * a Frankish castle with four round towers and banners
  * a Norse great hall
  * a Japanese castle keep
  * a Persian palace with domes
  Around the landmark there are houses, a well, and cottages that spread into the city area wherever there is free ground. If you later build on that ground, the cottage makes way.
* Walls are a slim wooden palisade, or stone with little turrets once you research Masonry.
* The fog of war is one smooth bank of drifting cloud with soft edges. Land you have explored but can't see right now is dimmed, and nothing under the clouds gives away what's there.
* The borders of every city area are dashed lines in the owner's colour.

## What's new in 3.3

**👑 Story campaign: The Iron Crown.** A new main-menu entry. It's a five-chapter tale, played with your own civilization, hero and colours.
1. **Landfall:** capture Ashford within 20 days.
2. **The Warlord's Hold:** take Warlord Hrok's walled capital within 30 days.
3. **Across the Strait:** ferry your army over the sea in your warship and take the Sea Kings' capital within 40 days.
4. **The Iron Horde:** hold your capital for 20 days.
5. **The Iron Crown:** storm the Iron King's capital within 40 days.

Each chapter opens with a cinematic cutscene: letterbox, a slow camera flight over the island, the chapter title and the story typed out line by line. You can skip it. Winning plays the next part of the story, and the last chapter ends with an epilogue and an achievement. Chapters unlock in order.

**⚓ War at sea.**
* **Fire pots.** A warship's shots can set an enemy ship ablaze. It burns for 2 days, losing 2 health a day, and doesn't heal while it burns. You see flames and smoke on deck.
* **Boarding.** A warship with troops aboard can storm an enemy ship right alongside it. Pick **⚔ Board** in the warship's panel; it shows your chance of winning, which depends on how strong your marines are against the crew. Win, and the enemy ship becomes yours with any troops aboard it lost. Lose, and one of your boarders falls into the sea.
* **Sinking.** Ships no longer just vanish. A ship that's lost lists over, goes down by the bow and sinks, leaving bubbles and broken planks.
* **Merchant ships.** From day 8, every kingdom with a harbour runs a merchant ship (two with 3 or more harbours). It sails on its own to the harbour of a kingdom you're at peace with, or to the edge of the world, and brings home 4 to 12 stars a trip. Enemies can sink or board it for 6 stars of plunder. A lost merchant ship is replaced after 10 days. Merchant ships don't count towards your army.
* **The built-in bots ferry troops.** Computer kingdoms now load warships with up to 3 troops at their staging beach, sail across and land them beside the target, alongside their troop boats. They also board weak enemy ships when the odds are good.
* Only Ironlings that really fell show a death or sinking effect. One that just walks out of sight no longer looks as if it died.

**🏘 Living cities.**
* **Cities grow.** A city grows from size 1 to 5 with the farms, fishing huts and harvests round it and the days it has been held in peace. A capital starts a size up. Bigger cities have more houses, and big towns build two to a tile.
* **Markets.** From size 2 a city has a market square, with striped stalls round a well.
* **Townsfolk.** Townsfolk walk between the houses and the market, stop to chat, and carry baskets. Fewer are out at night.
* **Scars of war.** Battered walls leave rubble. A city that has just been taken burns for a day or two and smokes for a few more. Smoke also rises over a city with enemies at its gates.

**🌐 Play with friends** (new main-menu entry).
* **Your own kingdom, your own device.** Each player takes one of the kingdoms set to *Human*, from their own phone, tablet or PC. You only ever see your own kingdom's view. Nobody can give orders for a kingdom someone else is playing, and the hot-seat "pass the device" screen is skipped.
* **Chat and emotes.** There's a chat panel (💬) with ten emotes. An emote pops up over the sender's capital for everyone.
* **Turn timer.** In Settings, give each person a set number of seconds a turn (0 = no limit). A countdown shows in the top bar, and the turn ends by itself when time runs out.
* **Invite link.** It shows when sharing is on (`--lan`).

**Playing over the internet.** Since 3.5, the easiest way is an **online room** through your own relay (see *What's new in 3.5*). Other ways that still work:
1. The easiest and safest way is a free private network such as **Tailscale** or **ZeroTier**.
   * Install it on your PC and on each friend's device, and join the same network.
   * Start Iron Feud with `--lan`.
   * Send your friends the invite link, but with your PC's Tailscale/ZeroTier address in place of the Wi-Fi one.
2. Or forward the game's port (8765 by default) on your router to your PC. Anyone with the link and access code can then reach it, so only share it with friends and close the port afterwards.

## What's new in 3.2

**🗿 Wonders are much harder on small maps.** On a small map a wonder used to be a quiet, easy win. Now:
* **Bigger maps, bigger wonders.** The cost in stars, the stone and iron needed, the building time and the days you must hold it all grow with the map. A 16×16 map uses the base numbers you set; a 32×32 map is about twice as dear and must be held several days longer. The Rules panel and the Build button show the real cost for this map.
* **Wonders need materials:** stone and iron as well as stars.
* **Everyone is told.** When a kingdom starts a wonder, every kingdom sees "X has started building a Wonder in Y!", with a banner and a horn. Its treaties are torn up, and nobody will make peace with a wonder-builder until the wonder falls or is finished.
* Computer players now race to stop wonders, and only start one when they have the materials.

**⚔ Battle forecast.** Hover over an enemy while an Ironling is selected to see what will happen before you attack: the damage you'll do, the damage you'll take back, whether either side dies, and the bonuses (flanking, forest, walls).

**🧭 Move path preview.** Hover over a green tile to see the exact route your Ironling will take, drawn as a line of beads. Gold beads are normal ground, orange beads are forest (slow), and blue beads are ice (fast, but it hurts). The tooltip says how many of your moves the trip uses.

**🏁 End-of-game summary.** When a game ends you get a full report:
* charts of cities, army size and score for every kingdom, day by day;
* a timeline of the key moments (capitals taken, kingdoms falling, wonders, krakens, Cthulhu);
* a table of kills and captures for each kingdom.

**⚓ Sea invasions on The Isles.** Computer kingdoms now gather an army at a harbour, sail it across together, and land it next to their target, instead of trickling boats over one at a time. Late in the game they go after the weakest kingdoms first, so Isles games end in conquest far more often.

**🌗 Day, night and weather** (looks only, no effect on play).
* The light changes as the days pass: five days of daylight, then a golden dusk, a blue night with glowing windows in every city, and a pink dawn.
* Every few days the weather may change: rain, thunderstorms with lightning, thick fog, or snow on the Frozen North.
* The icon next to the day counter shows the time and weather. Turn either off in **Options → Graphics**.

**⛵ A navy for every civilization.** Warships, scout ships and the boats that ferry troops are rebuilt as proper ships, each in its civilization's style, with the kingdom's colours on the sails, banners, shields or hull:
* **Romans:** a trireme with banks of oars, a bronze ram, a painted eye and a curled stern.
* **Britons:** a stout oak ship with a leather sail, a triskele and a row of shields.
* **Mongols:** a war junk with ribbed, battened sails, a stern castle and a horse-tail standard.
* **Egyptians:** a crescent Nile ship with papyrus-flower ends, a wide two-yard sail and steering oars.
* **Franks:** a cog with a castle at each end and a great cross on the sail.
* **Norse:** a longship with a dragon-head prow, a striped sail and a wall of shields.
* **Japanese:** an atakebune: a floating fortress with a tiered tower and tall banners.
* **Persians:** a dhow with a raked lateen sail and a painted stern house.
* Barbarian raiders sail black.

**🪖 Warships carry troops.**
* A warship holds up to **3** Ironlings. A troop boat still holds just the one troop in it.
* **To board:** select a troop next to your warship, or one that can walk to beside it, and click the ship's **blue** tile.
* **To land:** the next turn, open the warship's panel, pick a troop under **Aboard**, and click a **green** tile of free land next to the ship. It can still attack after landing.
* Troops aboard are safe from attack, but if the warship sinks they all go down with it.
* Troops aboard count towards your army limit, and you see them standing on deck.
* AI-model kingdoms are told how to use this. The built-in bots still invade in troop boats.

Ships also **sail smoothly** now. They follow the water round headlands on a curved course at an even speed, ease in and out, and turn gently. They no longer slide straight across land or jump.

**🌊 A living sea.**
* A rolling swell with ripples, sun glints and foam on the crests.
* Ships pitch and roll with the waves, leave a spreading foam wake and push a bow wave.
* Water laps round ships at anchor.
* Krakens ride the swell in a ring of foam, with spray where their tentacles slap the sea.
* Turn the waves off with **Animated water** in Options.

**🩸 Health bars that show the hit.**
* When an Ironling is hit, the part of its bar it just lost flashes **red**.
* A moment later the bar slides down to the new health, leaving a dark red trail that drains away.
* Healing fills the bar up gently.
* The bars also have a proper frame now: the dark backing sits round the whole bar, instead of looking smaller than the health inside it.

**🌊 No more seam at the edge of the map.** The open ocean round the map now rolls with the same swell as the playable sea and fades smoothly into the distance. The hard line where the two met is gone.

**🐙 Sea monsters stay at sea.** A kraken only attacks ships, warships and troops sailing in boats. Troops on land are out of its reach, and it can't strike back at an archer shooting from the shore.

**Calmer sea, proper fog, tidier map** (3.3 update).
* **Water:** the sea is smooth and clean, with a soft sheen and a gentle sun glint instead of the blotchy ripples. Rain is finer and fainter.
* **Fog of war:** it now covers the ocean beyond the map's edge too, so open water stays hidden under cloud until you've explored it.
* **City borders:** the dashed borders round city areas only show for the city you select or point at. Switch them back to always-on in **Options → Graphics → City area borders**.

**🐟 A living world** (3.3 update).
* **Fish** swim in little loops on their fishing spots and every few seconds one leaps out of the water with a splash.
* **Birds:** flocks circle over the land and gulls wheel over the sea. They stay away at night and thin out in bad weather.
* **Animals:** sheep, cows and rabbits wander the grassland and stop to graze; deer and boar roam the forests. They step aside from any tile with troops, cities or buildings on it.
* **Butterflies** flutter over meadows and woods by day, and **fireflies** glow there at night.
* Wildlife only appears on land you can see, so it never gives away what's hidden in the fog. On **Low** graphics there's half as much.

**♿ Colour-blind friendly colours.** In **Options → Graphics**, swap every kingdom's colour to a palette that stays easy to tell apart with red-green or blue-yellow colour blindness.

**🎓 Three more lessons** (nine in all):
7. **Boats and warships:** board a boat at a harbour, land on another shore, train a warship and sink an enemy boat.
8. **Monks and healing:** heal your wounded with a monk and train another.
9. **Relics and quests:** race for a quest treasure, and have your Hero claim Excalibur.

**🏅 Challenges and achievements.** A new main-menu entry.
* **Three challenges** on the practice islands, each against a real computer opponent with one goal and a day limit:
  * **The Bandit King:** take a walled capital within 25 days.
  * **Across the Water:** build a fleet and take a capital across the sea within 40 days.
  * **Hold the Line:** keep your capital for 20 days against the Iron Horde.
* **Twenty achievements**, kept in your browser. For example: first blood, regicide, wonder of the world, admiral, kraken slayer, Lord of war, explorer, and one for each challenge. A gold banner pops up when you unlock one.

**Fixes**
* Ironlings, ships and the kraken always face the way they are moving, and archers turn to face what they shoot.
* A rare error in the Kingdoms list after a kingdom split in two.

## What's new in 3.1

**🎓 How to play: six hands-on lessons.** Open **How to play** on the main menu. New players also get a "Start learning" button on the home screen. Each lesson is a small practice island with a coach. The coach shows you something with an animated pointer, then rings the thing to click and lets you do it yourself, with hints if you get stuck.
1. **First steps:** the camera, selecting and moving, ending your turn.
2. **Fighting:** archers' ranged shots, finishing an enemy off, cover and ganging up.
3. **Taking cities:** capturing villages, and why you need to start the day on the city.
4. **Training and building:** training Ironlings, Builders, walls.
5. **Growing and research:** harvesting food and researching upgrades.
6. **Your kingdom at a glance:** the panels, the minimap, and how to win.

Your game in progress is put aside while you learn. When you leave a lesson you go straight back to it, at the start of the current day. Lessons never touch your autosave.

**A cleaner screen.** The sidebar on the right is gone and the map fills the window.
* A column of icons on the left opens each panel as a pop-up: 📜 Events, 👑 Kingdoms, 🏆 Victory, 🎯 Quests, ✨ Relics, 🔬 Research, 🕊 Treaties and messages, ⚙ Game (pause, speed, save, settings).
* Red badges show new events and messages, and a gold dot means there's something to look at.
* Keyboard shortcuts: **E K V Q R T G**, and **Esc** closes a pop-up.
* Orders for the selected Ironling or city appear in a card at the bottom right. The ▾ button folds it away.
* On a phone, the icons sit along the bottom of the screen.

**Minimap zoom.** Use the **− / +** buttons on the minimap, or scroll over it, to zoom up to 4×. A zoomed minimap follows the camera.

**Frozen North: frozen rivers and lakes.** Every river and lake freezes into **ice**, and each Frozen North map gets a few extra frozen lakes.
* Any Ironling can walk on ice, and each step onto it costs only **half a move**, so troops slide much further (a warrior can cross two ice tiles in a day).
* Crossing ice costs **1 health** (it never kills).
* Ships can't sail on ice.

**New undead models.** Zombies, ghouls and abominations are rebuilt in much more detail. Zombies shamble with outstretched arms and slack jaws. Ghouls are hunched, with burning eyes, needle teeth and long claws. The abomination is a stitched hulk with a cleaver and a hook on a chain. They turn to face the living. In big hordes far from the camera they switch to simpler models, to keep the game smooth.

## What's new in 3.0

**New worlds** (pick one under *World* when you set up a Skirmish or Campaign):

| World | What's different |
|---|---|
| 🏞 The Continent | One big island, as before. |
| 🏝 The Isles | An island each. **Death match**: no wonders, no domination. |
| 🌊 Two Shores | Two lands split by a narrow strait. Cross at the fords, or land behind the enemy by boat. |
| ⛰ Highlands | Mountain ranges with narrow passes. Hold the passes and you hold the land. |
| 👑 King of the Hill | The neutral **Holy City** stands in the middle. It pays +5★ a day and counts as 3 cities for domination. Hold it **20 days in a row** to win. No wonders. |
| 🏞 River Delta | Rivers everywhere, and stepping into one ends a move, so armies crawl. Sailing round is often faster. Lots of fish. |
| ❄ Frozen North | Snowy tundra. Every 20 days a 5-day **winter** falls: everyone moves 1 less, and Ironlings only heal in their own cities. |
| 🌉 Pangaea Rising | Everyone starts on an island with Sailing and a harbour. Land bridges rise from the sea on day 30 and day 60. |

**🧟 Zombie Siege**, a new mode on the main menu:
* Every living kingdom is on one side: allies who share what they see.
* Every 4 days the dead rise, from **graves** and from the wild earth, more each wave.
* First come slow **zombies**, then fast **ghouls** (from about day 16), then huge **abominations** (from about day 45). Every 25 days the dead get stronger.
* The dead **overrun** any city with no walls and nobody inside. It becomes empty, and you have to take it back.
* Attack a grave to **seal** it for 12 days, for a little loot. A new grave opens every 16 days.
* **Survive to the day limit** and the living win together. If every living kingdom falls, the dead win.
* In bot tests on a 32×32 map, the living hold fine until about day 100. Then the waves break through, and about half the games are overrun before day 150.

**New ships and troops**
* **Warships** are tougher: 18 health, attack 3, defence 2.5.
* **🔭 Scout ship** (4★ + 1 wood, at a harbour city): sails 5 and sees 4 tiles, but can't attack. Use it to chart the seas and find enemy coasts.
* **✚ Monk**: research **Faith** (6★ + 2 stone), then train monks (4★, health 9). Click a monk, then a gold-highlighted hurt Ironling next to it: the monk heals it by a random **25% to 90%** of its full health.
* **Troop limit**: on top of food (4 + 2 per city + food), there's now a hard limit of **12 + the map size** (36 on a 24×24 map), and at most 4 Builders. Bot tests had armies of up to 77 on a 16×16 map, which was slow and messy.

**From the deep**
* **🐙 Krakens.** From about day 25 a kraken can rise in open sea (health 30, attack 4). It drags boats and ships under, but can't reach troops on land (from 3.2). Warships shooting from 2 tiles are the safe way to kill one, and slaying it pays a **bounty** of 20★ or more.
* **💰 Fortunes.** Every week or so a shipwreck, a lost caravan or a buried treasure turns up somewhere. You're told where, and it vanishes after 15 days. The first Ironling there opens it. About half the time it's gold, about a quarter of the time nothing, and the rest of the time an **ambush**.
* **The Drowned Altar.** An old altar stands on a shore. Stand an ordinary Ironling on or next to it and press **🐙 Sacrifice**: it is gone for good. The first kingdom to give **3** wins the **Idol of Cthulhu**, a relic with two powers:
  * sea monsters spare its kingdom's Ironlings;
  * every enemy next to its keeper loses 2 health each morning.

  There's only one Idol. If its keeper falls it drops, like any relic.

**Fixes**
* On The Isles the capitals are spread round the whole map now, not just the top half.

## Worlds and teams (2.6)

When you set up a Skirmish or a Campaign you now choose a **World** and the **Sides**.

**Worlds**
* **🏞 The Continent:** one big island, as before.
* **🏝 The Isles:** every kingdom starts on an island of its own.
  * The villages sit on small islands of their own, one each, and larger maps have a contested island in the middle.
  * Resources, ruins and relics are spread across the islands.
  * Everyone starts with **Sailing** and a **harbour** at the capital, because you can't take anything without boats. Troops board from any shore tile in the area of a city that has your harbour.
  * Warships matter here.
  * The Isles is a **death match** (3.0): no wonder and no domination win. Wipe out your rivals, or have the best score at the day limit.
  * The maps are a size bigger: Small 24×24, Medium 32×32, Large 40×40.
  * The computer kingdoms ship their armies across the sea: they walk to a boarding shore, sail towards the target island and land.

**Sides**
* **Free-for-all**, or **2 v 2**, **3 v 3** or **4 v 4** teams. You play on Team 1 with your allies.
* Team-mates start side by side, with the two teams facing each other across the map (or across the sea).
* Team-mates can never attack each other, they **share what they see**, and they **win together**:
  * by holding **75% of all cities** for 10 days;
  * with a team-mate's wonder;
  * by wiping out the other team;
  * or with the best team score at the day limit.
* Team games have no treaties or vassal kingdoms. It's team against team.

## Seas, harbours and warships ⚓ (2.5)

* Research **Sailing** at your capital (5★ + 4 wood). Then a Builder can raise a **harbour** (5★, 2 days of work) on a shore tile in a city's area. You can have one harbour per city.
* **Troops in boats:** any trooper standing on your harbour, or on any shore tile in the area of a city that has your harbour, can sail out onto the water. In a boat it sails 3 tiles a turn and can step ashore anywhere, which is good for landing behind the enemy. Boats defend badly, at only ×0.6.
* **Warships** (6★ + 2 wood): a city with a harbour can train them. A warship has 18 health, attack 3 and defence 2.5 (3.0). It sails 3 tiles, shoots 2 tiles (even after moving) and never leaves the water. Warships pick off troops in boats and on the coast, and batter coastal walls and towers. Each has a sail in its kingdom's colour.
* **Treasure islands:** small islands out at sea hold ruins you can only reach by boat. The first to land finds a **pirate hoard** of stars and 3 iron.
* The computer kingdoms research Sailing in mid-game, build a harbour and keep one or two warships hunting along the coast.

## Treaties 🕊 (2.5, Standard mode)

* Open the **🕊 Treaties** box in the play panel to **offer peace** to another kingdom. They have 3 days to accept or decline. If two kingdoms offer each other peace, it's agreed at once.
* At peace, neither kingdom nor its vassals can attack the other or enter its cities.
* A treaty holds for at least **10 days**. After that either side can **declare war**.
* Breaking a treaty sooner makes you an **oathbreaker**: you pay a 15★ fine, and nobody will treat with you for 20 days. Everyone is told.
* The computer kingdoms accept peace from strong neighbours they aren't attacking. They refuse anyone who is close to winning, and they end treaties with a kingdom that gets close to winning.

## The dragon egg 🥚 (on by default now)

* On day 40 (day 120 in a Campaign) a dragon egg appears near the middle of the island.
* Carry it to your capital and hold the capital for **12 days** to hatch a dragon. It has 24 health, attack 4 and defence 2.5, flies 3 tiles and breathes fire 2 tiles.
* If the carrier dies, the egg drops. Capture the capital where it is nesting and you seize it.
* Switch it off in the game setup or in Settings if you prefer.

## Special troops ★

Each civilization has one special troop that only it can train, in any of its cities. Special troops wear a small gold star instead of rank badges and **never gain ranks** (Veteran, Hero or Lord). Each has its own look:

| Civilization | Special troop | Cost | Health / attack / defence / move / range | What makes it special |
|---|---|---|---|---|
| Romans | **Legionary** | 4★ | 17 / 2.5 / 2.5 / 1 / 1 | A better-armoured warrior: banded armour, a big curved scutum shield and a short gladius |
| Britons | **Woad Raider** | 3★ | 13 / 3 / 1 / 2 / 1 | Painted with blue woad (as Caesar described). Moves through forests without stopping. Long Celtic sword, oval shield, gold torc |
| Mongols | **Keshig Horse Archer** | 4★ | 11 / 2.5 / 1 / 3 / 2 | The only mounted archer in the game. Rides 3 tiles and can **move and shoot** in the same turn |
| Egyptians | **Chariot Archer** | 5★ | 13 / 2.5 / 1.5 / 2 / 2 | A gilded war chariot with an archer. Moves and shoots, but chariots need open ground and **can't enter forests** |
| Franks | **Paladin** | 8★ | 16 / 3 / 2 / 2 / 1 | Charlemagne's heavy cavalry: great helm, kite shield, lance, and an armoured horse in your colours. Heals 2 extra each day |
| Norse | **Berserker** | 3★ | 14 / 3 / 1 / 2 / 1 | Bear-skin hood and two bearded axes. **+1 attack in a rage** when below half health |
| Japanese | **Samurai** | 5★ | 13 / 3.5 / 1.5 / 2 / 2 | Fights with a curved **katana** up close (attack 3.5) or a **bow** at range 2 (attack 2). Wears a face mask and a banner on its back |
| Persians | **Immortal** | 6★ | 15 / 2 / 3 / 1 / 1 | A tall wicker shield, a spear with a golden pomegranate, and a bow. Recovers 2 extra health every day, anywhere |

The Persian capital bonus is now called **Satrapies**, so the name "Immortals" belongs to the troop. In 1,900 bot-only test games each civilization won between 19% and 30% of the time (25% would be perfectly even).

## Barbarians and world events

Both are on by default. Switch them off with **Barbarian camps** and **World events** in the menu's game setup or in Settings.

* **Barbarians** ☠: a few wild camps sit in remote corners of the island: one on a small map, more on big ones.
  * Every 5 days each camp sends out a raider, up to 3 at a time. Raiders can be warriors, horsemen or archers, and wear horned helmets.
  * They attack any kingdom's Ironlings, towers and walls within reach of their camp.
  * A raider standing in a city with no walls **pillages** it and steals stars. Walls keep them out.
  * Attack a camp's tile to damage it (15 hp). Burning it gives loot (15★ and more as the game goes on) and a victory for the Ironling that did it.
  * Camps show on the minimap as a red ✕ once you've explored that area.
  * Barbarians never win, hold cities or count as a kingdom for victory.
  * In Rebellion mode, camps start away from the empire's lands.
* **World events** 🌍: from day 12, something happens to the whole island every 2–3 weeks. It's shown in the side panel, and in the top bar while it lasts.
  * **Gold rush:** +1★ per city per day for 5 days.
  * **Drought:** 2 less food for 4 days, so watch your troop limit.
  * **Plague:** Ironlings standing in cities lose 4 health.
  * **Harvest festival:** everyone is fully healed and vassals grow more loyal.
  * **Barbarian uprising:** a new camp appears with two raiders.

## Quests, secret missions and ranks

These are on by default. Switch them off with the **Quests & secret missions** box in the menu's game setup or in Settings.

* **Island quests** 📜: from day 6, the whole island gets a public quest. A new one starts a few days after the last one ends. The 📜 box in the side panel shows what's running and who's ahead. There are three kinds:
  * **Bounty hunt:** the kingdom that destroys the most enemy Ironlings in the next 10 days (at least 2) wins the prize.
  * **Lost treasure:** a glowing chest washes up somewhere fair to everyone. The first Ironling to step on it claims the prize.
  * **King of the hill:** a banner marks a spot near the middle of the island. The first kingdom to keep an Ironling standing there for 3 days in a row wins the prize, and that Ironling rises in rank.

  Prizes start at 15★ and grow as the game goes on. Quest spots show through the fog of war and are ringed on the minimap.
* **Secret mission** 🎯: every kingdom always has one, and only it knows what it is. Examples are "Destroy 6 enemy Ironlings", "Capture 2 cities", "Have 2 more towers", "Raise a Hero" and "Take a city from Boudica". The target is always set from where you stand now, so you always have real work to do. Finishing one gives you a Veteran knight and 5★, plus 5 points of score, and then you get a new mission. Everyone else is only told that you completed one.
* **Ranks** ⭐: an Ironling earns a victory each time it destroys an enemy Ironling or captures a city. At 2 victories it becomes a **Veteran** with +1 attack, at 5 a **Hero** with +1 defence as well, and at 8 a **Lord** (see Lords and vassal kingdoms). Each promotion fully heals it. Gold stars above an Ironling show its rank.

Because quests and missions add stars, the default wonder cost went up from 300★ to 350★. That keeps wonder and domination wins about as common as before.

## Rules in brief

* The map is 16×16 by default (`map_size`). Diagonal moves count as one step. Water and mountains block ground units. Entering a river ends a unit's move.
* **Forests slow troops down.** Each forest tile costs 2 moves, and an Ironling that starts its turn in the trees has 1 move less until it gets out. Every Ironling can always take at least one step, so warriors and defenders (1 move) walk into forests as normal. Woad Raiders move through forests freely, and chariots can't enter them.
* Units (train them in your own cities, one per city per day):
  * **Builder** (2★): never fights; needed for every build (see *Builders, resources and research*).
  * **Warrior** (2★): sturdy, with 14 health and good armour, but it has to stand **next to** its target.
  * **Archer** (3★): shoots from **3 tiles** away and moves 2 tiles, but each turn it either **moves or shoots**, never both. It has only 8 health and light armour.
  * **Defender** (4★): the toughest Ironling, for holding cities.
  * **Knight** (5★ + 1 iron, needs Stables): hits hard and moves 2 tiles.
  * **Horseman** (4★, needs Stables): a warrior on a horse. It has the same strength as a warrior (14 health, attack 2, defence 2, fights next to its target) but rides up to **3 tiles**. Forests and rivers still stop it. Great for grabbing villages, ruins and quest treasure, and for chasing raiders. Mongols train horsemen for 3★ in their capital.
* Mountains can't be crossed by any Ironling (only a dragon can fly over them).
* **Resources:** fruit 🍎, fish 🐟 (in the water) and ore ⛏ lie around the island. A city can harvest any of them in the 3×3 block around it, once each: fruit costs 2★ for +1 food, fish 3★ for +1 food, and ore 4★ for +1★ a day. Every capital starts next to one fruit and one ore.
* **Farms** 🌾 (3★): build them on open plains next to a city for +1 food each (+2 with Irrigation).
* **Fishing huts** 🛖 (2★, at most 2 per city, needs a Builder): build one on a shore tile in your city area.
  * Next to **fish**: +1 food every day.
  * Next to open water with no fish: a **50/50 chance** each day of +1 food.
  * In the middle of a field with no water next to it: nothing.
  * When you place one, the tiles are coloured: cyan for fish, blue for water, grey for dry.
* **Food and the troop limit:** you can have 4 Ironlings, plus 2 per city, plus 1 per food. If you go over the limit (for example after losing a city), Ironlings away from home lose health every day until you're back under it.
* Harvesting, a farm, walls, a tower, a camp or a wonder is a **project** that needs a Builder on site, and each city works on **one project at a time**, as well as training one Ironling a day.
* **Ruins** 🏛: the first Ironling to step on a ruin explores it and gets a random reward: treasure, a band of recruits, an old map that reveals the land around it, an ancient weapon (+1 attack for good), or sometimes a trap.
* **Turn order** is shuffled every day, so no kingdom always moves before its neighbour.
* Income: your capital gives +3★ a day and each village +1★. Units heal every day.
* To capture a city, a unit must start its turn standing on it.
* **Defence bonuses:**
  * garrisoned in your own village or capital: ×1.5;
  * the same city with its walls standing: **×1.7**, so walls are worth building;
  * in a forest: ×1.3;
  * anywhere else inside your own city areas: ×1.1.
  * The Britons' Hillfort adds +0.5 in their own capital.
* **Surround to win fights:** count the attacker plus each of your other Ironlings standing next to the target. With 2 you get +20% attack, and with 3 or more +40%. This works against Ironlings, walls and towers. When you're playing, the red attack tiles show the bonus when you hover over them.
* **Sieges:** a city with an enemy Ironling right next to it heals slowly and can't train new Ironlings. You can switch the training part off in Settings.
* **City area:** the 3×3 block around each city belongs to it. It's tinted and outlined in the owner's colour. Areas never overlap.
* **Walls** cost 5★ and are built on a city tile. They have 15 hp (24 once you research Masonry). While they stand, enemies can't enter or capture the city. Enemies break them by attacking the city tile when no unit is inside. Repairs cost 5★ and aren't allowed while an enemy unit is next to the city (siege).
* **Towers** cost 6★, with at most 2 per city, on free plains or forest tiles inside the city area. They have 12 hp, block their tile, and at the end of their owner's turn shoot the weakest enemy within 2 tiles. Attack a tower's tile to damage it. Towers change sides when their city is captured.
* A kingdom with no cities left falls.
* **Ways to win** (choose them in Settings):
  * **Conquest:** be the last kingdom standing. This is always on.
  * **Domination:** own 60% of all cities for 10 days in a row. Everyone is warned as soon as a kingdom gets there.
  * **Wonder:** spend 350★ and 3 days of Builder work to raise a wonder in your own capital and keep that capital for 20 days. Everyone is told where it is, and if the capital is captured the wonder is torn down.
  * **Score:** if nobody has won by the day limit, the highest score wins (cities, army, stars and defences). Scores are shown openly in the side panel.
  * The **Victory watch** box in the side panel shows anyone who is close to winning and how many days they have left.
* **Dragon egg:** on by default (see *The dragon egg*).
* Fog of war: each AI sees only what is near its own units and cities. It keeps its own private notes from day to day, and it can send messages to other kingdoms, which may be true or false.

## How this differs from the video that inspired it

In the video every Ironling is a separate AI agent. Here each kingdom has a single commander, which keeps a full game to a few hundred calls rather than thousands. The engine has no warships, and the fallen kingdoms don't come back.
