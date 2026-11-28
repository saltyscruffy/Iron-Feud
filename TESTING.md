# Iron Feud 3.5: tester guide

Thanks for helping test Iron Feud! This is an early release for friends, so expect a few rough edges. Your notes decide what gets fixed next.

## Getting the game

Pick whichever is easiest:

| You have | Do this |
|---|---|
| The downloads page link from Sam | Pick your device and follow the note under the button. |
| An invite link from Sam | Just open it, on any phone, tablet or PC. Type your name, pick a kingdom and play. Nothing to install. |
| Any computer, tablet or phone | Open the **Iron Feud website** Sam sends you, or the **IronFeud.html** file, in Chrome, Edge, Safari or Firefox. The first load downloads about 10 MB, so it needs internet. After that it starts quickly. Your games stay saved in that browser. |
| iPhone or iPad | Open the website in Safari, then **Share → Add to Home Screen** for an app icon. |
| Android | Install **IronFeud-Android.apk**: copy it to the phone, open it, and allow installs from that app when Android asks. Or use the website. |
| Windows | Unzip **IronFeud-Windows** and run **IronFeud.exe** from inside the folder. If Windows SmartScreen warns you, choose **More info → Run anyway**. |
| Mac | Unzip **IronFeud-Mac** (pick `AppleSilicon` for M1 and newer Macs, `Intel` for older ones), then unzip **Iron Feud.app.zip** inside it and move **Iron Feud.app** to Applications. The first time, right-click it and choose **Open**, then **Open** again. Gatekeeper only asks once. |
| Python 3 installed | Run `python ironfeud.py`. |

The Windows, Mac and Android versions and the website aren't in the kit. GitHub builds them (see the steps for Sam below), and Sam sends them to you.

## What to try (about an hour, spread over a few sessions)

1. **How to play.** Do a couple of the lessons. Are they clear?
2. **A Skirmish.** Play a small map against 3 bots on Normal. Does it feel fair? Too easy or too hard?
3. **Online with Sam.** Join a game from Sam's invite link, ideally on your phone away from his Wi-Fi. Does it feel quick enough? Did anything not work for you as a guest?
4. **Talk to a rival.** In the treaty panel, press 💬 next to a kingdom, send a message and offer a deal. Do the answers make sense?
5. **Story Book II.** Try a chapter or two after *The Iron Crown*. Is the goal clear? Too hard?
6. **Seasons and diplomacy.** Play past day 30 to see a full year. Offer peace, break a treaty, and pay or refuse a bot's demand.
7. **Map editor and replays.** Draw a map, save it and play it. After a game ends, watch the replay.
8. **Sound.** Are the war cries, battle sounds, music and nature sounds pleasant together? Is anything too loud or too quiet? (Options → Audio.)

## Telling us what you found

Use **💬 Send feedback** in the main menu. Choose what it's about, write a few lines and press **📨 Send it**. It goes straight to Sam. If the game ever stops with "Something went wrong", press **Send crash report**.

If Send it isn't there or doesn't work, pick one of these instead:

* **Email it**, or **Copy** it and paste it into a message.
* **Save it**. This puts it in the `feedback` folder; zip the folder up and send it over. (In an online game, saved feedback goes to Sam's PC.)

For a bug, the most useful note says:

* what you were doing
* what you expected
* what happened instead
* whether it happens again if you try

A save file helps too. You'll find it in the `saves` folder, or use Load game.

---

## For Sam: checks before sending this out

None of these could be tested from the build machine, so do them once yourself:

- [ ] **Set up the GitHub builds (once, about 15 minutes):**
  1. On github.com, make a new **private** repository (tick *Add a README*).
  2. **Add file → Upload files**: everything from the kit except `IronFeud.html` and `TESTING.md`, then **Commit changes**. Never upload your real `.env`.
  3. **Add file → Create new file**, name it exactly `.github/workflows/build.yml`, paste in the contents of `build.yml` from the kit, then **Commit changes**.
  4. Open the **Actions** tab. **Build Iron Feud** runs by itself (or press **Run workflow**) and takes 5–15 minutes. The downloads are under **Artifacts** at the bottom of the run: Windows, Mac, Website and Android.
  5. After an update, upload the new files the same way, and the builds run again.
- [ ] **Windows build:** run it on a Windows PC with no Python installed, and check a game starts.
- [ ] **Mac build:** open IronFeud-Mac-AppleSilicon (or -Intel) on your MacBook (right-click → Open the first time).
- [ ] **The relay (once, about 10 minutes):**
  1. Sign up at **render.com** with your GitHub account.
  2. **New → Blueprint**, pick the repository, **Apply**.
  3. Render asks for **FEEDBACK_TOKEN**: make a fine-grained GitHub token with *Issues: Read and write* on the Iron Feud repository only (the README shows exactly where), and paste it in.
  4. When it's **Live**, open its address. It should say "Iron Feud relay". Send Claude the address so every copy of the game uses it.
  - Full steps, and what to do if Blueprint doesn't show your repo, are in the README under *What's new in 3.5*.
- [ ] **An online game:**
  1. On the PC, start a Skirmish with two kingdoms set to **Human**.
  2. Open **Play with friends**, paste the relay address and press **Open an online room**.
  3. Open the link on your phone **on mobile data, not Wi-Fi**. Pick the other kingdom and play a few days.
  - Check that the phone can't see your kingdom's view, and that its menu only shows Play with friends, Options and Feedback.
- [ ] **The website:**
  1. Unzip the **IronFeud-Website** download and drag the folder onto **app.netlify.com/drop**.
  2. Open the address it gives you, on a PC and on your phone.
  3. Sign up free to keep the site, or it's deleted after an hour.
- [ ] **Android app:** install IronFeud-Android.apk on an Android phone if you have one, or ask an Android tester. It needs internet the first time it starts. If the *android* step failed in Actions, send me its error. The other builds are unaffected.
- [ ] **Your .env:** keep it out of anything you send. The builds, the website, the relay and IronFeud.html never contain your API keys. Friends who want AI rivals add their own keys in **AI & advanced rules**.

If any step fails, send the error message or a screenshot. Each one is usually a quick fix.
