# ScreenPlink

This is a ***laser shooting game***. Your monitor is the target.

You shoot your own monitor with either a laser training pistol or with your own gun & laser bullet. A webcam watches the
monitor (instead of watching you), the app figures out which pixel you hit, punches a bullet hole there and
plays the shot. Targets fall, scores count, the gun's magazine runs dry.

Full source code included with the build. Free, offline, no account, no ads. Version 1.1 works on Windows only. Feel free to clone and make it work for Mac if you feel like it.

**Three places I think this belongs.** A man cave or a games room, obviously.
But also a **gun shop**, where a corner of the floor lets a customer put real
trigger pulls through their own gun with a laser cartridge, which beats a dry
click and a nod. And a **bar**, next to the darts. The licence is Apache-2.0, so
commercial use is fine and you owe me nothing.

**The constraint is light, not space.** You need a corner where you can bring
the light down enough for the camera to see the dot, and then keep it there.
Not darkness: you still want to see your sights. A dimmable corner beats a
bright showroom every time, and constant beats bright. Past that it is a matte
monitor, a Windows PC and a webcam that does 60 fps.

<p align="center">
  <a href="https://youtu.be/tg2Bt8K5IE0" target="_blank" rel="noopener">
    <img src="media/trailer-thumb.jpg" width="900"
         alt="Watch the trailer: two laser pistols shooting figures on a monitor">
  </a>
</p>

<h3 align="center">
  🎬 <a href="https://youtu.be/tg2Bt8K5IE0" target="_blank" rel="noopener">Watch the trailer</a>
  &nbsp;&nbsp;&nbsp;
  🔬 <a href="https://youtu.be/pIdJhRYK-Bw" target="_blank" rel="noopener">How it actually works</a>
</h3>

<p align="center">
  <a href="https://github.com/vkorost/screenplink/releases/latest"><b>&#11015;&nbsp; Download for Windows</b></a>
  &nbsp;&nbsp;v1.1.0, 232&nbsp;MB, no Python needed
</p>

<p align="center"><i>The trailer is what it is. The second one is the physics:
why the monitor has to be matte, and why an ordinary webcam is enough.</i></p>

### If you set this up, I would like to see it

Especially in a shop or a bar. Tell me what hardware you used, what broke, and
what people asked for, and send pictures or video of it running. I am genuinely
collecting this: one monitor and one webcam is the honest limit of everything
here, and footage from somebody else's corner is worth more to me than any
feature. If shops or bars find it useful, I will build the next version with
them in mind.

