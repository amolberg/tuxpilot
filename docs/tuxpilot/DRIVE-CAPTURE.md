# Drive capture checklist (signal decoding)

Goal: one drive that lets us find the **blind-spot (BSD/LCA)** signal and a set of other body signals in the CAN
log. openpilot records everything on the CAN bus whenever the car is on. It doesn't need to be engaged.
What we're missing is **when** things happened, and that part is your job.

**Safety first:** the driver drives. A **passenger** does the marking and note-taking. If you're alone, only use
steps marked 🅿️ (parked) and the voice memo. Never look at the phone or the comma while driving.

## Before you leave (2 min, parked)

1. In the car's settings (head unit → driving assistance), make sure **Blind Spot Detection** and **Lane Change
   Assist** are **ON**. (Optional, later in the drive: RCTA and door-open warning ON too.)
2. Phone: start a **voice memo** (or have the passenger open a notes app). Leave it running for the whole drive.
3. Turn the car on (comma screen goes onroad). As the **first mark**, swipe **left** on the comma's onroad screen
   (the bookmark gesture) and at the same moment say "**sync**" into the voice memo.
   This lines up phone time with log time.

## Marking events

Each time one of the events below happens, the passenger swipes left on the comma screen (bookmark) **and** says
the label out loud for the voice memo (e.g. "left blind spot on", "left blind spot off"). If you're alone and
driving, only speak. Don't touch the screen.

Say **on** when it starts and **off** when it ends. A rough second is fine. Speaking the start and end is
better than only marking a moment.

### A. Blind spot (most important): aim for 10+ passes per side

Multi-lane road (motorway or dual carriageway), normal traffic.

| Label | When | What we learn |
|---|---|---|
| `left BSD on/off` | The **left mirror warning lamp lights steady** (a car is in your left blind spot) / goes out | Left BSD level 1 |
| `right BSD on/off` | Same, right mirror | Right BSD level 1 |
| `left LCA on/off` | Blinker **left** while the left lamp is lit (lamp **flashes** / chimes). Only signal; don't change lanes | Left level 2 (BSD + blinker) |
| `right LCA on/off` | Same, right | Right level 2 |
| `blinker left, clear` | Blinker left with **no** car in the blind spot | Negative example (must not trigger) |
| `blinker right, clear` | Same, right | Negative example |

Also useful: a few passes where a car **overtakes you quickly** and a few where **you overtake** a car
(it stays in the blind spot briefly from behind).

### B. Other signals (do these parked 🅿️, car on, at the start or end; takes about 5 min)

Do each one **3 times**, with ~3 s between on and off, and say the label each time.

| Label | Action |
|---|---|
| `door FL/FR/RL/RR open/close` | Open and close each door |
| `trunk open/close`, `hood open/close` | Tailgate; bonnet if easy |
| `belt driver/passenger off/on` | Unbuckle / buckle |
| `hazards on/off` | Hazard switch |
| `low beam on/off`, `high beam on/off`, `fog rear on/off` | Light switch / stalk (set the light switch to manual, not AUTO) |
| `wipers int/low/high/off`, `washer` | Wiper stalk positions; one washer squirt |
| `brake press/release` | Firm brake pedal press, parked (brake lights) |
| `EPB on/off` | Electronic parking brake switch (foot on brake) |
| `auto hold on/off` | Auto-hold button |
| `gear P/R/N/D` | Shift through, foot on brake |
| `drive mode eco/normal/sport`, `regen 1/2/3/one-pedal` | Change drive mode / regen level |
| `LKA button`, `star button`, `cruise main` | Any steering-wheel buttons not already decoded |
| `RCTA` | (optional) Reverse out of a parking space with traffic passing behind |

## After the drive

1. Note the **date and approximate start time** of the drive, and how long it was.
2. Turn the car off and wait for the comma to go offroad. The device maintainer pulls the **rlogs** (full CAN
   logs, not just qlogs) for that route. You don't need to do anything on the device.
3. Send the voice memo (or a transcript), or type the labels into a CSV. Either use **memo times** (seconds after
   the "sync" mark, which we convert using that bookmark's time in the log) or **clock times** read from the
   phone (`HH:MM:SS`, say which time zone):

   ```csv
   label,start_s,end_s,note
   bsd_left,312.0,315.5,truck overtaking
   lca_left,402.0,404.0,
   blinker_right_clear,450.0,453.0,
   door_fl,14:32:10,14:32:13,parked (clock time)
   ```

   This is the timeline format `tuxpilot/tools/can_correlate.py` reads (see `tuxpilot/tools/README.md`).
   An empty `end_s` means a single moment.

That's it. One good drive with 10+ blind-spot passes per side should be enough to confirm the BSD signal and
enable it.