Find me here: **[linktr.ee/vkorost](https://linktr.ee/vkorost)**

---

## What you get

- **Nine drills.** Static targets, an escalating ball, bouncing balls, reaction,
  clear the board, **clay pigeon**, pop-up figures, a figure that walks in and
  back out, and a soldier who takes hits and drops.
- **Clay pigeon, new in 1.1.** A disc is thrown from the left, the right or
  either bottom corner, with a low crossing throw about one in five. Break it
  before it lands. It speeds up every time you hit one, and in two-player mode
  there are two birds in the air.
- **Fifteen figures** with scoring rings printed on them, and a fall for each.
- **A magazine, set to yours.** Seventeen by default; the up and down arrows set
  it to anything from 6 to 30 and the app remembers it, so you train against the
  gun you carry. Every shot spends a round, hit or miss, and firing on empty gets
  you a click instead of a bang. The right arrow adds ten rounds to the string
  you are shooting when you want to carry on.
- **Two players on one screen**, left and right, scored separately, each with
  their own magazine and their own score. Play someone else, or take both halves
  yourself with a pistol in each hand and work your weak side. **Two lasers
  landing in the same camera frame are detected as two separate shots**, so
  firing together is not a problem.
- **Set the pace yourself.** Page Up and Page Down change how fast the targets
  move, and each drill remembers its own setting between sessions. Slow a drill
  down while you learn it, speed it up when it stops being hard.
- **Shoot the menu.** The menu is targets too, so you never need the keyboard.
- **It sets itself up without you firing a shot.** It photographs its own markers
  on the screen to learn where the screen is and which pixel is which, so
  calibration costs you no ammunition and no patience.
- **It tells you when it is ready**, in about thirty seconds, or tells you the one
  thing to fix.

📖 The [User Guide](manual/README.md) describes the gameplay exactly: every drill
and how it is scored, the magazine, two players, and every key.

## Why this exists

In Q4 2026 I went looking for a free game that would let me shoot moving targets
on my own computer monitor with my laser trainer pistols. I did not find anything
quite like that.

So I [read up on the dry-fire laser landscape][book], and worked out that it
ought to be possible, provided the monitor is matte and the camera does at least
60 frames per second. Then I built the game I wanted, to my own taste and my own
requirements.

I am sharing it in case a few other people find it useful.

## What you need

| | |
|---|---|
| **A matte screen** | Anti-glare, not glossy. A matte television works and a glossy monitor does not, so test the screen rather than the category. This one is not negotiable. See the physics below |
| **A webcam** | Anything that does 60 fps. It goes *beside* the monitor, angled at it, not downrange |
| **A laser trainer** | Any visible red (650 nm) cartridge or trainer pistol. Two work at once |

### Two setups, honestly

Version 1.0 was built and measured against exactly one rig: a Dell U4320Q
(42.5″ 4K, matte) watched by a Razer Kiyo Pro, shot with two LaserLyte LT-TTL
trainers.

Version 1.1 added a second, and it was worth more than any feature. A **Samsung
S95H** (77″ matte QD-OLED **television**) driven by a markedly slower PC, same
camera, same trainers. It measured 98% of trigger pulls detected and calibration
good to about a millimetre, so a television is not disqualified by being a
television, only by being glossy.

**The slower machine is the part worth repeating.** Several costs that the first
PC absorbed with no visible symptom were large enough on the second to overrun a
frame, and they showed up as stuttering targets and as shots landing behind a
target that was clearly hit. Nothing was wrong that the first machine could see.
Most of what is in 1.1 came out of that.

Nothing is hard-coded to either rig, and the app measures your camera and your
room rather than assuming mine. But two screens and one webcam is still two
screens and one webcam. Your camera may report its exposure differently, your
panel may scatter the dot differently, and you may meet something I never did.

That is what [TROUBLESHOOTING.md](TROUBLESHOOTING.md) is for. It is written from
the faults this hardware actually produced, and it lists the numbers a healthy
setup gives, so you can tell how far yours is from working. If you hit
something that is not in it, open an issue: numbers from a second rig are worth
more to this project than any feature.

## Get it

**[Download the latest release](https://github.com/vkorost/screenplink/releases/latest)**, unzip it anywhere, and run
**`Play.cmd`**. That is the whole installation: no Python, no dependencies, no
installer. Windows only for now.

Run **`Doctor.cmd`** first if you want to know which of your cameras is fit for
this before you start. It tests every one it finds and writes
`doctor-report.txt` beside itself.

**Or do not set it up at all: ask Claude Code to.** Unzip the release, open the
folder with [Claude Code](https://claude.com/claude-code), and ask it to set up
the app. The release ships a `CLAUDE.md` written for exactly that job, and an
`.mcp.json` so the session finds the app's own tools by itself. Nothing to
configure first. It runs the camera doctor, picks the camera that is actually
pointed at your monitor (by what each one measures, not by its name), starts the
app, reads what the app measured about your room, and tells you when to shoot or
which one physical thing is in the way.

This is how the author sets it up now. See [Asking the app what it sees](MCP.md).

If you would rather run from source, or you are on a machine where you build
your own things:

```bat
python -m venv app\.venv
app\.venv\Scripts\python.exe -m pip install -r app\requirements.txt
app\scripts\Play.cmd
```

Close the game with **Escape**, then Enter or Space on YES: it asks first, so a stray keystroke cannot end a string. Never End Task because a force-killed app can leave the webcam needing a replug.

---

## The physics, briefly

Your trainer fires about 100 ms of red light per trigger pull. At 60 frames per
second the camera gets six looks at it, which is what makes an ordinary webcam
enough: six frames is a shot, one frame is noise.

The detector does not hunt for *bright*. It hunts for *red*, meaning red minus
the stronger of green and blue. That is why the whole game is grey and dim.
Anything red on that screen is something the camera could mistake for your laser,
and anything bright underneath the dot drowns it.

The reason the panel must be matte is the same sort of thing. A matte coating
scatters the dot, so a camera off to one side can see it. Glossy glass reflects
it away instead, in a direction that changes with every shot, so no camera
placement can follow.

<p align="center">
  🔬 <b><a href="https://youtu.be/pIdJhRYK-Bw" target="_blank" rel="noopener">
  The full explanation is a short video</a></b>
</p>

## If you are building something like this

The whole thing was written by [Claude Code](https://claude.com/claude-code)
over about two weeks. I directed it, shot at it, and decided what was
acceptable, but I did not write the implementation.

**[Built with Claude Code](BUILT-WITH-CLAUDE.md)** is the index to how that
worked: giving an agent an instrument instead of a log, making tests that can
actually fail, and gating the word "ready". It links everything else worth
reading.

The file underneath it is **[Lessons learned](LESSONS-LEARNED.md)**:
twenty-five findings, each with the measurement that caused it.

I am putting it in front of you because almost none of it is about lasers. It is
about the things that go wrong when a program has to measure the physical world
and then decide something on the strength of it:

- I chose an exposure by a number that **correlated** with what I cared about
  instead of the thing itself, and darkening the room, the single best condition
  this app can have, is what broke it.
- My whole-launch test harness **exited after its first launch and reported
  success**, for as long as it had existed. A figure I had quoted for days had
  never been measured.
- A cleanup worked for weeks **because of what happened to run after it**, and
  failed the day that stopped being true.
- One missing file raised an exception inside a paint handler, and the app spent
  days telling me to unplug a camera that was measuring sub-millimetre accuracy
  four seconds earlier.

If you are writing anything with a camera, a real-time loop, or a program that
has to diagnose its own hardware and explain itself to a human, I think you will
recognise several of these, and some of them are cheaper to read about than to
find. There is nothing personal in that file and nothing specific to my setup.

## Read more

| | |
|---|---|
| 📖 **[User Guide](manual/README.md)** | Thirteen chapters: the screen it needs, setup, the nine drills, the magazine, the score, two players and every key. PDF and EPUB included |
| 🔧 **[Troubleshooting](TROUBLESHOOTING.md)** | When the app does not work. Start at the top: the most common fault is not in this app at all |
| 🗺️ **[Project layout](PROJECT-LAYOUT.md)** | Every folder, for anyone changing the code |
| 🤖 **[Built with Claude Code](BUILT-WITH-CLAUDE.md)** | How an agent developed and debugged a program that measures the physical world, when it cannot see the monitor or pull the trigger. The index to everything below |
| 🧭 **[Lessons learned](LESSONS-LEARNED.md)** | Twenty-five things this project got wrong and what each one cost. Mostly not about lasers: measuring the wrong quantity, checks that could not fail, a cleanup that only worked by accident, a note that stopped being true |
| 🤖 **[Asking the app what it sees](MCP.md)** | The app answers questions about itself while it runs, over MCP or plain HTTP: what the detector scored, what is painted, what it measured and why. Measurements, never conclusions |
| 📕 **[Laser Training for Home Shooters][book]** | A Q4 2026 book on the laser dry-fire category: the apps, the targets, the sensors, the scoring and the failure modes. Built from a few AI deep-research reports over vendor documentation and owner reports, with nothing in it bought or borrowed. It is not about this project. It is a survey of dry laser shooting that I built for myself, to understand the landscape and to check whether what I was about to build already existed in some shape or form |

## Issues and pull requests

Both are open.

Setting expectations honestly: this is one person's side project, built in two
weeks against one monitor and one webcam. There is no support commitment and no
promise about response times. What there is, is an app that measures everything
it does and writes it down, so a problem can usually be diagnosed from a file
rather than from a conversation.

**If something does not work**, the two files that answer most questions are
`app\logs\camera_lab.log` (one `GATE` line per launch, carrying the verdict,
the calibration error, the frame rate, the noise floor and the detection bar)
and the `doctor-report.txt` that `Doctor.cmd` writes. Paste those rather than
describing the symptom. [TROUBLESHOOTING.md](TROUBLESHOOTING.md) explains what
each number means and what a healthy one looks like.

**The most useful thing anyone can send is a second rig.** A different panel, a
different camera, a different room. There are two displays here now, a matte
monitor and a TV, but both of them hang off Windows machines and every number
in this README came from the monitor. The honest limit of this project is still
that almost nothing is known about anything else.

### Pull requests: please include a video

Code is cheap now. Anyone can ask a model for a feature and get back something
that compiles, and a good deal of it even looks right. What is still expensive
is evidence, and evidence is the only thing this project runs on. Every number
in this README was measured, and nothing in here was believed until a laser had
been fired at it.

So the bar for merging is not that the code looks correct, and it is not that
the suite passes. It is **a link to a short video**: the app running on real
hardware, a real laser trainer being fired at the screen, and the thing you
changed visibly working. Phone footage is fine. Thirty seconds is fine. Point
the camera at the monitor, shoot it, and let me see the holes appear.

That matters most for the things this repository has never been able to test
for itself:

- a projector, or any display that is not a matte monitor
- macOS, Linux, or anything that is not Windows
- a different camera, a different panel, a different room
- anything touching detection, calibration, or timing

The reason is not distrust. I can test two setups here, both of them Windows:
one machine driving a matte monitor, another driving a TV. A projector, a Mac
or a Linux box I simply cannot check. A change I cannot verify is a change I
would be publishing on somebody else's word, to people who download a release
and reasonably expect it to work. I am not able to do that, however good the
diff reads.

Two smaller asks while you are here. The full test suite ships with the release
and with the repository, needs no camera and no screen, and runs with
`app\scripts\run_tests.bat`, so please run it. And read
[LESSONS-LEARNED.md](LESSONS-LEARNED.md) first, because several of the things
that look like dead weight in this codebase are load-bearing for reasons that
cost days to find.

**And if the video is more trouble than the change is worth, that is genuinely
fine.** Fork it and keep it yours. Apache-2.0 lets you do whatever you like
with this, you owe me nothing, and I would honestly rather you ended up with a
version that does exactly what you want than with a pull request that neither
of us can stand behind. No hard feelings in either direction, and the fork is
not a consolation prize. It is often the better answer.

## Credits, and what is actually mine

The **code** is mine and is [Apache-2.0](LICENSE). The **assets are not all mine**
and do not come under that licence, so if you fork this, they travel with their
own terms rather than with mine.

| | |
|---|---|
| **Sound effects** | From [Pixabay](https://pixabay.com/sound-effects/) |
| **Images** | The startup screen, the fifteen target figures and their falls, the menu tiles and the magazine round were all generated with **Google Gemini** |
| **Spoken lines** | Generated with [ElevenLabs](https://elevenlabs.io): twenty-two lines in three voices |

The packaged release also bundles third-party libraries, two of them under the
LGPL. They are listed with their sources in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

## Safety

This is dry-fire practice: a laser cartridge or a laser pistol, and **no
ammunition anywhere in the room**. The app cannot know what is in your hand, so
that part is yours. The trainers are 5 mW Class IIIa. They will not harm an LCD,
but do not look into the muzzle.

---

<p align="center">
  <img src="resources/images/StartupScreen-v01.jpg" alt="ScreenPlink: turn your monitor into a laser dry-fire range" width="820">
</p>

[book]: https://github.com/vkorost/laser-dry-fire-field-guide
